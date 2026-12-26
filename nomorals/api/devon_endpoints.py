"""Devon's own standalone endpoints.

One small stdlib-only HTTP service that offers, as HTTP endpoints, the
capabilities other systems normally reach through WhatsApp bots — so a
system that cannot run the full Devon body can still call Devon for
them.  It wraps the libraries NoMorals already has instead of
rebuilding them; where a capability needs something this box does not
have (a model checkpoint, a binary, an API key), the endpoint answers
``503 unavailable`` naming the missing piece instead of faking a
result.

What the WhatsApp bots use, and what Devon offers instead
----------------------------------------------------------
* **ChatGPT-style chat** — bots POST ``https://api.openai.com/v1/chat/completions``
  with a key (model ``gpt-4o-mini`` is the usual pick). Devon offers the
  same shape at ``POST /v1/chat/completions``, backed by her own LLM
  router (Groq / OpenAI / DeepSeek / Gemini / OpenRouter / Venice /
  Ollama / llama.cpp, from env keys — see :func:`_chat_router`). No
  key configured means an honest 503, never a hallucinated reply.
* **Sora-style video** — bots call OpenAI's Videos API
  (``POST https://api.openai.com/v1/videos``, poll ``GET /v1/videos/{id}``,
  fetch ``GET /v1/videos/{id}/content``; models ``sora-2`` / ``sora-2-pro``).
  Devon offers the same shape at ``POST /v1/videos`` etc. OpenAI shut
  the Sora 2 Videos API down on 2026-09-24 (calls return 410 Gone), so
  no request is forwarded to it any more: every video renders on
  Devon's own video pipeline (``nomorals.media.videogen`` — neural
  LTX/Wan when a model is present, motion/code render otherwise), and
  a ``sora-*`` model name is answered with that local render plus a
  note saying Sora is retired.
* **Image generation** — bots call ``POST https://api.openai.com/v1/images/generations``
  (keyed) or the keyless-ish ``GET https://gen.pollinations.ai/image/{prompt}``
  (Pollinations now requires a key for generation). Devon offers
  ``POST /v1/images/generations`` backed by ``nomorals.media_edit.generate``
  (local native/diffusers/HF rungs, paid Leonardo/Stability/NanoBanana
  only on explicit opt-in).
* **Image editing** — bots call remove.bg / DeepAI / hosted editors
  (all keyed) or edit locally with Pillow/Sharp. Devon offers
  ``POST /v1/images/edits`` backed by her own op library
  (``nomorals.media_edit`` — the same ops behind ``/imgedit``), plus
  ``POST /v1/devon/removebg``, ``/v1/devon/sticker`` and
  ``/v1/devon/meme``.
* **The rest of the bot menu** — OCR, QR, currency, TTS/STT, lyrics,
  downloads, translate, weather, Wikipedia, units, short URLs, bible
  lookup — each as ``/v1/devon/*``, backed by the same providers the
  chat commands already use (tesseract, open.er-api, lrclib, yt-dlp,
  open-meteo/wttr.in, bible-api.com, is.gd/tinyurl …).

Long jobs (image/video generation, downloads) are asynchronous:
``POST`` returns ``202`` with a job id; poll ``GET /v1/jobs/{id}``;
fetch the file at ``GET /v1/devon/media/{file}``.

Configuration (all env, all optional; no hard caps — a limit of 0
means unlimited, which is the default):
  ``DEVON_ENDPOINTS_HOST`` (default ``127.0.0.1``),
  ``DEVON_ENDPOINTS_PORT`` (default ``8765``),
  ``DEVON_ENDPOINTS_HOME`` (default ``<NM_HOME or ~/.nomorals>/devon-endpoints``),
  ``DEVON_ENDPOINTS_TOKEN`` (bearer token; when unset the service is
  loopback-only — binding a public host without a token refuses to start),
  ``DEVON_ENDPOINTS_ALLOW_MOCK=1`` (let the deterministic offline mock
  provider answer chat — for tests and offline boxes; never on by default),
  ``DEVON_ENDPOINTS_MAX_BODY_MB`` (default 0 = unlimited),
  ``DEVON_ENDPOINTS_WORKERS`` (default 0 = profile-aware lane width),
  ``DEVON_ENDPOINTS_JOB_TTL_HOURS`` (default 0 = keep jobs until deleted).

Run it: ``python -m nomorals.api.devon_endpoints [--host H] [--port P]``.
"""

from __future__ import annotations

import base64
import cgi
import contextlib
import hashlib
import json
import mimetypes
import os
import re
import secrets
import threading
import time
import traceback
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------


class HttpError(Exception):
    """An error that maps straight onto an HTTP response."""

    def __init__(self, status: int, code: str, message: str,
                 hint: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.hint = hint


class Unavailable(HttpError):
    """503: the capability exists, but this box cannot serve it yet."""

    def __init__(self, code: str, message: str, hint: str = "") -> None:
        super().__init__(503, code, message, hint)


def _err_body(err: HttpError) -> dict[str, Any]:
    body: dict[str, Any] = {"error": {
        "code": err.code, "message": err.message, "status": err.status}}
    if err.hint:
        body["error"]["hint"] = err.hint
    return body


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8765
    home: Path = field(default_factory=lambda: Path(
        os.environ.get("DEVON_ENDPOINTS_HOME", "") or
        os.path.join(os.environ.get("NM_HOME", "") or
                     os.path.expanduser("~/.nomorals"),
                     "devon-endpoints")))
    token: str = ""
    allow_mock: bool = False
    max_body_mb: int = 0  # 0 = unlimited (the default: no hard caps)
    workers: int = 0  # 0 = profile-aware lane width
    job_ttl_hours: int = 0  # 0 = keep until deleted

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            host=os.environ.get("DEVON_ENDPOINTS_HOST", "127.0.0.1"),
            port=_env_int("DEVON_ENDPOINTS_PORT", 8765),
            token=os.environ.get("DEVON_ENDPOINTS_TOKEN", ""),
            allow_mock=os.environ.get(
                "DEVON_ENDPOINTS_ALLOW_MOCK", "") == "1",
            max_body_mb=_env_int("DEVON_ENDPOINTS_MAX_BODY_MB", 0),
            workers=max(0, _env_int("DEVON_ENDPOINTS_WORKERS", 0)),
            job_ttl_hours=_env_int("DEVON_ENDPOINTS_JOB_TTL_HOURS", 0),
        )

    def check_bind(self) -> None:
        if self.host not in ("127.0.0.1", "localhost", "::1") and not self.token:
            raise HttpError(
                400, "token_required",
                "refusing to bind a non-loopback host without "
                "DEVON_ENDPOINTS_TOKEN — set a bearer token first")


# ---------------------------------------------------------------------------
# job store (async image / video / download jobs)
# ---------------------------------------------------------------------------


class JobStore:
    """Jobs as one JSON file each under ``home/jobs``; outputs under ``home/media``."""

    def __init__(self, home: Path) -> None:
        self.jobs_dir = home / "jobs"
        self.media_dir = home / "media"
        self.uploads_dir = home / "uploads"
        for d in (self.jobs_dir, self.media_dir, self.uploads_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def new(self, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        job = {
            "id": f"{kind}_{secrets.token_hex(8)}",
            "kind": kind,
            "status": "queued",  # queued | running | completed | failed | cancelled
            "created_at": time.time(),
            "updated_at": time.time(),
            "params": params,
            "result": None,
            "error": None,
        }
        self._write(job)
        return job

    def _write(self, job: dict[str, Any]) -> None:
        job["updated_at"] = time.time()
        path = self.jobs_dir / f"{job['id']}.json"
        # Unique tmp per writer: a shared .tmp name let concurrent
        # updates interleave into a torn job file.
        tmp = path.with_name(
            f".{job['id']}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(job, indent=2, default=str),
                       encoding="utf-8")
        tmp.replace(path)

    def get(self, job_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", job_id or ""):
            return None
        path = self.jobs_dir / f"{job_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    #: Terminal states are final: a cancelled job must not flip to
    #: completed when its worker finishes, nor a completed job to
    #: cancelled by a late DELETE.
    TERMINAL = frozenset({"completed", "failed", "cancelled"})

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            job = self.get(job_id)
            if job is None:
                return None
            if job.get("status") in self.TERMINAL and \
                    fields.get("status") not in (None, job.get("status")):
                return job  # terminal wins; late transitions ignored
            job.update(fields)
            self._write(job)
            return job

    def recover_orphans(self) -> int:
        """Fail jobs a previous process left queued/running.

        Their worker died with that process; without recovery they
        poll as running forever — a stale outcome never graded.
        Called once at service start, before any new job exists."""
        recovered = 0
        for job in self.list(limit=100000):
            if job.get("status") in ("queued", "running"):
                self.update(
                    job["id"], status="failed",
                    error={"code": "interrupted_by_restart",
                           "message": "job was "
                           f"{job.get('status')} when the service "
                           "restarted; resubmit to run it again"})
                recovered += 1
        return recovered

    def list(self, kind: str = "", limit: int = 50) -> list[dict[str, Any]]:
        out = []

        def _mtime(path: Path) -> float:
            try:
                return path.stat().st_mtime
            except OSError:
                return 0.0  # deleted mid-listing: sort last, skip below

        for path in sorted(self.jobs_dir.glob("*.json"),
                           key=_mtime, reverse=True):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if kind and job.get("kind") != kind:
                continue
            out.append(job)
            if len(out) >= max(1, limit):
                break
        return out


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------



def _b64_json(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_media_name(name: str) -> str:
    name = os.path.basename(name or "")
    if not name or name in (".", ".."):
        raise HttpError(400, "bad_file", "bad media file name")
    return name


def _http_get_json(url: str, *, timeout: float = 20.0,
                   headers: dict[str, str] | None = None) -> Any:
    req = urllib.request.Request(url, headers=headers or {
        "User-Agent": "devon-endpoints/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _http_get_text(url: str, *, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "devon-endpoints/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# the service
# ---------------------------------------------------------------------------

#: (method, path-template) -> handler name. ``{name}`` matches one segment.
ROUTES: list[tuple[str, str, str]] = [
    ("GET", "/", "index"),
    ("GET", "/health", "health"),
    ("GET", "/ready", "health"),
    ("GET", "/v1/models", "models"),
    ("POST", "/v1/chat/completions", "chat_completions"),
    ("POST", "/v1/embeddings", "embeddings"),
    ("POST", "/v1/audio/speech", "audio_speech"),
    ("POST", "/v1/audio/transcriptions", "audio_transcriptions"),
    ("POST", "/v1/images/generations", "images_generations"),
    ("POST", "/v1/images/edits", "images_edits"),
    ("POST", "/v1/videos", "videos_create"),
    ("GET", "/v1/videos/{video_id}", "videos_get"),
    ("GET", "/v1/videos/{video_id}/content", "videos_content"),
    ("DELETE", "/v1/videos/{video_id}", "videos_delete"),
    ("GET", "/v1/jobs", "jobs_list"),
    ("GET", "/v1/jobs/{job_id}", "jobs_get"),
    ("DELETE", "/v1/jobs/{job_id}", "jobs_delete"),
    ("GET", "/v1/devon/media/{name}", "media_get"),
    ("POST", "/v1/devon/ocr", "devon_ocr"),
    ("POST", "/v1/devon/qr", "devon_qr_make"),
    ("POST", "/v1/devon/qr/decode", "devon_qr_decode"),
    ("POST", "/v1/devon/removebg", "devon_removebg"),
    ("POST", "/v1/devon/sticker", "devon_sticker"),
    ("POST", "/v1/devon/meme", "devon_meme"),
    ("POST", "/v1/devon/currency/convert", "devon_currency"),
    ("GET", "/v1/devon/weather", "devon_weather"),
    ("GET", "/v1/devon/wikipedia", "devon_wikipedia"),
    ("GET", "/v1/devon/lyrics", "devon_lyrics"),
    ("POST", "/v1/devon/download", "devon_download"),
    ("POST", "/v1/devon/units/convert", "devon_units"),
    ("POST", "/v1/devon/shorten", "devon_shorten"),
    ("POST", "/v1/devon/unshorten", "devon_unshorten"),
    ("GET", "/v1/devon/bible", "devon_bible"),
    ("GET", "/v1/devon/prayer", "devon_prayer"),
    ("GET", "/v1/devon/quran", "devon_quran"),
    ("GET", "/v1/devon/streaming", "devon_streaming"),
    ("POST", "/v1/devon/tempmail", "devon_tempmail"),
    ("GET", "/v1/devon/tempnumber", "devon_tempnumber"),
    ("GET", "/v1/devon/sports", "devon_sports"),
    ("GET", "/v1/devon/news", "devon_news"),
    ("GET", "/v1/devon/radio", "devon_radio"),
    ("GET", "/v1/devon/card-arena", "devon_card_arena"),
    ("POST", "/v1/devon/card-arena", "devon_card_arena"),
    ("GET", "/v1/devon/search-everything", "devon_search_everything"),
    ("POST", "/v1/devon/search-everything", "devon_search_everything"),
    ("POST", "/v1/devon/translate", "devon_translate"),
    ("GET", "/v1/devon/anime", "devon_anime"),
    ("GET", "/v1/devon/shows", "devon_shows"),
    ("POST", "/v1/devon/shows", "devon_shows"),
    ("GET", "/v1/devon/map", "devon_map"),
    ("GET", "/v1/devon/finance", "devon_finance"),
    ("GET", "/v1/devon/travel", "devon_travel"),
    ("POST", "/v1/devon/travel", "devon_travel"),
    ("GET", "/v1/devon/flight", "devon_flight"),
    ("POST", "/v1/devon/flight", "devon_flight"),
    ("GET", "/v1/devon/artist", "devon_artist"),
    ("POST", "/v1/devon/artist", "devon_artist"),
    ("GET", "/v1/devon/archive", "devon_archive"),
    ("POST", "/v1/devon/archive", "devon_archive"),
    ("GET", "/v1/devon/cipher", "devon_cipher"),
    ("POST", "/v1/devon/cipher", "devon_cipher"),
    ("GET", "/v1/devon/games", "devon_games"),
    ("POST", "/v1/devon/games", "devon_games"),
    ("GET", "/v1/devon/deals", "devon_deals"),
    ("POST", "/v1/devon/deals", "devon_deals"),
    ("GET", "/v1/devon/wisdom", "devon_wisdom"),
    ("POST", "/v1/devon/wisdom", "devon_wisdom"),
    ("GET", "/v1/devon/documents", "devon_documents"),
    ("POST", "/v1/devon/documents", "devon_documents"),
    ("GET", "/v1/devon/music", "devon_music"),
    ("POST", "/v1/devon/music", "devon_music"),
    ("GET", "/v1/devon/board", "devon_board"),
    ("POST", "/v1/devon/board", "devon_board"),
    ("GET", "/v1/devon/research", "devon_research"),
    ("POST", "/v1/devon/research", "devon_research"),
    ("GET", "/v1/devon/speedtest", "devon_speedtest"),
    ("POST", "/v1/devon/speedtest", "devon_speedtest"),
    ("GET", "/v1/devon/audio", "devon_audio"),
    ("POST", "/v1/devon/audio", "devon_audio"),
    ("GET", "/v1/devon/power", "devon_power"),
    ("POST", "/v1/devon/power", "devon_power"),
    ("GET", "/v1/devon/location", "devon_location"),
    ("POST", "/v1/devon/location", "devon_location"),
    ("GET", "/v1/devon/smarthome", "devon_smarthome"),
    ("POST", "/v1/devon/smarthome", "devon_smarthome"),
    ("GET", "/v1/devon/metadata", "devon_metadata"),
    ("POST", "/v1/devon/metadata", "devon_metadata"),
    ("GET", "/v1/devon/compress", "devon_compress"),
    ("POST", "/v1/devon/compress", "devon_compress"),
    ("GET", "/v1/devon/decoder", "devon_decoder"),
    ("POST", "/v1/devon/decoder", "devon_decoder"),
    ("GET", "/v1/devon/burn-note", "devon_burn_note"),
    ("POST", "/v1/devon/burn-note", "devon_burn_note"),
    ("GET", "/v1/devon/helpdesk", "devon_helpdesk"),
    ("POST", "/v1/devon/helpdesk", "devon_helpdesk"),
    ("GET", "/v1/devon/git", "devon_git"),
    ("POST", "/v1/devon/git", "devon_git"),
    ("GET", "/v1/devon/hardware", "devon_hardware"),
    ("POST", "/v1/devon/hardware", "devon_hardware"),
    ("GET", "/v1/devon/bench", "devon_bench"),
    ("POST", "/v1/devon/bench", "devon_bench"),
    ("GET", "/v1/devon/installed-apps", "devon_installed_apps"),
    ("POST", "/v1/devon/installed-apps", "devon_installed_apps"),
    ("GET", "/v1/devon/offline", "devon_offline"),
    ("POST", "/v1/devon/offline", "devon_offline"),
    ("GET", "/v1/devon/i18n", "devon_i18n"),
    ("POST", "/v1/devon/i18n", "devon_i18n"),
    ("GET", "/v1/devon/characters", "devon_characters"),
    ("POST", "/v1/devon/characters", "devon_characters"),
    ("GET", "/v1/devon/software", "devon_software"),
    ("POST", "/v1/devon/software", "devon_software"),
    ("GET", "/v1/devon/recruitment", "devon_recruitment"),
    ("POST", "/v1/devon/recruitment", "devon_recruitment"),
    ("GET", "/v1/devon/backup", "devon_backup"),
    ("POST", "/v1/devon/backup", "devon_backup"),
    ("GET", "/v1/devon/scheduling", "devon_scheduling"),
    ("POST", "/v1/devon/scheduling", "devon_scheduling"),
    ("GET", "/v1/devon/watchtower", "devon_watchtower"),
    ("POST", "/v1/devon/watchtower", "devon_watchtower"),
    ("GET", "/v1/devon/filesystem", "devon_filesystem"),
    ("POST", "/v1/devon/filesystem", "devon_filesystem"),
    ("GET", "/v1/devon/snapshot", "devon_snapshot"),
    ("POST", "/v1/devon/snapshot", "devon_snapshot"),
    ("GET", "/v1/devon/giftcard", "devon_giftcard"),
    ("POST", "/v1/devon/giftcard", "devon_giftcard"),
    ("GET", "/v1/devon/accounts", "devon_accounts"),
    ("POST", "/v1/devon/accounts", "devon_accounts"),
    ("GET", "/v1/devon/pulses", "devon_pulses"),
    ("POST", "/v1/devon/pulses", "devon_pulses"),
    ("GET", "/v1/devon/macros", "devon_macros"),
    ("POST", "/v1/devon/macros", "devon_macros"),
    ("GET", "/v1/devon/regex-lab", "devon_regex_lab"),
    ("POST", "/v1/devon/regex-lab", "devon_regex_lab"),
    ("GET", "/v1/devon/wordcraft", "devon_wordcraft"),
    ("POST", "/v1/devon/wordcraft", "devon_wordcraft"),
    ("GET", "/v1/devon/deckcraft", "devon_deckcraft"),
    ("POST", "/v1/devon/deckcraft", "devon_deckcraft"),
    ("GET", "/v1/devon/cadcraft", "devon_cadcraft"),
    ("POST", "/v1/devon/cadcraft", "devon_cadcraft"),
    ("GET", "/v1/devon/songrecon", "devon_songrecon"),
    ("POST", "/v1/devon/songrecon", "devon_songrecon"),
    ("GET", "/v1/devon/soundcraft", "devon_soundcraft"),
    ("POST", "/v1/devon/soundcraft", "devon_soundcraft"),
    ("GET", "/v1/devon/anicraft", "devon_anicraft"),
    ("POST", "/v1/devon/anicraft", "devon_anicraft"),
    ("GET", "/v1/devon/vectorcraft", "devon_vectorcraft"),
    ("POST", "/v1/devon/vectorcraft", "devon_vectorcraft"),
    ("GET", "/v1/devon/designcraft", "devon_designcraft"),
    ("POST", "/v1/devon/designcraft", "devon_designcraft"),
    ("GET", "/v1/devon/craftfonts", "devon_craftfonts"),
    ("POST", "/v1/devon/craftfonts", "devon_craftfonts"),
    ("GET", "/v1/devon/gridcraft", "devon_gridcraft"),
    ("POST", "/v1/devon/gridcraft", "devon_gridcraft"),
    ("GET", "/v1/devon/figcraft", "devon_figcraft"),
    ("POST", "/v1/devon/figcraft", "devon_figcraft"),
    ("GET", "/v1/devon/materialcraft", "devon_materialcraft"),
    ("POST", "/v1/devon/materialcraft", "devon_materialcraft"),
    ("GET", "/v1/devon/texturecraft", "devon_texturecraft"),
    ("POST", "/v1/devon/texturecraft", "devon_texturecraft"),
    ("GET", "/v1/devon/filmcraft", "devon_filmcraft"),
    ("POST", "/v1/devon/filmcraft", "devon_filmcraft"),
    ("GET", "/v1/devon/craftlibs", "devon_craftlibs"),
    ("POST", "/v1/devon/craftlibs", "devon_craftlibs"),
    ("GET", "/v1/devon/datasci", "devon_datasci"),
    ("POST", "/v1/devon/datasci", "devon_datasci"),
    ("GET", "/v1/devon/studio", "devon_studio"),
    ("POST", "/v1/devon/studio", "devon_studio"),
    ("GET", "/v1/devon/wiki", "devon_wiki"),
    ("POST", "/v1/devon/wiki", "devon_wiki"),
    ("GET", "/v1/devon/pagewise", "devon_pagewise"),
    ("POST", "/v1/devon/pagewise", "devon_pagewise"),
    ("GET", "/v1/devon/commerce", "devon_commerce"),
    ("POST", "/v1/devon/commerce", "devon_commerce"),
    ("GET", "/v1/devon/economy", "devon_economy"),
    ("POST", "/v1/devon/economy", "devon_economy"),
    ("GET", "/v1/devon/connectors", "devon_connectors"),
    ("POST", "/v1/devon/connectors", "devon_connectors"),
    ("GET", "/v1/devon/share", "devon_share"),
    ("POST", "/v1/devon/share", "devon_share"),
    ("GET", "/v1/devon/fleet", "devon_fleet"),
    ("POST", "/v1/devon/fleet", "devon_fleet"),
    ("GET", "/v1/devon/codecard", "devon_codecard"),
    ("POST", "/v1/devon/codecard", "devon_codecard"),
    ("GET", "/v1/devon/explain-command", "devon_explain_command"),
    ("POST", "/v1/devon/explain-command", "devon_explain_command"),
    ("GET", "/v1/devon/watch-offers", "devon_watch_offers"),
    ("POST", "/v1/devon/watch-offers", "devon_watch_offers"),
    ("GET", "/v1/devon/price-history", "devon_price_history"),
    ("POST", "/v1/devon/price-history", "devon_price_history"),
    ("GET", "/v1/devon/soundtrack", "devon_soundtrack"),
    ("POST", "/v1/devon/soundtrack", "devon_soundtrack"),
    ("GET", "/v1/devon/animato", "devon_animato"),
    ("POST", "/v1/devon/animato", "devon_animato"),
    ("GET", "/v1/devon/verification", "devon_verification"),
    ("POST", "/v1/devon/verification", "devon_verification"),
    ("GET", "/v1/devon/datatools", "devon_datatools"),
    ("POST", "/v1/devon/datatools", "devon_datatools"),
    ("GET", "/v1/devon/parsers", "devon_parsers"),
    ("POST", "/v1/devon/parsers", "devon_parsers"),
    ("GET", "/v1/devon/evidence", "devon_evidence"),
    ("POST", "/v1/devon/evidence", "devon_evidence"),
    ("GET", "/v1/devon/hashcrack", "devon_hashcrack"),
    ("POST", "/v1/devon/hashcrack", "devon_hashcrack"),
    ("GET", "/v1/devon/scam", "devon_scam"),
    ("POST", "/v1/devon/scam", "devon_scam"),
    ("GET", "/v1/devon/breach", "devon_breach"),
    ("POST", "/v1/devon/breach", "devon_breach"),
    ("GET", "/v1/devon/union-catalog", "devon_union_catalog"),
    ("POST", "/v1/devon/union-catalog", "devon_union_catalog"),
    ("GET", "/v1/devon/paper-graph", "devon_paper_graph"),
    ("POST", "/v1/devon/paper-graph", "devon_paper_graph"),
    ("GET", "/v1/devon/paper-reader", "devon_paper_reader"),
    ("POST", "/v1/devon/paper-reader", "devon_paper_reader"),
    ("GET", "/v1/devon/paper-record", "devon_paper_record"),
    ("POST", "/v1/devon/paper-record", "devon_paper_record"),
    ("GET", "/v1/devon/voicestudio", "devon_voicestudio"),
    ("POST", "/v1/devon/voicestudio", "devon_voicestudio"),
    ("GET", "/v1/devon/consensus", "devon_consensus"),
    ("POST", "/v1/devon/consensus", "devon_consensus"),
    ("GET", "/v1/devon/video-brief", "devon_video_brief"),
    ("POST", "/v1/devon/video-brief", "devon_video_brief"),
    ("GET", "/v1/devon/shorts", "devon_shorts"),
    ("POST", "/v1/devon/shorts", "devon_shorts"),
    ("GET", "/v1/devon/scriptgen", "devon_scriptgen"),
    ("POST", "/v1/devon/scriptgen", "devon_scriptgen"),
    ("GET", "/v1/devon/soundscape", "devon_soundscape"),
    ("POST", "/v1/devon/soundscape", "devon_soundscape"),
    ("GET", "/v1/devon/photo-editor", "devon_photo_editor"),
    ("POST", "/v1/devon/photo-editor", "devon_photo_editor"),
    ("GET", "/v1/devon/optimize", "devon_optimize"),
    ("POST", "/v1/devon/optimize", "devon_optimize"),
    ("GET", "/v1/devon/facemesh", "devon_facemesh"),
    ("POST", "/v1/devon/facemesh", "devon_facemesh"),
    ("GET", "/v1/devon/vtuber", "devon_vtuber"),
    ("POST", "/v1/devon/vtuber", "devon_vtuber"),
    ("GET", "/v1/devon/camwall", "devon_camwall"),
    ("POST", "/v1/devon/camwall", "devon_camwall"),
    ("GET", "/v1/devon/mocap", "devon_mocap"),
    ("POST", "/v1/devon/mocap", "devon_mocap"),
    ("GET", "/v1/devon/cloudcam", "devon_cloudcam"),
    ("POST", "/v1/devon/cloudcam", "devon_cloudcam"),
    ("GET", "/v1/devon/facemcap", "devon_facemcap"),
    ("POST", "/v1/devon/facemcap", "devon_facemcap"),
    ("GET", "/v1/devon/kinect", "devon_kinect"),
    ("POST", "/v1/devon/kinect", "devon_kinect"),
    ("GET", "/v1/devon/robot", "devon_robot"),
    ("POST", "/v1/devon/robot", "devon_robot"),
    ("GET", "/v1/devon/mesh", "devon_mesh"),
    ("POST", "/v1/devon/mesh", "devon_mesh"),
    ("GET", "/v1/devon/show", "devon_show"),
    ("POST", "/v1/devon/show", "devon_show"),
    ("GET", "/v1/devon/requirements", "devon_requirements"),
    ("POST", "/v1/devon/requirements", "devon_requirements"),
    ("GET", "/v1/devon/scene-project", "devon_scene_project"),
    ("POST", "/v1/devon/scene-project", "devon_scene_project"),
    ("GET", "/v1/devon/publicface", "devon_publicface"),
    ("POST", "/v1/devon/publicface", "devon_publicface"),
    ("GET", "/v1/devon/webgame", "devon_webgame"),
    ("POST", "/v1/devon/webgame", "devon_webgame"),
    ("GET", "/v1/devon/focus", "devon_focus"),
    ("POST", "/v1/devon/focus", "devon_focus"),
    ("GET", "/v1/devon/life", "devon_life"),
    ("POST", "/v1/devon/life", "devon_life"),
    ("GET", "/v1/devon/decisions", "devon_decisions"),
    ("POST", "/v1/devon/decisions", "devon_decisions"),
    ("GET", "/v1/devon/commitments", "devon_commitments"),
    ("POST", "/v1/devon/commitments", "devon_commitments"),
    ("GET", "/v1/devon/household", "devon_household"),
    ("POST", "/v1/devon/household", "devon_household"),
    ("GET", "/v1/devon/museum", "devon_museum"),
    ("POST", "/v1/devon/museum", "devon_museum"),
    ("GET", "/v1/devon/goals", "devon_goals"),
    ("POST", "/v1/devon/goals", "devon_goals"),
    ("GET", "/v1/devon/preferences", "devon_preferences"),
    ("POST", "/v1/devon/preferences", "devon_preferences"),
    ("GET", "/v1/devon/profiles", "devon_profiles"),
    ("POST", "/v1/devon/profiles", "devon_profiles"),
    ("GET", "/v1/devon/identity", "devon_identity"),
    ("POST", "/v1/devon/identity", "devon_identity"),
    ("GET", "/v1/devon/people", "devon_people"),
    ("POST", "/v1/devon/people", "devon_people"),
    ("GET", "/v1/devon/hub", "devon_hub"),
    ("POST", "/v1/devon/hub", "devon_hub"),
    ("GET", "/v1/devon/family", "devon_family"),
    ("POST", "/v1/devon/family", "devon_family"),
    ("GET", "/v1/devon/birthdays", "devon_birthdays"),
    ("POST", "/v1/devon/birthdays", "devon_birthdays"),
    ("GET", "/v1/devon/careers", "devon_careers"),
    ("POST", "/v1/devon/careers", "devon_careers"),
    ("GET", "/v1/devon/property", "devon_property"),
    ("POST", "/v1/devon/property", "devon_property"),
    ("GET", "/v1/devon/legal", "devon_legal"),
    ("POST", "/v1/devon/legal", "devon_legal"),
    ("GET", "/v1/devon/reviews", "devon_reviews"),
    ("POST", "/v1/devon/reviews", "devon_reviews"),
    ("GET", "/v1/devon/learning", "devon_learning"),
    ("POST", "/v1/devon/learning", "devon_learning"),
    ("GET", "/v1/devon/assets", "devon_assets"),
    ("POST", "/v1/devon/assets", "devon_assets"),
    ("GET", "/v1/devon/matching", "devon_matching"),
    ("POST", "/v1/devon/matching", "devon_matching"),
    ("GET", "/v1/devon/missions", "devon_missions"),
    ("POST", "/v1/devon/missions", "devon_missions"),
    ("GET", "/v1/devon/skills", "devon_skills"),
    ("POST", "/v1/devon/skills", "devon_skills"),
    ("GET", "/v1/devon/themes", "devon_themes"),
    ("POST", "/v1/devon/themes", "devon_themes"),
    ("GET", "/v1/devon/richmsg", "devon_richmsg"),
    ("POST", "/v1/devon/richmsg", "devon_richmsg"),
    ("GET", "/v1/devon/stickers", "devon_stickers"),
    ("POST", "/v1/devon/stickers", "devon_stickers"),
    ("GET", "/v1/devon/audiosticker", "devon_audiosticker"),
    ("POST", "/v1/devon/audiosticker", "devon_audiosticker"),
    ("GET", "/v1/devon/compat", "devon_compat"),
    ("POST", "/v1/devon/compat", "devon_compat"),
    ("GET", "/v1/devon/organs_bus", "devon_organs_bus"),
    ("POST", "/v1/devon/organs_bus", "devon_organs_bus"),
    ("GET", "/v1/devon/exporter", "devon_exporter"),
    ("POST", "/v1/devon/exporter", "devon_exporter"),
    ("GET", "/v1/devon/relay", "devon_relay"),
    ("POST", "/v1/devon/relay", "devon_relay"),
    ("GET", "/v1/devon/triage", "devon_triage"),
    ("POST", "/v1/devon/triage", "devon_triage"),
    ("GET", "/v1/devon/triggers", "devon_triggers"),
    ("POST", "/v1/devon/triggers", "devon_triggers"),
    ("GET", "/v1/devon/sync", "devon_sync"),
    ("POST", "/v1/devon/sync", "devon_sync"),
    ("GET", "/v1/devon/marketing", "devon_marketing"),
    ("POST", "/v1/devon/marketing", "devon_marketing"),
    ("GET", "/v1/devon/immune", "devon_immune"),
    ("POST", "/v1/devon/immune", "devon_immune"),
    ("GET", "/v1/devon/sources", "devon_sources"),
    ("POST", "/v1/devon/sources", "devon_sources"),
    ("GET", "/v1/devon/polyglot", "devon_polyglot"),
    ("POST", "/v1/devon/polyglot", "devon_polyglot"),
    ("GET", "/v1/devon/museum-failures", "devon_museum_failures"),
    ("POST", "/v1/devon/museum-failures", "devon_museum_failures"),
    ("GET", "/v1/devon/tier0-rollback", "devon_tier0_rollback"),
    ("POST", "/v1/devon/tier0-rollback", "devon_tier0_rollback"),
    ("GET", "/v1/devon/execbox", "devon_execbox"),
    ("POST", "/v1/devon/execbox", "devon_execbox"),
    ("GET", "/v1/devon/self-improvement", "devon_self_improvement"),
    ("POST", "/v1/devon/self-improvement", "devon_self_improvement"),
    ("GET", "/v1/devon/anticipation", "devon_anticipation"),
    ("POST", "/v1/devon/anticipation", "devon_anticipation"),
    ("GET", "/v1/devon/tech-radar", "devon_tech_radar"),
    ("POST", "/v1/devon/tech-radar", "devon_tech_radar"),
    ("GET", "/v1/devon/meta", "devon_meta"),
    ("POST", "/v1/devon/meta", "devon_meta"),
    ("GET", "/v1/devon/system-profile", "devon_system_profile"),
    ("POST", "/v1/devon/system-profile", "devon_system_profile"),
    ("GET", "/v1/devon/capability-ladder", "devon_capability_ladder"),
    ("POST", "/v1/devon/capability-ladder", "devon_capability_ladder"),
    ("GET", "/v1/devon/godtier", "devon_godtier"),
    ("POST", "/v1/devon/godtier", "devon_godtier"),
    ("GET", "/v1/devon/autonomy", "devon_autonomy"),
    ("POST", "/v1/devon/autonomy", "devon_autonomy"),
    ("GET", "/v1/devon/cognition", "devon_cognition"),
    ("POST", "/v1/devon/cognition", "devon_cognition"),
    ("GET", "/v1/devon/web", "devon_web"),
    ("POST", "/v1/devon/web", "devon_web"),
    ("GET", "/v1/devon/tui", "devon_tui"),
    ("POST", "/v1/devon/tui", "devon_tui"),
    ("GET", "/v1/devon/retrieval", "devon_retrieval"),
    ("POST", "/v1/devon/retrieval", "devon_retrieval"),
    ("GET", "/v1/devon/files", "devon_files"),
    ("POST", "/v1/devon/files", "devon_files"),
    ("GET", "/v1/devon/context", "devon_context"),
    ("POST", "/v1/devon/context", "devon_context"),
    ("GET", "/v1/devon/console", "devon_console"),
    ("POST", "/v1/devon/console", "devon_console"),
    ("GET", "/v1/devon/vision", "devon_vision"),
    ("POST", "/v1/devon/vision", "devon_vision"),
    ("GET", "/v1/devon/archives", "devon_archives"),
    ("POST", "/v1/devon/archives", "devon_archives"),
    ("GET", "/v1/devon/plugins", "devon_plugins"),
    ("POST", "/v1/devon/plugins", "devon_plugins"),
    ("GET", "/v1/devon/legacy", "devon_legacy"),
    ("POST", "/v1/devon/legacy", "devon_legacy"),
    ("GET", "/v1/devon/builders-proxy", "devon_builders_proxy"),
    ("POST", "/v1/devon/builders-proxy", "devon_builders_proxy"),
    ("GET", "/v1/devon/native", "devon_native"),
    ("POST", "/v1/devon/native", "devon_native"),
    ("GET", "/v1/devon/computer", "devon_computer"),
    ("POST", "/v1/devon/computer", "devon_computer"),
    ("GET", "/v1/devon/codews", "devon_codews"),
    ("POST", "/v1/devon/codews", "devon_codews"),
    ("GET", "/v1/devon/health", "devon_health"),
    ("POST", "/v1/devon/health", "devon_health"),
    ("GET", "/v1/devon/builders", "devon_builders"),
    ("POST", "/v1/devon/builders", "devon_builders"),
    ("GET", "/v1/devon/agency", "devon_agency"),
    ("POST", "/v1/devon/agency", "devon_agency"),
    ("GET", "/v1/devon/training", "devon_training"),
    ("POST", "/v1/devon/training", "devon_training"),
    ("GET", "/v1/devon/learn", "devon_learn"),
    ("POST", "/v1/devon/learn", "devon_learn"),
    ("GET", "/v1/devon/craft", "devon_craft"),
    ("POST", "/v1/devon/craft", "devon_craft"),
]

#: Short upstream inventory, served at GET / so a caller can discover
#: the surface without reading the docs.
ROUTE_DOCS: dict[str, str] = {
    "POST /v1/chat/completions": "ChatGPT-style chat (OpenAI shape) via Devon's LLM router",
    "POST /v1/embeddings": "Embeddings via Devon's LLM router",
    "POST /v1/audio/speech": "Text to speech (edge-tts when installed)",
    "POST /v1/audio/transcriptions": "Speech to text (faster-whisper when installed, else OpenAI whisper-1)",
    "POST /v1/images/generations": "Image generation, async job (local native/diffusers/HF rungs)",
    "POST /v1/images/edits": "Image edit via Devon's op library (filter/crop/resize/text/… or free text)",
    "POST /v1/videos": "Sora-style video job (OpenAI Videos API shape; local pipeline when no key)",
    "GET /v1/videos/{id}": "Video job status (OpenAI shape)",
    "GET /v1/videos/{id}/content": "Finished video bytes (MP4)",
    "GET /v1/jobs": "List async jobs",
    "POST /v1/devon/ocr": "Read text out of an image (tesseract, local)",
    "POST /v1/devon/qr": "QR make/payload/types/status (JSON {action, kind, fields, limit, offset}; kinds text/url/wifi/vcard/email/sms/tel/geo; no action = legacy PNG from text; generated locally)",
    "POST /v1/devon/qr/decode": "Decode QR codes in an image, paged count/total/has_more",
    "POST /v1/devon/removebg": "Remove an image background (rembg when installed)",
    "POST /v1/devon/sticker": "Sticker make/text/palettes/status, paged (JSON {action, text, emoji, bg, fg, fit, size, limit, offset}; no action = legacy photo → 512×512 WebP; Pillow + SVG spec local)",
    "POST /v1/devon/meme": "Make a meme from your photo (top | bottom text)",
    "POST /v1/devon/currency/convert": "Currency convert/rate/table/currencies/status, paged (JSON {action, amount, from, to, base, limit, offset}; no action = legacy convert; open.er-api chain)",
    "GET /v1/devon/weather": "Weather now/forecast/hourly/alerts/places/compare/usa/status (?place=Lagos | ?action=hourly&place=Lagos&hours=12 | ?action=compare&places=Lagos,Accra | ?action=places&q=Cambridge | ?action=alerts&place=Miami; open-meteo → wttr.in → met.no, NWS alerts)",
    "GET /v1/devon/wikipedia": "Wikipedia search/summary/status/home, paged (?q=Lagos | ?action=summary&q=Lagos | ?action=search&q=Lagos&limit=5&offset=5&lang=simple)",
    "GET /v1/devon/lyrics": "Song lyrics (lrclib → lyrics.ovh → Genius when keyed)",
    "POST /v1/devon/download": "Download media from a URL (yt-dlp when installed), async job",
    "POST /v1/devon/units/convert": "Units convert/table/units/dimensions/status, paged (JSON {action, value, from, to, dimension, limit, offset}; no action = legacy convert; computed locally)",
    "POST /v1/devon/shorten": "Links shorten/inspect/providers/status, paged params (JSON {action, url, limit, offset}; no action = legacy shorten; is.gd → v.gd → tinyurl)",
    "POST /v1/devon/unshorten": "Links unshorten/inspect/providers/status (JSON {action, url, limit, offset}; no action = legacy follow to destination, hops named)",
    "GET /v1/devon/bible": "Bible passage lookup (bible-api.com → bolls.life)",
    "GET /v1/devon/prayer": "Prayer today/date/next/qibla/hijri/methods/calendar/status computed locally, paged days (?place=Lagos | ?lat=6.52&lon=3.38&tz=Africa/Lagos | ?action=calendar&place=Lagos&days=30&limit=7&offset=7 | ?action=status)",
    "GET /v1/devon/quran": "Quran lookup quoted exactly (?ref=2:255 | ?surah=36 | ?search=patience, ?edition=asad)",
    "GET /v1/devon/streaming": "Film/show/drama search/details/episodes/sources/subtitles/trending/similar/genres/status, paged (?q=dark | ?action=episodes&ref=tvmaze:169 | ?action=trending&limit=8&offset=8)",
    "POST /v1/devon/tempmail": "Disposable receive-only inbox create/inbox/message/delete/domains/status, paged (JSON body {action, address, password, provider, message_id, account_id, limit, offset}; no action = legacy create; password in body, never query; mail.tm -> mail.gw)",
    "GET /v1/devon/tempnumber": "Public temp phone numbers + SMS inbox list/inbox/providers/status, paged (?action=list&country=us&limit=5&offset=5 | ?action=inbox&number=+1... | ?action=providers; public/shared warning on every result)",
    "GET /v1/devon/sports": "Football/cricket scores, fixtures, tables (?sport=cricket&league=ipl&action=live | ?action=team&query=Arsenal, q= also accepted)",
    "GET /v1/devon/news": "News headlines/search/trending/sources composed from live RSS + topic rung (?category=tech | ?action=search&q=Dangote | ?action=trending | ?action=sources)",
    "GET /v1/devon/radio": "Live radio stations by place/genre/name (?place=Lagos | ?action=search&q=afrobeats | ?action=genres | ?action=places | ?action=near&lat=6.5&lon=3.4 | ?action=station&q=<name>)",
    "GET /v1/devon/card-arena": "Anime card arena search/card/collection/trades/profile/tiers/status paged (?action=search&q=Luffy&limit=5&offset=5 | ?action=profile&player=Anu | ?action=tiers)",
    "GET /v1/devon/search-everything": "Federated search status/sources/search/retrieve/ask paged (?action=search&q=tide&sources=memory,books&fusion=rrf&limit=5&offset=5 | ?action=ask&text=search+everything+for+tide; provenance per hit, searched/skipped named, caps refused not clamped; private sources only with the bearer token, loopback/no-token is public-only audience_restricted)",
    "POST /v1/devon/search-everything": "Federated search (JSON {action, q, text, sources, types, fusion, mode, limit, offset, since, before, parallel, diversify, deadline_s}; private sources only with the bearer token, loopback/no-token public-only)",
    "POST /v1/devon/card-arena": "Anime card arena pack/trade (JSON {action, player, sub, partner, give, want, trade_id, limit, offset})",
    "POST /v1/devon/translate": "Translate text via Devon's chat router",
    "GET /v1/devon/anime": "Anime/manga title/character/staff/studio/cast/episodes/trailer/streaming/review/next/recommend/top/popular/trending/airing/upcoming/season/random/quote/genres/genre/status, paged lines+picks (?q=frieren | ?action=trending&kind=manga&limit=5&offset=5 | ?action=status; AniList + Jikan cross-check)",
    "GET /v1/devon/shows": "Devon shows list/show/episodes/rss/status paged (?action=list&limit=5&offset=5 | ?action=episodes&target=<show_id> | ?action=status)",
    "POST /v1/devon/shows": "Devon shows create/episode/publish/delete/remove/schedule/tick (JSON {action, target, title, text, approve, limit, offset}; publish needs approve=true)",
    "GET /v1/devon/finance": "Finance price/sources/health/analyze/signal/backtest/macro/status paged sources (?symbol=BTC | ?action=sources&limit=5&offset=5 | ?action=signal&symbol=XAUUSD&market=forex | ?action=status; freshness + source named)",
    "GET /v1/devon/travel": "Travel visa/airport/airports/watches/trips/clients/templates/status paged lines (?action=visa&origin=NG&destination=GH&passport=NG | ?action=airport&code=LOS | ?action=watches&limit=5&offset=5 | ?action=status; prices advisory, visa curated-only unknown stays unknown)",
    "POST /v1/devon/travel": "Travel watch/grid/check/trip/client mutations (JSON {action, sub, origin, destination, date, id, text, name, kind, limit, offset})",
    "GET /v1/devon/flight": "Flight track/area/watches/feed/status live ADS-B paged (?flight=BA249 | ?action=area&near=LOS&limit=5&offset=5 | ?action=status; never schedule-filled)",
    "POST /v1/devon/flight": "Flight watch/unwatch mutations (JSON {action, flight, destination, expect_at, limit, offset})",
    "GET /v1/devon/artist": "Artist IDE status/list/show/capabilities paged scenes+collections (?action=list&limit=5&offset=5 | ?id=<scene_id> | ?action=status; ArtCraft port, own rungs)",
    "POST /v1/devon/artist": "Artist IDE create/delete/character/layer/pose/camera/location/shot/stage/compose/generate/edit/cutout/upscale/video (JSON {action, id, title, name, prompt, mode, image, limit, offset})",
    "GET /v1/devon/map": "Devon Atlas packs/find/near/route/view/overlays/overlay/marks/status paged tickets with receipts (?action=find&q=Ilawe | ?action=near&point=7.62,5.22 | ?action=route&start=Ilawe&end=Ado+Ekiti&limit=5&offset=5 | ?action=status; local packs, federation owner-gated)",
    "GET /v1/devon/archive": "Archive status/formats/inspect/list paged entries without extracting (?path=archives/x.zip | ?action=list&path=archives/x.zip&limit=5&offset=5 | ?action=status; magic-byte format, Archivist engine)",
    "POST /v1/devon/archive": "Archive create/extract/compress/append/remove + reads (JSON {action, path, sources, name, destination, format, members, password, limit, offset}; password POST-only, never echoed)",
    "GET /v1/devon/cipher": "Cipher status/algorithms paged catalogue only (?action=status | ?action=algorithms&limit=5&offset=5; data and secrets are POST-only, never in a query string)",
    "POST /v1/devon/cipher": "Cipher classic/hash/hmac/encrypt/decrypt + reads (JSON {action, data, algorithm, shift, keyword, decrypt, key, passphrase, blob, mode, iterations, limit, offset}; key/passphrase/keyword POST-only, never echoed)",
    "GET /v1/devon/games": "Games status/list/game/leaderboard/ratings/profile/season/rooms/state/spectate paged catalogue+boards (?action=list&limit=5&offset=5 | ?action=game&game=wordchain | ?action=leaderboard | ?action=status; public roster, ledger scope named)",
    "POST /v1/devon/games": "Games start/join/move/invent/tournament/onboarding/trivia_bank + reads (JSON {action, game, q, players, move, room, theme, chat, name, rounds, stake, sub, tournament, daily, timed, difficulty, variant, step, limit, offset}; trivia purge stays owner-only)",
    "GET /v1/devon/deals": "Deals status/sites/scan/compare/steals/hunt/flash/watchlist/alerts/history paged (?action=scan&query=iphone+15&limit=5&offset=5 | ?action=sites | ?action=status; marketplace prices as returned)",
    "POST /v1/devon/deals": "Deals track/check_watchlists + reads (JSON {action, query, sites, max_price, threshold, url, user_id, target_price, category, min_discount, limit, offset})",
    "GET /v1/devon/wisdom": "Wisdom status/corpus/traditions/seeds/ask/synthesize/read/digest/brief paged passages+provenance (?q=creation | ?action=traditions&limit=5&offset=5 | ?action=read&work=gospel-of-thomas | ?action=status; WisdomKeeper corpus)",
    "POST /v1/devon/wisdom": "Wisdom ingest queue + reads (JSON {action, query, tradition, mode, work, chapter, page, slug, url, title, sub, limit, offset})",
    "GET /v1/devon/documents": "Documents status/formats/capabilities/read/summarize/compare/citations/contract/versions paged lines+provenance (?action=formats&limit=5&offset=5 | ?action=read&source=<path>&limit=20 | ?action=status; local stdlib parsers, offline)",
    "POST /v1/devon/documents": "Documents convert + version writes + reads (JSON {action, source, text, target, output, other, subaction, version, version_a, version_b, label, keep, contract_type, style, home, limit, offset})",
    "GET /v1/devon/music": "Music status/styles/grooves/sections/catalogue/notebook/taste_profile paged lines+provenance (?action=styles&limit=3&offset=3 | ?action=catalogue | ?action=status; Devon music studio)",
    "GET /v1/devon/board": "Board status/themes/shapes/list/show paged shapes+bindings+provenance (?action=list&limit=5&offset=5 | ?action=show&board_id=<id> | ?action=status; Devon whiteboard organ)",
    "POST /v1/devon/board": "Board create/add/move/update/remove/bind/unbind/undo/redo/delete/render/page + reads (JSON {action, board_id, title, theme, diagram, shape, shape_id, x, y, changes, from_shape, to_shape, label, binding_id, size, out, home, limit, offset})",
    "POST /v1/devon/music": "Music song/label/draft/revise/perform/freestyle/taste/album/video/collab/dj_mix + reads (JSON {action, text, style, n, session, home, limit, offset})",
    "GET /v1/devon/research": "Research status/watches/gaps/gap_stats/weak_sources paged (?action=watches&limit=5&offset=5 | ?action=gaps | ?action=status; autonomous research organ)",
    "POST /v1/devon/research": "Research schedule/run/remove/gap/investigate/defaults/tick + reads (JSON {action, topic, queries, cadence_hours, goals, watch_id, question, gap_context, gap_id, home, limit, offset})",
    "GET /v1/devon/speedtest": "Speedtest status/seeds/history/latest/baseline paged (?action=history&limit=5&offset=5 | ?action=baseline&target=cloudflare | ?action=status; throughput to named seeds from this host, vantage labelled)",
    "POST /v1/devon/speedtest": "Speedtest run + reads (JSON {action, target, home, down_only, budget_mb, max_seconds, days, limit, offset}; public seeds need NM_NET_ALLOWED_TARGETS)",
    "GET /v1/devon/audio": "Audio status/engines/paces/formats/info paged (?action=engines&limit=5&offset=5 | ?action=info&path=<file> | ?action=status; detected rungs named, none faked)",
    "POST /v1/devon/audio": "Audio speak/transcribe + reads (JSON {action, text, path, home, engine, voice, pace, speed, gap_ms, provider, language, limit, offset}; credentials from server env only, never echoed)",
    "GET /v1/devon/power": "Power status/home/classes/tiers/constraints/scheduler/deferred/ledger paged (?action=deferred&power_class=heavy&limit=5&offset=5 | ?action=status; heavy waits for good power)",
    "POST /v1/devon/power": "Power enqueue/poll/complete/fail/tick + reads (JSON {action, params, power_class, tier, task_type, job_id, worker, limit, offset})",
    "GET /v1/devon/location": "Location status/home/scopes/precisions/consent/fences/reminders/share/share_decisions paged (?action=fences&limit=5&offset=5 | ?action=status; consent-gated, owner-supplied pins, never tracking)",
    "POST /v1/devon/location": "Location grant/revoke/fence_add/fence_remove/remind/unremind/rearm/pin/share_start/share_stop + reads (JSON {action, sub, scope, shape, point, points, lat, lon, radius_m, label, ref, fence, fire_on, message, chat, minutes, precision, limit, offset}; share ceiling 0=unlimited)",
    "GET /v1/devon/smarthome": "Smarthome status/home/actions/backends/list/gate/health/subscriptions/events/device paged (?action=list&limit=5&offset=5 | ?action=status; reads open, control owner-gated)",
    "POST /v1/devon/smarthome": "Smarthome discover/on/off/toggle/brightness/enable/disable/subscribe + hub devices/rooms/scenes/routines/presence/energy/safety/away/control (JSON {action, op, device_id, name, room, role, principal_name, confirm_token, dry_run, value, sid, timeout_s, backend, limit, offset})",
    "GET /v1/devon/metadata": "Metadata status/home/formats paged + source reads inspect/extract/fields/hash (?action=formats&limit=5&offset=5 | ?action=inspect&source=<workspace path or URL> | ?action=status; offline local parse, provenance+sha256 named)",
    "POST /v1/devon/metadata": "Metadata inspect/extract/fields/hash + reads (JSON {action, source, data_b64, limit, offset}; data_b64 POST-only, never in a query string; source labels supplied bytes)",
    "GET /v1/devon/compress": "Compress status/home/strategies paged + plan (?action=strategies&limit=2 | ?action=plan&source=<workspace path> | ?action=status; local ffmpeg/zip, provenance named)",
    "POST /v1/devon/compress": "Compress a workspace file + reads (JSON {action, source, video_crf, video_preset, audio_bitrate, limit, offset}; compress POST-only, original never overwritten)",
    "GET /v1/devon/decoder": "Decoder status/home/decoders/limits paged (?action=decoders&limit=5&offset=5 | ?action=status; offline, decoded content inert, never executed)",
    "POST /v1/devon/decoder": "Decoder identify/analyze/decode/crack + reads (JSON {action, data, path, limit, offset, max_depth, auto_crack, algo, charset, min_len, max_len, max_candidates}; data POST-only, never in a query string)",
    "GET /v1/devon/burn-note": "Burn-note status/home/expiries paged (?action=expiries&limit=2&offset=2 | ?action=status; metadata only, never note contents or keys)",
    "POST /v1/devon/burn-note": "Burn-note seal/read/list/purge/burned/sweep + reads (JSON {action, text, code, expire, password, note_id, limit, offset}; text/code/password POST-only, never in a query string; first read burns)",
    "GET /v1/devon/helpdesk": "Helpdesk status/home/groups/catalogue/search/how/command/related/suggest/gaps/recent/frequent/config/accuracy paged (?action=how&query=download+a+video | ?action=catalogue&limit=5&offset=5; live catalog, read-only)",
    "POST /v1/devon/helpdesk": "Helpdesk reads (JSON {action, query, kind, group, chat_key, public_only, platform, limit, offset}; read-only, commands cited exactly)",
    "GET /v1/devon/git": "Git status/home/operations/branches/log/diff paged (?action=log&limit=5&offset=5 | ?action=status&repo=<path>; reads only)",
    "POST /v1/devon/git": "Git commit/push/stash/restore + reads (JSON {action, repo, ref, paths, message, remote, branch, path, limit, offset}; writes POST-only, scoped commit refusal kept)",
    "GET /v1/devon/hardware": "Hardware status/home/subsystems/kinect/robots/serial/present/missing paged (?action=subsystems&limit=2&offset=2 | ?action=status; missing hardware reported, never faked)",
    "POST /v1/devon/hardware": "Hardware probe + reads (JSON {action, frames, limit, offset}; probe frames>0 POST-only, real capture probe)",
    "GET /v1/devon/bench": "Bench status/home/sections/metrics/learning/doctor/history paged (?action=history&limit=2&offset=2 | ?action=status; recorded runs only, never faked)",
    "POST /v1/devon/bench": "Bench speed_proofs + reads (JSON {action, limit, offset}; speed proofs measure live and record, POST-only)",
    "GET /v1/devon/installed-apps": "Installed-apps status/home/actions/list/search/running paged (?action=list&limit=5&offset=5 | ?action=search&query=code; host inventory, cache staleness named)",
    "POST /v1/devon/installed-apps": "Installed-apps refresh/launch/focus/kill + reads (JSON {action, query, name, target, source, session, args, include_hidden, force, limit, offset}; host actions POST-only)",
    "GET /v1/devon/offline": "Offline status/home/actions/queue/matrix/explain paged (?action=matrix&level=degraded&limit=5 | ?action=explain&feature=chat_reply; durable state, live connectivity named unknown)",
    "POST /v1/devon/offline": "Offline sync drain + reads (JSON {action, level, status, feature, limit, offset}; sync POST-only)",
    "GET /v1/devon/i18n": "i18n status/home/actions/locales/translate/plural/check/health/stats/format/bridge/mt paged (?action=locales&limit=5&offset=5 | ?action=translate&key=Welcome&locale=yo | ?action=format&kind=currency&value=1234.5&currency=NGN; pinned catalogs, served locale named)",
    "POST /v1/devon/i18n": "i18n batch + reads (JSON {action, key, locale, count, params, kind, value, currency, style, decimals, pack, keys, jobs, workers, limit, offset}; batch POST-only)",
    "GET /v1/devon/characters": "Characters status/home/actions/list/presets/cast/arc/failures/learned/department paged (?action=list&limit=5&offset=5 | ?action=presets | ?action=cast&target=podcast_host&n=2; same bank every surface)",
    "POST /v1/devon/characters": "Characters talk/direct/scene/podcast/create + reads (JSON {action, target, text, n, limit, offset}; writes POST-only)",
    "GET /v1/devon/software": "Software status/home/actions/catalogue/record/alternatives/search/platforms/categories/licenses/health paged (?action=alternatives&target=Photoshop&platform=linux | ?action=catalogue&limit=5&offset=5; catalogue reads, no network, provenance named)",
    "POST /v1/devon/software": "Software refresh (live AlternativeTo fetch+merge) + reads (JSON {action, target, platform, license_tier, category, open_source, limit, offset}; refresh POST-only)",
    "GET /v1/devon/recruitment": "Recruitment status/home/actions/list/vacancy/candidates/shortlist/funnel/tier/explain/audit/duplicates/health/doctor/integrity/learning paged (?action=list&limit=5&offset=5 | ?action=shortlist&vacancy=<ref>; one store every surface, CV text counted never echoed)",
    "POST /v1/devon/recruitment": "Recruitment add/candidate/stage/note/scrape/scrape-all/retier/remove-candidate + reads (JSON {action, vacancy, candidate, title, employer, source_url, source_kind, skills, min_years, deadline, location, name, email, phone, years, cv, stage, note, query, tier, vacancy_status, limit, offset}; writes POST-only)",
    "GET /v1/devon/backup": "Backup status/home/actions/systems/list/storage/check/verify paged, both systems labelled (?action=list&system=local&limit=5&offset=5 | ?action=verify&system=local; reads never migrate or create a database)",
    "POST /v1/devon/backup": "Backup now/drill/vacuum/prune + reads (JSON {action, system, label, backup_id, full, dry_run, limit, offset}; writes POST-only, prune dry_run by default)",
    "GET /v1/devon/scheduling": "Scheduling status/home/actions/states/specs/list/reminders/health/explain/preview/runs paged (?action=list&state=enabled&limit=5&offset=5 | ?action=explain&ref=<job>; one schedule_jobs table every surface, reads never create the database)",
    "POST /v1/devon/scheduling": "Scheduling add/reminder/cancel/pause/resume/run_now/update/revive/snooze + reads (JSON {action, ref, name, spec, payload_kind, text, tool, args, command, timezone, depends_on, fields, minutes, limit, offset}; writes POST-only)",
    "GET /v1/devon/watchtower": "Watchtower status/home/actions/kinds/states/list/verdict/samples/incidents/health paged (?action=list&state=down&limit=5&offset=5 | ?action=verdict&name=<service>; verdicts carry single-host vantage, unknown below baseline)",
    "POST /v1/devon/watchtower": "Watchtower watch/unwatch/check + reads (JSON {action, name, url, kind, state, critical, critical_only, active_only, note, signals, limit, offset}; writes POST-only)",
    "GET /v1/devon/filesystem": "Filesystem status/home/actions/list/glob/info/hash/search paged (?action=list&path=.&limit=5&offset=5 | ?action=search&pattern=needle | ?action=hash&path=<file>; workspace containment, provenance named)",
    "POST /v1/devon/filesystem": "Filesystem read/read_range/write/mkdir/copy/move + reads, delete refused naming biometric gate (JSON {action, path, source, destination, pattern, glob, content, algorithm, encoding, recursive, append, overwrite, parents, regex, case_sensitive, byte_offset, length, start_line, line_count, max_bytes, max_write_bytes, limit, offset}; content+writes POST-only)",
    "GET /v1/devon/snapshot": "Snapshot status/home/actions/sources/kinds/list/show/verify paged (?action=list&kind=capture&limit=5&offset=5 | ?action=show&ref=<id-or-url>; hashes/vantage/rendered named, reference never sole evidence)",
    "POST /v1/devon/snapshot": "Snapshot capture/seed/cite/prune/retention + reads (JSON {action, url, source, ref, kind, days, dry_run, limit, offset}; capture/seed/cite-text/prune/retention POST-only)",
    "GET /v1/devon/giftcard": "Giftcard status/home/actions/symbologies/limits paged (?action=symbologies&limit=2&offset=2; offline barcode math, PIN never generated)",
    "POST /v1/devon/giftcard": "Giftcard analyze/recover/scanline/verify/encode/photo_text + reads (JSON {action, data, number, known, text, alphabet, unknown_start, unknown_end, max_symbols, max_candidates, limit, offset}; card data POST-only, never in query string)",
    "GET /v1/devon/accounts": "Accounts status/home/actions/limits/department paged (?action=home&limit=5&offset=5 | ?action=status; vault counts only, no usernames, no secrets)",
    "POST /v1/devon/accounts": "Accounts list/health/default/profiles/profile/identity/pending/create/resume/cancel/rotate/deactivate/delete + reads (JSON {action, service, username, tag, email, name, phone, checkpoint_id, note, sub_action, length, confirm, clear, probe, active_only, limit, offset}; usernames/identity/writes POST-only, writes need confirm=true, passwords never accepted or returned)",
    "GET /v1/devon/pulses": "Pulses status/home/actions/slots/schedule/confirm/drift/fire/adopted paged (?action=schedule&limit=2&offset=2 | ?action=fire&slot=morning; owner-timezone anchor, DST-safe instants)",
    "POST /v1/devon/pulses": "Pulses adopt + reads (JSON {action, timezone, slot, on_date, before, after, confirm, limit, offset}; adopt POST-only and needs confirm=true)",
    "GET /v1/devon/macros": "Macros status/home/actions/list/show/export/recording paged (?action=list&limit=5&offset=5 | ?action=show&name=flow; reads never create a database)",
    "POST /v1/devon/macros": "Macros start/step/checkpoint/stop/continue/run/delete/import + reads (JSON {action, name, description, tool, args, text, format, overrides, expect_contains, confirm, limit, offset}; writes POST-only, delete needs confirm=true, run needs live registry)",
    "GET /v1/devon/regex-lab": "Regex lab status/home/actions/flavours/languages/sessions/show paged (?action=flavours&limit=3&offset=3 | ?action=show&session_id=rx-…; reads never create the store)",
    "POST /v1/devon/regex-lab": "Regex lab explain/match/substitute/test/trace/code/verify/generate/session/link + reads (JSON {action, pattern, flavour, flags, text, texts, replacement, tests, description, positives, negatives, lang, code_lang, code, expected, session_id, link, trace_text, budget, limit, offset}; pattern/text POST-only so they never ride the query string; python runs in-process, other flavours named not verifiable without a code runner)",
    "GET /v1/devon/wordcraft": "Wordcraft status/home/actions/kinds/inspect/paragraphs/outline/tables/styles/parts/text/parity/attribution paged (?action=paragraphs&source=doc.docx&limit=5&offset=5; workspace-confined .docx reads)",
    "POST /v1/devon/wordcraft": "Wordcraft create/replace/style/add/table/metadata + reads (JSON {action, source, output, text, new_text, first_only, para, run, bold, italic, color, size, style_name, kind, level, ordered, headers, rows, title, author, limit, offset}; writes POST-only, source/output confined to the workspace)",
    "GET /v1/devon/deckcraft": "Deckcraft status/home/actions/kinds/layouts/inspect/slides/shapes/notes/tables/images/parts/text/parity/attribution paged (?action=slides&source=deck.pptx&limit=5&offset=5; workspace-confined .pptx reads)",
    "POST /v1/devon/deckcraft": "Deckcraft create/replace/style/add/table/image/set_notes/render/reorder/remove/metadata + reads (JSON {action, source, output, image, text, new_text, first_only, slide, shape, para, run, bold, italic, color, size, kind, layout, headers, rows, title, author, to, width, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/cadcraft": "Cadcraft status/home/actions/kinds/constraints/commands/inspect/entities/layers/blocks/text/dof/parity/attribution paged (?action=entities&source=draw.cadcraft&limit=5&offset=5; workspace-confined drawing reads)",
    "GET /v1/devon/songrecon": "SongRecon status/home/actions/stages/catalog paged (?action=stages&limit=2&offset=2; no audio/catalog touch on status)",
    "POST /v1/devon/songrecon": "SongRecon identify/match/lineage/enroll + reads (JSON {action, audio, title, artist, limit, offset}; audio-bearing actions POST-only, paths confined to the workspace, enroll is the only write)",
    "GET /v1/devon/soundcraft": "SoundCraft status/home/actions/kinds/hosts/inspect/buses/sources/mix/parity/attribution paged (?action=buses&path=song.scraft&limit=5&offset=5; workspace-confined .scraft reads)",
    "POST /v1/devon/soundcraft": "SoundCraft create/add/set/automate/plugin/render/realtime + reads (JSON {action, path, output, title, kind, name, track, node, source, start, duration, pitch, velocity, value, param, points, host, target, bus, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/anicraft": "AniCraft status/home/actions/kinds/formats/presets/easings/inspect/layers/scenes/symbols/library/parity/attribution paged (?action=layers&path=anim.acraft&limit=5&offset=5; workspace-confined .acraft reads)",
    "POST /v1/devon/anicraft": "AniCraft create/add/tween/set/play/render/publish/preset/suggest/import/export + reads (JSON {action, path, output, title, kind, value, command, node, frame, x, y, amount, flag, params, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/vectorcraft": "VectorCraft status/home/actions/kinds/ops/inspect/layers/nodes/gradients/parity/attribution paged (?action=layers&path=art.svg&limit=5&offset=5; workspace-confined .svg reads)",
    "POST /v1/devon/vectorcraft": "VectorCraft create/add/style/transform/group/boolean/render + reads (JSON {action, path, output, title, kind, op, node, nodes, a, b, text, d, fill, stroke, name, x, y, width, height, r, dx, dy, rotate, scale, stroke_width, opacity, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/designcraft": "DesignCraft status/home/actions/kinds/axes/inspect/pages/items/layers/swatches/stories/parity/attribution paged (?action=items&path=page.designcraft&limit=5&offset=5; workspace-confined .designcraft reads)",
    "POST /v1/devon/designcraft": "DesignCraft create/add/style/move/resize/group/layout/render/guides + reads (JSON {action, path, output, page, kind, node, nodes, name, title, text, fill, stroke, axis, x, y, width, height, opacity, position, scale, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/craftfonts": "CraftFonts status/home/actions/tables/scripts/catalog/families/faces/for_script/installed/check/load/health/parity/attribution paged (?action=for_script&script=Jpan&limit=5&offset=5; workspace-confined checkout reads)",
    "POST /v1/devon/craftfonts": "CraftFonts install/bundle/render/preview + reads (JSON {action, path, output, script, family, table, text, style, size, weight, max_width, allowlist, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/gridcraft": "GridCraft status/home/actions/inspect/sheets/cells/formulas/names/merged/values/recalc/parity/attribution paged (?action=cells&source=book.xlsx&limit=5&offset=5; workspace-confined .xlsx reads)",
    "POST /v1/devon/gridcraft": "GridCraft create/set/formula/style/add/rename/remove/insert_rows/insert_cols/metadata + reads (JSON {action, source, output, sheet, ref, text, name, bold, italic, color, number_format, title, author, at, count, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/figcraft": "FigCraft status/home/actions/inspect/pages/nodes/flows/parity/attribution paged (?action=nodes&source=design.figcraft&limit=5&offset=5; workspace-confined .figcraft reads)",
    "POST /v1/devon/figcraft": "FigCraft create/add/set/style/text/component/instance/prototype/render/collab + reads (JSON {action, source, output, node, parent, source_id, page, destination, kind, name, text, fill, title, trigger, interaction, x, y, width, height, opacity, corner_radius, limit, offset}; writes/render/collab POST-only, paths confined to the workspace)",
    "GET /v1/devon/materialcraft": "MaterialCraft status/home/actions/catalog/channels/library/inspect/nodes/connections/outputs/parity/attribution paged (?action=nodes&source=brick.mcraft&limit=5&offset=5; workspace-confined .mcraft reads)",
    "POST /v1/devon/materialcraft": "MaterialCraft create/preset/add/connect/disconnect/remove/move/set/cook/render/export/import + reads (JSON {action, source, output, kind, node, nodes, from_port, to_port, x, y, value, params, title, query, limit, offset}; writes/cook/render POST-only, paths confined to the workspace)",
    "GET /v1/devon/texturecraft": "TextureCraft status/home/actions/patterns/blend_modes/channels/filters/inspect/sets/layers/compose/mipmap/parity/attribution paged (?action=layers&source=skin.tcraft&limit=5&offset=5; workspace-confined .tcraft reads)",
    "POST /v1/devon/texturecraft": "TextureCraft create/add/paint/fill/pattern/blend/render/normal/dilate/filter/resize/undo + reads (JSON {action, source, output, title, width, height, set, kind, name, layer, channel, fill, pattern, seed, scale, mode, opacity, color, points, size, level, max_dist, strength, value, limit, offset}; writes/render POST-only, paths confined to the workspace, source untouched unless output is the source)",
    "GET /v1/devon/filmcraft": "FilmCraft status/home/actions/projects/show/tracks/clips/transitions/markers/validate/effects/compositions/comp_show/layers/probe_aep paged (?action=clips&name=demo&limit=5&offset=5; workspace-confined media reads)",
    "POST /v1/devon/filmcraft": "FilmCraft create/add_clip/insert/split/trim/lift/extract/ripple_delete/transition/title/caption/marker/grade/duck/export_srt/render/delete/comp_create/comp_add_layer/comp_keyframe/comp_expression/comp_effect/comp_camera/comp_preview/comp_render/comp_delete + reads (JSON {action, name, track, source, at, duration, kind, clip, edge, delta, from_id, to_id, text, words, time, label, lift, gamma, gain, saturation, duck_gain, out, width, height, fps, layer, color, image_path, size, blend, opacity, property, value, easing, expr, effect, params, position, rotation, fov_y, limit, offset}; writes POST-only, media confined to the workspace)",
    "GET /v1/devon/craftlibs": "CraftLibs status/home/actions/modules/noise_functions/pdf_url/i18n_format/i18n_parse/file_size/translate/plural/languages/i18n_check/ai_models/parity/attribution paged (?action=languages&limit=5&offset=5 | ?action=i18n_format&value=1234.5&locale=de; shared codec/noise/ai/pdf/i18n organ, offline)",
    "POST /v1/devon/craftlibs": "CraftLibs noise/codec/pdf_write/ai_suggest/ai_conformance/ai_status/ai_tools/ai_http/ai_plan/ai_bind/ai_consent + reads (JSON {action, function, args, document, safe_url, write, title, locale, value, text, decimals, file_size, style, prompt, kind, key, source, context, count, role, base, connection, model, term, limit, offset}; bind/consent writes POST-only)",
    "GET /v1/devon/datasci": "Datasci status/home/actions/formats/plot_kinds/themes/backends/list/describe/head/tail/sample/counts/validate/compare paged rows+datasets (?action=list&limit=5&offset=5 | ?action=head&name=sales&limit=5 | ?action=status; pandas workspace, provenance sha256 named)",
    "POST /v1/devon/datasci": "Datasci load/query/sql/aggregate/merge/clean/export/plot/drop/rename + reads (JSON {action, name, path, expr, statement, column, as_name, by, agg, left, right, on, how, a, b, old, new, kind, x, y, title, theme, format, coerce, drop_na, n, seed, bins, top_n, overwrite, drop_duplicates, trend, limit, offset}; writes POST-only, expr/statement never in a query string)",
    "GET /v1/devon/studio": "Studio status/home/actions/looks/effects/formats/templates/easings/detect_scenes/scopes/keyframe/fade/zoom_ramp/timeline_new paged (?action=looks&limit=2&offset=2 | ?action=detect_scenes&path=clip.mp4 | ?action=status; workspace-confined media reads, provenance named)",
    "POST /v1/devon/studio": "Studio cut_silences/split_scenes/reframe/remove_background/rough_cut/batch/grade_lut/grade_curves/grade_wheels/auto_grade/match_shot/look/render_timeline/apply_effect/edit_template + reads (JSON {action, path, paths, lut, reference, image, background, tier, segmentation, aspect, op, look, effect, param, clip_id, keys, easing, direction, format, template, name, out_name, master, red, green, blue, params, timeline, beats, words, noise_db, min_duration, padding, threshold, min_length, strength, at, start, duration, end, z0, z1, still_duration, lift_r, lift_g, lift_b, gamma_r, gamma_g, gamma_b, gain_r, gain_g, gain_b, limit, offset}; writes POST-only, paths confined to the workspace)",
    "GET /v1/devon/wiki": "Wiki status/home/actions/types/categories/list/read/search/links/backlinks/orphans/broken/history/nav/sitemap/sidebar/canonical/related/duplicates/graph/stale/health/doctor/integrity/stats/audit/learning/export paged (?action=list&limit=5&offset=5 | ?action=search&query=alpha | ?action=status; local wiki store, provenance named)",
    "POST /v1/devon/wiki": "Wiki create/edit/retitle/revert/template/import/from_memory/board/remove/reparent/move/metadata/canonical_new/backup/repair/restore + reads (JSON {action, slug, title, body, query, text, type, category, parent, summary, note, subcategory, cover, prev, next, path, new_slug, tag, tags, order, rev, days, threshold, payload, replace, prefix, limit, offset}; writes POST-only, backup confined to the workspace)",
    "GET /v1/devon/pagewise": "Pagewise status/home/actions/positions/levels/info/inspect/pages/fonts/images/annotations/parity/attribution paged (?action=actions&limit=5&offset=5 | ?action=info&source=doc.pdf | ?action=status; local PDF organ, workspace-confined, provenance named)",
    "POST /v1/devon/pagewise": "Pagewise merge/select/delete/reorder/rotate/crop/stamp/compress/repair/protect/unlock/archive/scan/sign/annotate/metadata + reads (JSON {action, sources, source, output, ranges, pages, order, degrees, box, text, position, password, owner_password, level, images, rect, title, page, author, limit, offset}; writes POST-only, passwords never in a query string, paths confined to the workspace, original never clobbered)",
    "GET /v1/devon/commerce": "Commerce status/home/actions/providers/carriers/marketplaces/stores/store/recovery/cart/products/page/pay/invoice/subscribe/ship/reconcile/ticket/report/tax/sale/loyalty/stock/sell/digest/order_status/besttimes reads paged (?action=providers&limit=2&offset=2 | ?action=products | ?action=status; same durable store as /store, money integer minor units, provenance named)",
    "POST /v1/devon/commerce": "Commerce provision/cart_webhook/run_due_steps/cart_expire/dunning_tick + write subs (products add, pay charge/refund, invoice create, stock set, sale record...) + reads (JSON {action, sub, product_id, name, price_minor, amount_minor, provider, reference, customer, carrier, weight_kg, distance_km, qty, days, event, limit, offset}; writes POST-only, secrets never in a query string, live charges never faked)",
    "GET /v1/devon/economy": "Economy status/home/actions/balance/shop/quests/gems/wallet/welcome/referral/directory/motw/addbot reads paged (?action=actions&limit=5&offset=5 | ?action=shop | ?action=balance&group=<group>; game coins/gems + group sparks, refusal-before-spending, provenance named)",
    "POST /v1/devon/economy": "Economy buy/use/claim/pay/convert + welcome step claim + reads (JSON {action, player, name, group, item, amount, target, quest, direction, bot, limit, offset}; money moves POST-only, nothing moves on a refusal)",
    "GET /v1/devon/connectors": "Connectors status/home/actions/list/manifest/show/params reads paged (?action=list&limit=2&offset=2 | ?action=show&name=weather | ?action=params&name=github; keyless built-ins + http_api, required params named, provenance named)",
    "POST /v1/devon/connectors": "Connectors call + reads (JSON {action, name, params, limit, offset}; call POST-only so tokens never ride a query string, unknown/missing params refused before network, upstream failure named never faked)",
    "GET /v1/devon/share": "Share status/home/actions/expiries/list/show reads paged (?action=list&limit=2&offset=2 | ?action=show&share_id=<id> | ?action=expiries; live shares as metadata with links, never contents, provenance named)",
    "POST /v1/devon/share": "Share mint/revoke + reads (JSON {action, file, downloads, expire, share_id, filename, limit, offset}; mint/revoke POST-only, file paths confined to the workspace or blob:<sha256>, anyone holding a minted link can download until budget/expiry dies)",
    "GET /v1/devon/fleet": "Fleet status/home/actions/states/list/board/tasks/show/review/wait reads paged (?action=list&limit=2&offset=2 | ?action=board&fleet=<id or name> | ?action=review&task=<id>; coding-agent fleets in isolated worktrees, provenance named)",
    "POST /v1/devon/fleet": "Fleet create/dispatch/approve/cleanup/recover + reads (JSON {action, fleet, repo, name, brief, key, task, base, state, wait, limit, offset}; writes POST-only, repo confined to the workspace, approval only from review with a cleanly-applying patch, dispatch needs a live agent context and is unavailable here rather than faked)",
    "GET /v1/devon/codecard": "Codecard status/home/actions/themes/presets/languages/plan reads paged (?action=themes&limit=2&offset=2 | ?action=languages&query=python | ?action=plan&file=snippet.py&language=python; plan resolves the effective look and writes nothing, provenance named)",
    "POST /v1/devon/codecard": "Codecard render + reads (JSON {action, code, file, language, theme, preset, chrome, watermark, title, font_size, line_numbers, out, query, limit, offset}; render POST-only so code never rides a query string, file/out confined to the workspace, PNG plus editable document, deterministic render hash)",
    "GET /v1/devon/explain-command": "Explain status/home/actions/list/show reads paged (?action=list&limit=2&offset=2 | ?action=show&explanation_id=<id>; host man-corpus state + stored explanations, reads create nothing, provenance named)",
    "POST /v1/devon/explain-command": "Explain explain/ingest/explain_and_run + reads (JSON {action, command, explanation_id, query, man_roots, force, auto_ingest, timeout, limit, offset}; writes POST-only so command text never rides a query string, fragments grounded in host man pages or marked unknown never guessed, no sandboxed runner on this surface so explain_and_run names the run unavailable and never fakes it)",
    "GET /v1/devon/watch-offers": "Watch-offers status/home/actions/offers/list reads paged (?action=list&limit=2&offset=2 | ?action=offers&title=Dune&territory=NG; stored offers + watchlist only, reads create nothing and check no catalogue, every offer carries checked_at + staleness, provenance named)",
    "POST /v1/devon/watch-offers": "Watch-offers where/watch/unwatch/reconcile/changes + reads (JSON {action, title, territory, refresh, query, limit, offset}; writes POST-only — where may check archive.org/TMDB catalogues and store offers, changes consumes the alerts it returns; TMDB key is server-side input only, never echoed; no-offer is 404, already-watched 403, every catalogue down 503)",
    "GET /v1/devon/price-history": "Price-history status/home/actions/marketplaces/list/show/history reads paged (?action=list&limit=2&offset=2 | ?action=history&product_ref=iPhone+15&days=0; stored watches + journal only, reads create nothing and build no fetcher, history starts the day watching began, provenance named)",
    "POST /v1/devon/price-history": "Price-history parse/watch/unwatch/check/check_all/chart + reads (JSON {action, product_ref, watch_id, marketplace, series, target_minor, target_text, threshold_pct, currency, cooldown_hours, text, query, days, workers, check_now, include_inactive, limit, offset}; writes POST-only so plain-words text never rides a query string, chart PNG written under the home, exact duplicate/ambiguous is 403, unknown watch 404, no price source 503, nothing observed 502)",
    "GET /v1/devon/soundtrack": "Soundtrack status/home/actions/catalogue/works/placements/lookup/song reads paged (?action=lookup&query=Stranger+Things+S4E4 | ?action=song&track=Misirlou | ?action=placements&limit=2&offset=2; seed catalogue answers on a fresh home and reads create nothing, every placement carries provenance + confidence, unknown work/song is 404 never invented)",
    "POST /v1/devon/soundtrack": "Soundtrack clip/add/vote + reads (JSON {action, query, track, artist, path, work, kind, season, episode, scene, confirm, limit, offset}; clip/add/vote POST-only so a clip path never rides a query string, clip identifies through Devon's fingerprint memory then answers from the catalogue, vote on a non-community placement is 403, no identifier/store is 503, identification failure is 502)",
    "GET /v1/devon/animato": "Animato status/home/actions/projects/project/episodes/queue/cast/templates/template/autopost_status/autopost_recent reads paged (?action=projects&limit=2&offset=2 | ?action=episodes&project=stories&episode_status=ready | ?action=template&genre=stories; reads create nothing on a fresh home, corrupt manifests counted not crashed on, provenance named)",
    "POST /v1/devon/animato": "Animato create/queue_topic/add_cast/spark/post/export/apply_template/autopost_start/autopost_stop/autopost_run + reads (JSON {action, project, name, idea, topic, query, niche, style, voice, music, channel, schedule, footage, cast_name, face_ref, character_id, episode, publish, private, force, dest, genre, seed, count, sweep_limit, episode_status, limit, offset}; writes POST-only so an idea, face-reference path or export dest never rides a query string, spark renders through the shorts factory and publish=youtube posts honestly or hands back the file, duplicate/not-ready is 403, unknown project/episode/template 404, no publisher wire 503, render/publish failure 502)",
    "GET /v1/devon/verification": "Verification status/home/actions/summary/domains/list/domain/row/gaps/departments/qa/history/stats/export/report reads paged (?action=list&domain=llm&limit=2&offset=2 | ?action=row&name=groq | ?action=gaps; seeded statuses answer on a fresh home and reads create nothing, Evidence QA demotions and ledger errors named, unknown domain/row is 404 never invented)",
    "POST /v1/devon/verification": "Verification record/compact/import/diff + reads (JSON {action, query, domain, name, status, result, evidence, recorded_by, when, format, stale_only, include_stale, replace, bundle, before, after, limit, offset}; writes POST-only so evidence text and ledger bundles never ride a query string, verified marks require a passed result plus evidence, ambiguous row or broken ledger is 403, unknown domain/row 404, ledger write failure 503)",
    "GET /v1/devon/datatools": "Datatools status/home/actions/formats/format/conversions/diagnostics reads paged (?action=formats&limit=2&offset=2 | ?action=format&name=json | ?action=conversions&query=hex; pure local organ, nothing stored, yaml/prettier rung availability named, unknown format name is 404 never invented)",
    "POST /v1/devon/datatools": "Datatools detect/validate/beautify/minify/fix/convert + reads (JSON {action, text, format, from_format, to_format, name, query, limit, offset}; text-bearing actions POST-only so pasted text never rides a query string, validate answers valid=false with located diagnostics, unsupported conversion pair is 403, undetectable/unknown format 404, missing yaml/prettier rung 503, prettier timeout 502)",
    "GET /v1/devon/parsers": "Parsers status/home/actions/formats/kinds/detect/parse/lines/meta/head reads paged (?action=formats&limit=2&offset=2 | ?action=detect&path=doc.pdf | ?action=lines&path=notes.txt&limit=20&offset=20; stdlib local parsers offline, kind by magic bytes first, path confined to the workspace, max_chars caps text with 0 = unlimited and truncation named)",
    "POST /v1/devon/parsers": "Parsers reads with a JSON body (JSON {action, path, query, max_chars, limit, offset}; every action is a read so nothing is POST-only, path confined to the workspace, missing file 404, escape 403, unparseable document 502)",
    "GET /v1/devon/evidence": "Evidence status/home/actions/sources/columns/criteria/reviews/review/latest/papers/cells/decisions/synthesis reads paged (?action=reviews&limit=2&offset=2 | ?action=papers&review_id=<id> | ?action=sources; stored reviews only, reads create nothing and check no scholarly source, every cell quotes its paper, unknown review is 404 never invented, provenance named)",
    "POST /v1/devon/evidence": "Evidence ask/table/ris + reads (JSON {action, question, review_id, query, max_papers, limit, offset}; ask/table/ris POST-only so the research question never rides a query string, ask retrieves from OpenAlex/Semantic Scholar/arXiv and records the review, max_papers 0 = unlimited, no papers 404, every source down or corrupt/unwritable review store 503, organ failure 502)",
    "GET /v1/devon/hashcrack": "Hashcrack status/home/actions/algorithms/modes/corpus reads paged (?action=algorithms&limit=2&offset=2 | ?action=corpus | ?action=status; offline md5/sha1/sha256/sha512/ntlm organ, corpus counts only, provenance named)",
    "POST /v1/devon/hashcrack": "Hashcrack detect/hash/mutate/markov/crack/benchmark/corpus_list/learn/forget/generate + reads (JSON {action, target, word, algo, mode, wordlist, charset, query, output, min_len, max_len, max_candidates, threads, count, secs, limit, offset}; content-bearing actions POST-only so digests/words never ride a query string, batch crack tests every candidate against all digests, max_candidates 0 = unlimited, wordlist/output confined to the workspace, missing wordlist or unknown learned word 404, workspace escape or existing output 403, corrupt learned store 503, organ failure 502, digests/taught words never echoed)",
    "GET /v1/devon/scam": "Scam status/home/actions/descriptors/kinds/checks/brands/shorteners/thresholds/caps reads paged (?action=descriptors&query=otp&limit=2&offset=2 | ?action=checks | ?action=status; descriptor + structural-link catalogues only, scoring is stateless and reads create nothing, heuristic patterns not proof, provenance named)",
    "POST /v1/devon/scam": "Scam assess/listing/url/urls + reads (JSON {action, text, url, kind, evidence, threshold_mode, link_mode, query, review_at, suspicious_at, overlap_at, max_text_chars, max_urls, max_reasons, limit, offset}; content-bearing actions POST-only so a message or link never rides a query string, listing delegates to property checks, link_mode=feeds runs the live feed ladder, caps 0 = unlimited, hostless link 404, organ failure 502, assessed text/links never echoed)",
    "GET /v1/devon/breach": "Breach status/home/actions/sources reads paged (?action=sources&query=password&limit=2&offset=2 | ?action=status; catalogue + counts only, never addresses, reads create nothing, password checks are k-anonymity and account checks ride HaveIBeenPwned v3, provenance named)",
    "POST /v1/devon/breach": "Breach watched/seen/password/account/watch_add/watch_remove/check + reads (JSON {action, password, target, address, query, limit, offset}; content-bearing actions POST-only so an address or password never rides a query string, HIBP key is server-side NM_OSINT_HIBP_KEY only never a body field, unwatched 404, already-watched 403, no key/home 503, organ failure 502, password/prefix/key never echoed)",
    "GET /v1/devon/union-catalog": "Union-catalogue status/home/actions/sources/works/work/holdings/merges reads paged (?action=works&limit=2&offset=2 | ?action=sources&query=open | ?action=work&work_id=work:isbn:9780141439518; one merged record per work over the owner's library then Open Library/Internet Archive/Project Gutenberg, every holding carries source + health and dead holdings stay listed, reads create nothing, unknown work 404, provenance named)",
    "POST /v1/devon/union-catalog": "Union-catalogue find/refresh/export/unmerge/add_source + reads (JSON {action, query, work_id, merged_id, source_id, label, licence, legal_basis, health_url, path, live, limit, offset}; writes/content POST-only so a title, export path or source row never rides a query string, find ingests live answers and pages with a probe row, export confined to the home, duplicate/no-legal-basis source or home escape 403, unknown work/merge 404, unwritable store 503, organ failure 502)",
    "GET /v1/devon/paper-graph": "Paper-graph status/home/actions/depths/reviews/review/latest/nodes/edges/clusters/reading/prior/derivative/diagram reads paged (?action=reviews&limit=2&offset=2 | ?action=nodes&review_id=<id> | ?action=depths; stored citation graphs only, reads create nothing and check no scholarly source, a graph over N papers is a neighbourhood not the whole field, unknown review 404, provenance named)",
    "POST /v1/devon/paper-graph": "Paper-graph map + reads (JSON {action, query, review_id, depth, limit, offset}; map POST-only so a seed title or DOI never rides a query string, map resolves the seed from OpenAlex (Semantic Scholar only to resolve) and records the graph or the miss, depth quick|deep, no paper 404, seed with no OpenAlex record 403, unwritable store 503, organ failure 502)",
    "GET /v1/devon/household": "Household status/home/actions/commitments/calendar/assets/members/audit/visible/search reads paged (?action=commitments&limit=2&offset=2 | ?action=search&query=<text> | ?action=visible&person_id=<id>; owner-context only, a non-owner actor 403, reads create nothing, missing household reads not-ready, no such commitment 404, ambiguous prefix 403, provenance the household's own shared records, no filesystem path echoed outside home)",
    "POST /v1/devon/household": "Household add/done/reopen/cancel + reads (JSON {action, query, kind, what, title, name, owner_person, person_id, commitment_id, due, when, actor, limit, offset}; writes POST-only so shared text never rides a query string, limit 0 refused and never widened while due/when 0 is a real instant, garbage types and fields that do not belong to the action named, unparseable due/when refused, symlinked store 403, damaged store 503, organ failure 502)",
    "GET /v1/devon/museum": "Museum status/home/actions/shelves/census/shelf/search/show/companions/cite/health reads paged (?action=census&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&ref=<id-or-unique-prefix> | ?action=shelf&shelf=<name>; owner-context census over the home shelves, reads create nothing, unknown shelf/card 404, ambiguous prefix 403, corrupt companions quarantined and named, provenance each card's shelf/exhibitor, no filesystem path echoed outside home)",
    "POST /v1/devon/museum": "Museum zip/unzip/attach/detach + reads (JSON {action, query, shelf, kind, date, ref, slug, note, dest_name, limit, offset}; writes POST-only so a companion note never rides a query string, limit 0 refused and never widened, garbage types and fields that do not belong to the action named, symlinked store 403, damaged store 503, organ failure 502)",
    "GET /v1/devon/goals": "Goals status/home/actions/list/board/search/show/progress/classes/briefing/review/focus/checkins/milestones/due/history/audit/health reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&ref=<id-or-unique-prefix-or-title-part> | ?action=list&goal_class=finance&status=active; owner-context, user_id scopes the rows, reads create nothing, missing store reads empty not-ready, no such goal 404, ambiguous ref 403, progress always labelled measured or self-reported, provenance the goals organ, no filesystem path echoed outside home)",
    "POST /v1/devon/goals": "Goals add/update/complete/checkin/class/define_class/remove_class/set_status/delete + reads (JSON {action, query, ref, title, description, goal_class, class_id, status, kind, tags, priority, progress, note, notes, target_date, clear_target_date, milestone_templates, include_archived, within_days, confirm, user_id, limit, offset}; writes POST-only so a title or note never rides a query string, delete needs confirm=true, limit 0 refused and never widened while progress/target_date 0 is real, garbage types, bare-string tags and fields that do not belong to the action named, symlinked database 403, corrupt database 503 left untouched, organ failure 502)",
    "GET /v1/devon/preferences": "Preferences status/home/actions/list/search/show/weights/signals/adapters/capabilities/config/health/metrics/learning/department/qa/doctor reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&domain=music | ?action=weights&domain=music&axis=genre; owner-context, person_id scopes the rows, reads create nothing, missing store reads empty not-ready, unknown domain/axis 404, ambiguous prefix 403, weights learned from explicit signals only starting at zero, provenance the preferences organ, no filesystem path or person id echoed)",
    "POST /v1/devon/preferences": "Preferences like/dislike/record/rank/reader_rank/score/learn/clear/batch_record/batch_rank + reads (JSON {action, query, domain, axis, value, item, candidates, entries, batch, approve, source, confirm, mode, weight, include_zero, person_id, limit, offset}; writes POST-only so an item or candidate never rides a query string, record needs an explicit approve boolean and clear needs confirm=true, limit 0 refused and never widened while reader weight 0 is real, garbage types, bare-string lists and fields that do not belong to the action named, symlinked store 403, corrupt store 503 quarantined by name (JSON) or left untouched (SQLite), organ failure 502)",
    "GET /v1/devon/profiles": "Profiles status/home/actions/list/search/show/active/export/capabilities/doctor/health/metrics/learning/lanes/department/qa reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&ref=<id-or-unique-prefix-or-name-part> | ?action=list&kind=custom; owner-context, reads create nothing, missing store reads built-ins not-ready, unknown profile 404, ambiguous ref 403, capability identical across profiles — preferences and sizing only, provenance the profiles organ, no filesystem path, chat key or person id echoed)",
    "POST /v1/devon/profiles": "Profiles create/update/set/delete/switch/switch_many/import + reads (JSON {action, query, ref, name, kind, person_id, locale, timezone, provider, verbosity, fallback_chain, field, value, chat_key, switches, rows, replace, confirm, limit, offset}; writes POST-only so a name, setting or chat key never rides a query string, delete needs confirm=true, limit 0 refused and never widened, garbage types, bare-string lists and fields that do not belong to the action named, symlinked store/roster/chat database 403, corrupt store 503 quarantined by name, organ failure 502)",
    "GET /v1/devon/identity": "Identity status/home/actions/list/search/show/expiring/overdue/renew/config/capabilities/doctor/health/metrics/learning/lanes/department/qa reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&ref=<id-or-unique-prefix> | ?action=expiring&days=90 | ?action=list&doc_type=passport; owner-context, reads create nothing, missing store reads empty not-ready, unknown document 404, ambiguous prefix 403, vault references only — raw document numbers never stored or echoed, provenance the identity organ, no filesystem path or owner id echoed)",
    "POST /v1/devon/identity": "Identity add/add_many/update/delete/remind + reads (JSON {action, query, ref, doc_type, expiry, issued, number_ref, country, notes, owner_id, days, state, rows, confirm, mark_sent, limit, offset}; writes POST-only so a vault reference, note or owner binding never rides a query string, delete needs confirm=true, limit 0 refused and never widened while days 0 is real, garbage types, bare-string rows and fields that do not belong to the action named, symlinked store/reminder state 403, corrupt store 503 quarantined by name, organ failure 502)",
    "GET /v1/devon/people": "People status/home/actions/list/search/show/closeness/distribution/reconnect/graph/neighbours/path/duplicates/config/capabilities/doctor/health/metrics/learning/lanes/department/qa reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words> | ?action=show&ref=<id-or-exact-name-or-unique-part> | ?action=neighbours&ref=<id>&depth=2; owner-context, reads create nothing, missing store reads empty not-ready, unknown person 404, ambiguous ref 403, closeness derived from interaction counters, note content never rides a GET, provenance the people organ, no filesystem path echoed)",
    "POST /v1/devon/people": "People add/note/link/gift/obligation/obligation_status/merge/import/export + reads (JSON {action, query, ref, name, person_id, text, other_ref, kind, description, direction, value_minor, currency, date, what, deadline, commitment_id, obligation_id, status, keep_id, merge_id, confirm, rows, depth, days, min_closeness, limit, offset}; writes and export POST-only so a name, note or obligation never rides a query string, merge needs confirm=true, limit 0 refused and never widened while depth/value 0 is real, garbage types, bare-string rows/notes and fields that do not belong to the action named, symlinked store 403, corrupt store 503 quarantined by name, organ failure 502)",
    "GET /v1/devon/hub": "Hub status/home/actions/routes/config/discover/describe/receipts/verify_chain/gateway_servers/openapi_servers/capabilities/doctor/health/metrics/learning/lanes/department/qa reads paged (?action=routes&limit=2&offset=2 | ?action=describe&kind=tool&name=<tool>; device hub + control plane, NOT MediaHub; owner-context, reads create nothing, missing db not-ready, unknown entry 404, provenance the hub organ, no path/token echoed)",
    "POST /v1/devon/hub": "Hub route/gateway_call/openapi_import/openapi_unregister/call_openapi/serve_skill/serve/stop + reads (JSON {action, query, kind, name, goal, server, tool, args, doc, execute, host, port, token, confirm, max_body_bytes, pull_max_limit, limit, offset}; writes POST-only so a goal, args, doc or token never rides a query string, stop needs confirm=true, port 0 ephemeral real while limit 0 refused, garbage types, bare-string args/doc and fields that do not belong named, symlinked home/db 403, corrupt shared db 503 never quarantined, organ failure 502)",
    "GET /v1/devon/family": "Family status/home/actions/list/search/show/items/item_show/board/audit/policy/safety/locales/digests/capabilities/doctor/health/metrics/learning/lanes/department/qa reads paged (?action=list&limit=2&offset=2 | ?action=show&person_id=<id> | ?action=search&query=<words>; private household distinct from household layer, roster authority, reads create nothing, missing root empty not-ready, unknown member 404, private items owner/self only, provenance the family organ, no path echoed)",
    "POST /v1/devon/family": "Family add/revoke/role/item_add/item_share/item_delete/check/safety_set/export + reads (JSON {action, query, person_id, name, role, locale, reason, item_id, kind, title, body, visibility, text, scope, actor_id, include_revoked, confirm, enabled, child_mode, teen_mode, extra_terms, removed_terms, add_terms, remove_terms, limit, offset}; writes/check/export POST-only, revoke/delete need confirm=true, safety is household owner config only disable-able, limit 0 refused, garbage types, bare-string term lists and fields that do not belong named, symlinked root/roster 403, corrupt roster 503 never quarantined, organ failure 502)",
    "GET /v1/devon/birthdays": "Birthdays status/home/actions/list/search/show/upcoming/today/banner/wishes/preferences/reminders/radar/commands/capabilities/doctor/health reads paged (?action=upcoming&within_days=14&tenant_id=<tenant> | ?action=show&contact_id=<id>; consent-first tenant-isolated, pending/private invisible, reads create nothing, provenance the birthdays organ, no path echoed)",
    "POST /v1/devon/birthdays": "Birthdays add/consent/forget/wish/wish_cancel/preference_set/reminders_claim/dispatch/export/import + reads (JSON {action, tenant_id, actor_id, contact_id, name, date, consent, share_in_groups, show_age, receive_wishes, timezone, leap_day_policy, source, within_days, group_id, member_ids, subscriber_id, advance_days, at_time, enabled, message, send_at, channel, wish_id, cards, confirm, limit, offset}; writes/export/import/dispatch POST-only, forget/dispatch need confirm=true, consent personal, garbage/bare-string/false types named, symlinked db 403, corrupt db 503)",
    "GET /v1/devon/careers": "Careers status/home/actions/commands/board/list/show/resolve/search/funnel/analytics/attention/duplicates/stages/cohorts/reminders/prep/offers/doctor/health reads paged (?action=list&limit=2&offset=2 | ?action=search&query=<words>; owner pipeline, reads create nothing, provenance the careers organ, no path echoed)",
    "POST /v1/devon/careers": "Careers add/add_many/move/move_many/note/next_action/attach_cv/remove/export/import/import_csv/merge/reopen + reads (JSON {action, query, ref, company, role, source, link, stage, note, text, next_action, due, artifact_id, keep, merge, format, csv, rows, moves, include_closed, dedupe, workers, confirm, limit, offset}; writes/export/import POST-only, remove needs confirm=true, garbage/false types named, symlinked store 403, corrupt store 503)",
    "GET /v1/devon/property": "Property status/home/actions/commands/areas/norms/capabilities/specialists/doctor/health/metrics/learning/qa/demo/speed reads paged (?action=areas&limit=2&offset=2 | ?action=norms&area=lekki; reads create nothing, seeded norms labelled not live, provenance the property organ, no path echoed)",
    "POST /v1/devon/property": "Property scamcheck/passport/truecost/value/valuepick/assess/batch + reads (JSON {action, text, area, listings, workers, limit, offset}; listing/passport content POST-only never a query string, listings is a list never char-split, garbage/false types named, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/legal": "Legal status/home/actions/commands/citations/caps/types/languages/regulators/specialists/health/doctor/metrics/learning/qa reads paged (?action=regulators&limit=2&offset=2; reads create nothing, information never legal advice, provenance the legal organ, no path echoed)",
    "POST /v1/devon/legal": "Legal contract/portfolio/regulatory/aid/ask/research + reads (JSON {action, text, limit, offset}; contract/question content POST-only never a query string, garbage/false types named, symlinked/damaged store refused/unavailable never emptied, disclaimer on every reply)",
    "GET /v1/devon/reviews": "Reviews status/home/actions/list/search/show/trend/compare/period/weekly/monthly/quarterly/yearly/health/doctor/metrics/learning/qa/capabilities/job_status reads paged (?action=list&limit=2&offset=2; reads create nothing, provenance reviews organ, no path echoed)",
    "POST /v1/devon/reviews": "Reviews archive/remove/prune/tick + reads (JSON {action, query, id, kind, first, second, weeks, keep, limit, offset}; search/id content POST-only never a query string, garbage/false types named, symlinked/damaged archive refused/unavailable never emptied)",
    "GET /v1/devon/learning": "Learning status/home/actions/skills/modules/runs/frontier/config/health/doctor/metrics/learning/qa/capabilities/specialists reads paged (?action=skills&limit=2&offset=2; reads create nothing, only verified skills learned, provenance learning organ, no path echoed)",
    "POST /v1/devon/learning": "Learning teach/tick/reverify + reads (JSON {action, text, module, skill, status_filter, limit, offset}; teach area/skill content POST-only never a query string, garbage/false types named, symlinked/damaged registry refused/unavailable never emptied)",
    "GET /v1/devon/assets": "Assets status/home/actions/kinds/list/show/history/due/forecast/costs/summary/integrity/valuation/replacement/warranties/export/health/doctor/metrics/learning/qa reads paged (?action=list&limit=2&offset=2; reads create nothing, provenance assets organ, no path echoed)",
    "POST /v1/devon/assets": "Assets add/update/retire/remove/service/repair/import/import_csv/register_kind + reads (JSON {action, asset_id, name, kind, description, cost_minor, fields, snapshot, limit, offset}; content POST-only never a query string, garbage/false types named, symlinked/damaged ledger refused/unavailable never emptied)",
    "GET /v1/devon/matching": "Matching status/home/actions/surfaces/daily/why/questionnaire/stats/run/roommates/assign/ttc/draft/candidates/history/health/doctor/metrics/learning/qa reads paged (?action=candidates&surface=gig&limit=2; reads create nothing, provenance matching organ, no path echoed)",
    "POST /v1/devon/matching": "Matching add/remove/like/pass/answer/acceptable/dealbreaker/rank/capacity + reads (JSON {action, surface, owner, text, n, limit, offset}; candidate/preference content POST-only never a query string, garbage types named, symlinked/damaged stores refused/unavailable never emptied)",
    "GET /v1/devon/missions": "Missions status/home/actions/list/templates/golden/stats/resumable/health/doctor/metrics/learning/qa reads paged (?action=list&status_filter=pending&limit=2; reads create nothing, goal/name/reply stripped on GET, provenance missions organ, no path echoed)",
    "POST /v1/devon/missions": "Missions create/create_template/spawn_child/pause/cancel/checkpoint/stall/clear_stall/archive + show/detail/progress/results/checkpoints/children/tree/search reads (JSON {action, mission_id, goal, name, template, note, label, code, priority, tags, status_filter, tag, text, limit, offset}; goal/note/id content POST-only never a query string, garbage/false/bare-string types named, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/skills": "Skills status/home/actions/list/verify/bench/tickets/ticket_patterns/compiled/filebook/packs/caps/health/doctor/metrics/learning/qa reads paged (?action=list&limit=2; reads create nothing, description/reply/manifest stripped on GET, provenance skills organ, no path echoed)",
    "POST /v1/devon/skills": "Skills scaffold/validate/install/import/enable/disable/pin/uninstall/run/dry_run/resolve_ticket/compile/retire_compiled/filebook_delete/filebook_disable/filebook_enable + show/search/recommend/versions/diff/export/regression reads (JSON {action, name, version, to_version, query, text, description, tools, tags, manifest, package, inputs, ticket_id, note, tag, owner, status_filter, min_runs, min_success_rate, limit, offset}; manifest/input/note/name content POST-only never a query string, garbage/false/bare-string types named, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/themes": "Themes status/home/actions/help/presets/routes/parity/provenance reads paged (?action=presets&limit=2; catalog reads create nothing, reply stripped on GET, provenance themes organ, no path/id echoed)",
    "POST /v1/devon/themes": "Themes set_preset/set_solid/set_bubble_color/set_wallpaper_stock/set_wallpaper_animated/set_wallpaper_image/set_wallpaper_dim/clear/undo/command + preset/parse/preview/preflight/check/current/history/attempts scoped reads (JSON {action, text, name, color, light, dark, doodle, dim, stock_id, animated_id, tenant_id, chat_id, chat_kind, actor_id, actor_role, is_system_owner, participants, sender_id, sender_role, edit_info, route, allow_discard_risk, image_b64, limit, offset}; tenant/chat/actor/image content POST-only never a query string, tenant+chat scoping fail-closed, garbage/false/bare-string types named, fake transport labelled sent-unverified, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/richmsg": "Richmsg status/home/actions/help/catalog/occasions/palettes/typography/layouts/motifs/animations reads paged (?action=catalog&limit=2; catalog reads create nothing, reply stripped on GET, proto claims labelled unverified, no path/id echoed)",
    "POST /v1/devon/richmsg": "Richmsg draft/request_confirmation/confirm_send/send_direct/command + entry/occasion/contrast/variants/animation/build/card/occasion_card/preview/parity/intent/audit/verify reads (JSON {action, text, kind, name, occasion, palette, animation, seed, count, width, fields, spec, design, personal, tenant_id, chat_id, to, sender_id, sender_name, chat_kind, mode, relation, consent_context, owner_override, intent_id, idempotency_key, confirm_token, category, devon_status, currency, request_from, note, amount_minor, headline, limit, offset}; content/tenant/token POST-only never a query string, tenant scoping fail-closed, garbage/false/bare-string types named, fake transport labelled never delivered, commerce confirms first, symlinked/damaged ledger refused/unavailable never emptied)",
    "GET /v1/devon/stickers": "Stickers library status/home/actions/help/formats reads paged (?action=formats&limit=2; catalog reads create nothing, reply stripped on GET, provenance stickers organ, no path/id echoed; distinct from singular POST /v1/devon/sticker maker)",
    "POST /v1/devon/stickers": "Stickers save/delete/react/emoji_react/cancel_sequence/command + list/search/packs/show/usage/audit/sequences/sequence/parse/sniff scoped reads (JSON {action, text, query, name, pack, tag, tags, ref, principal_kind, principal_id, actor_id, actor_role, is_system_owner, animated, data_b64, emoji, emojis, count, target, target_key, idempotency_key, sequence_id, event, limit, offset}; principal/actor/data/target content POST-only never a query string, tenant scoping fail-closed, ambiguous refs named, garbage/false/bare-string types named, fake transport labelled sent-unverified, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/audiosticker": "Audiosticker status/home/actions/help/claims/parity/limits reads paged (?action=claims&limit=2; catalog reads create nothing, reply stripped on GET, proto field claims labelled unverified, provenance audiosticker organ, no path/id echoed)",
    "POST /v1/devon/audiosticker": "Audiosticker arm/cancel/set_pack/submit_photo/submit_audio/submit_video/command/stamp_pack + session/sessions/pack/parse/preview/waveform/exif_read scoped reads (JSON {action, text, tenant_id, user_id, chat_id, pack_name, pack_author, image_b64, audio_b64, video_b64, webp_b64, ogg_b64, pcm_b64, seconds, animated, platform, state_filter, session_id, emojis, limit, offset}; tenant/user/chat/media content POST-only never a query string, tenant scoping fail-closed, garbage/false/bare-string types named, real ffmpeg conversion or honest unavailable, fake transport labelled sent-unverified, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/compat": "Compat status/home/actions/help/features/binaries/specialists reads paged (?action=features&limit=2; catalog reads create nothing, reply/items stripped on GET, provenance compat organ, no path echoed)",
    "POST /v1/devon/compat": "Compat capture/prune/refresh/register_feature/register_binary/unregister_feature/unregister_binary/load/qa/command + feature/binary/report/environment/readiness/plan/history/diff/metrics/learning/health reads (JSON {action, text, name, binary, module, purpose, install, fallback, dist_name, min_version, label, present, present_only, missing_only, versions, binary_versions, allow_import, extra_env, keep, workers, old_index, new_index, limit, offset}; name/label/filter content POST-only never a query string, garbage/false/bare-string types named, env values never echoed, symlinked/damaged snapshot store refused/unavailable never emptied)",
    "GET /v1/devon/organs_bus": "Organs bus status/home/actions/help/specialists/topics reads paged (?action=topics&limit=2; catalog reads create nothing, reply/items stripped on GET, provenance organs_bus organ, no path echoed)",
    "POST /v1/devon/organs_bus": "Organs bus publish/publish_many/drain/dispatch/dead_letter/replay/compact/release/qa/command + pending/dead/event/audit/triage/retention/replay_plan/metrics/learning/targets/capabilities/health reads (JSON {action, text, kind, kinds, src, dst, topic, payload, event, events, event_id, reason, priority, owner, workers, max_pending, limit, offset}; payload/event content POST-only never a query string, garbage/false/bare-string types named, falsy-zero kept, symlinked/damaged bus store refused/unavailable never emptied)",
    "GET /v1/devon/exporter": "Exporter status/home/actions/help/specialists/formats/exclusions catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance exporter organ, no path/title echoed)",
    "POST /v1/devon/exporter": "Exporter preview/convert/validate/write/verify/command + ledger/history/metrics/learning/health/qa/resume_plan scoped reads (JSON {action, text, dialogs, format, name, tenant_id, owner_id, window_turns, min_turns, workers, owner_override_exclusions, dialog_keys, limit, offset}; dialog content/tenant POST-only never a query string, tenant+owner scoping fail-closed, PII-scrubbed examples only, hard exclusions owner-override only, garbage/false/bare-string types named, workers=0 unlimited, symlinked/damaged ledger refused/unavailable never emptied)",
    "GET /v1/devon/relay": "Relay status/home/actions/help/specialists/states/verbs catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance relay organ, no path/reporter echoed)",
    "POST /v1/devon/relay": "Relay open/open_many/comment/post_many/close/close_many/sync/refile/pending/command + board/ticket/audit/metrics/learning/health/qa scoped reads (JSON {action, text, ref, refs, repo, title, body, reporter, reporter_id, origin_platform, origin_chat, origin_thread, ticket_type, labels, tickets, comments, state, tenant_id, owner_id, workers, owner_lane, stale_after_s, limit, offset}; ticket content/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, github-not-connected named unavailable never fabricated, symlinked/damaged ticket store refused/unavailable never emptied)",
    "GET /v1/devon/triage": "Triage status/home/actions/help/specialists/capabilities/profiles catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance triage organ, no path/title echoed)",
    "POST /v1/devon/triage": "Triage track/untrack/sync/run/classify/classify_batch/urgency_batch/pr_batch/duplicates_batch/answer/apply/command + repos/board/queue/item/decisions/duplicates/urgent/stale/metrics/learning/health/qa scoped reads (JSON {action, text, repo, key, number, decision_id, option, note, decision_status, issue, issues, prs, title, body, keep, fetch_limit, max_age_days, owner_lane, tenant_id, owner_id, limit, offset}; backlog content/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, keep=0 unlimited, github-not-connected named unavailable never fabricated, symlinked/damaged triage store refused/unavailable never emptied)",
    "GET /v1/devon/triggers": "Triggers status/home/actions/help/specialists/capabilities/templates/sources catalog reads paged (?action=templates&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance triggers organ, no path/pattern/secret echoed)",
    "POST /v1/devon/triggers": "Triggers create/create_template/remove/enable/disable/run/tick/flush_digests/command + list/show/history/failures/metrics/learning/health/qa scoped reads (JSON {action, text, ref, name, source, condition, trigger_action, action_params, template, params, cooldown_s, poll_s, mode, conditions, enabled, workers, force, tenant_id, owner_id, limit, offset}; definitions/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, webhook secret masked except generated-once, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/sync": "Sync status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance sync organ, no path/hub/device echoed)",
    "POST /v1/devon/sync": "Sync put/put_many/delete/run/push/pull/gc/ns_create/ns_put/ns_append/ns_incr/ns_resolve/ns_delete/ns_merge/command + list/show/namespaces/namespace/conflicts/history/digest/peer/preview/metrics/learning/health/qa/audit scoped reads (JSON {action, text, key, value, records, name, kind, amount, item_id, direction, peer_db, hub_url, hub, publish, apply, ping, workers, tenant_id, owner_id, limit, offset}; record values/peer locations/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, no-peer named unavailable never fabricated, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/marketing": "Marketing status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance marketing organ, no path/brand/account/recipient echoed)",
    "POST /v1/devon/marketing": "Marketing template_add/provider_add/enqueue/drain/brief_build/rule_add/rule_preset/rule_enable/rule_disable/rule_remove/metrics_record/guardrails_evaluate/competitor_track/competitor_untrack/aeo_track/command + providers/templates/queue/briefs/calendar/rules/tracked/reports/failures/limits/metrics/learning/health/qa/audit/content_score/geo_score/spam_score scoped reads (JSON {action, text, name, kind, brand, account, platform, topic, template, provider, recipient, subject, body, rule, preset, rule_id, adset_id, prompts, competitors, vars, metrics, rate_per_minute, workers, enabled, tenant_id, owner_id, limit, offset}; content/recipient/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 and rate_per_minute=0 unlimited, no-backend/no-engine-key named unavailable never fake-sent/fabricated, symlinked/damaged store refused/unavailable never emptied)",
    "GET /v1/devon/immune": "Immune status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance immune organ, no path/pattern/grant/process echoed)",
    "POST /v1/devon/immune": "Immune scan/antibody_add/antibody_promote/antibody_retire/mark_fp/corpus_harvest/quarantine/disarm/arrest/fever_start/fever_end/drift_add/casefile_add/casefile_seal/gate_probe/gate_tick/command + antibodies/corpus/observations/feeds/gate/fever/drift_report/casefiles/receipts/vault/pathogens/barriers/rungs/metrics/learning/health/qa/test_pattern scoped reads (JSON {action, text, pattern, reason, antibody_id, grant_id, process_id, artifact, kind, pathogen_class, casefile_id, seconds, spawned, growth, tokens, grants, errors, system, resolved, workers, tenant_id, owner_id, limit, offset}; content/pattern/ids/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, revoke-only never acquire, owner work report-only, unwired teeth named unavailable never fake-revoked/killed, symlinked/damaged store refused/unavailable never emptied/degraded/quarantined)",
    "GET /v1/devon/sources": "Sources status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance sources organ, no path/target/subject echoed)",
    "POST /v1/devon/sources": "Sources refresh_all/watch_add/watch_remove/watch_check/watch_tick/software_refresh/software_upsert/software_edge/learning_add/learning_remove/learning_refresh/learn/command + software/alternatives/record/watchlist/verdict/incidents/samples/learning_entries/subjects/directories/metrics/learning/health/qa scoped reads (JSON {action, text, name, url, kind, note, subject, title, provider, format, level, description, provenance, slug, platform, license_tier, category, state, from_slug, to_slug, homepage, license_id, critical, open_source, discontinued, active_only, critical_only, owner, categories, platforms, signals, since_year, likes, comments, alternatives_count, workers, tenant_id, owner_id, limit, offset}; targets/urls/subjects/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, live legs only on scoped POST, verdict unknown below baseline, symlinked/damaged/emptied store refused/unavailable never emptied/seeded-over/quarantined)",
    "GET /v1/devon/polyglot": "Polyglot status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create/probe/build nothing, reply/items stripped on GET, counts only, provenance polyglot organ, no path/toolchain/content echoed)",
    "POST /v1/devon/polyglot": "Polyglot scan_text/scan_jsonl/benchmark/build/provision/run_tool/validate_request/validate_response/command + toolchains/toolchain/matrix/gaps/recommend/work_kinds/traits/contract/schema/helpers/cache/provision_plan/make_request/health/qa scoped reads (JSON {action, text, language, work_kind, status, system, tool, argv, payload, weights, deadline_ms, timeout_s, nbytes, repeats, prefer_native, execute, tenant_id, owner_id, limit, offset}; content/argv/payload/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, provision without executor named unavailable never fake-installed, python-fallback never dressed as native, symlinked/corrupt cache refused/named never emptied)",
    "GET /v1/devon/museum-failures": "Museum-failures status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance museum_failures organ, no path/site/message echoed)",
    "POST /v1/devon/museum-failures": "Museum-failures record/acknowledge/unacknowledge/prune/import/flush/restart_writer/proof/command + recent/query/groups/metrics/trend/alerts/site_report/fingerprint_report/retention_plan/acknowledged/export/format/learning/health/qa/writer/count scoped reads (JSON {action, text, site, site_prefix, exc_type, contains, fingerprint, message, detail, rows, dedup, keep_last, total_ever, threshold, buckets, burst, since, until, bucket_s, window_s, now, older_than, timeout_s, tenant_id, owner_id, limit, offset}; content/filters/fingerprints/rows/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, keep_last=0/threshold=0 honoured, ledger bound to one home cross-home refused, symlinked/corrupt store refused/unavailable never emptied/quarantined, acknowledgements in-memory+bundles labelled not persisted)",
    "GET /v1/devon/tier0-rollback": "Tier0-rollback status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance tier0_rollback organ, no path/promotion name echoed)",
    "POST /v1/devon/tier0-rollback": "Tier0-rollback rollback/rollback_many/rollback_all/retry/forget/prune/compact_journal/proof/command/record + list/promotion/history/recover/verify_journal/journal/plan/audit/graph/metrics/learning/health/qa/stuck/export/workers scoped reads (JSON {action, text, name, names, status, statuses, contains, description, metadata, depends_on, cascade, force, workers, timeout_s, attempts, backoff_s, max_backoff_s, keep_last, stuck_after_s, history_limit, jobs, sleep_s, tenant_id, owner_id, limit, offset}; promotion names/content/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0/attempts=0 unlimited and keep_last=0 honoured, registry bound to one home cross-home refused, symlinked/corrupt journal refused/unavailable never emptied/compacted-over, record named unavailable from JSON rollback fns are code never faked)",
    "GET /v1/devon/execbox": "Execbox status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance execbox organ, no code/path echoed)",
    "POST /v1/devon/execbox": "Execbox run/run_many/until_green/proof/command + languages/language/detect/version/metrics/learning/health/qa/workers/caps scoped reads (JSON {action, text, code, stdin, lang, filename, contains, status, expected, argv, jobs, refresh, available_only, timeout_s, max_rounds, workers, proof_jobs, sleep_s, tenant_id, owner_id, limit, offset}; code/stdin/argv/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, timeout_s=0 owner ceiling and workers=0 unlimited honoured, file/project/env/egress stay code-surface only, no code/path/binary/tenant echoed)",
    "GET /v1/devon/self-improvement": "Self-improvement status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance self_improvement organ, no path/detail echoed)",
    "POST /v1/devon/self-improvement": "Self-improvement proof/command/record/search_demo + pipeline/brief/targets/deep_eval/verification/experiments/store/metrics/learning/health/qa/workers scoped reads (JSON {action, text, contains, department, outcome_action, detail, success, gate_passed, promoted, forced, measurable, threshold, timeout_s, workers, full, tenant_id, owner_id, limit, offset}; filters/detail/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false types named, workers=0/timeout_s=0 unlimited honoured, deep-eval without responder honest UNVERIFIED, symlinked/corrupt metrics store refused/unavailable never emptied)",
    "GET /v1/devon/anticipation": "Anticipation status/home/actions/help/mechanisms/capabilities catalog reads paged (?action=mechanisms&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance anticipation organ, no path/text echoed)",
    "POST /v1/devon/anticipation": "Anticipation pre_mortem/deploy/learn/drill/drill_live/tick/proof/command + dimensions/counterfactuals/curriculum/held_out/claims/claim/store/health/idle/evaluate scoped reads (JSON {action, text, contains, mechanism, mechanisms, guards, components, detail, weight, budget, seed, profile, full, tenant_id, owner_id, limit, offset}; text/detail/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, budget=0 unlimited and weight=0 honoured, guard-claim status derived never stored-trusted, proven never minted without wiring+live, symlinked/corrupt proof store refused/unavailable never emptied)",
    "GET /v1/devon/tech-radar": "Tech-radar status/home/actions/help/departments/capabilities catalog reads paged (?action=departments&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance tech_radar organ, no path/text echoed)",
    "POST /v1/devon/tech-radar": "Tech-radar ingest/scan_local/register_assumption/retire_assumption/mission/proof/command + assumptions/audit/producers/watchlist/signals/events/store/health/idle/ladder scoped reads (JSON {action, text, name, kind, summary, department, departments, capabilities, maturity, trust, cost, breaking, budget, assumption_id, full, tenant_id, owner_id, limit, offset}; text/summary/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, budget=0 unlimited honoured, local scan is code-side no network, live fetch opt-in owner-enabled code-surface, symlinked/corrupt ledger refused/unavailable never emptied)",
    "GET /v1/devon/meta": "Meta status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance meta organ, no path/text echoed)",
    "POST /v1/devon/meta": "Meta scan/reconcile/snapshot/qa/proof/command/dispatch + entries/find/verify/status_counts/health/metrics/learning/store/diff scoped reads (JSON {action, text, contains, keyword, status, full, workers, scan_limit, tenant_id, owner_id, limit, offset}; keyword/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false types named, workers=0 unlimited and scan_limit=0 truncated honoured, full-tree scan expensive and bounded by scan_limit, symlinked/corrupt snapshot refused/unavailable never emptied or overwritten)",
    "GET /v1/devon/system-profile": "System-profile status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and trigger no detect/scan, reply/items stripped on GET, counts only, provenance system_profile organ, no path/text echoed)",
    "POST /v1/devon/system-profile": "System-profile refresh/invalidate/qa/proof/command/dispatch + show/line/gaps/cached/live/apps/pipeline/health/metrics/learning/targets/stats/audit/history/store scoped reads (JSON {action, text, contains, query, configured_kind, public_ip, full, workers, max_age_s, probe_timeout_s, tenant_id, owner_id, limit, offset}; filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 unlimited, max_age_s=0 always revalidate and probe_timeout_s=0 no budget honoured, offline unless public_ip true, hostname/IP/serial/path identity stripped, symlinked/corrupt ledger refused/unavailable never emptied or overwritten)",
    "GET /v1/devon/capability-ladder": "Capability-ladder status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and run no mission, reply/items stripped on GET, counts only, provenance capability_ladder organ, no path/text echoed)",
    "POST /v1/devon/capability-ladder": "Capability-ladder run/run_mission/record/daily_run/schedule_install/qa/proof/command/dispatch + missions/mission/gates/provider_gate/live_proof/claim_tiers/verdicts/velocity/history/store/schedule_spec/tech_radar/health/stats scoped reads (JSON {action, text, contains, name, missions, seed, hour, minute, window_days, stale_assumptions, adoption_lags_days, department_score, provider_probe, live_proof_records, record_history, full, apply, tenant_id, owner_id, limit, offset}; filters/probe records/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, seed/hour/minute/stale 0 honoured, local scores never minted as live capability without fresh live provider+deployment+surface proof, symlinked/corrupt ledger refused/unavailable never emptied or overwritten)",
    "GET /v1/devon/godtier": "Godtier status/home/actions/help/specialists/capabilities catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and scan no tree, reply/items stripped on GET, counts only, provenance godtier organ, no path/text echoed)",
    "POST /v1/devon/godtier": "Godtier qa/proof/clear_cache/command/dispatch + summary/weakest/strongest/packages/package/modules/module/classes/layers/grades/contract/departments/department/work_queue/json/health/metrics/learning/targets/stats/store/cache scoped reads (JSON {action, text, contains, name, grade, layer, workers, min_modules, min_score, max_score, proof_modules, full, refresh, include_trivial, learning_stats, tenant_id, owner_id, limit, offset}; filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, workers=0 every machine lane and min_modules/min_score 0 honoured, scores are static proxies never capability proof with unknown labelled unknown, symlinked/corrupt learning ledger refused/unavailable never emptied or overwritten)",
    "GET /v1/devon/autonomy": "Autonomy status/home/actions/help/specialists/capabilities/ladder catalog reads paged (?action=ladder&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance autonomy organ, no path/text echoed)",
    "POST /v1/devon/autonomy": "Autonomy why_record/preempt_log/usage_record/usage_used/usage_unused/command/dispatch + why_last/why/why_list/preemptions/usage/usage_rate/rhythm/should_fire/should_preempt/budget_check/interruption/power/department/health/metrics/learning/sizing/qa/store scoped reads (JSON {action, text, contains, firing_id, item_id, what_fired, evidence, victim, preempted_by, priority, current, incoming, title, organ, state, intensity, profile, force, busy, quiet_start, quiet_end, now, urgency, importance, ceiling_tokens, spent_tokens, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, ceiling 0 unlimited and now/urgency 0 honoured, unknown priorities named never laundered, symlinked/corrupt store refused/unavailable never emptied or overwritten)",
    "GET /v1/devon/cognition": "Cognition status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no database, reply/items stripped on GET, counts only, provenance cognition organ, no path/text echoed)",
    "POST /v1/devon/cognition": "Cognition trajectory_record/calibration_record/failure_note/proposal_approve/proof/command/dispatch + overview/failures/calibration/calibration_records/thresholds/trajectories/clusters/trend/rank/recommend/thinking/lessons/proposals/strategies/strategy/department/health/metrics/learning/qa/store/doctor scoped reads (JSON {action, text, contains, name, task_kind, capability, model, candidates, cluster_key, note, error, success, confidence, latency_s, cost, index, workers, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, confidence/latency/cost 0 honoured and workers 0 sized to the work, missing database reads empty labelled missing and reads create nothing, symlinked/corrupt database refused/unavailable never emptied or overwritten, proposal handoff unwired named never faked)",
    "GET /v1/devon/web": "Web status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no ledger, reply/items stripped on GET, counts only, provenance web organ, no path/text echoed; /v1/devon/web is the page-shell organ, not web browsing)",
    "POST /v1/devon/web": "Web outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/store/doctor/escape/render scoped reads (JSON {action, text, contains, title, heading, body, manage_line, name, detail, success, updated_at, latency_ms, workers, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, updated_at/latency_ms 0 honoured and workers 0 sized to the work, missing ledger reads empty labelled missing and reads create nothing, symlinked/corrupt ledger refused/unavailable never emptied or overwritten, render body already-escaped HTML by contract named body_trusted)",
    "GET /v1/devon/tui": "TUI status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no session, reply/items stripped on GET, counts only, provenance tui organ, no path/text echoed)",
    "POST /v1/devon/tui": "TUI session_save/theme_register/theme_unregister/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/store/doctor/themes/theme/keybindings/parse_key/fuzzy/width/wrap/session/transcript/search/commands scoped reads (JSON {action, text, contains, name, notation, buffer, history, lines, colors, success, latency_ms, width, height, workers, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 honoured and workers 0 sized to the work, missing session reads empty labelled missing and reads create nothing, symlinked/corrupt session refused/unavailable never emptied or overwritten, theme registry process-local named not persisted)",
    "GET /v1/devon/retrieval": "Retrieval status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no index, reply/items stripped on GET, counts only, provenance retrieval organ, no path/query/text echoed)",
    "POST /v1/devon/retrieval": "Retrieval upsert/upsert_many/remove/clear/import/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/store/doctor/backends/caps/documents/document/search/batch_search/tokenize/chunk/embed/fuse/rerank/evaluate/export scoped reads (JSON {action, text, contains, query, name, detail, doc_id, doc, docs, queries, texts, qrels, rankings, weights, items, payload, mode, success, diversify, replace, chunk, latency_ms, min_score, mmr_lambda, top, k, chunk_chars, chunk_overlap, workers, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, top/chunk_chars 0 unlimited and min_score/latency_ms 0 honoured and workers 0 sized to the work, missing index reads empty labelled missing and reads create nothing, symlinked/corrupt index refused/unavailable never emptied or overwritten, NM_RETRIEVAL_INDEX override not honoured on this surface)",
    "GET /v1/devon/files": "Files status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance files organ, no path/ref/text echoed; /v1/devon/files is the file-class organ, not /v1/devon/filesystem)",
    "POST /v1/devon/files": "Files shelve/unshelve/pack/unpack/send/ingest/index/dedupe/verify/kind_register/kind_unregister/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/store/doctor/kinds/shelves/list/downloads/info/packinfo/search/exhibit scoped reads (JSON {action, text, contains, query, name, detail, ref, refs, dest, shelf, title, container, platform, chat_id, caption, kind, extensions, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; refs/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt index refused/unavailable never emptied or overwritten, send needs a live tool caller refused in words, kind registry process-local named not persisted)",
    "GET /v1/devon/context": "Context status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance context organ, no path/content/record echoed)",
    "POST /v1/devon/context": "Context snapshot_save/snapshot_delete/snapshot_prune/build_many/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/store/doctor/sections/profiles/caps/sizing/snapshots/snapshot/snapshot_load/diff/budget/tokens/build/cache_plan/waste/compress/compact/scope_check scoped reads (JSON {action, text, contains, query, name, detail, other, profile, profile_kind, ordering, mode, chat_key, platform, kind, sender_id, focus, sections, records, history, rooms, keep, budget_tokens, max_tokens, keep_last_n, keep_n, breakpoints, workers, success, is_owner_chat, owner_override, latency_ms, tenant_id, owner_id, limit, offset}; content/records/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, own-room scope gate with cross-room snapshot restore refused, garbage/false/bare-string types named, budget_tokens 0 invariant and keep_last_n/keep_n/breakpoints/max_tokens/latency_ms 0 honoured as named and workers 0 sized to the work, missing snapshot store reads empty labelled missing and reads create nothing, symlinked/corrupt snapshot refused/unavailable never emptied or overwritten or pruned)",
    "GET /v1/devon/console": "Console status/home/actions/help/specialists/capabilities reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance console organ, no path/content/record echoed)",
    "POST /v1/devon/console": "Console run/theme_set/export/recording_save/failure_record/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/commands/search/themes/views/dashboard/banner/widgets/transcript/failures/debug/alerts/cost/recording_load scoped reads (JSON {action, text, args, contains, query, name, detail, mode, style, format, title, organ, severity, role, label, snapshot, state, events, entries, rows, values, commands, queries, prefixes, views, adapters, labels, headers, success, color, battery_low, owner, workers, width, seed, tokens, value, ngn, window_s, latency_ms, tenant_id, owner_id, limit, offset}; content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, width 0 unlimited transcript and seed/tokens/ngn/value/latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, terminal-only console/watch/clear/arbitrary-path export refused in words, theme_set process-local named not persisted, alert decision delivers nothing without a sender)",
    "GET /v1/devon/vision": "Vision status/home/actions/help/specialists/capabilities reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance vision organ, no path/content/record echoed)",
    "POST /v1/devon/vision": "Vision analyze/analyze_many/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/matrix/native/backends/failures/cache/synthetic/metadata/exif/colors/quality/hashes/compare/hash_distance/classify/grounded/fusion_prompt/ocr/qr/faces/layout/marks scoped reads (JSON {action, text, contains, query, name, detail, mode, profile_kind, backend, kind, language, image_b64, image2_b64, images_b64, backends, ocr_text, answer, report, success, owner, parallel, use_cache, synthetic, seed, width, height, workers, psm, latency_ms, timeout_s, tenant_id, owner_id, limit, offset}; image content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string/base64 types named, seed/psm/latency_ms 0 honoured and workers 0 sized to the work and width/height 0 named bad input, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, model describe/screen refused in words never faked, synthetic images labelled synthetic)",
    "GET /v1/devon/archives": "Archives status/home/actions/help/specialists/capabilities reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance archives organ, no path/content/record echoed)",
    "POST /v1/devon/archives": "Archives bundle_create/extract/index_refresh/index_prune/outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/formats/bundles/bundle_list/bundle_verify/bundle_read/index_search/duplicates/identify/digest/manifest_compare/audit scoped reads (JSON {action, text, contains, query, name, detail, mode, kind, container, format, member, data_b64, members, member_names, before, after, success, owner, workers, count, size_kib, latency_ms, tenant_id, owner_id, limit, offset}; bundle content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string/base64 types named, latency_ms/size_kib 0 honoured and workers 0 sized to the work and count 0 named bad input, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt index refused/unavailable never emptied or overwritten, hostile member names refuse the whole bundle, confined bundle names never a host path)",
    "GET /v1/devon/plugins": "Plugins status/home/actions/help/specialists/capabilities reads paged (?action=specialists&limit=2; catalog reads create nothing, open no store and load no plugin code, reply/items stripped on GET, counts only, provenance plugins organ, no path/content/record echoed)",
    "POST /v1/devon/plugins": "Plugins outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/posture/manifest_validate/version_check/dependency_order/render_card scoped reads (JSON {action, text, contains, query, name, detail, version, spec, manifest, manifests, theme, profile, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; manifest content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, garbage version named never padded to 0.0.0, latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt ledger refused/unavailable never emptied or overwritten, validates/renders/orders only - never installs, loads or executes plugin code)",
    "GET /v1/devon/legacy": "Legacy status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and read no will content, reply/items stripped on GET, counts only, provenance legacy organ, no path/content/record echoed)",
    "POST /v1/devon/legacy": "Legacy outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/will_summary/watch_status/will_validate/watch_check scoped reads (JSON {action, text, contains, query, name, detail, will, watch, days, today, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; will/watch content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, days 0 named never defaulted and latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt will file or ledger refused/unavailable never emptied or overwritten, counts and watch arithmetic only - never names, instructions, sealed blob/hash, seal or reveal)",
    "GET /v1/devon/builders-proxy": "Builders-proxy status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and launch/probe nothing, reply/items stripped on GET, counts only, provenance builders_proxy organ, no path/content/record echoed)",
    "POST /v1/devon/builders-proxy": "Builders-proxy outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/strategies/route_resolve/breaker_check/deployment_validate/deploy_preview scoped reads (JSON {action, text, contains, query, name, detail, path, prefix, domain, backend, listen, routes, deployment, failures, threshold, cooldown_s, tls, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; route/deployment content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, port 0 named never defaulted and retries/cooldown_s/threshold/latency_ms 0 honoured and workers 0 sized to the work, missing ledger reads empty labelled missing and reads create nothing, symlinked/corrupt ledger refused/unavailable never emptied or overwritten, validates/resolves/previews only - never launches, stops or probes a proxy)",
    "GET /v1/devon/native": "Native status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and build/probe no kernel, reply/items stripped on GET, counts only, provenance native organ, no path/content/record echoed)",
    "POST /v1/devon/native": "Native outcome_record/proof/verify/benchmark/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/kernels/dot/normalize/topk/bpe_encode/mem_extract scoped reads (JSON {action, text, contains, query, name, detail, slot, vector, vectors, matrix, queries, pairs, words, merges, texts, k, n, dim, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; vector/text content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, benchmark n/dim 0 named never defaulted and k/latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes/verifies only - never builds, provisions, quarantines or resets a kernel)",
    "GET /v1/devon/computer": "Computer status/home/actions/help/specialists/capabilities/catalog reads paged (?action=specialists&limit=2; catalog reads create nothing and probe/provision no desktop, reply/items stripped on GET, counts only, provenance computer organ, no path/session/content echoed)",
    "POST /v1/devon/computer": "Computer outcome_record/proof/speed_proof/open/close/act/run/takeover/handback/stop/resume/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/targets/pipeline/protocol/action_kinds/availability/sessions/journal/failures/perceive/windows scoped reads (JSON {action, text, contains, query, name, detail, session, kind, goal, mission, profile_kind, state, mode, event, site, args, success, latency_ms, workers, max_steps, items, tenant_id, owner_id, limit, offset}; session/goal/typed content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, x/y/latency_ms/max_steps 0 honoured and workers 0 sized to the work and speed items below 2 named, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt store refused/unavailable never emptied/overwritten/quarantined, acting/run/perceive delegate to the real service under the owner stop/takeover/degraded-brain gate - unavailable/refused named, never a faked desktop action, no session id/display/mission/window title/frame path/goal echoed)",
    "GET /v1/devon/codews": 'Codews status/home/actions/help/specialists/capabilities/catalog/formats/man_docs reads paged (?action=specialists&limit=2; catalog reads create nothing and open no repo/execute nothing, reply/items stripped on GET, counts only, provenance codews organ, no path/content/record echoed)',
    "POST /v1/devon/codews": 'Codews outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/compute/transform/detect/explain_parse/patch_review/patch_split scoped reads (JSON {action, text, contains, query, name, detail, operation, format_in, format_out, diff, command_text, profile_kind, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; compute/transform/command/diff content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, compute 0 and latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes/formats/parses/reviews only - never applies a patch, commits, runs tests/builds or executes a command)',
    "GET /v1/devon/health": 'Health status/home/actions/help/specialists/capabilities/catalog/event_types/muscle_groups reads paged (?action=specialists&limit=2; catalog reads create nothing and open no timeline, reply/items stripped on GET, counts only, provenance health organ, no path/content/record echoed)',
    "POST /v1/devon/health": 'Health outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/limits/sleep/readiness/measurement/parse_note/sparkline/joint_angle/plan/exercise_groups scoped reads (JSON {action, text, contains, query, name, detail, unit, level, goal, equipment, weeks, score, width, hours, need, recent_avg_hours, workouts_48h, debt_nights, sleep_hours, hrv_ratio, rhr_delta_bpm, hard_sessions_7d, values, points, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; health content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, sleep hours 0 scored and latency_ms 0 honoured and workers 0 sized to the work and weeks 0 named never defaulted, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, parses/computes/plans only - never logs an event, reads stored records or echoes note words/DB path)',
    "GET /v1/devon/builders": 'Builders status/home/actions/help/specialists/capabilities/catalog/modules/templates reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance builders organ, no path/content/record echoed)',
    "POST /v1/devon/builders": 'Builders outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/describe/banner/spinner scoped reads (JSON {action, text, args, contains, query, name, detail, kind, style, width, success, latency_ms, workers, home, tenant_id, owner_id, actor_id, limit, offset}; caller content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 and falsy-zero values honoured and workers 0 sized to the work, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes only over caller-supplied values - never stores caller content or echoes paths/ids)',
    "GET /v1/devon/agency": 'Agency status/home/actions/help/specialists/capabilities/catalog/modules/lead_states reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance agency organ, no path/content/record echoed)',
    "POST /v1/devon/agency": 'Agency outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/gig/deal/social scoped reads (JSON {action, text, args, contains, query, name, detail, unanswered, promised_replies, milestones, competing_commitments, advertised_payout, win_probability, costs, hours, discount_pct, price, landed_price, historical_low, needed, fresh, variant_matches, stop_signal, cadence_ok, success, latency_ms, workers, home, tenant_id, owner_id, actor_id, limit, offset}; caller content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 and falsy-zero values honoured and workers 0 sized to the work, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes only over caller-supplied values - never stores caller content or echoes paths/ids)',
    "GET /v1/devon/training": 'Training status/home/actions/help/specialists/capabilities/catalog/modules/golden reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance training organ, no path/content/record echoed)',
    "POST /v1/devon/training": 'Training outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/gate/wilson/caps scoped reads (JSON {action, text, args, contains, query, name, detail, backend, judge_total, passed, total, steps, train_loss, eval_loss, perplexity, judge_score, success, latency_ms, workers, home, tenant_id, owner_id, actor_id, limit, offset}; caller content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 and score/passed/total 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes only over caller-supplied values - never stores caller content or echoes paths/ids)',
    "GET /v1/devon/learn": 'Learn status/home/actions/help/specialists/capabilities/catalog/modules/bands/lessons reads paged (?action=specialists&limit=2; catalog reads create nothing, reply/items stripped on GET, counts only, provenance learn organ, no path/content/record echoed)',
    "POST /v1/devon/learn": 'Learn outcome_record/proof/command/dispatch + department/health/metrics/learning/qa/doctor/store/sizing/grade/diagnose/fsrs scoped reads (JSON {action, text, args, contains, query, name, detail, expected, rating, reps, score, stability, difficulty, success, latency_ms, workers, home, tenant_id, owner_id, actor_id, limit, offset}; caller content/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 and score/passed/total 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and catalog reads create nothing, symlinked/corrupt store refused/unavailable never emptied or overwritten, computes only over caller-supplied values - never stores caller content or echoes paths/ids)',
    "GET /v1/devon/craft": "Craft status/home/actions/help/specialists/capabilities reads paged (?action=specialists&limit=2; catalog reads create nothing and open no store, reply/items stripped on GET, counts only, provenance craft organ, no path/content/record echoed)",
    "POST /v1/devon/craft": "Craft outcome_record/proof/command/dispatch + department/health/backends/learning/qa/doctor/store/levels/level/derive/seed_domains/seed_domain/occupations/occupation/presets/preset/compose scoped reads (JSON {action, text, contains, query, name, detail, goal, preset, domain, occupation, level, writes, live_knowledge, draft_knowledge, produced, tool_executed, operated, success, latency_ms, workers, tenant_id, owner_id, limit, offset}; goal/filters/tenant POST-only never a query string, tenant+owner scoping fail-closed, garbage/false/bare-string types named, latency_ms 0 honoured and workers 0 sized to the work, missing store reads empty labelled missing and reads create nothing, symlinked/corrupt ledger refused/unavailable never emptied or overwritten, no records earn no level, compose is a preview that opens nothing)",
    "GET /v1/devon/paper-reader": "Paper-reader status/home/actions/styles/list/show/findings/questions/cite reads paged (?action=list&limit=2&offset=2 | ?action=findings&reading_id=<id> | ?action=cite&reading_id=<id>&style=bibtex; stored readings only, reads create nothing and check no scholarly source, every finding quoted verbatim from the paper, unknown reading 404, provenance named)",
    "POST /v1/devon/paper-reader": "Paper-reader read/explain/ask/paraphrase/explain_span + reads (JSON {action, query, reading_id, question, text, style, limit, offset}; content actions POST-only so pasted text, a question or a span never rides a query string, read/explain ingest from the open-access or arXiv PDF, the abstract, pasted text or a local file and store the reading, ask logs the question, style apa|mla|chicago|bibtex, no paper/reading/span 404, question the paper does not cover 403, unwritable store 503, dead paper source 502)",
    "GET /v1/devon/paper-record": "Paper-record status/home/actions/intents/list/show/influential/feeds reads paged (?action=list&limit=2&offset=2 | ?action=influential&record_id=<id> | ?action=intents; stored records and watched topics only, reads create nothing and check no scholarly source, TLDR is Semantic Scholar's own or generated locally and stored, unknown record 404, provenance named)",
    "POST /v1/devon/paper-record": "Paper-record record/search/watch/unwatch/check_feeds + reads (JSON {action, query, record_id, topic, limit, offset}; content actions POST-only so a title, DOI or topic never rides a query string, record fetches the full Semantic Scholar record, stores it and names the influential citations, search pages with a probe row, check_feeds reports only never-seen papers, no paper/record/feed 404, titleless stored row 403, unwritable store 503, dead paper source 502)",
    "GET /v1/devon/voicestudio": "VoiceStudio status/home/actions/formats/licenses/voices/recorded/dub_status reads paged (?action=voices&limit=2&offset=2 | ?action=recorded | ?action=dub_status&job_id=<id>; local backend health + profiles + recorded receipts, catalogue reads touch nothing, API key never echoed, provenance named)",
    "POST /v1/devon/voicestudio": "VoiceStudio speak/transcribe/clone/design/dub/narrate + reads (JSON {action, query, text, voice, model, response_format, audio, video, language, name, description, sample_text, out, job_id, timeout, limit, offset}; content actions POST-only so text, a description, a sample or a file path never rides a query string, base URL environment-only, missing file 404, auth/unexposed operation 403, down backend/unwritable store 503, backend failure 502)",
    "GET /v1/devon/consensus": "Consensus status/home/actions/stances/depths/list/latest/show/meter/verdicts/papers/dissent reads paged (?action=list&limit=2&offset=2 | ?action=verdicts&review_id=<id>&stance=no | ?action=stances; stored reviews only, reads create nothing and check no scholarly source, every verdict quotes its paper, unknown review 404, non-yes/no review meter 403, provenance named)",
    "POST /v1/devon/consensus": "Consensus ask + reads (JSON {action, query, question, review_id, depth, stance, limit, offset}; ask POST-only so a research question never rides a query string, ask retrieves from OpenAlex/Semantic Scholar/arXiv keyless, classifies and weighs each paper and stores the review, depth quick|deep, no papers/review 404, unwritable store 503, dead scholarly source 502)",
    "GET /v1/devon/video-brief": "Video-brief status/home/actions/sources/ref_kinds/list/latest/show/sections/key_points/limits reads paged (?action=list&limit=2&offset=2 | ?action=sections&brief_id=<id> | ?action=sources; stored briefs only, reads create nothing and fetch no transcript, every brief names its transcript source, unknown brief 404, stored non-brief 403, provenance named)",
    "POST /v1/devon/video-brief": "Video-brief parse/brief + reads (JSON {action, query, ref, brief_id, source, window_s, abstractive, limit, offset}; parse/brief POST-only so a YouTube link or local path never rides a query string, brief takes captions first with ASR fallback, sections aligned to transcript timestamps and stores the brief, source captions|asr, no file/brief/transcript 404, non-file path 403, unwritable store 503, dead acquisition rung 502)",
    "GET /v1/devon/shorts": "Shorts status/home/actions/niches/styles/footage/voices/platforms/jobs/latest/show/rungs reads paged (?action=jobs&limit=2&offset=2 | ?action=rungs&job_id=<id> | ?action=niches; stored jobs only, reads create nothing and render nothing, every rung named honestly, unknown job 404, job with no run yet 403, provenance named)",
    "POST /v1/devon/shorts": "Shorts plan/make/publish + reads (JSON {action, query, topic, niche, style, footage, voice, platform, job_id, job_status, path, limit, offset}; plan/make/publish POST-only so a topic or video path never rides a query string, make renders a narrated vertical short through the factory, publish posts through official APIs OAuth-configured only, no job/video 404, non-file path/job with no run 403, unwritable store/no publisher 503, render/publish failure 502)",
    "GET /v1/devon/scriptgen": "Scriptgen status/home/actions/kinds/fields/services/generated/latest/show/lines reads paged (?action=kinds&limit=2&offset=2 | ?action=fields&kind=backup | ?action=lines&name=nightly.sh&limit=5; generated scripts only, reads create nothing and render nothing, previews/lines scrubbed so webhook tokens are never echoed, unknown script 404, symlink/directory/non-text script 403, provenance named)",
    "POST /v1/devon/scriptgen": "Scriptgen validate/generate + reads (JSON {action, query, kind, name, config, ext, limit, offset}; validate/generate POST-only so a config that may carry a webhook token never rides a query string, every render validated with bash -n or compile before it lands in workspace/generated, unknown kind/config field 400, no script 404, symlink/directory script 403, unwritable folder/no bash validator 503, organ failure 502)",
    "GET /v1/devon/soundscape": "Soundscape status/home/actions/generators/presets/sliders/bands/mixes/mix/hearing/latest reads paged (?action=generators&limit=2&offset=2 | ?action=sliders&generator=rain | ?action=mix&name=<mix>; catalogue reads touch nothing, store reads create nothing and render nothing, damaged saved mix 403, no mix/latest 404, corrupt store 503, provenance synthesised named)",
    "POST /v1/devon/soundscape": "Soundscape parse/render/save/tune/calibrate/tone/delete + reads (JSON {action, query, name, generator, band, sliders, duration_s, timer_min, animate, db, freq, limit, offset}; parse/render/save/tune/calibrate/tone/delete POST-only so natural words and slider maps never ride a query string, render synthesises a stereo WAV and stores the receipt, unknown name/mix 404, damaged mix/symlinked store or output/duration cap 403, corrupt/unwritable store 503, organ failure 502)",
    "GET /v1/devon/photo-editor": "Photo editor status/home/actions/ops/documents/document/layers/info/history/latest reads paged (?action=documents&limit=2&offset=2 | ?action=layers&doc_id=<id> | ?action=ops; store reads create nothing and render nothing, damaged documents named in the listing, no photo/latest/layer 404, ambiguous prefix 400, corrupt store 503, provenance the owner's own PSD files)",
    "POST /v1/devon/photo-editor": "Photo editor open/edit/layer/undo/redo/save/render/page/delete + reads (JSON {action, query, doc_id, path, op, params, out, layer, visible, opacity, title, limit, offset}; open/edit/layer/undo/redo/save/render/page/delete POST-only so PSD paths and edit params never ride a query string, edits checkpoint so undo/redo survive reload, no photo/PSD/layer 404, damaged PSD/symlinked store or folder 403, corrupt/unwritable store 503, organ failure 502)",
    "GET /v1/devon/optimize": "Optimize status/home/actions/targets/target/codecs/codec/rungs/outputs/latest reads paged (?action=targets&limit=2&offset=2 | ?action=target&target=whatsapp | ?action=codec&codec=webp; catalogue reads touch nothing, output reads create nothing, symlinked outputs named damaged, no optimised photo/latest 404, provenance the owner's own photos and the codec ladder's measured trials)",
    "POST /v1/devon/optimize": "Optimize measure/optimize + reads (JSON {action, query, target, codec, path, out, max_bytes, codecs, psnr_floor_db, limit, offset}; measure/optimize POST-only so photo paths never ride a query string, max_bytes omitted = target budget and 0 = no cap, optimised file plus Studio document written under generations, no photo 404, damaged photo/no trial fits/symlinked or source-overwriting output 403, unwritable output/no encoder 503, organ failure 502)",
    "GET /v1/devon/facemesh": "Facemesh status/home/actions/model/blendshapes/takes/take/frames/latest reads paged (?action=takes&limit=2&offset=2 | ?action=frames&name=<take> | ?action=blendshapes; registry/catalogue reads create and install nothing, damaged takes named in the listing, no take/latest 404, provenance the owner's own recordings and the 52-shape mapping)",
    "POST /v1/devon/facemesh": "Facemesh capture/landmarks/camera/drop + reads (JSON {action, query, name, path, max_frames, device, width, height, limit, offset}; capture/landmarks/camera/drop POST-only so a recording path never rides a query string, capture registers the take for facemcap, device 0 is the first camera, no recording/take 404, no face/damaged recording 403, mediapipe/model/camera unavailable 503, organ failure 502)",
    "GET /v1/devon/vtuber": "VTuber status/home/actions/characters/acts/beats/shows/shots reads paged (?action=characters&limit=2&offset=2 | ?action=beats&name=<act> | ?action=status&name=<show>; registry/catalogue reads create no show and attach nothing, no act/show 404, provenance the owner's own character/act files and the shared process registries)",
    "POST /v1/devon/vtuber": "VTuber load_character/load_act/perform/cue/live/live_detach/tick/stop/drop/drop_character/drop_act + reads (JSON {action, query, name, path, act, character, kind, value, duration_s, receiver, detach, limit, offset}; loads/perform/cue/live/tick/stop/drop POST-only so a character/act path and a cue line never ride a query string, perform validates act+character before creating a show, duration_s 0 refused and detach must be a real boolean, no file/act/character/show/receiver 404, damaged character/act or state conflict 403, no rig 503, organ failure 502)",
    "GET /v1/devon/camwall": "Camwall status/home/actions/walls/cameras/served reads paged (?action=walls&limit=2&offset=2 | ?action=cameras&name=<wall> | ?action=status&name=<wall>; registry reads create no wall and fetch no frame, camera URLs shown with credentials stripped, no wall 404, provenance the owner's own cameras config and the shared process registries)",
    "POST /v1/devon/camwall": "Camwall load/start/stop/drop/tick/pause/resume/focus/wall/server/rows/add/snapshot/export/serve/unserve + reads (JSON {action, query, name, camera, path, output, config, camera_entry, rows, server, host, port, title, overwrite, wait, limit, offset}; writes POST-only so a cameras config with camera passwords, a config/output path and a camera entry never ride a query string, rows 0 refused and port 0 picks a free port, wait/overwrite must be real booleans, a damaged config leaves the old wall running, no config/wall/camera/frame/export 404, damaged config/symlinked output or non-empty export 403, unwritable snapshot 503, camera fetch failure 502)",
    "GET /v1/devon/mocap": "Mocap status/home/actions/channels/engines/categories/subscribers/route/read/snapshot/rig_list/rig_status/ingest_status/mvn_status/mvn_names/kinect_status reads paged (?action=channels&limit=2&offset=2 | ?action=read&name=<channel> | ?action=route&value=<category>; registry reads create no channel, engine or session and materialise no rig default, no channel/engine/category/session 404, provenance the owner's own takes, recordings and captures and the shared process store/registries)",
    "POST /v1/devon/mocap": "Mocap register/publish/claim/release/subscribe/poll/unsubscribe/bvh_write/bvh_read/kinect_fixture/kinect_record/kinect_playback/save/load/rig_load/rig_pose/rig_render/rig_drive/rig_export/ingest_start/ingest_stop/ingest_tick/ingest_publish/mvn_listen/mvn_send/mvn_replay/mvn_stop/mvn_decode + reads (JSON {action, query, name, value, path, output, params, limit, offset}; writes POST-only so a publish/subscriber payload, a rig frame/face/text, a path/output and recording tags never ride a query string, falsy payloads 0/false/empty are real and fps/width/port 0 refused while count/pace/avatar 0 honoured, booleans must be real booleans, a damaged store load leaves the live store running and load restores into the same shared store, duplicate ingest/MVN starts open no device and bind no socket, no channel/engine/session/file/take/device 404, ownership/duplicate/damaged-store/symlinked-output 403, missing Pillow/pyzmq/SDK or unwritable output 503, organ failure 502)",
    "GET /v1/devon/cloudcam": "Cloudcam status/home/actions/sources/sessions/session/points/bounds/latest reads paged (?action=sessions&limit=2&offset=2 | ?action=points&name=<session> | ?action=status&name=<session>; registry reads create no session and materialise no default, dropped frames counted, no session/latest 404, provenance the owner's own stream and the shared process registry)",
    "POST /v1/devon/cloudcam": "Cloudcam start/stop/tick/stage/export/render/drop + reads (JSON {action, query, name, source, endpoint, path, output, view, width, height, capacity, limit, offset}; writes POST-only so a frames-file path, a ZeroMQ endpoint and an output path never ride a query string, width/height/capacity 0 refused and never widened, a failed load leaves the old stream running and export/render write atomically, no session/file 404, no frame/damaged file/symlinked input or output 403, missing pyzmq/Pillow or unwritable output 503, organ failure 502)",
    "GET /v1/devon/facemcap": "Facemcap status/home/actions/takes/take/frames/frame/morphs/unmapped/latest reads paged (?action=takes&limit=2&offset=2 | ?action=frames&name=<take> | ?action=status&name=<take>; registry reads create no take and materialise no default, unmapped morphs named, no take/frame/latest 404, provenance the owner's own recording and the shared process registry)",
    "POST /v1/devon/facemcap": "Facemcap load/drive/export/render/attach/drop + reads (JSON {action, query, name, path, mapping, root, fps, rig, render_dir, export, output, show, index, limit, offset}; writes POST-only so a recording/mapping/output path never rides a query string, fps 0 refused and never widened while frame index 0 is the first frame, mapping/root/fps belong to a .csv load only, a damaged replacement leaves the old take loaded and export/render write atomically, no take/rig/show/file/frame 404, damaged recording/mapping or symlinked input or output 403, missing Pillow or unwritable output 503, organ failure 502)",
    "GET /v1/devon/kinect": "Kinect status/home/actions/info/devices/device/enums/enum/config/libraries/parity/attribution reads paged (?action=enums&limit=2&offset=2 | ?action=enum&name=depth_mode | ?action=device&index=0; reads create nothing and never start the cameras, a missing SDK/device is a report with sdk_present/device_count, device index 0 is the first device, no device 404, no SDK for a device read 503, provenance the owner's own sensor and SDK)",
    "POST /v1/devon/kinect": "Kinect probe + reads (JSON {action, query, name, index, frames, timeout_ms, limit, offset}; probe POST-only so a frame count and capture timeout never ride a query string and cameras never start from a GET, frames 0 is enumeration-only while timeout_ms 0 is refused and never widened, frames/timeout_ms belong to probe only, no device 404, no SDK for a device read 503, organ failure 502)",
    "GET /v1/devon/robot": "Robot status/home/actions/list/served/map/errors reads paged (?action=list&limit=2&offset=2 | ?action=status&name=<robot> | ?action=map&name=<robot>&width=40; reads create nothing and a missing robot is 404, never a materialised default, simulated drives labelled simulated, provenance the owner's own robot daemons)",
    "POST /v1/devon/robot": "Robot create/drive/stop/start/tick/scan/localize/plan/serve/unserve/blink/battery/attach/detach/drop/export + reads (JSON {action, query, name, m1, m2, seconds, dt, source, session, ranges, depths, fov, max_range, beams, steps, host, port, l1, l2, kind, device, baud, output, width, limit, offset}; writes POST-only so scan ranges, plan steps, a serial device path and an export directory never ride a query string and motors never move from a GET, seconds/max_range/fov/baud 0 refused and never widened while dt 0 and serve port 0 are real, loopback-only control serve, export atomic and symlink-refused with no path echoed, no robot/scan/depth 404, refused plan/serve/symlink 403, no serial hardware 503, organ failure 502)",
    "GET /v1/devon/mesh": "Mesh status/home/actions/errors/nodes/all_nodes/suspect/node/select/pending/live/dead/orphans/progress/result/stats/ping/peers/shard_status/department reads paged (?action=nodes&limit=2&offset=2 | ?action=node&node=<id> | ?action=result&job_id=<id>; reads create nothing — a missing database is an empty mesh and a missing node/task is 404, presence ready/suspect/gone labelled, provenance the owner's own devices and tasks)",
    "POST /v1/devon/mesh": "Mesh register/heartbeat/deregister/labels/dispatch/dispatch_many/poll/task_heartbeat/complete/fail/cancel/wait/retry_dead/prune/retarget/reclaim/reap/peer_add/peer_remove/shard_attach/shard_submit/shard_get/shard_ownership/shard_membership/shard_rebalance/shard_retry_outbox + reads (JSON {action, query, node, name, platform, capabilities, labels, info, task_type, payload, payloads, origin_node, target_node, priority, delay, max_attempts, dedupe_key, expire_after, target_capabilities, target_labels, retry_policy, max_depth, batch, wait, lease_seconds, job_id, result, error, retry, lease_token, detail, extend_seconds, stale_after, prune_after, retarget, to_node, hub_url, token, timeout, peers, peer_node, peer_url, probe, key, owner, force_owner, force, limit, offset}; writes POST-only so payloads, results, labels and hub credentials never ride a query string and tasks are never claimed from a GET, priority/delay/wait/timeout 0 are real while batch/max_attempts/expire_after/stale_after 0 are refused and never widened, a bare-string capabilities never char-splits and \"false\" is not a boolean, hub-unsupported actions answer 503 instead of silently dropping labels/dedupe, no node/task 404, auth/stale-lease/terminal 403, hub unreachable/corrupt store 503, organ failure 502)",
    "GET /v1/devon/show": "Live show status/home/actions/states/phases/shows/show/events/demos/latest reads paged (?action=shows&limit=2&offset=2 | ?action=events&name=<show> | ?action=status&name=<show>; registry reads create no show, rig or cloudcam, journal drops counted, no show/latest 404, provenance the owner's own takes, rig and stream; /v1/devon/shows is the podcast organ, a different department)",
    "POST /v1/devon/show": "Live show create/start/pause/resume/stop/tick/run/export/web/serve/unserve/attach_rig/attach_cloudcam/load_take/drop + reads (JSON {action, query, name, rig, cloudcam, cloudcam_source, endpoint, path, take, fps, render_dir, export_path, output, title, host, port, ticks, interval_s, max_frames, width, height, overwrite, limit, offset}; writes POST-only so a take path, frames-file path, endpoint and output path never ride a query string, fps/ticks/max_frames/width/height 0 refused and never widened while port/interval_s 0 are real, \"false\" is not a boolean, a bad take or unknown rig/cloudcam never replaces a live show and web export writes atomically, no show/session/take 404, bad transition/no rig/no poses/symlinked take or output 403, missing Pillow or unwritable/bind-failed output 503, organ failure 502)",
    "GET /v1/devon/requirements": "Requirements status/home/actions/kinds/flags/link_kinds/analyses/analysis/requirements/requirement/graph/clusters/orphans/contradictions/flagged reads paged (?action=analyses&limit=2&offset=2 | ?action=requirements&analysis_id=<id>&kind=functional | ?action=graph&analysis_id=<id>; reads create nothing, no analysis/requirement 404, corrupt stored analysis 403, provenance the owner's own specification with verbatim spans, contradictions are labelled brain judgments)",
    "POST /v1/devon/requirements": "Requirements analyze/corpus/report + reads (JSON {action, query, analysis_id, requirement_id, kind, flag, text, path, paths, doc_ref, use_lsa, min_score, limit, offset}; writes POST-only so spec text and file paths never ride a query string, paths is a list and never char-split, \"false\" is not a boolean, min_score 0 is real, a corpus validates every file before parsing any so a partial corpus stores nothing, corrupt store bytes quarantined by name on save, no file/analysis 404, symlinked spec/corpus/report or corrupt row 403, unwritable report 503, organ failure 502)",
    "GET /v1/devon/scene-project": "Scene project status/home/actions/kinds/asset_kinds/modules/plugins/projects/project/entries/entry/validate/config/open_scene reads paged (?action=projects&limit=2&offset=2 | ?action=entries&name=<project>&kind=scenes | ?action=validate&name=<project>; reads create and load nothing, no project/entry 404, ambiguous entry 400, provenance the owner's own project directory with a sealed manifest, no filesystem path echoed)",
    "POST /v1/devon/scene-project": "Scene project create/open/import_uproject/add_scene/add_take/add_rig/add_asset/remove/set_default/export/bind_show/drop/save + reads (JSON {action, query, name, kind, entry, scene, take, show, description, category, root, path, output, copy, delete_file, asset_kind, limit, offset}; writes POST-only so file paths never ride a query string, create/import default under NM_HOME/projects never the cwd, \"false\"/0 is not a boolean and copy=false is a real link, corrupt/unsealed manifest or config and symlinked source/project/export 403, no project/entry/file 404, already-exists/duplicate 403, unwritable 503, organ failure 502)",
    "GET /v1/devon/publicface": "Publicface status/home/actions/packs/pages/page/public reads paged (?action=pages&limit=2&offset=2 | ?action=page&target=<id> | ?action=public&pack=jamb-tutor; reads create nothing, no page 404, ambiguous id prefix 400, damaged store named and a page in damaged rows 403, provenance the owner's own pages, no filesystem path or server endpoint echoed)",
    "POST /v1/devon/publicface": "Publicface draft/approve/publish/unpublish/remove/scan + reads (JSON {action, query, target, pack, title, text, slug, page_status, approve, limit, offset}; writes POST-only so page content never rides a query string, limit 0 refused and never widened, \"false\"/0/1 is not the owner's approval and approve without approve=true is 403, private-data markers or a slug already public 403, corrupt store bytes quarantined by name on save and a symlinked store 403, no page 404, unwritable store 503, organ failure 502)",
    "GET /v1/devon/webgame": "Webgame status/home/actions/counters/target/amount/slots/maxslots/cap reads paged (?action=actions&limit=2&offset=2 | ?action=counters | ?action=target; a setter with no value reads, reads create nothing, damaged state named in status, provenance the owner's own runner config/counters, minted accounts never listed, no filesystem path echoed outside home)",
    "POST /v1/devon/webgame": "Webgame target/amount/slots/maxslots/cap/start/stop/provision + reads (JSON {action, query, value, limit, offset}; writes POST-only so a target handle or a start never rides a query string, value is one handle or whole number and never char-split, amount/slots 0 and negative cap/maxslots refused and never laundered to 1/unlimited, maxslots/cap 0 is real unlimited, corrupt state bytes quarantined by name on save and a symlinked state path 403, unwritable state/browser provision 503, organ failure 502)",
    "GET /v1/devon/focus": "Focus status/home/actions/sessions/session/today/week/month reads paged (?action=sessions&limit=2&offset=2 | ?action=session&session_id=<id-or-unique-prefix> | ?action=today; reads create nothing, damaged store and dropped rows named in status, no such session 404, ambiguous prefix 403, provenance the owner's own session ledger, no filesystem path echoed outside home)",
    "POST /v1/devon/focus": "Focus start/pause/resume/stop/interrupt/attach + reads (JSON {action, query, label, note, mix_id, mix_title, session_id, limit, offset}; writes POST-only so a session label or note never rides a query string, limit 0 refused and never widened, garbage types and fields that do not belong to the action named, already/nothing running or a symlinked store 403, corrupt store bytes quarantined by name on save, unwritable store 503, organ failure 502)",
    "GET /v1/devon/life": "Life status/home/actions/list/show/search/kinds/sources reads paged (?action=list&limit=2&offset=2 | ?action=show&event_id=<id-or-unique-prefix> | ?action=search&query=<text>; reads create nothing, damaged store and dropped rows named in status, search %/_ literal never wildcards, no such event 404, ambiguous prefix 403, provenance the owner's own recorded events, owner-only append-only with no delete, no filesystem path echoed outside home)",
    "POST /v1/devon/life": "Life add + reads (JSON {action, query, kind, source, text, provenance, event_id, date, ts, private, limit, offset}; add POST-only so event text and provenance never ride a query string, limit 0 refused and never widened while ts/date 0 is a real instant, \"false\"/0/1 is not a boolean, garbage types and fields that do not belong to the action named, symlinked store 403, corrupt store bytes quarantined by name on add, unwritable store 503, organ failure 502)",
    "GET /v1/devon/decisions": "Decisions status/home/actions/list/search/show/tags/review/calibration/whatif reads paged (?action=list&limit=2&offset=2 | ?action=show&decision_id=<id-or-unique-prefix> | ?action=search&query=<text>; reads create nothing, damaged journal/RFC stores and dropped rows named in status, no such decision 404, ambiguous prefix 403, provenance the owner's own recorded decisions, calibration descriptive never moral, no filesystem path echoed outside home)",
    "POST /v1/devon/decisions": "Decisions add/resolve/rfc + reads (JSON {action, query, tag, state, decision_id, decision, chosen, prediction, predicted_outcome, context, stakes, options, tags, confidence, outcome, success, note, period, text, limit, offset}; writes POST-only so decision text, outcomes and RFC tails never ride a query string, options/tags are lists and never char-split, limit 0 refused and never widened while confidence 0 is real, \"false\"/0/1 is not a boolean, garbage types and fields that do not belong to the action named, symlinked store 403, corrupt store bytes quarantined by name on write, unwritable store 503, organ failure 502)",
    "GET /v1/devon/commitments": "Commitments status/home/actions/list/search/show/overdue/due/remind/reliability/verify/household/audit reads paged (?action=list&limit=2&offset=2 | ?action=show&commitment_id=<id-or-unique-prefix> | ?action=search&query=<text>; reads create nothing and log no nag, damaged ledger and dropped rows named in status, no such commitment 404, ambiguous prefix 403, provenance the owner's own recorded promises, reliability descriptive never moral, no filesystem path echoed outside home)",
    "POST /v1/devon/commitments": "Commitments add/kept/broken/cancel/extract/supersede/correct/note + reads (JSON {action, query, promisee, state, commitment_id, what, deadline, evidence, text, sender, hours, limit, offset}; writes POST-only so promise text, evidence and extracted messages never ride a query string, limit 0 refused and never widened while deadline 0 is a real instant and hours 0 means every open item, garbage types and fields that do not belong to the action named, unparseable deadline refused never silently dropped, symlinked store 403, corrupt store bytes quarantined by name on write, unwritable store 503, organ failure 502)",
    "POST /v1/devon/cadcraft": "Cadcraft create/add/move/rotate/scale/constrain/solve/dimension/draft/render/import/export + reads (JSON {action, source, output, kind, x, y, width, height, radius, text, node, nodes, dx, dy, angle, factor, value, command, params, title, render_width, render_height, limit, offset}; writes POST-only, paths confined to the workspace)",
}


def _search_everything_http_audience(token: str,
                                     authorization: str) -> str:
    """Private federated sources over HTTP only for the bearer
    token holder. Loopback callers bypass the token gate (the box
    is the trust boundary for routing), but loopback alone is not
    a MEM_READ principal: no token presented = restricted,
    public sources only, private named audience_restricted."""
    if token and authorization == f"Bearer {token}":
        return "private"
    return "restricted"


class Request:
    """One parsed HTTP request."""

    def __init__(self, handler: BaseHTTPRequestHandler) -> None:
        self.handler = handler
        parsed = urllib.parse.urlparse(handler.path)
        self.path = parsed.path.rstrip("/") or "/"
        self.query = dict(urllib.parse.parse_qsl(parsed.query))
        self.headers = handler.headers
        self._raw: bytes | None = None
        self._json: Any = ...

    @property
    def raw(self) -> bytes:
        if self._raw is None:
            length = int(self.headers.get("Content-Length") or 0)
            self._raw = self.handler.rfile.read(length) if length else b""
        return self._raw

    def json(self) -> dict[str, Any]:
        if self._json is ...:
            if not self.raw:
                self._json = {}
            else:
                try:
                    self._json = json.loads(self.raw.decode("utf-8"))
                except Exception as exc:
                    raise HttpError(400, "bad_json",
                                    f"request body is not valid JSON: {exc}") from None
            if not isinstance(self._json, dict):
                raise HttpError(400, "bad_json",
                                "request body must be a JSON object")
        return self._json

    def form(self) -> cgi.FieldStorage:
        """Multipart / urlencoded form fields (OpenAI-style uploads)."""
        return cgi.FieldStorage(
            fp=self.handler.rfile, headers=self.headers,
            environ={"REQUEST_METHOD": self.handler.command,
                     "CONTENT_TYPE": self.headers.get("Content-Type", "")})

    def upload_bytes(self, *field_names: str) -> tuple[bytes, str]:
        """First uploaded file found under ``field_names`` (or a raw body).

        Accepts multipart ``image``/``file``/``audio`` fields, a JSON
        ``image_b64``/``file_b64``/``audio_b64`` field, or a raw image
        body. Returns ``(bytes, filename-hint)``.
        """
        ctype = (self.headers.get("Content-Type") or "")
        if ctype.startswith("multipart/") or ctype.startswith(
                "application/x-www-form-urlencoded"):
            form = self.form()
            for name in field_names:
                if name in form:
                    item = form[name]
                    if getattr(item, "file", None) is not None:
                        return item.file.read(), item.filename or name
                    value = item.value
                    if isinstance(value, str) and value:
                        return value.encode("utf-8"), name
            raise HttpError(400, "missing_file",
                            f"upload a file as multipart field "
                            f"{'/'.join(field_names)}")
        body = self.json() if self.raw[:1] in (b"{", b"[") else {}
        for key in ("image_b64", "file_b64", "audio_b64", "data_b64"):
            if isinstance(body, dict) and body.get(key):
                try:
                    return base64.b64decode(str(body[key])), body.get(
                        "filename", "upload")
                except Exception as exc:
                    raise HttpError(400, "bad_base64",
                                    f"{key} is not valid base64: {exc}") from None
        if self.raw:
            return self.raw, "upload"
        raise HttpError(400, "missing_file",
                        "send the file as multipart, JSON base64, or a raw body")


class DevonEndpoints:
    """The service: routing, auth, handlers, job workers."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config.from_env()
        self.config.check_bind()
        self.jobs = JobStore(self.config.home)
        self.recovered_jobs = self.jobs.recover_orphans()
        self._router: Any = None
        self._router_error: str = ""
        # Priority lanes: long video renders must not starve image /
        # download jobs behind one FIFO pool; per-kind FIFO, aging,
        # reserved interactive lane, profile-aware width (explicit
        # DEVON_ENDPOINTS_WORKERS pins it, owner override).
        from ..core.lanes import PriorityLaneExecutor

        self._executor = PriorityLaneExecutor(
            workers=self.config.workers or None,
            thread_name_prefix="devon-endpoints-job", work_kind="unknown")
        self._started = time.monotonic()

    # -- plumbing ------------------------------------------------------

    def _submit_job(self, kind: str, fn: Any, job_id: str) -> Any:
        from ..core.lanes import STANDARD

        return self._executor.submit(
            fn, job_id, priority=STANDARD, key=f"devon-job:{kind}")

    def dispatch(self, method: str, request: Request) -> tuple[int, str, bytes]:
        started = time.monotonic()
        try:
            status, ctype, body = self._dispatch_inner(method, request)
        except HttpError as exc:
            self._learn(method, request.path, exc.status, started)
            raise
        except Exception:
            self._learn(method, request.path, 500, started)
            raise
        self._learn(method, request.path, status, started)
        return status, ctype, body

    @staticmethod
    def _learn(method: str, path: str, status: int,
               started: float) -> None:
        """Every Devon-endpoint outcome teaches the api department,
        true labels (401 denied=access, 5xx errored, 4xx failure).
        /health probes do no work and are not recorded."""
        if path in ("/health", "/ready"):
            return
        try:
            from .department import note_dispatch

            # Collapse id segments so job ids cannot explode the
            # learning ledger's action cardinality.
            route = re.sub(r"/(image|video|download)_[0-9a-f]+",
                           r"/{job_id}", path)
            note_dispatch(method, route, status,
                          latency_ms=(time.monotonic() - started) * 1000)
        except Exception:  # noqa: BLE001 - learning never breaks serving
            pass

    def _dispatch_inner(self, method: str, request: Request) -> tuple[int, str, bytes]:
        """Route one request. Returns ``(status, content_type, body)``."""
        if not self._authorized(request):
            raise HttpError(401, "unauthorized",
                            "this endpoint needs a bearer token "
                            "(DEVON_ENDPOINTS_TOKEN)")
        for m, template, name in ROUTES:
            if m != method:
                continue
            params = self._match(template, request.path)
            if params is None:
                continue
            handler = getattr(self, "h_" + name)
            return handler(request, **params)
        allowed = sorted({m for (m, t, _n) in ROUTES
                          if self._match(t, request.path) is not None})
        if allowed:
            raise HttpError(405, "method_not_allowed",
                            f"{method} not allowed here; use "
                            f"{'/'.join(allowed)}")
        raise HttpError(404, "not_found", f"no route {method} {request.path}")

    @staticmethod
    def _match(template: str, path: str) -> dict[str, str] | None:
        t_parts = [p for p in template.split("/") if p]
        p_parts = [p for p in path.split("/") if p]
        if len(t_parts) != len(p_parts):
            return None
        params: dict[str, str] = {}
        for t, p in zip(t_parts, p_parts, strict=True):
            if t.startswith("{") and t.endswith("}"):
                params[t[1:-1]] = urllib.parse.unquote(p)
            elif t != p:
                return None
        return params

    def _authorized(self, request: Request) -> bool:
        if not self.config.token:
            return True  # loopback-only binding (enforced at bind time)
        auth = request.headers.get("Authorization") or ""
        if auth == f"Bearer {self.config.token}":
            return True
        # Loopback callers never need the token on a token-protected box
        # either — the box itself is the trust boundary.
        host = (request.handler.client_address or [""])[0]
        return host in ("127.0.0.1", "::1")

    # -- generic -------------------------------------------------------

    def h_index(self, request: Request) -> tuple[int, str, bytes]:
        routes = [{"method": m, "path": t,
                   "description": ROUTE_DOCS.get(f"{m} {t}", "")}
                  for (m, t, _n) in ROUTES]
        return 200, "application/json", _json_bytes({
            "service": "devon-endpoints", "version": VERSION,
            "description": "Devon's own standalone endpoints — chat, video, "
                           "image generation/editing, and the bot utilities — "
                           "for systems that cannot run the full Devon body.",
            "docs": "docs/DEVON_ENDPOINTS.md in Oluwacutyp/nomorals-2.0",
            "routes": routes})

    def h_health(self, request: Request) -> tuple[int, str, bytes]:
        return 200, "application/json", _json_bytes({
            "ok": True, "service": "devon-endpoints", "version": VERSION,
            "uptime_s": round(time.monotonic() - self._started, 1),
            "jobs_dir": str(self.jobs.jobs_dir),
            "chat": self._chat_status()})

    def _chat_status(self) -> dict[str, Any]:
        try:
            from nomorals.llm.defaults import specs_from_env
            specs = specs_from_env()
            names = [s.name for s in specs]
        except Exception:
            names = []
        return {"providers_configured": names,
                "mock_allowed": self.config.allow_mock,
                "ready": bool(names) or self.config.allow_mock}

    def h_models(self, request: Request) -> tuple[int, str, bytes]:
        data: list[dict[str, Any]] = []
        try:
            from nomorals.llm.defaults import specs_from_env
            for spec in specs_from_env():
                model = (spec.kwargs or {}).get("model", "") or spec.name
                data.append({"id": str(model), "object": "model",
                             "owned_by": spec.name, "provider": spec.name})
        except Exception:
            pass
        if self.config.allow_mock:
            data.append({"id": "devon-mock-7b", "object": "model",
                         "owned_by": "devon", "provider": "mock"})
        data.append({"id": "devon", "object": "model",
                     "owned_by": "devon",
                     "provider": "router",
                     "description": "alias: Devon's router picks the "
                                    "configured provider"})
        return 200, "application/json", _json_bytes({
            "object": "list", "data": data})

    # -- chat ----------------------------------------------------------

    def _chat_router(self) -> Any:
        if self._router is not None:
            return self._router
        try:
            from nomorals.llm.defaults import build_chain, specs_from_env
            from nomorals.llm.providers.mock import MockProvider
            specs = specs_from_env()
            if not specs and not self.config.allow_mock:
                raise Unavailable(
                    "no_chat_provider",
                    "no chat provider is configured on this box",
                    "set one of GROQ_API_KEY, OPENAI_API_KEY, "
                    "DEEPSEEK_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY, "
                    "VENICE_API_KEY (or NM_* variants), point an Ollama / "
                    "llama.cpp server at it, or start with "
                    "DEVON_ENDPOINTS_ALLOW_MOCK=1 for the offline mock")
            router = build_chain(specs if specs else None)
            if self.config.allow_mock:
                # Mock is the fallback of last resort, not the primary:
                # real providers are tried first, and only when every
                # configured provider fails does the deterministic offline
                # mock answer (its replies are scripted — the response
                # names provider "mock", so no caller mistakes it for a
                # real model). Without any keyed provider at all, the
                # local specs above are unreachable servers, so the mock
                # is what actually answers.
                router.add(MockProvider())
            self._router = router
            return router
        except Unavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - router build must not 500 opaquely
            self._router_error = str(exc)
            raise Unavailable("chat_router_failed",
                              f"could not build the chat router: {exc}") from None

    def h_chat_completions(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.llm.base import Message, SamplingParams
        body = request.json()
        raw = body.get("messages") or []
        if not isinstance(raw, list) or not raw:
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                raise HttpError(400, "bad_messages",
                                "send messages: [{role, content}] (or a "
                                "plain prompt)")
            raw = [{"role": "user", "content": prompt}]
        messages = []
        for m in raw:
            if not isinstance(m, dict) or not str(m.get("content") or ""):
                continue
            messages.append(Message(
                role=str(m.get("role") or "user"),
                content=str(m.get("content") or "")))
        if not messages:
            raise HttpError(400, "bad_messages",
                            "messages must carry at least one non-empty turn")
        params = SamplingParams(
            temperature=float(body.get("temperature", 0.7)),
            max_tokens=int(body.get("max_tokens", 1024) or 1024),
        )
        router = self._chat_router()
        model = str(body.get("model") or "devon")
        if body.get("stream"):
            return self._chat_stream(router, messages, params, model)
        response = router.chat(messages, params, task_kind="chat")
        if getattr(response, "error", ""):
            raise HttpError(502, "provider_error",
                            f"chat provider failed: {response.error}")
        usage = response.usage.as_dict if hasattr(
            response.usage, "as_dict") else {}
        payload: dict[str, Any] = {
            "id": f"chatcmpl-{secrets.token_hex(12)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": response.model or model,
            "choices": [{"index": 0,
                         "message": {"role": "assistant",
                                     "content": response.text},
                         "finish_reason": response.finish_reason or "stop"}],
            "usage": {"prompt_tokens": usage.get("prompt_tokens", 0),
                      "completion_tokens": usage.get("completion_tokens", 0),
                      "total_tokens": usage.get("total_tokens", 0)},
            "devon": {"provider": response.provider,
                      "degraded": response.degraded,
                      "fallback_note": response.fallback_note,
                      "route_trace": response.route_trace,
                      "cost_usd": response.cost_usd},
        }
        return 200, "application/json", _json_bytes(payload)

    def _chat_stream(self, router: Any, messages: list,
                     params: Any, model: str) -> tuple[int, str, bytes]:
        chunks: list[bytes] = []
        created = int(time.time())
        cid = f"chatcmpl-{secrets.token_hex(12)}"
        try:
            stream = router.chat_stream(messages, params, task_kind="chat")
            for chunk in stream:
                text = getattr(chunk, "text", "") or ""
                if not text:
                    continue
                data = {"id": cid, "object": "chat.completion.chunk",
                        "created": created, "model": model,
                        "choices": [{"index": 0,
                                     "delta": {"content": text},
                                     "finish_reason": None}]}
                chunks.append(f"data: {json.dumps(data)}\n\n".encode())
        except Exception as exc:  # noqa: BLE001 - stream must end, not hang
            data = {"id": cid, "object": "chat.completion.chunk",
                    "created": created, "model": model,
                    "choices": [{"index": 0, "delta": {},
                                 "finish_reason": "error"}],
                    "error": str(exc)}
            chunks.append(f"data: {json.dumps(data)}\n\n".encode())
        chunks.append(b"data: [DONE]\n\n")
        return 200, "text/event-stream", b"".join(chunks)

    def h_embeddings(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        texts = body.get("input")
        if isinstance(texts, str):
            texts = [texts]
        if not isinstance(texts, list) or not texts:
            raise HttpError(400, "bad_input",
                            "send input: a string or a list of strings")
        router = self._chat_router()
        try:
            vectors = router.embed([str(t) for t in texts])
        except Exception as exc:  # noqa: BLE001 - embed support varies by provider
            raise Unavailable("embeddings_unavailable",
                              f"no configured provider offers embeddings: {exc}",
                              "the offline mock (DEVON_ENDPOINTS_ALLOW_MOCK=1) "
                              "does offer hashing embeddings") from None
        return 200, "application/json", _json_bytes({
            "object": "list",
            "data": [{"object": "embedding", "index": i,
                      "embedding": list(map(float, vec))}
                     for i, vec in enumerate(vectors)],
            "model": str(body.get("model") or "devon"),
            "usage": {"prompt_tokens": sum(len(t) // 4 for t in texts),
                      "total_tokens": sum(len(t) // 4 for t in texts)}})

    # -- audio ---------------------------------------------------------
    # TTS / STT / removebg route through nomorals.core.endpoint_backends
    # (native first, keyed external fallback, receipt on every call) —
    # the same routing the rest of Devon uses.  The service used to
    # hand-roll each path (edge-tts inline, faster-whisper inline plus
    # a hand-built OpenAI multipart for STT, rembg inline): native-only,
    # so a box without the binary 503'd even when a usable key existed.
    # Chat, image-gen and image-edit deliberately do NOT route through
    # it: the service's chat router (multi-provider, streaming) and its
    # /imgedit op chain are richer than the backends module's
    # single-path natives; re-routing them would be a downgrade.

    def _backend_call(self, capability: str, *args: Any,
                      unavailable_code: str, **kwargs: Any) -> Any:
        """One capability via ``endpoint_backends.call``.

        Returns ``(result, receipt)``.  Backend errors become the
        service's own error shape with the same ``*_unavailable`` code
        the handlers used to raise, plus the receipt line as the hint —
        so a caller sees which path was tried and why it could not run.
        """
        from nomorals.core import endpoint_backends as _eb

        try:
            return _eb.call(capability, *args, **kwargs)
        except _eb.BackendUnavailable as exc:
            receipt = getattr(exc, "receipt", None)
            raise Unavailable(
                unavailable_code, str(exc)[:400],
                receipt.line() if receipt is not None else "") from None
        except (_eb.NativeUnavailable, _eb.ExternalUnavailable) as exc:
            raise Unavailable(
                unavailable_code, str(exc)[:400],
                "no path could run this capability on this box") from None
        except _eb.BackendCallError as exc:
            receipt = getattr(exc, "receipt", None)
            raise HttpError(
                502, f"{capability}_failed",
                (receipt.line() if receipt is not None else str(exc))[:500]
            ) from None

    def h_audio_speech(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        text = str(body.get("input") or body.get("text") or "").strip()
        if not text:
            raise HttpError(400, "bad_input", "send input: the text to speak")
        voice = str(body.get("voice") or "en-US-AriaNeural")
        audio, _receipt = self._backend_call(
            "tts", text, unavailable_code="tts_unavailable", voice=voice)
        return 200, "audio/mpeg", bytes(audio)

    def h_audio_transcriptions(self, request: Request) -> tuple[int, str, bytes]:
        data, _name = request.upload_bytes("file", "audio")
        if not data:
            raise HttpError(400, "bad_input", "send file: the audio to transcribe")
        text, _receipt = self._backend_call(
            "stt", data, unavailable_code="transcription_unavailable",
            filename="audio.wav")
        return 200, "application/json", _json_bytes({"text": text})


    # -- images --------------------------------------------------------

    def h_images_generations(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise HttpError(400, "bad_prompt", "send prompt: what to draw")
        size = str(body.get("size") or "1024x1024")
        width, height = self._parse_size(size)
        params = {"prompt": prompt, "model": str(body.get("model") or "devon"),
                  "n": int(body.get("n", 1) or 1), "size": size,
                  "width": width, "height": height,
                  "seed": body.get("seed")}
        job = self.jobs.new("image", params)
        self._submit_job("image", self._run_image_job, job["id"])
        return 202, "application/json", _json_bytes({
            "id": job["id"], "object": "image.job", "status": "queued",
            "poll": f"/v1/jobs/{job['id']}",
            "note": "image generation is async: poll the job, then fetch "
                    "files at /v1/devon/media/{file}"})

    @staticmethod
    def _parse_size(size: str) -> tuple[int, int]:
        m = re.fullmatch(r"(\d+)x(\d+)", (size or "").strip())
        if m:
            return int(m.group(1)), int(m.group(2))
        named = {"256x256": (256, 256), "512x512": (512, 512),
                 "1024x1024": (1024, 1024), "1792x1024": (1792, 1024),
                 "1024x1792": (1024, 1792)}
        return named.get((size or "").strip(), (1024, 1024))

    def _run_image_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job is None or job.get("status") == "cancelled":
            return
        self.jobs.update(job_id, status="running")
        params = job["params"]
        try:
            from nomorals.media_edit.generate import generate_image
            kwargs: dict[str, Any] = {"width": params["width"],
                                      "height": params["height"],
                                      "n": max(1, int(params.get("n", 1)))}
            if params.get("seed") is not None:
                kwargs["seed"] = int(params["seed"])
            images, rung, notes = generate_image(params["prompt"], **kwargs)
            files = []
            for i, img in enumerate(images):
                name = f"{job_id}_{i}.png"
                dest = self.jobs.media_dir / name
                if hasattr(img, "save"):
                    img.save(dest)
                else:
                    dest.write_bytes(bytes(img))
                files.append({"file": name, "url": f"/v1/devon/media/{name}",
                              "bytes": dest.stat().st_size})
            self.jobs.update(job_id, status="completed", result={
                "created": int(time.time()), "data": files,
                "backend": rung, "notes": notes})
        except Exception as exc:  # noqa: BLE001 - rung failures are the result
            self.jobs.update(job_id, status="failed", error={
                "code": "generation_failed", "message": str(exc)[:800],
                "hint": "the message names every rung tried and what each "
                        "needs (torch/diffusers, huggingface_hub + "
                        "HF_TOKEN, a ComfyUI server, or a paid backend key)"})

    def h_images_edits(self, request: Request) -> tuple[int, str, bytes]:
        """Multipart ``image`` + ``prompt``/``instruction``, or JSON base64.

        ``prompt`` is the /imgedit tail: ``filter vintage``, ``crop
        square``, ``meme top | bottom``, or free text (``make it black
        and white and crop square``). ``ops`` (a JSON op chain) is
        accepted instead of a prompt for programmatic callers.
        """
        ctype = (request.headers.get("Content-Type") or "")
        if ctype.startswith("multipart/"):
            form = request.form()
            if "image" not in form:
                raise HttpError(400, "missing_file",
                                "multipart field 'image' is required")
            image_field = form["image"]
            if getattr(image_field, "file", None) is None:
                raise HttpError(400, "missing_file",
                                "multipart field 'image' is required")
            data = image_field.file.read()
            prompt = str(form.getvalue("prompt", "") or "")
            if not prompt:
                prompt = str(form.getvalue("instruction", "") or "")
            ops = None
            if "ops" in form:
                try:
                    ops = json.loads(str(form.getvalue("ops") or ""))
                except Exception as exc:
                    raise HttpError(400, "bad_ops", f"ops is not JSON: {exc}") from None
        else:
            body = request.json()
            data, _name = request.upload_bytes("image")
            prompt = str(body.get("prompt") or body.get("instruction") or "")
            ops = body.get("ops")
        if not data:
            raise HttpError(400, "missing_file", "no image bytes received")
        src = self.jobs.uploads_dir / f"edit_in_{secrets.token_hex(8)}.png"
        src.write_bytes(data)
        try:
            if ops is not None:
                if not isinstance(ops, list) or not ops:
                    raise HttpError(400, "bad_ops",
                                    "ops must be a non-empty list of op dicts")
                from nomorals.media_edit.images import edit_image
                result = edit_image(src, ops, out_dir=self.jobs.media_dir,
                                    suffix="edit")
                summary = f"{len(ops)} op(s): " + ", ".join(
                    str(o.get("op")) for o in ops)
            else:
                if not prompt.strip():
                    raise HttpError(400, "bad_prompt",
                                    "send prompt (an /imgedit tail) or ops")
                from nomorals.media_edit.chat import run_imgedit
                result = run_imgedit(src, prompt, out_dir=self.jobs.media_dir)
                summary = result.get("summary", "")
        except HttpError:
            raise
        except Exception as exc:  # noqa: BLE001 - op errors are the answer
            raise HttpError(400, "edit_failed", str(exc)[:500]) from None
        out_path = Path(result["output"])
        out_bytes = out_path.read_bytes()
        return 200, "application/json", _json_bytes({
            "created": int(time.time()),
            "data": [{"b64_json": _b64_json(out_bytes),
                      "file": out_path.name,
                      "url": f"/v1/devon/media/{out_path.name}",
                      "bytes": len(out_bytes)}],
            "summary": summary,
            "ops": result.get("ops", [])})

    # -- videos (Sora shape) -------------------------------------------

    def h_videos_create(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise HttpError(400, "bad_prompt", "send prompt: what to film")
        model = str(body.get("model") or "devon-motion")
        seconds = int(body.get("seconds", 4) or 4)
        size = str(body.get("size") or "1280x720")
        input_reference = None
        if body.get("input_reference"):
            ref_b64 = str(body["input_reference"])
            ref_bytes = base64.b64decode(ref_b64) \
                if len(ref_b64) > 100 else b""
            if ref_bytes:
                ref_path = self.jobs.uploads_dir / \
                    f"vid_ref_{secrets.token_hex(8)}.png"
                ref_path.write_bytes(ref_bytes)
                input_reference = str(ref_path)
        params = {"prompt": prompt, "model": model, "seconds": seconds,
                  "size": size, "input_reference": input_reference}
        job = self.jobs.new("video", params)
        self._submit_job("video", self._run_video_job, job["id"])
        return 202, "application/json", _json_bytes(
            self._video_object(job))

    def _video_object(self, job: dict[str, Any]) -> dict[str, Any]:
        status_map = {"queued": "queued", "running": "in_progress",
                      "completed": "completed", "failed": "failed",
                      "cancelled": "failed"}
        obj: dict[str, Any] = {
            "id": job["id"], "object": "video",
            "model": job["params"].get("model", "devon-motion"),
            "status": status_map.get(job.get("status", ""), "queued"),
            "created_at": int(job.get("created_at", time.time())),
            "prompt": job["params"].get("prompt", ""),
            "seconds": job["params"].get("seconds", 4),
            "size": job["params"].get("size", "1280x720"),
            "poll": f"/v1/videos/{job['id']}",
        }
        result = job.get("result") or {}
        if result.get("file"):
            obj["content_url"] = f"/v1/videos/{job['id']}/content"
            obj["file"] = result["file"]
        if result.get("note"):
            obj["note"] = result["note"]
        if job.get("error"):
            obj["error"] = job["error"]
        return obj

    def _run_video_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job is None or job.get("status") == "cancelled":
            return
        self.jobs.update(job_id, status="running")
        params = job["params"]
        model = str(params.get("model", ""))
        try:
            out = self._local_video_job(params, job_id)
            if model.startswith("sora"):
                # Sora is retired: OpenAI shut the Videos API down on
                # 2026-09-24 (calls return 410 Gone).  The old code
                # still forwarded sora-model requests to it; the local
                # motion-studio job renders instead, and says so.
                out = dict(out)
                out["note"] = ("Sora is retired (OpenAI Videos API shut "
                               "down 2026-09-24); rendered locally by the "
                               "motion studio instead. " +
                               str(out.get("note") or ""))
            self.jobs.update(job_id, status="completed", result=out)
        except Exception as exc:  # noqa: BLE001 - backend failures are the result
            self.jobs.update(job_id, status="failed", error={
                "code": "video_failed", "message": str(exc)[:500]})

    def _local_video_job(self, params: dict[str, Any],
                         job_id: str) -> dict[str, Any]:
        from nomorals.media.videogen import pipeline as videogen
        backend = {"devon-motion": "motion", "devon-code": "code",
                   "devon": "auto"}.get(str(params.get("model", "")),
                                        "auto")
        out_path = self.jobs.media_dir / f"{job_id}.mp4"
        result = videogen.generate(
            params["prompt"], backend=backend,
            duration_s=float(params.get("seconds", 4) or 4),
            image=params.get("input_reference"),
            out=out_path)
        src = Path(result.path)
        if src.resolve() != out_path.resolve():
            out_path.write_bytes(src.read_bytes())
        return {"file": out_path.name,
                "url": f"/v1/videos/{job_id}/content",
                "engine": result.engine, "routed": result.routed,
                "note": result.note}

    def h_videos_get(self, request: Request,
                     video_id: str) -> tuple[int, str, bytes]:
        job = self.jobs.get(video_id)
        if job is None or job.get("kind") != "video":
            raise HttpError(404, "not_found", f"no video job {video_id}")
        return 200, "application/json", _json_bytes(self._video_object(job))

    def h_videos_content(self, request: Request,
                         video_id: str) -> tuple[int, str, bytes]:
        job = self.jobs.get(video_id)
        if job is None or job.get("kind") != "video":
            raise HttpError(404, "not_found", f"no video job {video_id}")
        result = job.get("result") or {}
        if job.get("status") != "completed" or not result.get("file"):
            raise HttpError(409, "not_ready",
                            f"video {video_id} is {job.get('status')} — "
                            f"poll GET /v1/videos/{video_id} until completed")
        path = self.jobs.media_dir / _safe_media_name(result["file"])
        if not path.exists():
            raise HttpError(404, "not_found", "video file is gone")
        return 200, "video/mp4", path.read_bytes()

    def h_videos_delete(self, request: Request,
                        video_id: str) -> tuple[int, str, bytes]:
        job = self.jobs.get(video_id)
        if job is None or job.get("kind") != "video":
            raise HttpError(404, "not_found", f"no video job {video_id}")
        self.jobs.update(video_id, status="cancelled")
        result = job.get("result") or {}
        if result.get("file"):
            with contextlib.suppress(Exception):
                (self.jobs.media_dir / result["file"]).unlink(missing_ok=True)
        return 200, "application/json", _json_bytes(
            {"id": video_id, "object": "video", "deleted": True})

    # -- jobs + media ----------------------------------------------------

    def h_jobs_list(self, request: Request) -> tuple[int, str, bytes]:
        kind = request.query.get("kind", "")
        raw_limit = request.query.get("limit", "50") or "50"
        try:
            limit = int(raw_limit)
        except ValueError:
            raise HttpError(400, "bad_input",
                            f"limit must be an integer, got {raw_limit!r}") from None
        if not 1 <= limit <= 500:
            raise HttpError(400, "bad_input",
                            f"limit must be between 1 and 500, got {limit}")
        return 200, "application/json", _json_bytes({
            "object": "list",
            "data": self.jobs.list(kind=kind, limit=limit)})

    def h_jobs_get(self, request: Request,
                   job_id: str) -> tuple[int, str, bytes]:
        job = self.jobs.get(job_id)
        if job is None:
            raise HttpError(404, "not_found", f"no job {job_id}")
        if job.get("kind") == "video":
            return 200, "application/json", _json_bytes(
                self._video_object(job))
        return 200, "application/json", _json_bytes(job)

    def h_jobs_delete(self, request: Request,
                      job_id: str) -> tuple[int, str, bytes]:
        job = self.jobs.get(job_id)
        if job is None:
            raise HttpError(404, "not_found", f"no job {job_id}")
        self.jobs.update(job_id, status="cancelled")
        return 200, "application/json", _json_bytes(
            {"id": job_id, "deleted": True})

    def h_media_get(self, request: Request,
                    name: str) -> tuple[int, str, bytes]:
        path = self.jobs.media_dir / _safe_media_name(name)
        if not path.exists():
            raise HttpError(404, "not_found", f"no media file {name}")
        ctype, _enc = mimetypes.guess_type(str(path))
        return 200, ctype or "application/octet-stream", path.read_bytes()


    # -- devon utilities ---------------------------------------------------

    def _input_image(self, request: Request) -> tuple[bytes, Path]:
        data, _name = request.upload_bytes("image", "file")
        if not data:
            raise HttpError(400, "missing_file", "no image bytes received")
        src = self.jobs.uploads_dir / f"in_{secrets.token_hex(8)}.png"
        src.write_bytes(data)
        return data, src

    @staticmethod
    def _media_response(path: Path) -> tuple[int, str, bytes]:
        ctype, _enc = mimetypes.guess_type(str(path))
        return 200, ctype or "application/octet-stream", path.read_bytes()

    def h_devon_ocr(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json() if request.raw[:1] in (b"{",) else {}
        language = str(body.get("language") or body.get("lang") or "eng")
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-101 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            # status/languages need no image upload.
            from nomorals.tools.ocr import ocr_query

            image = None
            if action.lower() in ("read", "lines", "words"):
                image, _src = self._input_image(request)
            out = ocr_query(
                action, image=image, language=language,
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                if out.get("error_kind") == "unavailable":
                    raise Unavailable(
                        "ocr_unavailable",
                        str(out.get("error") or "")[:400],
                        "install the tesseract binary "
                        "(apt install tesseract-ocr) — OCR is "
                        "local, no key, no network") from None
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad ocr query")[:400])
            return 200, "application/json", _json_bytes(out)
        data, _src = self._input_image(request)
        try:
            from nomorals.social.chat.makers import ocr_image
            result = ocr_image(data, language=language)
        except Exception as exc:  # noqa: BLE001 - tesseract absence is the answer
            raise Unavailable("ocr_unavailable", str(exc)[:400],
                              "install the tesseract binary "
                              "(apt install tesseract-ocr) — OCR is local, "
                              "no key, no network") from None
        return 200, "application/json", _json_bytes(result)

    def h_devon_qr_make(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-98 query composition on the existing route
            # (zero census); no action keeps the legacy PNG.
            from nomorals.tools.qr import qr_query

            out = qr_query(
                action,
                text=str(body.get("text") or body.get("data") or ""),
                kind=str(body.get("kind") or "text"),
                fields=body.get("fields") or body,
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                if out.get("error_kind") == "unavailable":
                    raise Unavailable(
                        "qr_unavailable",
                        str(out.get("error") or "")[:400],
                        "pip install 'qrcode[pil]'") from None
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad qr query")[:400])
            if out.get("png") is not None:
                return 200, "image/png", out["png"]
            return 200, "application/json", _json_bytes(out)
        text = str(body.get("text") or body.get("data") or "").strip()
        if not text:
            raise HttpError(400, "bad_input", "send text: what the QR should say")
        try:
            from nomorals.social.chat.makers import make_qr_png
            png = make_qr_png(text)
        except Exception as exc:  # noqa: BLE001 - missing qrcode lib is the answer
            raise Unavailable("qr_unavailable", str(exc)[:400],
                              "pip install 'qrcode[pil]'") from None
        return 200, "image/png", png

    def h_devon_qr_decode(self, request: Request) -> tuple[int, str, bytes]:
        data, _src = self._input_image(request)
        from nomorals.tools.qr import qr_query

        out = qr_query("decode", image=data)
        if not out.get("ok"):
            raise Unavailable("qr_decode_unavailable",
                              str(out.get("error") or "")[:400],
                              "decoding needs pyzbar/zbar on this box") from None
        return 200, "application/json", _json_bytes(
            {"codes": out["codes"], "count": out["count"],
             "total": out["total"], "has_more": out["has_more"]})

    def h_devon_removebg(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json() if request.raw[:1] in (b"{",) else {}
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-104 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            # tiers/status need no image upload.
            from nomorals.tools.removebg import removebg_query

            image = None
            if action.lower() == "remove":
                image, _src = self._input_image(request)
            out = removebg_query(
                action, image=image,
                tier=str(body.get("tier") or "auto"),
                margin=body.get("margin", 0.06),
                feather=body.get("feather", 2),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                if out.get("error_kind") == "unavailable":
                    raise Unavailable(
                        "removebg_unavailable",
                        str(out.get("error") or "")[:400],
                        "install Pillow (pip install Pillow) — "
                        "background removal is local, no key, "
                        "no network") from None
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad removebg query")[:400])
            if action.lower() == "remove":
                dest = self.jobs.media_dir / \
                    f"removebg_{secrets.token_hex(8)}.png"
                dest.write_bytes(bytes(out.pop("png")))
                return self._media_response(dest)
            return 200, "application/json", _json_bytes(out)
        data, _src = self._input_image(request)
        out_bytes, _receipt = self._backend_call(
            "removebg", data, unavailable_code="removebg_unavailable")
        dest = self.jobs.media_dir / \
            f"removebg_{secrets.token_hex(8)}.png"
        dest.write_bytes(bytes(out_bytes))
        return self._media_response(dest)

    def h_devon_sticker(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json() if request.raw[:1] in (b"{",) else {}
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-103 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            # text/palettes/status need no image upload.
            from nomorals.tools.sticker import sticker_query

            image = None
            if action.lower() == "make":
                image, _src = self._input_image(request)
            out = sticker_query(
                action, image=image,
                text=str(body.get("text") or ""),
                emoji=str(body.get("emoji") or ""),
                bg=str(body.get("bg") or ""),
                fg=str(body.get("fg") or ""),
                fit=str(body.get("fit") or "contain"),
                size=body.get("size", 512),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                if out.get("error_kind") == "unavailable":
                    raise Unavailable(
                        "sticker_unavailable",
                        str(out.get("error") or "")[:400],
                        "install Pillow (pip install Pillow) — "
                        "sticker making is local, no key, "
                        "no network") from None
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad sticker query")[:400])
            if action.lower() == "make":
                dest = self.jobs.media_dir / \
                    f"sticker_{secrets.token_hex(8)}.webp"
                dest.write_bytes(bytes(out.pop("webp")))
                return self._media_response(dest)
            return 200, "application/json", _json_bytes(out)
        _data, src = self._input_image(request)
        try:
            from nomorals.social.chat.media_convert import image_to_sticker
            out = image_to_sticker(src, out_dir=self.jobs.media_dir)
            dest = Path(str(out))
        except Exception as exc:  # noqa: BLE001 - Pillow/ffmpeg absence
            raise HttpError(400, "sticker_failed", str(exc)[:400]) from None
        return self._media_response(dest)

    def h_devon_meme(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json() if request.raw[:1] in (b"{",) else {}
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-102 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            # caption/styles/status need no image upload.
            from nomorals.tools.meme import meme_query

            image = None
            if action.lower() == "make":
                image, _src = self._input_image(request)
            out = meme_query(
                action, image=image,
                top=str(body.get("top") or ""),
                bottom=str(body.get("bottom") or ""),
                caption=str(body.get("caption") or ""),
                style=str(body.get("style") or "classic"),
                color=str(body.get("color") or ""),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                if out.get("error_kind") == "unavailable":
                    raise Unavailable(
                        "meme_unavailable",
                        str(out.get("error") or "")[:400],
                        "install Pillow (pip install Pillow) — "
                        "meme rendering is local, no key, "
                        "no network") from None
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad meme query")[:400])
            if action.lower() == "make":
                dest = self.jobs.media_dir / \
                    f"meme_{secrets.token_hex(8)}.png"
                dest.write_bytes(bytes(out.pop("png")))
                return self._media_response(dest)
            return 200, "application/json", _json_bytes(out)
        _data, src = self._input_image(request)
        top = str(body.get("top") or "")
        bottom = str(body.get("bottom") or "")
        tail = f"meme {top} | {bottom}".strip()
        try:
            from nomorals.media_edit.chat import run_imgedit
            result = run_imgedit(src, tail, out_dir=self.jobs.media_dir)
        except Exception as exc:  # noqa: BLE001 - op errors are the answer
            raise HttpError(400, "meme_failed", str(exc)[:400]) from None
        return self._media_response(Path(result["output"]))

    def h_devon_currency(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-96 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            from nomorals.tools.currency import currency_query

            out = currency_query(
                action, amount=body.get("amount", 1),
                from_code=str(body.get("from")
                              or body.get("base") or "USD"),
                to_code=str(body.get("to")
                            or body.get("quote") or "NGN"),
                base=str(body.get("base") or ""),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                kind = out.get("error_kind")
                status = (400 if kind == "bad_input"
                          else 404 if kind == "not_found" else 502)
                code = ("bad_input" if status == 400
                        else "not_found" if status == 404
                        else "fx_failed")
                raise HttpError(
                    status, code,
                    str(out.get("error") or "fx failed")[:400])
            return 200, "application/json", _json_bytes(out)
        raw_amount = body.get("amount", 1)
        if isinstance(raw_amount, bool):
            raise HttpError(400, "bad_amount", "amount must be a number")
        try:
            amount = float(raw_amount)
        except (TypeError, ValueError):
            raise HttpError(400, "bad_amount", "amount must be a number") from None
        if amount != amount or amount in (float("inf"), float("-inf")) or amount < 0:
            raise HttpError(400, "bad_amount",
                            "amount must be a finite, non-negative number")
        base = str(body.get("from") or body.get("base") or "USD").strip().upper()
        quote = str(body.get("to") or body.get("quote") or "NGN").strip().upper()
        for code in (base, quote):
            if not re.fullmatch(r"[A-Z]{3}", code):
                raise HttpError(400, "bad_input",
                                f"currency code must be 3 letters, got {code!r}")
        try:
            from nomorals.integrations.naija_shopping import get_fx_rate_info
            info = get_fx_rate_info(base, quote)
        except Exception as exc:  # noqa: BLE001 - no rate is the answer
            raise HttpError(502, "fx_failed",
                            f"no rate for {base}/{quote} right now: "
                            f"{str(exc)[:200]}") from None
        if not isinstance(info, dict):
            raise HttpError(502, "fx_failed",
                            f"no rate for {base}/{quote} right now")
        raw_rate = info.get("rate")
        if isinstance(raw_rate, bool):
            raise HttpError(502, "fx_failed",
                            f"no rate for {base}/{quote} right now")
        try:
            rate = float(raw_rate)
        except (TypeError, ValueError):
            raise HttpError(502, "fx_failed",
                            f"no rate for {base}/{quote} right now") from None
        if rate != rate or rate in (float("inf"), float("-inf")) or rate <= 0:
            raise HttpError(502, "fx_failed",
                            f"no sane rate for {base}/{quote} right now")
        # The organ's provenance vocabulary is live/fallback/identity
        # plus rate_date; name the actual provider for a live rate and
        # never dress the stale fallback up as live data. An unknown
        # kind is refused, not passed through as a source name.
        kind = str(info.get("source") or "")
        source = {"live": "open.er-api",
                  "fallback": "built-in fallback table (approximate)",
                  "identity": "identity"}.get(kind)
        if source is None:
            raise HttpError(502, "fx_failed",
                            f"rate for {base}/{quote} arrived without "
                            f"known provenance ({kind!r})")
        return 200, "application/json", _json_bytes({
            "amount": amount, "from": base, "to": quote, "rate": rate,
            "converted": amount * rate, "source": source,
            "asof": str(info.get("rate_date") or info.get("date") or ""),
            "approximate": info.get("approximate") is True
            or kind == "fallback",
            "note": "free daily reference data — show the source and date, "
                    "not a live-market claim"})

    def h_devon_weather(self, request: Request) -> tuple[int, str, bytes]:
        action = (request.query.get("action") or "").strip()
        if action:
            # Wave-85 query composition on the existing route (zero
            # census); no action keeps the legacy shape below.
            from nomorals.agents.weather import weather_query

            numbers: dict[str, float | None] = {}
            for name, default in (("days", 3.0), ("hours", 24.0),
                                  ("lat", None), ("lon", None)):
                raw = request.query.get(name)
                try:
                    numbers[name] = float(raw) if raw else default
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        f"{name} must be a number, got {raw!r}") from None
            places_raw = request.query.get("places") or ""
            out = weather_query(
                action,
                place=(request.query.get("place")
                       or request.query.get("q") or "").strip(),
                places=[p.strip() for p in places_raw.split(",")
                        if p.strip()] or None,
                lat=numbers["lat"], lon=numbers["lon"],
                days=int(numbers["days"] or 3),
                hours=int(numbers["hours"] or 24),
                units=(request.query.get("units")
                       or "metric").strip().lower())
            if not out.get("ok"):
                status = {"bad_input": 400,
                          "not_found": 404}.get(
                              str(out.get("error_kind")), 502)
                code = ("bad_input" if status == 400 else
                        "place_not_found" if status == 404
                        else "weather_failed")
                raise HttpError(status, code,
                                str(out.get("error")
                                    or "weather failed")[:400])
            return 200, "application/json", _json_bytes(out)
        place = (request.query.get("place") or request.query.get("q") or "").strip()
        if not place:
            raise HttpError(400, "bad_input",
                            "send ?place=Lagos (or ?q=…) ")
        units = (request.query.get("units") or "metric").strip().lower()
        if units not in ("metric", "imperial"):
            raise HttpError(400, "bad_input",
                            "units must be metric or imperial, "
                            f"got {units!r}")
        raw_days = request.query.get("days", "3") or "3"
        try:
            days = int(raw_days)
        except ValueError:
            raise HttpError(400, "bad_input",
                            f"days must be an integer, got {raw_days!r}") from None
        if not 1 <= days <= 7:
            raise HttpError(400, "bad_input",
                            f"days must be between 1 and 7, got {days}")
        try:
            from nomorals.agents import weather as wx
            loc = wx.geocode(place)
            if loc is None:
                raise HttpError(404, "place_not_found",
                                f"could not find a place called {place!r}")
            forecast = wx.fetch_forecast(loc.latitude, loc.longitude,
                                         days=days, units=units)
            if not forecast:
                raise HttpError(502, "weather_failed",
                                "every weather source is down right now")
        except HttpError:
            raise
        except Exception as exc:  # noqa: BLE001 - all three sources down
            raise HttpError(502, "weather_failed", str(exc)[:400]) from None
        import dataclasses
        def _dump(obj: Any) -> Any:
            if dataclasses.is_dataclass(obj):
                return dataclasses.asdict(obj)
            if isinstance(obj, (list, tuple)):
                return [_dump(o) for o in obj]
            if isinstance(obj, dict):
                return {k: _dump(v) for k, v in obj.items()}
            return obj
        return 200, "application/json", _json_bytes({
            "place": {"name": loc.name, "country": getattr(loc, "country", ""),
                      "latitude": loc.latitude, "longitude": loc.longitude,
                      "timezone": getattr(loc, "timezone", "") or None},
            "units": units,
            "forecast": _dump(forecast)})

    def h_devon_wikipedia(self, request: Request) -> tuple[int, str, bytes]:
        q = (request.query.get("q") or request.query.get("query")
             or "").strip()
        action = (request.query.get("action") or "search").strip()
        if not q and action not in ("status", "home"):
            raise HttpError(400, "bad_input", "send ?q=… to search")
        raw_limit, raw_offset = (request.query.get("limit"),
                                 request.query.get("offset"))
        try:
            limit = int(raw_limit) if raw_limit else 5
            offset = int(raw_offset) if raw_offset else 0
        except ValueError:
            raise HttpError(400, "bad_input",
                            "limit/offset must be integers") from None
        try:
            from nomorals.tools.wikipedia import wikipedia_query
            out = wikipedia_query(
                action, query=q,
                lang=request.query.get("lang") or "en",
                limit=limit, offset=offset, fetch_fn=_http_get_json)
        except Exception as exc:  # noqa: BLE001 - Wikipedia down
            raise HttpError(502, "wikipedia_failed",
                            str(exc)[:300]) from None
        if not out.get("ok"):
            kind = out.get("error_kind")
            status = 400 if kind == "bad_input" else 404
            code = "bad_input" if status == 400 else "wikipedia_not_found"
            raise HttpError(status, code, str(out.get("error") or ""))
        return 200, "application/json", _json_bytes(out)

    def h_devon_lyrics(self, request: Request) -> tuple[int, str, bytes]:
        title = (request.query.get("title") or "").strip()
        artist = (request.query.get("artist") or "").strip()
        action = (request.query.get("action") or "get").strip()
        if not title and action not in ("status", "home"):
            raise HttpError(400, "bad_input",
                            "send ?title=…&artist=… (artist optional)")
        raw_limit, raw_offset = (request.query.get("limit"),
                                 request.query.get("offset"))
        try:
            limit = int(raw_limit) if raw_limit else 50
            offset = int(raw_offset) if raw_offset else 0
        except ValueError:
            raise HttpError(400, "bad_input",
                            "limit/offset must be integers") from None
        try:
            from nomorals.media.lyrics import lyrics_query
            out = lyrics_query(action, title=title, artist=artist,
                               limit=limit, offset=offset)
        except Exception as exc:  # noqa: BLE001 - lyric sources down
            raise HttpError(502, "lyrics_failed", str(exc)[:300]) from None
        if not out.get("ok"):
            kind = out.get("error_kind")
            status = 400 if kind == "bad_input" else 404
            code = "bad_input" if status == 400 else "lyrics_not_found"
            raise HttpError(status, code, str(out.get("error") or ""))
        return 200, "application/json", _json_bytes(out)

    def h_devon_download(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        action = str(body.get("action") or "").strip()
        if action and action != "download":
            # Wave-105 query composition on the existing
            # route (zero census); no action (or download)
            # keeps the legacy async-job shape.
            from nomorals.tools.download import download_query

            out = download_query(
                action, url=str(body.get("url") or ""),
                want=str(body.get("want") or "video"),
                quality=str(body.get("quality") or "best"),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                raise HttpError(400, "bad_input",
                                str(out.get("error") or ""))
            return 200, "application/json", _json_bytes(out)
        url = str(body.get("url") or "").strip()
        if not url or not url.startswith(("http://", "https://")):
            raise HttpError(400, "bad_url", "send url: an http(s) link")
        # No yt-dlp pre-check: MediaDownloader is a fallback CHAIN
        # (direct HTTP / kit / connector / browser rungs run without
        # yt-dlp), so refusing up front narrowed the endpoint to one
        # rung and 503'd downloads the chain could serve. The job
        # runs the chain and fails honestly as download_failed when
        # every rung fails (wave 23).
        job = self.jobs.new("download", {"url": url})
        self._submit_job("download", self._run_download_job, job["id"])
        return 202, "application/json", _json_bytes({
            "id": job["id"], "object": "download.job", "status": "queued",
            "poll": f"/v1/jobs/{job['id']}"})

    def _run_download_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job is None or job.get("status") == "cancelled":
            return
        self.jobs.update(job_id, status="running")
        try:
            from nomorals.media.downloader import MediaDownloader
            dl = MediaDownloader()
            report = dl.download(job["params"]["url"],
                                 dest_dir=self.jobs.media_dir)
            info: dict[str, Any] = {"report": str(report)}
            for attr in ("path", "filepath", "title", "size", "bytes",
                         "ext", "url"):
                if hasattr(report, attr):
                    info[attr] = str(getattr(report, attr))
            # The downloader reports failure as data (ok=False), not by
            # raising — a job that "completed" with ok=False would lie.
            if getattr(report, "ok", True) is False:
                err = str(getattr(report, "error", "") or
                          getattr(report, "last_error", "") or
                          "download failed")[:500]
                self.jobs.update(job_id, status="failed", error={
                    "code": "download_failed", "message": err,
                    "report": str(report)[:500]})
                return
            path = getattr(report, "path", None) or getattr(
                report, "filepath", None)
            if path:
                p = Path(str(path))
                if p.exists():
                    info["file"] = p.name
                    info["url"] = f"/v1/devon/media/{p.name}"
            self.jobs.update(job_id, status="completed", result=info)
        except Exception as exc:  # noqa: BLE001 - downloader errors are the result
            self.jobs.update(job_id, status="failed", error={
                "code": "download_failed", "message": str(exc)[:500]})

    def h_devon_units(self, request: Request) -> tuple[int, str, bytes]:
        body = request.json()
        action = str(body.get("action") or "").strip()
        if action:
            # Wave-97 query composition on the existing route
            # (zero census); no action keeps the legacy shape.
            from nomorals.tools.units import units_query

            out = units_query(
                action, value=body.get("value", 1),
                from_unit=str(body.get("from") or "km"),
                to_unit=str(body.get("to") or "mi"),
                dimension=str(body.get("dimension") or ""),
                limit=body.get("limit", 20),
                offset=body.get("offset", 0))
            if not out.get("ok"):
                raise HttpError(
                    400, "bad_input",
                    str(out.get("error") or "bad units query")[:400])
            return 200, "application/json", _json_bytes(out)
        try:
            value = float(body.get("value"))
        except (TypeError, ValueError):
            raise HttpError(400, "bad_value", "value must be a number") from None
        from_unit = str(body.get("from") or "").strip().lower()
        to_unit = str(body.get("to") or "").strip().lower()
        if not from_unit or not to_unit:
            raise HttpError(400, "bad_unit", "send from and to unit names")
        try:
            converted = convert_units(value, from_unit, to_unit)
        except ValueError as exc:
            raise HttpError(400, "unknown_unit", str(exc)) from None
        return 200, "application/json", _json_bytes({
            "value": value, "from": from_unit, "to": to_unit,
            "converted": converted})

    def _links(self, request: Request, default: str):
        # Wave 100: compose links_query; legacy no-action shape
        # kept (ok/short/url/source, ok/final/hops/status).
        from nomorals.tools.links import links_query

        body = request.json()
        out = links_query(
            str(body.get("action") or default),
            url=str(body.get("url") or ""),
            limit=body.get("limit", 10),
            offset=body.get("offset", 0))
        if not out.get("ok"):
            kind = out.get("error_kind")
            raise HttpError(400 if kind == "bad_input" else 502,
                            kind or "links_failed",
                            str(out.get("error") or "link failed"))
        return 200, "application/json", _json_bytes(out)

    def h_devon_shorten(self, request: Request) -> tuple[int, str, bytes]:
        return self._links(request, "shorten")

    def h_devon_unshorten(self, request: Request) -> tuple[int, str, bytes]:
        return self._links(request, "unshorten")

    def h_devon_bible(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools.bible import bible_query

        q = (request.query.get("q") or "").strip()
        action = (request.query.get("action") or "").strip()
        if not action:
            action = ("search" if request.query.get("search")
                      or q.lower().startswith("search ")
                      else "passage")
        try:
            limit = int(request.query.get("limit") or 10)
            offset = int(request.query.get("offset") or 0)
        except ValueError:
            raise HttpError(400, "bad_input",
                            "limit/offset must be integers") from None
        out = bible_query(
            action,
            ref=(request.query.get("ref") or q),
            query=(request.query.get("search") or q),
            version=(request.query.get("version") or "kjv").strip(),
            limit=limit, offset=offset)
        if not out.get("ok"):
            kind = out.get("error_kind")
            status = (400 if kind == "bad_input"
                      else 404 if kind == "not_found" else 502)
            code = ("bad_input" if status == 400
                    else "not_found" if status == 404
                    else "bible_failed")
            raise HttpError(status, code,
                            str(out.get("error") or "bible failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_prayer(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools.prayer import prayer_query

        action = (request.query.get("action") or "").strip()
        if not action:
            action = "date" if request.query.get("date") else "today"
        numbers = {}
        for name, default in (("asr", 1), ("days", 7),
                              ("limit", 7), ("offset", 0)):
            raw = request.query.get(name)
            try:
                numbers[name] = int(raw) if raw else default
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be an integer, got {raw!r}") from None
        lat_q, lon_q = (request.query.get("lat"),
                        request.query.get("lon"))
        try:
            lat = float(lat_q) if lat_q is not None else None
            lon = float(lon_q) if lon_q is not None else None
        except ValueError:
            raise HttpError(400, "bad_input",
                            "lat/lon must be numbers") from None
        out = prayer_query(
            action,
            place=(request.query.get("place")
                   or request.query.get("q") or "").strip(),
            lat=lat, lon=lon,
            tz=(request.query.get("tz") or "").strip(),
            on=(request.query.get("date") or "").strip(),
            method=(request.query.get("method") or "mwl").strip(),
            asr_factor=numbers["asr"], days=numbers["days"],
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            kind = out.get("error_kind")
            status = (400 if kind == "bad_input"
                      else 404 if kind == "not_found" else 502)
            code = ("bad_input" if status == 400
                    else "not_found" if status == 404
                    else "prayer_failed")
            raise HttpError(status, code,
                            str(out.get("error") or "prayer failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_quran(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools.quran import quran_query

        action = (request.query.get("action") or "").strip()
        if not action:
            action = ("search" if request.query.get("search")
                      else "surah" if request.query.get("surah")
                      else "ayah")
        try:
            limit = int(request.query.get("limit") or 10)
            offset = int(request.query.get("offset") or 0)
        except ValueError:
            raise HttpError(400, "bad_input",
                            "limit/offset must be integers") from None
        out = quran_query(
            action,
            ref=(request.query.get("ref") or request.query.get("surah")
                 or ""),
            query=(request.query.get("search")
                   or request.query.get("q") or ""),
            edition=(request.query.get("edition") or "asad").strip(),
            limit=limit, offset=offset)
        if not out.get("ok"):
            kind = out.get("error_kind")
            status = 400 if kind == "bad_input" else 502
            code = "bad_input" if status == 400 else "quran_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "quran failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_streaming(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import streaming as streaming_tool

        action = (request.query.get("action") or "search").strip()
        numbers: dict[str, int] = {}
        for name, default in (("season", 0), ("limit", 8), ("offset", 0)):
            raw = request.query.get(name)
            try:
                numbers[name] = int(raw) if raw else default
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be an integer, got {raw!r}") from None
        out = streaming_tool.streaming_query(
            action=action,
            query=(request.query.get("query")
                   or request.query.get("q") or "").strip(),
            ref=(request.query.get("ref") or "").strip(),
            kind=(request.query.get("kind") or "all").strip(),
            season=numbers["season"], limit=numbers["limit"],
            offset=numbers["offset"])
        if not out.get("ok"):
            # Client mistakes are 400, a missing title 404, a refused
            # (dark) item 403; only an upstream rung failure is 502.
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403}.get(str(out.get("error_kind")), 502)
            code = "bad_input" if status == 400 else "streaming_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "streaming failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_tempmail(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import temp_comms

        body = request.json()
        # Wave-112 query composition on the existing route; no
        # action = legacy create. Password in body, never query.
        action = str(body.get("action") or "create").strip().lower()
        mapping = {"create": "mail-create", "inbox": "mail-inbox",
                   "messages": "mail-inbox", "check": "mail-inbox",
                   "message": "mail-message", "read": "mail-message",
                   "delete": "mail-delete",
                   "domains": "mail-domains", "status": "status",
                   "home": "home"}
        if action not in mapping:
            raise HttpError(400, "bad_input",
                            f"unknown action {action!r}")
        out = temp_comms.tempcomms_query(
            mapping[action],
            address=str(body.get("address") or ""),
            password=str(body.get("password") or ""),
            provider=str(body.get("provider") or ""),
            message_id=str(body.get("message_id") or ""),
            account_id=str(body.get("account_id") or ""),
            limit=(body["limit"] if body.get("limit") is not None else 20),
            offset=body.get("offset") or 0)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403}.get(str(out.get("error_kind")),
                                          502)
            code = "bad_input" if status == 400 else "tempmail_failed"
            raise HttpError(status, code,
                            str(out.get("error")
                                or "tempmail failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_tempnumber(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import temp_comms

        # Wave-112 query composition; no action = legacy list.
        action = (request.query.get("action")
                  or "list").strip().lower()
        mapping = {"list": "number-list", "numbers": "number-list",
                   "get": "number-list", "grab": "number-list",
                   "inbox": "number-inbox",
                   "messages": "number-inbox",
                   "check": "number-inbox",
                   "providers": "providers", "status": "status",
                   "home": "home"}
        if action not in mapping:
            raise HttpError(400, "bad_input",
                            f"unknown action {action!r}")
        out = temp_comms.tempcomms_query(
            mapping[action],
            country=(request.query.get("country") or "us").strip(),
            provider=(request.query.get("provider") or "").strip(),
            number=(request.query.get("number") or "").strip(),
            inbox_id=(request.query.get("inbox_id") or "").strip(),
            limit=request.query.get("limit") or 10,
            offset=request.query.get("offset") or 0)
        if not out.get("ok"):
            status = 400 if out.get("error_kind") == "bad_input" else 502
            code = "bad_input" if status == 400 else "tempnumber_failed"
            raise HttpError(status, code,
                            str(out.get("error")
                                or "tempnumber failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_sports(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import sports as sports_tool

        raw_limit = request.query.get("limit")
        raw_offset = request.query.get("offset")
        try:
            limit = int(raw_limit) if raw_limit else 25
            offset = int(raw_offset) if raw_offset else 0
        except ValueError:
            raise HttpError(
                400, "bad_input",
                "limit/offset must be integers, got "
                f"limit={raw_limit!r} offset={raw_offset!r}"
            ) from None
        out = sports_tool.sports_query(
            action=(request.query.get("action")
                    or "scoreboard").strip(),
            sport=(request.query.get("sport") or "football").strip(),
            league=(request.query.get("league") or "").strip(),
            query=(request.query.get("query")
                   or request.query.get("q") or "").strip(),
            date=(request.query.get("date") or "").strip(),
            limit=limit, offset=offset)
        if not out.get("ok"):
            status = 400 if out.get("error_kind") == "bad_input" else 502
            code = "bad_input" if status == 400 else "sports_failed"
            raise HttpError(status, code,
                            str(out.get("error")
                                or "sports failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_news(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.agents.news import news_query

        numbers: dict[str, float] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("since_hours", 0)):
            raw = request.query.get(name)
            try:
                numbers[name] = float(raw) if raw else default
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be a number, got {raw!r}") from None
        out = news_query(
            (request.query.get("action") or "headlines").strip(),
            category=(request.query.get("category") or "").strip(),
            query=(request.query.get("query")
                   or request.query.get("q") or "").strip(),
            limit=int(numbers["limit"]), offset=int(numbers["offset"]),
            since_hours=numbers["since_hours"])
        if not out.get("ok"):
            status = 400 if out.get("error_kind") == "bad_input" else 502
            code = "bad_input" if status == 400 else "news_failed"
            raise HttpError(status, code,
                            str(out.get("error")
                                or "news failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_radio(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools.radio import radio_query

        numbers: dict[str, float | None] = {}
        for name, default in (("limit", 20.0), ("offset", 0.0),
                              ("radius_km", 100.0),
                              ("lat", None), ("lon", None)):
            raw = request.query.get(name)
            try:
                numbers[name] = float(raw) if raw else default
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be a number, got {raw!r}") from None
        out = radio_query(
            (request.query.get("action") or "stations").strip(),
            query=(request.query.get("query")
                   or request.query.get("q") or "").strip(),
            place=(request.query.get("place") or "").strip(),
            genre=(request.query.get("genre") or "").strip(),
            lat=numbers["lat"], lon=numbers["lon"],
            radius_km=numbers["radius_km"] or 100.0,
            limit=int(numbers["limit"] or 20),
            offset=int(numbers["offset"] or 0))
        if not out.get("ok"):
            status = {"bad_input": 400,
                      "not_found": 404}.get(
                          str(out.get("error_kind")), 502)
            code = ("bad_input" if status == 400 else
                    "not_found" if status == 404 else "radio_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "radio failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_search_everything(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import search_everything as search_tool

        # GET reads (status/sources/search/retrieve/ask); query text
        # in GET is the caller's choice, POST JSON keeps it out of
        # logs. Caps/refusals live in the organ, never clamped here.
        params = dict(request.query)
        if request.handler.command == "POST":
            body = request.json()
            params.update({k: v if isinstance(v, (bool, int)) else str(v)
                           for k, v in body.items()})
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0),
                              ("deadline_s", 30)):
            raw = params.get(name)
            try:
                numbers[name] = int(raw) if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer, got {raw!r}") from None
        def flag(name: str) -> bool:
            raw = params.get(name, False)
            if isinstance(raw, bool):
                return raw
            if str(raw).lower() in ("1", "true", "yes"):
                return True
            if str(raw).lower() in ("0", "false", "no", ""):
                return False
            raise HttpError(400, "bad_input", f"{name} must be a boolean")
        audience = _search_everything_http_audience(
            self.config.token,
            request.headers.get("Authorization") or "")
        out = search_tool.search_everything(
            audience=audience,
            action=str(params.get("action") or "status").strip(),
            query=str(params.get("q") or params.get("query") or "").strip(),
            text=str(params.get("text") or "").strip(),
            sources=params.get("sources") or "",
            types=params.get("types") or "",
            fusion=str(params.get("fusion") or "").strip(),
            mode=str(params.get("mode") or "hybrid").strip(),
            limit=numbers["limit"], offset=numbers["offset"],
            since=str(params.get("since") or "").strip(),
            before=str(params.get("before") or "").strip(),
            parallel=flag("parallel"), diversify=flag("diversify"),
            deadline_s=numbers["deadline_s"])
        if not out.get("ok"):
            status = {"bad_input": 400,
                      "audience_restricted": 403}.get(
                          str(out.get("error_kind")), 502)
            code = str(out.get("error_kind")) if status in (400, 403) \
                else "search_everything_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "search failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_card_arena(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import card_arena as arena_tool

        # GET carries the read actions in the query string; POST
        # carries pack/trade in a JSON body. Player identity is the
        # caller's word, same trust as every other /v1/devon route
        # behind this service's token/loopback gate.
        params = dict(request.query)
        if request.handler.command == "POST":
            params.update({k: str(v) for k, v in request.json().items()})
        # No seed parameter: the pack draw is server-seeded only,
        # a caller-chosen seed would be a pack-farming exploit.
        numbers: dict[str, int] = {}
        for name, default in (("limit", 8), ("offset", 0)):
            raw = params.get(name)
            try:
                numbers[name] = int(raw) if raw else default
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be an integer, got {raw!r}") from None
        # Wave 113: composed query surface (paged search/
        # collection/trades/tiers, status/home); legacy action
        # shapes and text ride through unchanged.
        out = arena_tool.card_arena_query(
            action=(params.get("action") or "search").strip(),
            query=(params.get("q") or params.get("query") or "").strip(),
            ref=(params.get("ref") or "").strip(),
            player=(params.get("player") or "").strip(),
            partner=(params.get("partner") or "").strip(),
            sub=(params.get("sub") or "list").strip(),
            give=(params.get("give") or "").strip(),
            want=(params.get("want") or "").strip(),
            trade_id=(params.get("trade_id") or "").strip(),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403}.get(str(out.get("error_kind")), 502)
            code = "bad_input" if status == 400 else "card_arena_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "card arena failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_anime(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 114: composed anime query surface (paged
        # lines/picks, status/home); read actions only —
        # favorites/open/picture/identify stay on chat.
        from nomorals.tools.anime import anime_query

        q = (request.query.get("q") or request.query.get("query")
             or "").strip()
        action = (request.query.get("action") or "title").strip()
        raw_limit, raw_offset = (request.query.get("limit"),
                                 request.query.get("offset"))
        try:
            limit = int(raw_limit) if raw_limit else 10
            offset = int(raw_offset) if raw_offset else 0
        except ValueError:
            raise HttpError(400, "bad_input",
                            "limit/offset must be integers") from None
        try:
            out = anime_query(
                action, query=q,
                kind=request.query.get("kind") or "anime",
                limit=limit, offset=offset)
        except Exception as exc:  # noqa: BLE001 - anime sources down
            raise HttpError(502, "anime_failed",
                            str(exc)[:300]) from None
        if not out.get("ok"):
            status = {"bad_input": 400,
                      "not_found": 404}.get(
                          str(out.get("error_kind")), 502)
            code = "bad_input" if status == 400 else "anime_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "anime failed"))
        return 200, "application/json", _json_bytes(out)

    def h_devon_shows(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 115: composed shows query surface. Context home is
        # the organ home (NM_HOME), not the endpoints job home, so
        # endpoint and chat read the same shows store. Publish
        # still needs approve=true in the call.
        from types import SimpleNamespace

        from nomorals.tools.shows import shows_query

        params: dict[str, Any] = dict(request.query)
        if request.handler.command == "POST":
            params.update(request.json())
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0)):
            raw = params.get(name)
            try:
                numbers[name] = int(raw) if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        approve = params.get("approve", False)
        if isinstance(approve, str):
            approve = approve.lower() in ("true", "1", "yes")
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        out = shows_query(
            action=str(params.get("action") or "list"),
            target=str(params.get("target") or ""),
            title=str(params.get("title") or ""),
            text=str(params.get("text") or ""),
            approve=approve, limit=numbers["limit"],
            offset=numbers["offset"], context=context)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403}.get(str(out.get("error_kind")), 502)
            code = "bad_input" if status == 400 else "shows_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "shows failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_map(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 116: composed Atlas query surface. Context home
        # is the organ home (NM_HOME) so endpoint, brain tool
        # and /map chat read the same packs/marks/overlays.
        # Mark capture stays on the armed chat flow.
        from types import SimpleNamespace

        from nomorals.tools.map import map_query

        q = request.query
        numbers: dict[str, int | None] = {}
        for name, default in (("limit", 10), ("offset", 0),
                              ("zoom", None)):
            raw = q.get(name)
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        out = map_query(
            action=str(q.get("action") or "status"),
            query=str(q.get("q") or q.get("query") or ""),
            point=str(q.get("point") or ""),
            start=str(q.get("start") or ""),
            end=str(q.get("end") or ""),
            zoom=numbers["zoom"],
            overlay=str(q.get("overlay") or ""),
            limit=numbers["limit"], offset=numbers["offset"],
            context=context)
        if not out.get("ok"):
            status = {"bad_input": 400,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            code = "bad_input" if status == 400 else "map_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "map failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_finance(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 117: composed finance query surface over the
        # price chain + FinancialExpert brain tools.
        from types import SimpleNamespace

        from nomorals.tools.finance import finance_query

        q = request.query
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0)):
            raw = q.get(name)
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        action = str(q.get("action") or
                     ("price" if q.get("symbol") else "status"))
        out = finance_query(
            action=action, symbol=str(q.get("symbol") or ""),
            market=str(q.get("market") or "crypto"),
            timeframe=str(q.get("timeframe") or "1h"),
            strategy=str(q.get("strategy") or "trend"),
            limit=numbers["limit"], offset=numbers["offset"],
            context=context)
        if not out.get("ok"):
            status = 400 if out.get("error_kind") == "bad_input" else 502
            code = "bad_input" if status == 400 else "finance_failed"
            raise HttpError(status, code,
                            str(out.get("error") or "finance failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_travel(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 118: composed travel query over control_travel.
        from nomorals.tools.travel import travel_query

        if request.handler.command == "POST":
            body = request.json()
            q = {k: body.get(k) for k in
                 ("action", "sub", "origin", "destination", "passport",
                  "code", "id", "date", "days", "text", "name", "kind",
                  "limit", "offset")}
        else:
            q = dict(request.query)
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0)):
            raw = q.get(name)
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
        out = travel_query(
            action=str(q.get("action") or "status"),
            sub=str(q.get("sub") or ""),
            origin=str(q.get("origin") or ""),
            destination=str(q.get("destination") or ""),
            passport=str(q.get("passport") or ""),
            code=str(q.get("code") or q.get("q") or ""),
            id=str(q.get("id") or ""), date=str(q.get("date") or ""),
            days=q.get("days") or "", text=str(q.get("text") or ""),
            name=str(q.get("name") or ""), kind=str(q.get("kind") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404}.get(
                str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "travel_failed")
            raise HttpError(status, code,
                            str(out.get("error") or "travel failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_flight(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 119: composed flight query over the ADS-B organ.
        from nomorals.tools.flight_track import flight_query

        if request.handler.command == "POST":
            body = request.json()
            q = {k: body.get(k) for k in
                 ("action", "flight", "destination", "near",
                  "lat_min", "lon_min", "lat_max", "lon_max",
                  "expect_at", "map", "limit", "offset")}
        else:
            q = dict(request.query)
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        floats: dict[str, float | None] = {}
        for name in ("lat_min", "lon_min", "lat_max", "lon_max",
                     "expect_at"):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                floats[name] = float(raw) if raw not in (None, "") \
                    else None
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        action = str(q.get("action") or
                     ("track" if q.get("flight") else "status"))
        out = flight_query(
            action=action, flight=str(q.get("flight") or ""),
            destination=str(q.get("destination") or ""),
            near=str(q.get("near") or ""),
            lat_min=floats["lat_min"], lon_min=floats["lon_min"],
            lat_max=floats["lat_max"], lon_max=floats["lon_max"],
            expect_at=floats["expect_at"],
            map=q.get("map") in (True, "true", "1"),
            limit=numbers["limit"], offset=numbers["offset"],
            home=home)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "flight_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "flight failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_artist(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 120: composed artist query over the scene store +
        # engine. Home is the organ home (NM_HOME) so endpoint,
        # brain tool and chat read the same scenes.
        from nomorals.tools.artist import artist_query

        fields = ("action", "id", "title", "width", "height", "kind",
                  "name", "path", "text", "color", "opacity", "x",
                  "y", "shape", "font_size", "pose", "joints", "fov",
                  "z", "backdrop", "notes", "prompt", "mode",
                  "duration_s", "lines", "character", "depth",
                  "scale", "image", "mask", "backend", "narrate",
                  "strength", "seed", "ref_image", "lora", "limit",
                  "offset")
        if request.handler.command == "POST":
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = dict(request.query)
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0),
                              ("width", 0), ("height", 0),
                              ("font_size", 0), ("seed", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        floats: dict[str, float] = {}
        for name, default in (("opacity", 1.0), ("x", 0.0),
                              ("y", 0.0), ("fov", 0.0), ("z", 0.0),
                              ("duration_s", 0.0), ("depth", 1.0),
                              ("scale", 0.0), ("strength", 0.6)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                floats[name] = float(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        joints = q.get("joints")
        if isinstance(joints, str) and joints:
            try:
                joints = json.loads(joints)
            except ValueError:
                raise HttpError(400, "bad_input",
                                "joints must be a JSON object") \
                    from None
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        action = str(q.get("action") or
                     ("show" if q.get("id") else "status"))
        out = artist_query(
            action=action, id=str(q.get("id") or ""),
            title=str(q.get("title") or ""),
            width=numbers["width"], height=numbers["height"],
            kind=str(q.get("kind") or ""),
            name=str(q.get("name") or ""),
            path=str(q.get("path") or ""),
            text=str(q.get("text") or ""),
            color=str(q.get("color") or ""),
            opacity=floats["opacity"], x=floats["x"], y=floats["y"],
            shape=str(q.get("shape") or ""),
            font_size=numbers["font_size"],
            pose=str(q.get("pose") or ""), joints=joints or None,
            fov=floats["fov"], z=floats["z"],
            backdrop=str(q.get("backdrop") or ""),
            notes=str(q.get("notes") or ""),
            prompt=str(q.get("prompt") or ""),
            mode=str(q.get("mode") or ""),
            duration_s=floats["duration_s"],
            lines=str(q.get("lines") or ""),
            character=str(q.get("character") or ""),
            depth=floats["depth"], scale=floats["scale"],
            image=str(q.get("image") or ""),
            mask=str(q.get("mask") or ""),
            backend=str(q.get("backend") or ""),
            narrate=q.get("narrate") in (True, "true", "1"),
            strength=floats["strength"], seed=numbers["seed"],
            ref_image=str(q.get("ref_image") or ""),
            lora=str(q.get("lora") or ""),
            limit=numbers["limit"], offset=numbers["offset"],
            home=home)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "artist_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "artist failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_archive(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 121: composed archive query over the Archivist
        # engine. Workspace is the organ workspace
        # (<NM_HOME>/workspace, the settings.workspace_dir
        # convention) so endpoint, brain tool and /zip chat read
        # the same files. Password is POST-body only — never a
        # query string, never echoed back.
        from types import SimpleNamespace

        from nomorals.tools.archive import archive_query

        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in
                 ("action", "path", "sources", "name", "destination",
                  "format", "members", "password", "limit", "offset")}
        else:
            q = dict(request.query)
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(
                workspace_dir=os.path.join(home, "workspace")))
        action = str(q.get("action") or
                     ("inspect" if q.get("path") else "status"))
        password = q.get("password") if is_post else None
        out = archive_query(
            action=action, path=str(q.get("path") or ""),
            sources=q.get("sources"),
            name=str(q.get("name") or ""),
            destination=str(q.get("destination") or ""),
            format=str(q.get("format") or ""),
            members=q.get("members"),
            password=(str(password) if password is not None
                      else None),
            limit=numbers["limit"], offset=numbers["offset"],
            context=context)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "archive_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "archive failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_cipher(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 122: composed cipher query over the classic/HMAC
        # organ + audited core AES. GET serves status/algorithms
        # only — data, key, passphrase and keyword are POST-body
        # only, never a query string, never echoed back.
        from nomorals.tools.cipher import cipher_query

        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in
                 ("action", "data", "algorithm", "shift", "keyword",
                  "decrypt", "key", "passphrase", "blob", "mode",
                  "iterations", "limit", "offset")}
        else:
            q = {k: request.query.get(k)
                 for k in ("action", "limit", "offset")}
        action = str(q.get("action") or "status")
        if not is_post and action not in ("status", "home",
                                          "algorithms"):
            raise HttpError(400, "bad_input",
                            "cipher data/secrets are POST-only; "
                            "GET serves status/algorithms")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("shift", 0), ("iterations", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        decrypt = q.get("decrypt") or False
        if not isinstance(decrypt, bool):
            raise HttpError(400, "bad_input",
                            "decrypt must be a boolean")
        out = cipher_query(
            action=action, data=str(q.get("data") or ""),
            algorithm=str(q.get("algorithm") or ""),
            shift=numbers["shift"],
            keyword=str(q.get("keyword") or "") if is_post else "",
            decrypt=decrypt,
            key=str(q.get("key") or "") if is_post else "",
            passphrase=(str(q.get("passphrase") or "")
                        if is_post else ""),
            blob=str(q.get("blob") or ""),
            mode=str(q.get("mode") or ""),
            iterations=numbers["iterations"],
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "refused": 403}.get(
                str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "cipher_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "cipher failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_games(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 123: composed games query over the GameEngine
        # organ. GET serves reads only; start/join/move/invent/
        # tournament/onboarding/trivia refill are POST. One engine
        # is cached on the endpoint context so rooms started here
        # stay live across calls; its ledger scope is named in
        # every result's source, never dressed as the chat ledger.
        from types import SimpleNamespace

        from nomorals.tools.games import games_query

        fields = ("action", "game", "q", "players", "move", "room",
                  "theme", "chat", "name", "rounds", "stake", "sub",
                  "tournament", "daily", "timed", "difficulty",
                  "variant", "step", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or
                     ("game" if q.get("game")
                      else "list" if q.get("q") else "status"))
        read_actions = ("status", "home", "list", "catalogue",
                        "catalog", "game", "detail", "leaderboard",
                        "board", "ratings", "profile", "season",
                        "rooms", "live", "state", "spectate")
        trivia_read = action == "trivia_bank" and str(
            q.get("sub") or "status").lower() == "status"
        if not is_post and action not in read_actions \
                and not trivia_read:
            raise HttpError(400, "bad_input",
                            "games mutations are POST-only; GET "
                            "serves status/list/game/boards/rooms")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("rounds", 3), ("stake", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        flags: dict[str, bool] = {}
        for name in ("daily", "timed"):
            raw = q.get(name)
            if isinstance(raw, str):
                raw = raw.lower() in ("true", "1", "yes")
            if raw is not None and not isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
            flags[name] = bool(raw)
        context = getattr(self, "_games_context", None)
        if context is None:
            home = os.environ.get("NM_HOME") or os.path.expanduser(
                "~/.nomorals")
            context = SimpleNamespace(
                settings=SimpleNamespace(home_path=home))
            self._games_context = context
        out = games_query(
            action=action, game=str(q.get("game") or ""),
            q=str(q.get("q") or ""),
            players=str(q.get("players") or ""),
            move=str(q.get("move") or ""),
            room=str(q.get("room") or ""),
            theme=str(q.get("theme") or ""),
            chat=str(q.get("chat") or "spine"),
            name=str(q.get("name") or ""),
            rounds=numbers["rounds"], stake=numbers["stake"],
            sub=str(q.get("sub") or ""),
            tournament=str(q.get("tournament") or ""),
            daily=flags["daily"], timed=flags["timed"],
            difficulty=str(q.get("difficulty") or "normal"),
            variant=str(q.get("variant") or ""),
            step=str(q.get("step") or ""),
            limit=numbers["limit"], offset=numbers["offset"],
            context=context)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            code = str(out.get("error_kind") or "games_failed")
            raise HttpError(status, code,
                            str(out.get("error")
                                or "games failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_deals(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 124: composed deals query over the marketplace
        # organ. GET reads; track/check are POST.
        from nomorals.tools.deals import deals_query

        fields = ("action", "query", "q", "sites", "max_price",
                  "threshold", "url", "user_id", "target_price",
                  "category", "min_discount", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or
                     ("scan" if (q.get("query") or q.get("q"))
                      else "status"))
        if not is_post and action in ("track", "check_watchlists"):
            raise HttpError(400, "bad_input",
                            "deals track/check are POST-only")
        numbers: dict[str, float] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("threshold", 70), ("target_price", 0),
                              ("min_discount", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                numbers[name] = float(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        max_price = q.get("max_price")
        if isinstance(max_price, bool):
            raise HttpError(400, "bad_input",
                            "max_price must be a number")
        try:
            max_price = (float(max_price)
                         if max_price not in (None, "") else None)
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "max_price must be a number") from None
        out = deals_query(
            action=action,
            query=str(q.get("query") or q.get("q") or ""),
            sites=q.get("sites"), max_price=max_price,
            threshold=numbers["threshold"],
            url=str(q.get("url") or ""),
            user_id=str(q.get("user_id") or ""),
            target_price=numbers["target_price"],
            category=str(q.get("category") or ""),
            min_discount=numbers["min_discount"],
            limit=int(numbers["limit"]),
            offset=int(numbers["offset"]))
        if not out.get("ok"):
            status = {"bad_input": 400}.get(
                str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "deals_failed"),
                            str(out.get("error")
                                or "deals failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_wisdom(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 125: composed wisdom query over WisdomKeeper.
        # Context home is the organ home (NM_HOME) so endpoint,
        # brain tools and /wisdom chat read the same corpus.
        # Ingest queueing is POST-only.
        from types import SimpleNamespace

        from nomorals.tools.wisdom import wisdom_query

        fields = ("action", "query", "q", "tradition", "mode",
                  "work", "chapter", "page", "slug", "url",
                  "title", "sub", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or
                     ("ask" if (q.get("query") or q.get("q"))
                      else "status"))
        if not is_post and action == "ingest":
            raise HttpError(400, "bad_input",
                            "wisdom ingest is POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 10), ("offset", 0),
                              ("page", 1)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        chapter = q.get("chapter")
        if isinstance(chapter, str) and chapter.isdigit():
            chapter = int(chapter)
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        out = wisdom_query(
            action=action,
            query=str(q.get("query") or q.get("q") or ""),
            tradition=str(q.get("tradition") or ""),
            mode=str(q.get("mode") or "keyword"),
            work=str(q.get("work") or ""), chapter=chapter,
            page=numbers["page"], slug=str(q.get("slug") or ""),
            url=str(q.get("url") or ""),
            title=str(q.get("title") or ""),
            sub=str(q.get("sub") or "status"),
            limit=numbers["limit"], offset=numbers["offset"],
            context=context)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "wisdom_failed"),
                            str(out.get("error")
                                or "wisdom failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_documents(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 126: composed documents query over the universal
        # document organ. GET serves reads; convert/version
        # writes are POST-only.
        from nomorals.tools.documents import documents_query

        fields = ("action", "source", "text", "target", "output",
                  "other", "subaction", "version", "version_a",
                  "version_b", "label", "keep", "contract_type",
                  "style", "home", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or
                     ("read" if q.get("source") else "status"))
        verb = str(q.get("subaction") or "list").lower()
        if not is_post and (action == "convert" or (
                action == "versions" and verb in (
                    "snapshot", "restore", "prune"))):
            raise HttpError(400, "bad_input",
                            "documents writes are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("keep", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        out = documents_query(
            action=action, source=str(q.get("source") or ""),
            text=str(q.get("text") or ""),
            target=str(q.get("target") or ""),
            output=str(q.get("output") or ""),
            other=str(q.get("other") or ""),
            subaction=verb, version=str(q.get("version") or ""),
            version_a=str(q.get("version_a") or ""),
            version_b=str(q.get("version_b") or ""),
            label=str(q.get("label") or ""), keep=numbers["keep"],
            contract_type=str(q.get("contract_type") or "auto"),
            style=str(q.get("style") or "full"),
            home=str(q.get("home") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "documents_failed"),
                            str(out.get("error")
                                or "documents failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_music(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 127: composed music query over the studio organ.
        # GET serves reads; generation/taste/DJ writes are POST-only.
        from nomorals.tools.music import music_query

        fields = ("action", "text", "style", "n", "session",
                  "home", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or "status").strip().lower()
        if action == "dj":
            action = "dj_mix"
        if not is_post and action not in (
                "status", "home", "styles", "grooves", "sections",
                "catalogue", "notebook", "taste_profile"):
            raise HttpError(400, "bad_input",
                            "music generation writes are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("n", 8)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        out = music_query(
            action=action, text=str(q.get("text") or ""),
            style=str(q.get("style") or ""), n=numbers["n"],
            session=str(q.get("session") or "default"),
            home=str(q.get("home") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "music_failed"),
                            str(out.get("error")
                                or "music failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_board(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 128: composed board query over the whiteboard organ.
        # GET serves reads; edits/render/page writes are POST-only.
        from nomorals.tools.board import board_query

        fields = ("action", "board_id", "title", "theme", "diagram",
                  "shape", "shape_id", "x", "y", "changes",
                  "from_shape", "to_shape", "label", "binding_id",
                  "size", "out", "home", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "themes", "shapes", "list",
                "show"):
            raise HttpError(400, "bad_input",
                            "board writes are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        coords: dict[str, float | None] = {}
        for name in ("x", "y"):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                coords[name] = float(raw) if raw not in (None, "") \
                    else None
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        out = board_query(
            action=action,
            board_id=str(q.get("board_id") or ""),
            title=str(q.get("title") or ""),
            theme=str(q.get("theme") or ""),
            diagram=q.get("diagram"), shape=q.get("shape"),
            shape_id=str(q.get("shape_id") or ""),
            x=coords["x"], y=coords["y"], changes=q.get("changes"),
            from_shape=str(q.get("from_shape") or ""),
            to_shape=str(q.get("to_shape") or ""),
            label=str(q.get("label") or ""),
            binding_id=str(q.get("binding_id") or ""),
            size=str(q.get("size") or ""),
            out=str(q.get("out") or ""),
            home=str(q.get("home") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "board_failed"),
                            str(out.get("error")
                                or "board failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_research(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 129: composed research query over the autonomous
        # research organ. GET serves reads; writes are POST-only.
        # Home is the organ home (NM_HOME) so endpoint, brain
        # tools and the scheduler tick share one organ database.
        from nomorals.tools.research import research_query

        fields = ("action", "topic", "queries", "cadence_hours",
                  "goals", "watch_id", "question", "gap_context",
                  "gap_id", "home", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "watches", "gaps", "gap_stats",
                "weak_sources"):
            raise HttpError(400, "bad_input",
                            "research writes are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        cadence = q.get("cadence_hours")
        if isinstance(cadence, bool):
            raise HttpError(400, "bad_input",
                            "cadence_hours must be a number")
        try:
            cadence_hours = float(cadence) \
                if cadence not in (None, "") else 24.0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "cadence_hours must be a number") from None
        gap_id = q.get("gap_id")
        if isinstance(gap_id, bool):
            raise HttpError(400, "bad_input",
                            "gap_id must be an integer")
        try:
            gap_id = int(gap_id) if gap_id not in (None, "") else None
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "gap_id must be an integer") from None
        home = str(q.get("home") or "") or \
            os.environ.get("NM_HOME") or \
            os.path.expanduser("~/.nomorals")
        out = research_query(
            action=action,
            topic=str(q.get("topic") or ""),
            queries=q.get("queries"),
            cadence_hours=cadence_hours,
            goals=q.get("goals"),
            watch_id=str(q.get("watch_id") or ""),
            question=str(q.get("question") or ""),
            gap_context=str(q.get("gap_context") or ""),
            gap_id=gap_id, home=home,
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "research_failed"),
                            str(out.get("error")
                                or "research failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_speedtest(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 130: composed speedtest query over the throughput
        # organ. GET serves reads; measuring is POST-only. Home is
        # the organ home (NM_HOME) so endpoint, brain tool and
        # chat share one journaled history.
        from nomorals.tools.speedtest import speedtest_query

        fields = ("action", "target", "home", "down_only",
                  "budget_mb", "max_seconds", "days",
                  "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "seeds", "history", "latest",
                "baseline"):
            raise HttpError(400, "bad_input",
                            "speedtest run is POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("days", 14)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        floats: dict[str, float] = {}
        for name in ("budget_mb", "max_seconds"):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                floats[name] = float(raw) if raw not in (None, "") \
                    else 0.0
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        down_only = q.get("down_only")
        if isinstance(down_only, str):
            down_only = down_only.strip().lower() in (
                "1", "true", "yes")
        home = str(q.get("home") or "") or \
            os.environ.get("NM_HOME") or \
            os.path.expanduser("~/.nomorals")
        out = speedtest_query(
            action=action, target=str(q.get("target") or ""),
            home=home, limit=numbers["limit"],
            offset=numbers["offset"],
            down_only=bool(down_only),
            budget_mb=floats["budget_mb"],
            max_seconds=floats["max_seconds"], days=numbers["days"],
            allowed_targets=os.environ.get(
                "NM_NET_ALLOWED_TARGETS", ""))
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "speedtest_failed"),
                            str(out.get("error")
                                or "speedtest failed")[:400])
        return 200, "application/json", _json_bytes(out)



    def h_devon_audio(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 131: composed audio query over the TTS/STT organ.
        # GET serves reads; speak/transcribe are POST-only.
        # Credentials come from server env only, never the caller.
        from nomorals.tools.audio import audio_query

        fields = ("action", "text", "path", "home", "engine",
                  "voice", "pace", "speed", "gap_ms", "auto_tags",
                  "provider", "language", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
        else:
            q = {k: request.query.get(k) for k in fields}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "engines", "paces", "formats",
                "info"):
            raise HttpError(400, "bad_input",
                            "audio speak/transcribe are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("gap_ms", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        raw_speed = q.get("speed")
        if isinstance(raw_speed, bool):
            raise HttpError(400, "bad_input", "speed must be a number")
        try:
            speed = float(raw_speed) if raw_speed not in (None, "") \
                else 1.0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "speed must be a number") from None
        auto_tags = q.get("auto_tags")
        if isinstance(auto_tags, str):
            auto_tags = auto_tags.strip().lower() in (
                "1", "true", "yes")
        home = str(q.get("home") or "") or \
            os.environ.get("NM_HOME") or \
            os.path.expanduser("~/.nomorals")
        out = audio_query(
            action=action, text=str(q.get("text") or ""),
            path=str(q.get("path") or ""), home=home,
            engine=str(q.get("engine") or "auto"),
            voice=str(q.get("voice") or ""),
            pace=str(q.get("pace") or "natural"), speed=speed,
            gap_ms=numbers["gap_ms"],
            auto_tags=True if auto_tags is None else bool(auto_tags),
            provider=str(q.get("provider") or "auto"),
            language=str(q.get("language") or "en"),
            limit=numbers["limit"], offset=numbers["offset"],
            base_url=os.environ.get("NM_AUDIO_STT_BASE_URL", ""),
            api_key=os.environ.get("NM_AUDIO_STT_API_KEY", ""))
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "audio_failed"),
                            str(out.get("error")
                                or "audio failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_power(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 132: composed power query over battery/scheduler.
        # GET serves reads; mutations are POST-only.
        from nomorals.tools.power import power_query

        fields = ("action", "params", "power_class", "tier",
                  "task_type", "job_id", "worker", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
            params = q.get("params") if isinstance(
                q.get("params"), dict) else {}
            for k in ("power_class", "tier", "task_type", "job_id",
                      "worker", "batch", "priority", "payload",
                      "subsystem", "constraints", "preemptible",
                      "max_deferrals", "deadline", "result", "error",
                      "retry", "force", "force_heavy"):
                if k in body and k not in params:
                    params[k] = body[k]
            q["params"] = params
        else:
            q = {k: request.query.get(k) for k in fields}
            q["params"] = {}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "classes", "tiers", "constraints",
                "scheduler", "deferred", "ledger"):
            raise HttpError(400, "bad_input",
                            "power mutations are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        out = power_query(
            action=action, params=q.get("params"),
            power_class=str(q.get("power_class") or ""),
            tier=str(q.get("tier") or ""),
            task_type=str(q.get("task_type") or ""),
            job_id=str(q.get("job_id") or ""),
            worker=str(q.get("worker") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "power_failed"),
                            str(out.get("error")
                                or "power failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_location(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 133: composed location query over consent/fence/
        # reminder/live-share organ. GET serves reads; mutations
        # (incl. pin evaluation and sub-alias forms) are POST-only.
        # Owner only: person/root are never taken from the caller.
        from nomorals.tools.location import location_query

        fields = ("action", "sub", "scope", "shape", "point",
                  "points", "lat", "lon", "radius_m", "label", "ref",
                  "id", "fence", "fire_on", "message", "chat",
                  "minutes", "precision", "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
            params = q.get("params") if isinstance(
                body.get("params"), dict) else {}
            params = {k: v for k, v in params.items()
                      if k not in ("person", "root")}
            for k in fields:
                if k in body and k not in params:
                    params[k] = body[k]
            q["params"] = params
        else:
            q = {k: request.query.get(k) for k in fields}
            q["params"] = {}
        action = str(q.get("action") or "status").strip().lower()
        sub = str(q.get("sub") or "").strip().lower()
        effective = {
            ("consent", "grant"): "grant",
            ("consent", "revoke"): "revoke",
            ("consent", "list"): "consent",
            ("fence", "add"): "fence_add",
            ("fence", "list"): "fences",
            ("fence", "remove"): "fence_remove",
            ("remind", "add"): "remind",
            ("remind", "list"): "reminders",
            ("remind", "remove"): "unremind",
            ("remind", "rearm"): "rearm",
            ("share", "start"): "share_start",
            ("share", "stop"): "share_stop",
            ("share", "status"): "share",
            ("share", "decisions"): "share_decisions",
        }.get((action, sub), action)
        if not is_post and effective not in (
                "status", "home", "scopes", "precisions", "consent",
                "fences", "reminders", "share", "share_decisions"):
            raise HttpError(400, "bad_input",
                            "location mutations are POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        out = location_query(
            action=action, params=q.get("params"), sub=sub,
            scope=str(q.get("scope") or ""),
            shape=str(q.get("shape") or ""),
            point=q.get("point") or "", points=q.get("points") or "",
            lat=q.get("lat"), lon=q.get("lon"),
            radius_m=q.get("radius_m"),
            label=str(q.get("label") or ""),
            ref=str(q.get("ref") or q.get("id") or ""),
            fence=str(q.get("fence") or ""),
            fire_on=str(q.get("fire_on") or ""),
            message=str(q.get("message") or ""),
            chat=str(q.get("chat") or ""), minutes=q.get("minutes"),
            precision=str(q.get("precision") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "location_failed"),
                            str(out.get("error")
                                or "location failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_smarthome(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 134: composed smarthome query over WeMo/Z-Wave +
        # HomeHub organ. GET serves reads; control/discover/hub
        # mutations are POST-only. The owner's per-device enable
        # gate and member confirm tokens stay in the organ.
        from nomorals.tools.smarthome import smarthome_query

        fields = ("action", "op", "device_id", "device", "name",
                  "room", "role", "principal_name", "confirm_token",
                  "dry_run", "value", "sid", "timeout_s", "backend",
                  "limit", "offset")
        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in fields}
            params = {k: v for k, v in body.items()
                      if k in fields}
            q["params"] = params
        else:
            q = {k: request.query.get(k) for k in fields}
            q["params"] = {}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in (
                "status", "home", "actions", "backends", "list",
                "gate", "health", "subscriptions", "events",
                "device"):
            raise HttpError(400, "bad_input",
                            "smarthome control is POST-only")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        value = q.get("value")
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            value = int(value)
        timeout_s = q.get("timeout_s")
        if isinstance(timeout_s, str) and timeout_s.strip().isdigit():
            timeout_s = int(timeout_s)
        out = smarthome_query(
            action=action, params=q.get("params"),
            op=str(q.get("op") or ""),
            device_id=str(q.get("device_id") or q.get("device")
                          or ""),
            name=str(q.get("name") or ""),
            room=str(q.get("room") or ""),
            role=str(q.get("role") or "owner"),
            principal_name=str(q.get("principal_name") or ""),
            confirm_token=str(q.get("confirm_token") or ""),
            dry_run=q.get("dry_run"), value=value,
            sid=str(q.get("sid") or ""), timeout_s=timeout_s,
            backend=str(q.get("backend") or ""),
            limit=numbers["limit"], offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "smarthome_failed"),
                            str(out.get("error")
                                or "smarthome failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_metadata(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 135: composed metadata query over the offline
        # forensics organ. GET serves status/home/formats and
        # source reads; supplied bytes are POST-only (data_b64
        # never rides a query string). Workspace matches the
        # archive handler (<NM_HOME>/workspace).
        import base64
        from types import SimpleNamespace

        from nomorals.tools.metadata import metadata_query

        is_post = request.handler.command == "POST"
        if is_post:
            body = request.json()
            q = {k: body.get(k) for k in
                 ("action", "source", "data_b64", "limit", "offset")}
        else:
            q = {k: request.query.get(k) for k in
                 ("action", "source", "data_b64", "limit", "offset")}
            if q.get("data_b64"):
                raise HttpError(400, "bad_input",
                                "data_b64 is POST-only")
        action = str(q.get("action") or
                     ("inspect" if q.get("source") else "status")
                     ).strip().lower()
        if not is_post and action not in (
                "status", "home", "formats", "inspect", "extract",
                "fields", "hash"):
            raise HttpError(400, "bad_input",
                            f"unknown metadata action {action!r}")
        numbers: dict[str, int] = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                numbers[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        source = q.get("source")
        if source is not None and not isinstance(source, str):
            raise HttpError(400, "bad_input",
                            "source must be a string")
        data = None
        if q.get("data_b64") is not None:
            if not isinstance(q["data_b64"], str):
                raise HttpError(400, "bad_input",
                                "data_b64 must be a base64 string")
            try:
                data = base64.b64decode(q["data_b64"], validate=True)
            except Exception:
                raise HttpError(400, "bad_input",
                                "data_b64 is not valid base64") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(
                workspace_dir=os.path.join(home, "workspace")))
        out = metadata_query(
            action=action, source=source or "", data=data,
            context=context, limit=numbers["limit"],
            offset=numbers["offset"])
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404}.get(
                str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "metadata_failed"),
                            str(out.get("error")
                                or "metadata failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_compress(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 136: composed compress query; GET reads/plan,
        # compress POST-only. Workspace = <NM_HOME>/workspace.
        from types import SimpleNamespace
        from nomorals.tools.compress import compress_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        q = {k: src.get(k) for k in ("action","source","limit","offset","video_crf","video_preset","audio_bitrate")}
        action = str(q.get("action") or ("plan" if q.get("source") else "status")).strip().lower()
        if not is_post and action not in ("status","home","strategies","plan"):
            raise HttpError(400, "bad_input", "compress is POST-only" if action=="compress" else f"unknown compress action {action!r}")
        nums={}
        for name, default in (("limit",20),("offset",0),("video_crf",28)):
            raw=q.get(name)
            if isinstance(raw,bool) or isinstance(raw,float):
                raise HttpError(400,"bad_input",f"{name} must be an integer")
            try: nums[name]=int(raw) if raw not in (None,"") else default
            except (TypeError,ValueError): raise HttpError(400,"bad_input",f"{name} must be an integer") from None
        for name in ("source","video_preset","audio_bitrate"):
            if q.get(name) is not None and not isinstance(q[name],str):
                raise HttpError(400,"bad_input",f"{name} must be a string")
        home=os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context=SimpleNamespace(settings=SimpleNamespace(workspace_dir=os.path.join(home,"workspace")))
        out=compress_query(action=action, source=q.get("source") or "", context=context,
                           limit=nums["limit"], offset=nums["offset"], video_crf=nums["video_crf"],
                           video_preset=q.get("video_preset") or "veryfast",
                           audio_bitrate=q.get("audio_bitrate") or "96k")
        if not out.get("ok"):
            status={"bad_input":400,"not_found":404,"unavailable":503}.get(str(out.get("error_kind")),502)
            raise HttpError(status,str(out.get("error_kind") or "compress_failed"),str(out.get("error") or "compress failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_decoder(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 137: composed decoder query; GET catalogue/limits only,
        # data-bearing actions POST-only so pasted secrets never ride
        # a query string. Workspace = <NM_HOME>/workspace.
        from types import SimpleNamespace
        from nomorals.tools.decoder import decoder_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        keys = ("action","data","path","limit","offset","max_depth",
                "auto_crack","algo","charset","min_len","max_len",
                "max_candidates")
        q = {k: src.get(k) for k in keys}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in ("status","home","decoders","limits"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only (data never rides a query string)"
                            if action in ("identify","analyze","decode","crack")
                            else f"unknown decoder action {action!r}")
        nums = {}
        for name, default in (("limit",20),("offset",0),("max_depth",3),
                              ("min_len",1),("max_len",6),
                              ("max_candidates",800000)):
            raw = q.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        for name in ("data","path","algo","charset"):
            if q.get(name) is not None and not isinstance(q[name], str):
                raise HttpError(400, "bad_input", f"{name} must be a string")
        auto = q.get("auto_crack")
        if auto is not None and not isinstance(auto, bool):
            raise HttpError(400, "bad_input", "auto_crack must be true or false")
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            workspace_dir=os.path.join(home, "workspace")))
        out = decoder_query(action=action, data=q.get("data") or "",
                            path=q.get("path") or "", context=context,
                            auto_crack=auto, algo=q.get("algo") or "",
                            charset=q.get("charset") or "", **nums)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,
                      "unavailable":503}.get(str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind") or "decoder_failed"),
                            str(out.get("error") or "decoder failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_burn_note(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 138: composed burn-note query; GET status/expiries
        # only, everything carrying text/code/password POST-only.
        from nomorals.tools.burn_note import burn_note_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        keys = ("action","text","code","expire","password","note_id",
                "limit","offset")
        q = {k: src.get(k) for k in keys}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action not in ("status","home","expiries"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only (secrets never ride a query string)"
                            if action in ("seal","read","list","purge","burned","sweep")
                            else f"unknown burn_note action {action!r}")
        nums = {}
        for name, default in (("limit",20),("offset",0)):
            raw = q.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        for name in ("text","code","expire","password","note_id"):
            if q.get(name) is not None and not isinstance(q[name], str):
                raise HttpError(400, "bad_input", f"{name} must be a string")
        home = os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")
        out = burn_note_query(action=action, text=q.get("text") or "",
                              code=q.get("code") or "",
                              expire=q.get("expire") or "",
                              password=q.get("password") or "",
                              note_id=q.get("note_id") or "",
                              home=home, **nums)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,
                      "unavailable":503}.get(str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind") or "burn_note_failed"),
                            str(out.get("error") or "burn note failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_helpdesk(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 139: composed helpdesk query; all actions read-only.
        from nomorals.tools.helpdesk import helpdesk_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        keys = ("action", "query", "kind", "group", "chat_key",
                "public_only", "platform", "limit", "offset")
        q = {k: src.get(k) for k in keys}
        action = str(q.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        for name in ("query", "kind", "group", "chat_key",
                     "platform"):
            if q.get(name) is not None and \
                    not isinstance(q[name], str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
        raw_pub = q.get("public_only")
        if isinstance(raw_pub, bool):
            public_only = raw_pub
        elif raw_pub in (None, "", "false", "0", "no"):
            public_only = False
        elif raw_pub in ("true", "1", "yes"):
            public_only = True
        else:
            raise HttpError(400, "bad_input",
                            "public_only must be a boolean")
        home = os.environ.get("NM_HOME") or \
            os.path.expanduser("~/.nomorals")
        out = helpdesk_query(
            action=action, query=q.get("query") or "",
            kind=q.get("kind") or "", group=q.get("group") or "",
            chat_key=q.get("chat_key") or "",
            public_only=public_only,
            platform=q.get("platform") or "", home=home, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "helpdesk_failed"),
                            str(out.get("error")
                                or "helpdesk failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_git(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 140: composed git query; GET reads, writes POST-only.
        from nomorals.tools.git import git_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        keys = ("action", "repo", "ref", "paths", "message",
                "remote", "branch", "path", "limit", "offset")
        q = {k: src.get(k) for k in keys}
        action = str(q.get("action") or "status").strip().lower()
        if not is_post and action in ("commit", "push", "stash",
                                      "restore"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = q.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        for name in ("repo", "ref", "message", "remote", "branch",
                     "path"):
            if q.get(name) is not None and \
                    not isinstance(q[name], str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
        raw_paths = q.get("paths")
        if raw_paths is None or raw_paths == "":
            paths = None
        elif isinstance(raw_paths, str):
            paths = [p for p in raw_paths.split(",") if p.strip()]
        elif isinstance(raw_paths, list) and all(
                isinstance(p, str) for p in raw_paths):
            paths = raw_paths
        else:
            raise HttpError(400, "bad_input",
                            "paths must be a list of strings")
        out = git_query(
            action=action, repo=q.get("repo") or None,
            ref=q.get("ref") or "", paths=paths,
            message=q.get("message") or "",
            remote=q.get("remote") or "origin",
            branch=q.get("branch") or "",
            path=q.get("path") or "", **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "git_failed"),
                            str(out.get("error")
                                or "git failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_hardware(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 141: composed hardware query; GET reads, capture
        # probe (frames>0) POST-only.
        from nomorals.tools.hardware import hardware_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("frames", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        if not is_post and action == "probe" and nums["frames"] > 0:
            raise HttpError(400, "bad_input",
                            "probe with frames>0 is POST-only")
        out = hardware_query(action=action, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "hardware_failed"),
                            str(out.get("error")
                                or "hardware failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_bench(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 142: composed bench query; GET reads, measured
        # speed proofs POST-only.
        from nomorals.tools.bench import bench_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        if not is_post and action in ("speed_proofs", "dept-speed",
                                      "dept_speed", "speed-proof",
                                      "speed"):
            raise HttpError(400, "bad_input",
                            "speed_proofs is POST-only")
        out = bench_query(action=action, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "bench_failed"),
                            str(out.get("error")
                                or "bench failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_installed_apps(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 143: composed installed-apps query; GET reads, host
        # actions (refresh/launch/focus/kill) POST-only.
        from nomorals.tools.installed_apps import installed_apps_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        bools = {}
        for name in ("include_hidden", "force"):
            raw = src.get(name, False)
            if isinstance(raw, bool):
                bools[name] = raw
            elif isinstance(raw, str) and raw.strip().lower() in (
                    "true", "1", "yes", "false", "0", "no", ""):
                bools[name] = raw.strip().lower() in ("true", "1", "yes")
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        if not is_post and action in ("refresh", "launch", "focus",
                                      "kill"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        out = installed_apps_query(
            action=action, query=str(src.get("query") or ""),
            name=str(src.get("name") or ""),
            target=str(src.get("target") or ""),
            source=str(src.get("source") or ""),
            session=str(src.get("session") or ""),
            args=src.get("args"), **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "installed_apps_failed"),
                            str(out.get("error")
                                or "installed-apps failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_i18n(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 145: composed i18n query; GET reads, batch POST-only.
        from nomorals.tools.i18n import i18n_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        if not is_post and action == "batch":
            raise HttpError(400, "bad_input", "batch is POST-only")
        def _num(name):
            raw = src.get(name)
            if raw in (None, ""):
                return None
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                return float(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        value = src.get("value")
        if action == "format" and str(src.get("kind") or "number") != "date":
            value = _num("value")
        decimals = src.get("decimals")
        if decimals not in (None, ""):
            if isinstance(decimals, bool) or isinstance(decimals, float):
                raise HttpError(400, "bad_input",
                                "decimals must be an integer")
            try:
                decimals = int(decimals)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "decimals must be an integer") from None
        else:
            decimals = None
        workers = src.get("workers")
        if workers not in (None, ""):
            if isinstance(workers, bool) or isinstance(workers, float):
                raise HttpError(400, "bad_input",
                                "workers must be an integer")
            try:
                workers = int(workers)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "workers must be an integer") from None
        else:
            workers = None
        out = i18n_query(
            action=action, key=str(src.get("key") or ""),
            locale=str(src.get("locale") or ""),
            count=_num("count"),
            params=src.get("params") if is_post else None,
            kind=str(src.get("kind") or "number"), value=value,
            currency=str(src.get("currency") or ""),
            style=str(src.get("style") or ""), decimals=decimals,
            pack=str(src.get("pack") or ""),
            keys=src.get("keys") if is_post else None,
            jobs=src.get("jobs") if is_post else None,
            workers=workers, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "i18n_failed"),
                            str(out.get("error")
                                or "i18n failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_characters(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 146: composed characters query; GET reads, writes POST-only.
        from nomorals.tools.characters import characters_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0), ("n", 1)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        if not is_post and action in ("talk", "direct", "scene",
                                      "podcast", "create"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        out = characters_query(
            action=action, target=str(src.get("target") or ""),
            text=str(src.get("text") or ""), **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "characters_failed"),
                            str(out.get("error")
                                or "characters failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_software(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 147: composed software query; GET catalogue reads,
        # live refresh (fetch+merge) POST-only. Organ home is
        # NM_HOME so endpoint, brain tool and /alternatives share
        # one catalogue.
        from types import SimpleNamespace

        from nomorals.tools.software import software_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        raw_open = src.get("open_source")
        if isinstance(raw_open, str):
            open_source = {"true": True, "false": False}.get(
                raw_open.strip().lower(), raw_open)
        else:
            open_source = raw_open
        if not is_post and action == "refresh":
            raise HttpError(400, "bad_input",
                            "refresh is POST-only")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        out = software_query(
            action=action, target=str(src.get("target") or ""),
            platform=str(src.get("platform") or ""),
            license_tier=str(src.get("license_tier") or ""),
            category=str(src.get("category") or ""),
            open_source=open_source, context=context, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "software_failed"),
                            str(out.get("error")
                                or "software failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_recruitment(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 148: composed recruitment query; GET reads, every
        # write (add/intake/stage/note/scrape/retier/remove)
        # POST-only.  Organ home is NM_HOME so endpoint, brain tool
        # and /recruit share one store.
        from types import SimpleNamespace

        from nomorals.tools.recruitment import recruitment_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        floats = {}
        for name in ("min_years", "years"):
            raw = src.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                floats[name] = float(raw) if raw not in (None, "") \
                    else None
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        if not is_post and action in (
                "add", "candidate", "stage", "note", "scrape",
                "scrape-all", "retier", "remove-candidate"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home))
        text = {name: str(src.get(name) or "") for name in (
            "vacancy", "candidate", "title", "employer",
            "source_url", "source_kind", "skills", "deadline",
            "location", "name", "email", "phone", "cv", "stage",
            "note", "query", "tier", "vacancy_status")}
        out = recruitment_query(action=action, context=context,
                                **text, **floats, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "recruitment_failed"),
                            str(out.get("error")
                                or "recruitment failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_backup(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 149: composed backup query; GET reads, every write
        # (now/drill/vacuum/prune) POST-only.  Settings home is
        # NM_HOME so endpoint, brain tools and /backup share one
        # backup dir and database.
        from types import SimpleNamespace

        from nomorals.core.config import Settings
        from nomorals.tools.backup import backup_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        bools = {}
        for name, default in (("full", False), ("dry_run", True)):
            raw = src.get(name)
            if raw in (None, ""):
                bools[name] = default
            elif isinstance(raw, bool):
                bools[name] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        if not is_post and action in (
                "now", "drill", "vacuum", "prune"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=Settings(home=home))
        text = {name: str(src.get(name) or "") for name in (
            "system", "backup_id")}
        label = str(src.get("label") or "manual")
        out = backup_query(action=action, context=context,
                           label=label, **text, **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "backup_failed"),
                            str(out.get("error")
                                or "backup failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_scheduling(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 150: composed scheduling query; GET reads, every
        # write (add/reminder/cancel/pause/resume/run_now/update/
        # revive/snooze) POST-only. Settings home is NM_HOME so
        # endpoint, brain tools and /schedule share one
        # schedule_jobs table; reads never create the database.
        from types import SimpleNamespace

        from nomorals.core.config import Settings
        from nomorals.tools.scheduling import scheduling_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("n", 5), ("max_retries", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        floats = {}
        for name, default in (("retry_delay", 60.0),
                              ("run_timeout_s", 0.0),
                              ("minutes", 15.0)):
            raw = src.get(name)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number")
            try:
                floats[name] = float(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be a number") from None
        bools = {}
        for name in ("heavy", "routine", "consume",
                     "include_disabled"):
            raw = src.get(name)
            if raw in (None, ""):
                bools[name] = False
            elif isinstance(raw, bool):
                bools[name] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        if not is_post and action in (
                "add", "reminder", "cancel", "pause", "resume",
                "run_now", "update", "revive", "snooze"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=Settings(home=home))
        text = {name: str(src.get(name) or "") for name in (
            "ref", "filter", "name", "spec", "text", "tool",
            "command", "timezone", "blackout_dates", "when",
            "enable_missed")}
        defaults = {"state": "all", "payload_kind": "message",
                    "depends_policy": "all_ok",
                    "backoff": "exponential",
                    "missed_fire_policy": "fire_now",
                    "overlap_policy": "concurrent",
                    "alert_on": "exhaustion"}
        for name, default in defaults.items():
            text[name] = str(src.get(name) or default)
        depends_on = src.get("depends_on") or ""
        if not isinstance(depends_on, (str, list)):
            raise HttpError(400, "bad_input",
                            "depends_on must be a string or list")
        out = scheduling_query(
            action=action, context=context, depends_on=depends_on,
            args=src.get("args"), fields=src.get("fields"),
            **text, **bools, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "scheduling_failed"),
                            str(out.get("error")
                                or "scheduling failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_watchtower(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 151: composed watchtower query; GET reads, every
        # write (watch/unwatch/check — check probes live) POST-only.
        # Settings home is NM_HOME so endpoint and brain tool share
        # one watchtower store.
        from types import SimpleNamespace

        from nomorals.core.config import Settings
        from nomorals.tools.watchtower import watchtower_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        bools = {}
        for name in ("critical", "critical_only", "active_only"):
            raw = src.get(name)
            if raw in (None, ""):
                bools[name] = False
            elif isinstance(raw, bool):
                bools[name] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        if not is_post and action in ("watch", "unwatch", "check"):
            raise HttpError(400, "bad_input",
                            f"{action} is POST-only")
        signals = src.get("signals")
        if signals is not None and not isinstance(signals, list):
            raise HttpError(400, "bad_input",
                            "signals must be a list")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=Settings(home=home))
        text = {name: str(src.get(name) or "") for name in (
            "name", "url", "kind", "state", "note")}
        out = watchtower_query(
            action=action, context=context, signals=signals,
            **text, **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "watchtower_failed"),
                            str(out.get("error")
                                or "watchtower failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_filesystem(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 152: composed filesystem query; GET metadata reads
        # only, content reads + writes + delete POST-only so file
        # content never rides a query string. Workspace is
        # <NM_HOME>/workspace (compress precedent), safe_path
        # containment unchanged, delete refused naming the
        # biometric confirm gate.
        from types import SimpleNamespace

        from nomorals.tools.filesystem import filesystem_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        get_reads = ("status", "home", "actions", "list", "glob",
                     "info", "hash", "search")
        post_only = ("read", "read_range", "write", "mkdir",
                     "copy", "move", "delete")
        if not is_post and action not in get_reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only (file content never rides "
                "a query string)" if action in post_only
                else f"unknown filesystem action {action!r}")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("byte_offset", 0),
                              ("length", 64 * 1024),
                              ("start_line", None),
                              ("line_count", None),
                              ("max_bytes", None),
                              ("max_write_bytes", None)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        bools = {}
        for name, default in (("recursive", False),
                              ("append", False),
                              ("overwrite", False),
                              ("parents", True),
                              ("regex", False),
                              ("case_sensitive", True)):
            raw = src.get(name)
            if raw in (None, ""):
                bools[name] = default
            elif isinstance(raw, bool):
                bools[name] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        text = {}
        for name in ("path", "source", "destination", "pattern",
                     "glob", "algorithm", "encoding"):
            raw = src.get(name)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
            text[name] = raw or ""
        content = src.get("content") if is_post else None
        if content is not None and not isinstance(content, str):
            raise HttpError(400, "bad_input",
                            "content must be a string")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            workspace_dir=os.path.join(home, "workspace")))
        out = filesystem_query(
            action=action, context=context, content=content,
            algorithm=text.pop("algorithm") or "sha256",
            encoding=text.pop("encoding") or "utf-8",
            glob=text.pop("glob") or "*",
            **text, **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "filesystem_failed"),
                            str(out.get("error")
                                or "filesystem failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_snapshot(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 153: composed snapshot query; GET receipt reads,
        # capture/seed/cite-text/prune/retention POST-only.
        # Home is NM_HOME, same store brain/chat read.
        from nomorals.tools.snapshot import snapshot_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        get_reads = ("status", "home", "actions", "sources",
                     "kinds", "list", "show", "verify")
        post_only = ("capture", "seed", "cite", "prune",
                     "retention")
        if not is_post and action not in get_reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in post_only
                else f"unknown snapshot action {action!r}")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("days", None)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        raw_dry = src.get("dry_run")
        if raw_dry in (None, ""):
            dry_run = False
        elif isinstance(raw_dry, bool):
            dry_run = raw_dry
        elif str(raw_dry).strip().lower() in ("true", "1", "yes"):
            dry_run = True
        elif str(raw_dry).strip().lower() in ("false", "0", "no"):
            dry_run = False
        else:
            raise HttpError(400, "bad_input",
                            "dry_run must be a boolean")
        text = {}
        for name in ("url", "source", "ref", "kind"):
            raw = src.get(name)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
            text[name] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = snapshot_query(action=action, home=home,
                             dry_run=dry_run, **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "integrity": 409,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "snapshot_failed"),
                            str(out.get("error")
                                or "snapshot failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_giftcard(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 154: composed giftcard query; GET catalogue only,
        # card numbers/scanlines/photo text POST-only.
        from nomorals.tools.giftcard import giftcard_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        get_reads = ("status", "home", "actions", "symbologies",
                     "limits")
        post_only = ("analyze", "recover", "scanline", "verify",
                     "encode", "photo_text", "photo")
        if not is_post and action not in get_reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in post_only
                else f"unknown giftcard action {action!r}")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("unknown_start", -1),
                              ("unknown_end", -1),
                              ("max_symbols", 3),
                              ("max_candidates", 5000)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        text = {}
        for name in ("data", "number", "known", "text", "url",
                     "alphabet"):
            raw = src.get(name)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
            text[name] = raw or ""
        out = giftcard_query(action=action, **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "giftcard_failed"),
                            str(out.get("error")
                                or "giftcard failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_accounts(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 155: composed accounts query; GET catalogue/status/
        # department only, usernames/identity/writes POST-only.
        # The database opens via factory after validation, so a
        # bad request never touches the store.
        from nomorals.tools.accounts import accounts_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        get_reads = ("status", "home", "actions", "limits",
                     "department")
        post_only = ("list", "health", "default", "profiles",
                     "profile", "identity", "pending", "create",
                     "resume", "cancel", "rotate", "deactivate",
                     "delete")
        if not is_post and action not in get_reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in post_only
                else f"unknown accounts action {action!r}")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0),
                              ("length", 32)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        bools = {}
        for name, default in (("confirm", False), ("clear", False),
                              ("probe", False),
                              ("active_only", True)):
            raw = src.get(name)
            if raw in (None, ""):
                bools[name] = default
            elif isinstance(raw, bool):
                bools[name] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name} must be a boolean")
        text = {}
        for name in ("service", "username", "tag", "email", "name",
                     "phone", "note", "sub_action"):
            raw = src.get(name)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
            text[name] = raw or ("health" if name == "sub_action"
                                 else "")
        raw_id = src.get("checkpoint_id", src.get("id"))
        if raw_id is not None and not isinstance(raw_id, str):
            raise HttpError(400, "bad_input",
                            "checkpoint_id must be a string")

        def _context() -> Any:
            from types import SimpleNamespace

            from nomorals.core.config import Settings
            from nomorals.storage.db import Database
            home = os.environ.get("NM_HOME") or os.path.expanduser(
                "~/.nomorals")
            return SimpleNamespace(
                db=Database(os.path.join(home, "nomorals.db")),
                settings=Settings(home=home))

        out = accounts_query(action=action, context_factory=_context,
                             checkpoint_id=raw_id or "",
                             **text, **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "accounts_failed"),
                            str(out.get("error")
                                or "accounts failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_pulses(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 156: composed pulses query; GET reads, adopt
        # POST-only with confirm=true.
        from nomorals.tools.pulses import pulses_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "slots", "schedule",
                 "confirm", "drift", "fire", "adopted")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                "adopt is POST-only" if action == "adopt"
                else f"unknown pulses action {action!r}")
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        raw_confirm = src.get("confirm")
        if raw_confirm in (None, ""):
            confirm = False
        elif isinstance(raw_confirm, bool):
            confirm = raw_confirm
        elif str(raw_confirm).strip().lower() in ("true", "1", "yes"):
            confirm = True
        elif str(raw_confirm).strip().lower() in ("false", "0", "no"):
            confirm = False
        else:
            raise HttpError(400, "bad_input",
                            "confirm must be a boolean")
        text = {}
        for name in ("timezone", "slot", "on_date", "before",
                     "after"):
            raw = src.get(name)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
            text[name] = raw or ""
        from types import SimpleNamespace

        from nomorals.core.config import Settings
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=Settings(home=home))
        out = pulses_query(action=action, context=context,
                           home=home, confirm=confirm,
                           **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "pulses_failed"),
                            str(out.get("error")
                                or "pulses failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_macros(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 157: composed macros query; GET reads, recording /
        # replay / delete / import POST-only, delete confirm=true.
        from nomorals.tools.macros import macros_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "list", "show",
                 "export", "recording")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "start", "step", "checkpoint", "stop", "continue",
                    "run", "delete", "import")
                else f"unknown macros action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_confirm = src.get("confirm")
        if raw_confirm in (None, ""):
            confirm = False
        elif isinstance(raw_confirm, bool):
            confirm = raw_confirm
        elif str(raw_confirm).strip().lower() in ("true", "1", "yes"):
            confirm = True
        elif str(raw_confirm).strip().lower() in ("false", "0", "no"):
            confirm = False
        else:
            raise HttpError(400, "bad_input",
                            "confirm must be a boolean")
        text = {}
        for name_ in ("name", "description", "tool", "text", "format",
                      "expect_contains"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["format"]:
            text["format"] = "json"
        args = src.get("args")
        if args is not None and not isinstance(args, dict):
            raise HttpError(400, "bad_input", "args must be an object")
        overrides = src.get("overrides") or ""
        if not isinstance(overrides, (str, dict)):
            raise HttpError(400, "bad_input",
                            "overrides must be an object or JSON")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = macros_query(action=action, home=home, args=args,
                           overrides=overrides, confirm=confirm,
                           **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "macros_failed"),
                            str(out.get("error")
                                or "macros failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_regex_lab(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 158: composed regex-lab query; GET catalogue/session
        # reads only, pattern/text-bearing actions POST-only.
        from nomorals.tools.regex_lab import regex_lab_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "flavours",
                 "languages", "sessions", "show")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "explain", "match", "substitute", "test",
                    "trace", "code", "verify", "generate",
                    "session", "link")
                else f"unknown regex-lab action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("budget", 10000)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("flavour", "flags", "description", "lang",
                      "code_lang", "code", "session_id", "link"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["flavour"]:
            text["flavour"] = "python"
        if not text["lang"]:
            text["lang"] = "python"
        # None means "not given" so an empty pattern/text stays valid.
        optional = {}
        for name_ in ("pattern", "text", "replacement",
                      "trace_text"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            optional[name_] = raw
        lists = {}
        for name_ in ("texts", "positives", "negatives", "tests",
                      "expected"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, list):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a list")
            lists[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = regex_lab_query(action=action, home=home,
                              **optional, **lists, **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "regex_lab_failed"),
                            str(out.get("error")
                                or "regex lab failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_wordcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 159: composed wordcraft query; GET reads, document
        # writes POST-only, paths confined to <NM_HOME>/workspace.
        from nomorals.tools.wordcraft import wordcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "inspect",
                 "paragraphs", "outline", "tables", "styles",
                 "parts", "text", "parity", "attribution")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "create", "replace", "style", "add", "table",
                    "metadata")
                else f"unknown wordcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("para", 0), ("run", 0),
                               ("size", 0), ("level", 1)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("source", "output", "text", "new_text",
                      "color", "style_name", "kind", "title",
                      "author"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["kind"]:
            text["kind"] = "paragraph"
        bools = {}
        for name_ in ("first_only", "ordered"):
            raw = src.get(name_)
            if raw is None:
                bools[name_] = False
            elif isinstance(raw, bool):
                bools[name_] = raw
            elif isinstance(raw, str) and raw.lower() in (
                    "true", "false"):
                bools[name_] = raw.lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        for name_ in ("bold", "italic"):
            raw = src.get(name_)
            if raw is None or raw == "":
                bools[name_] = None
            elif isinstance(raw, bool):
                bools[name_] = raw
            elif isinstance(raw, str) and raw.lower() in (
                    "true", "false"):
                bools[name_] = raw.lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        lists = {}
        for name_ in ("headers", "rows"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, (str, list)):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string or list")
            lists[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = wordcraft_query(action=action, home=home,
                              **text, **bools, **lists, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "wordcraft_failed"),
                            str(out.get("error")
                                or "wordcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_deckcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 160: composed deckcraft query; GET reads, deck
        # writes/render POST-only, paths confined to workspace.
        from nomorals.tools.deckcraft import deckcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "layouts",
                 "inspect", "slides", "shapes", "notes", "tables",
                 "images", "parts", "text", "parity", "attribution")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "create", "replace", "style", "add", "table",
                    "image", "set_notes", "render", "reorder",
                    "remove", "metadata")
                else f"unknown deckcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("slide", 0), ("shape", 0),
                               ("para", 0), ("run", 0),
                               ("size", 0), ("to", 0),
                               ("width", 960)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("source", "output", "image", "text",
                      "new_text", "color", "kind", "layout",
                      "title", "author"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["kind"]:
            text["kind"] = "slide"
        if not text["layout"]:
            text["layout"] = "content"
        bools = {}
        raw = src.get("first_only")
        if raw is None:
            bools["first_only"] = False
        elif isinstance(raw, bool):
            bools["first_only"] = raw
        elif isinstance(raw, str) and raw.lower() in (
                "true", "false"):
            bools["first_only"] = raw.lower() == "true"
        else:
            raise HttpError(400, "bad_input",
                            "first_only must be a boolean")
        for name_ in ("bold", "italic"):
            raw = src.get(name_)
            if raw is None or raw == "":
                bools[name_] = None
            elif isinstance(raw, bool):
                bools[name_] = raw
            elif isinstance(raw, str) and raw.lower() in (
                    "true", "false"):
                bools[name_] = raw.lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        lists = {}
        for name_ in ("headers", "rows"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, (str, list)):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string or list")
            lists[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = deckcraft_query(action=action, home=home,
                              **text, **bools, **lists, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "deckcraft_failed"),
                            str(out.get("error")
                                or "deckcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_cadcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 161: composed cadcraft query; GET reads, drawing
        # writes/render POST-only, paths confined to workspace.
        from nomorals.tools.cadcraft import cadcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds",
                 "constraints", "commands", "inspect", "entities",
                 "layers", "blocks", "text", "dof", "parity",
                 "attribution")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "create", "add", "move", "rotate", "scale",
                    "constrain", "solve", "dimension", "draft",
                    "render", "import", "export")
                else f"unknown cadcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("render_width", 800),
                               ("render_height", 600)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_, default in (("x", 0.0), ("y", 0.0),
                               ("width", 0.0), ("height", 0.0),
                               ("radius", 0.0), ("dx", 0.0),
                               ("dy", 0.0), ("angle", 0.0),
                               ("factor", 1.0)):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        raw_value = src.get("value")
        if raw_value in (None, ""):
            floats["value"] = None
        elif isinstance(raw_value, bool):
            raise HttpError(400, "bad_input",
                            "value must be a number")
        else:
            try:
                floats["value"] = float(raw_value)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "value must be a number") from None
        text = {}
        for name_ in ("source", "output", "kind", "text", "node",
                      "command", "title"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["kind"]:
            text["kind"] = "line"
        nodes = src.get("nodes")
        if nodes is not None and not isinstance(nodes, (str, list)):
            raise HttpError(400, "bad_input",
                            "nodes must be a string or list")
        params = src.get("params")
        if params is not None and not isinstance(params, dict):
            raise HttpError(400, "bad_input",
                            "params must be an object")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = cadcraft_query(action=action, home=home, nodes=nodes,
                             params=params, **text, **floats, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "cadcraft_failed"),
                            str(out.get("error")
                                or "cadcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_songrecon(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 162: composed songrecon query; GET reads only,
        # audio-bearing actions POST-only, workspace-confined.
        from nomorals.tools.songrecon import songrecon_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "stages", "catalog")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in (
                    "identify", "match", "lineage", "enroll")
                else f"unknown songrecon action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("audio", "title", "artist"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = songrecon_query(action=action, home=home,
                              **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "songrecon_failed"),
                            str(out.get("error")
                                or "songrecon failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_soundcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 163: composed soundcraft query; GET reads only,
        # writes/plugin/realtime POST-only, workspace-confined.
        from nomorals.tools.soundcraft import soundcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "hosts",
                 "inspect", "buses", "sources", "mix", "parity",
                 "attribution")
        writes = ("create", "add", "set", "automate", "plugin",
                  "render", "realtime")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown soundcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("track", 0), ("node", 0),
                               ("bus", 0), ("start", 0),
                               ("duration", 0), ("pitch", 69)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_, default in (("velocity", 0.8), ("value", 0.0)):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("path", "output", "title", "kind", "name",
                      "source", "param", "points", "host", "target"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["param"]:
            text["param"] = "gain_db"
        if not text["host"]:
            text["host"] = "clap"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = soundcraft_query(action=action, home=home,
                               **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "soundcraft_failed"),
                            str(out.get("error")
                                or "soundcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_anicraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 164: composed anicraft query; GET reads only,
        # writes/play/suggest POST-only, workspace-confined.
        from nomorals.tools.anicraft import anicraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "formats",
                 "presets", "easings", "inspect", "layers",
                 "scenes", "symbols", "library", "parity",
                 "attribution")
        writes = ("create", "add", "tween", "set", "play",
                  "render", "publish", "preset", "suggest",
                  "import", "export")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown anicraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("node", 0), ("frame", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_ in ("x", "y", "amount"):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) if raw not in (None, "") \
                    else 0.0
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("path", "output", "title", "kind", "value",
                      "command"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        flag = src.get("flag", True)
        if isinstance(flag, str):
            flag = flag.strip().lower() not in ("false", "0", "no")
        if not isinstance(flag, bool):
            raise HttpError(400, "bad_input",
                            "flag must be a boolean")
        params = src.get("params")
        if params is not None and not isinstance(params, dict):
            raise HttpError(400, "bad_input",
                            "params must be an object")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = anicraft_query(action=action, home=home, flag=flag,
                             params=params, **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "anicraft_failed"),
                            str(out.get("error")
                                or "anicraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_vectorcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 165: composed vectorcraft query; GET reads only,
        # writes POST-only, workspace-confined.
        from nomorals.tools.vectorcraft import vectorcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "ops",
                 "inspect", "layers", "nodes", "gradients",
                 "parity", "attribution")
        writes = ("create", "add", "style", "transform", "group",
                  "boolean", "render")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown vectorcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_ in ("x", "y", "width", "height", "r", "dx", "dy",
                      "rotate", "scale", "stroke_width"):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) if raw not in (None, "") \
                    else 0.0
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        raw_opacity = src.get("opacity")
        if isinstance(raw_opacity, bool):
            raise HttpError(400, "bad_input",
                            "opacity must be a number")
        try:
            floats["opacity"] = float(raw_opacity) \
                if raw_opacity not in (None, "") else -1.0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "opacity must be a number") from None
        text = {}
        for name_ in ("path", "output", "title", "kind", "op",
                      "node", "nodes", "a", "b", "text", "d",
                      "fill", "stroke", "name"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["op"]:
            text["op"] = "union"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = vectorcraft_query(action=action, home=home,
                                **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "vectorcraft_failed"),
                            str(out.get("error")
                                or "vectorcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_designcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 166: composed designcraft query; GET reads only,
        # writes POST-only, workspace-confined.
        from nomorals.tools.designcraft import designcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "kinds", "axes",
                 "inspect", "pages", "items", "layers", "swatches",
                 "stories", "parity", "attribution")
        writes = ("create", "add", "style", "move", "resize",
                  "group", "layout", "render", "guides")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown designcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_ in ("x", "y", "width", "height", "position",
                      "scale"):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) if raw not in (None, "") \
                    else 0.0
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        raw_opacity = src.get("opacity")
        if isinstance(raw_opacity, bool):
            raise HttpError(400, "bad_input",
                            "opacity must be a number")
        try:
            floats["opacity"] = float(raw_opacity) \
                if raw_opacity not in (None, "") else -1.0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "opacity must be a number") from None
        text = {}
        for name_ in ("path", "output", "page", "kind", "node",
                      "nodes", "name", "title", "text", "fill",
                      "stroke", "axis"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["axis"]:
            text["axis"] = "vertical"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = designcraft_query(action=action, home=home,
                                **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "designcraft_failed"),
                            str(out.get("error")
                                or "designcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_legacy(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 285: composed legacy query; GET catalog reads
        # only, content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.legacy.query import (
            GET_READS, legacy_is_write, legacy_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'will', 'watch', 'days', 'today', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if legacy_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"legacy {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['days', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['days', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = legacy_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "legacy_failed"), str(out.get("error") or "legacy failed")[:400])
        return 200, "application/json", _json_bytes(_legacy_public(out, include_content=is_post))

    def h_devon_builders_proxy(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 286: composed builders_proxy query; GET catalog
        # reads only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.builders_proxy.query import (
            GET_READS, builders_proxy_is_write,
            builders_proxy_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'path', 'prefix', 'domain', 'backend', 'listen', 'routes', 'deployment', 'failures', 'threshold', 'cooldown_s', 'tls', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if builders_proxy_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"builders_proxy {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['failures', None], ['threshold', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms', 'cooldown_s']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['failures', None], ['threshold', None]]} - set(['latency_ms', 'cooldown_s']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = builders_proxy_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "builders_proxy_failed"), str(out.get("error") or "builders_proxy failed")[:400])
        return 200, "application/json", _json_bytes(_builders_proxy_public(out, include_content=is_post))

    def h_devon_native(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 287: composed native query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.native.query import (
            GET_READS, native_is_write, native_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'slot', 'vector', 'vectors', 'matrix', 'queries', 'pairs', 'words', 'merges', 'texts', 'k', 'n', 'dim', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if native_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"native {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['k', None], ['n', None], ['dim', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['k', None], ['n', None], ['dim', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = native_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "native_failed"), str(out.get("error") or "native failed")[:400])
        return 200, "application/json", _json_bytes(_native_public(out, include_content=is_post))

    def h_devon_computer(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 288: composed computer query; GET catalog reads
        # only, session/content/writes POST-only, tenant+owner
        # fail-closed, owner gate preserved, nothing faked.
        from types import SimpleNamespace
        from nomorals.computer.query import (
            GET_READS, computer_is_write, computer_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'session', 'kind', 'goal', 'mission', 'profile_kind', 'state', 'mode', 'event', 'site', 'args', 'success', 'latency_ms', 'workers', 'max_steps', 'items', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if computer_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"computer {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['max_steps', None], ['items', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['max_steps', None], ['items', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = computer_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "computer_failed"), str(out.get("error") or "computer failed")[:400])
        return 200, "application/json", _json_bytes(_computer_public(out, include_content=is_post))

    def h_devon_codews(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 289: composed codews query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.codews.query import (
            GET_READS, codews_is_write, codews_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'operation', 'format_in', 'format_out', 'diff', 'command_text', 'profile_kind', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if codews_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"codews {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = codews_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "codews_failed"), str(out.get("error") or "codews failed")[:400])
        return 200, "application/json", _json_bytes(_codews_public(out, include_content=is_post))

    def h_devon_health(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 290: composed health query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.health.query import (
            GET_READS, health_is_write, health_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'unit', 'level', 'goal', 'equipment', 'weeks', 'score', 'width', 'hours', 'need', 'recent_avg_hours', 'workouts_48h', 'debt_nights', 'sleep_hours', 'hrv_ratio', 'rhr_delta_bpm', 'hard_sessions_7d', 'values', 'points', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if health_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"health {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['weeks', None], ['width', None], ['workouts_48h', None], ['debt_nights', None], ['hard_sessions_7d', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['weeks', None], ['width', None], ['workouts_48h', None], ['debt_nights', None], ['hard_sessions_7d', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = health_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "health_failed"), str(out.get("error") or "health failed")[:400])
        return 200, "application/json", _json_bytes(_health_public(out, include_content=is_post))

    def h_devon_learn(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 291: composed learn query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.learn.query import (
            GET_READS, learn_is_write, learn_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['text', 'args', 'contains', 'query', 'name', 'detail', 'expected', 'rating', 'reps', 'score', 'stability', 'difficulty', 'success', 'latency_ms', 'workers', 'home', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset', 'action'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if learn_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"learn {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['rating', None], ['reps', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['score', 'stability', 'difficulty', 'latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['rating', None], ['reps', None]]} - set(['score', 'stability', 'difficulty', 'latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = learn_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "learn_failed"), str(out.get("error") or "learn failed")[:400])
        return 200, "application/json", _json_bytes(_learn_public(out, include_content=is_post))

    def h_devon_training(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 292: composed training query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.training.query import (
            GET_READS, training_is_write, training_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['text', 'args', 'contains', 'query', 'name', 'detail', 'backend', 'judge_total', 'passed', 'total', 'steps', 'train_loss', 'eval_loss', 'perplexity', 'judge_score', 'success', 'latency_ms', 'workers', 'home', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset', 'action'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if training_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"training {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['judge_total', None], ['passed', None], ['total', None], ['steps', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['train_loss', 'eval_loss', 'perplexity', 'judge_score', 'latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['judge_total', None], ['passed', None], ['total', None], ['steps', None]]} - set(['train_loss', 'eval_loss', 'perplexity', 'judge_score', 'latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = training_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "training_failed"), str(out.get("error") or "training failed")[:400])
        return 200, "application/json", _json_bytes(_training_public(out, include_content=is_post))

    def h_devon_agency(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 293: composed agency query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.agency.query import (
            GET_READS, agency_is_write, agency_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['text', 'args', 'contains', 'query', 'name', 'detail', 'unanswered', 'promised_replies', 'milestones', 'competing_commitments', 'advertised_payout', 'win_probability', 'costs', 'hours', 'discount_pct', 'price', 'landed_price', 'historical_low', 'needed', 'fresh', 'variant_matches', 'stop_signal', 'cadence_ok', 'success', 'latency_ms', 'workers', 'home', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset', 'action'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if agency_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"agency {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['unanswered', None], ['promised_replies', None], ['milestones', None], ['competing_commitments', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['advertised_payout', 'win_probability', 'costs', 'hours', 'discount_pct', 'price', 'landed_price', 'historical_low', 'latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['unanswered', None], ['promised_replies', None], ['milestones', None], ['competing_commitments', None]]} - set(['advertised_payout', 'win_probability', 'costs', 'hours', 'discount_pct', 'price', 'landed_price', 'historical_low', 'latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = agency_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "agency_failed"), str(out.get("error") or "agency failed")[:400])
        return 200, "application/json", _json_bytes(_agency_public(out, include_content=is_post))

    def h_devon_builders(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 294: composed builders query; GET catalog reads
        # only, content/writes POST-only, tenant+owner
        # fail-closed.
        from types import SimpleNamespace
        from nomorals.builders.query import (
            GET_READS, builders_is_write, builders_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['text', 'args', 'contains', 'query', 'name', 'detail', 'kind', 'style', 'width', 'success', 'latency_ms', 'workers', 'home', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset', 'action'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action", "limit", "offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if builders_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"builders {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['width', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n, _ in [['limit', 20], ['offset', 0], ['workers', None], ['width', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = builders_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "builders_failed"), str(out.get("error") or "builders failed")[:400])
        return 200, "application/json", _json_bytes(_builders_public(out, include_content=is_post))

    def h_devon_craftfonts(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 167: composed craftfonts query; GET reads only,
        # writes POST-only, workspace-confined.
        from nomorals.tools.craftfonts import craftfonts_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "tables", "scripts",
                 "catalog", "families", "faces", "for_script",
                 "installed", "check", "load", "health", "parity",
                 "attribution")
        writes = ("install", "bundle", "render", "preview")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown craftfonts action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("size", 0), ("weight", 0),
                               ("max_width", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("path", "output", "script", "family",
                      "table", "text", "style"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["style"]:
            text["style"] = "regular"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = craftfonts_query(
            action=action, home=home,
            allowlist=src.get("allowlist") if is_post else None,
            **text, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "craftfonts_failed"),
                            str(out.get("error")
                                or "craftfonts failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_gridcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 168: composed gridcraft query; GET reads only,
        # writes POST-only, workspace-confined.
        from nomorals.tools.gridcraft import gridcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "inspect", "sheets",
                 "cells", "formulas", "names", "merged", "values",
                 "recalc", "parity", "attribution")
        writes = ("create", "set", "formula", "style", "add",
                  "rename", "remove", "insert_rows", "insert_cols",
                  "metadata")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown gridcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("at", 1), ("count", 1)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        text = {}
        for name_ in ("source", "output", "sheet", "ref", "text",
                      "name", "color", "number_format", "title",
                      "author"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        flags = {}
        for name_ in ("bold", "italic"):
            raw = src.get(name_)
            if raw in (None, ""):
                flags[name_] = None
            elif isinstance(raw, bool):
                flags[name_] = raw
            elif isinstance(raw, str) and raw.lower() in (
                    "true", "false"):
                flags[name_] = raw.lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true/false")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = gridcraft_query(action=action, home=home,
                              **text, **flags, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "gridcraft_failed"),
                            str(out.get("error")
                                or "gridcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_materialcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 171: composed materialcraft query; GET reads only,
        # writes/cook/render POST-only, workspace-confined.
        from nomorals.tools.materialcraft import materialcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "catalog",
                 "channels", "library", "inspect", "nodes",
                 "connections", "outputs", "parity",
                 "attribution")
        writes = ("create", "preset", "add", "connect",
                  "disconnect", "remove", "move", "set", "cook",
                  "render", "export", "import")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown materialcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_ in ("x", "y"):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) \
                    if raw not in (None, "") else 0.0
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("source", "output", "kind", "node",
                      "nodes", "from_port", "to_port", "title",
                      "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["from_port"]:
            text["from_port"] = "output"
        if not text["to_port"]:
            text["to_port"] = "input"
        params = src.get("params")
        if params is not None and not isinstance(params, dict):
            raise HttpError(400, "bad_input",
                            "params must be an object")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = materialcraft_query(
            action=action, home=home, value=src.get("value"),
            params=params, **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "materialcraft_failed"),
                            str(out.get("error")
                                or "materialcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_texturecraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 172: composed texturecraft query; GET reads only,
        # writes/render POST-only, workspace-confined.
        from nomorals.tools.texturecraft import texturecraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "patterns",
                 "blend_modes", "channels", "filters", "inspect",
                 "sets", "layers", "compose", "mipmap", "parity",
                 "attribution")
        writes = ("create", "add", "paint", "fill", "pattern",
                  "blend", "render", "normal", "dilate", "filter",
                  "resize", "undo")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown texturecraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("width", 128), ("height", 128),
                               ("layer", 0), ("seed", 1),
                               ("level", 0), ("max_dist", 8)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_, default in (("scale", 4.0), ("opacity", 1.0),
                               ("size", 16.0), ("strength", 1.0),
                               ("value", 0.0)):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("source", "output", "title", "kind", "name",
                      "channel", "fill", "pattern", "mode",
                      "color", "points"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["channel"]:
            text["channel"] = "base_color"
        if not text["mode"]:
            text["mode"] = "normal"
        set_name = src.get("set_name", src.get("set"))
        if set_name is not None and not isinstance(set_name, str):
            raise HttpError(400, "bad_input",
                            "set must be a string")
        points = text.pop("points") or src.get("path_points") or ""
        if not isinstance(points, str):
            raise HttpError(400, "bad_input",
                            "points must be a string")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = texturecraft_query(
            action=action, home=home, set_name=set_name or "",
            points=points, **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "texturecraft_failed"),
                            str(out.get("error")
                                or "texturecraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_craftlibs(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 173: composed craftlibs query; GET reads only,
        # noise/codec/pdf_write/ai actions POST-only.
        from nomorals.tools.craftlibs import craftlibs_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "modules",
                 "noise_functions", "pdf_url", "i18n_format",
                 "i18n_parse", "file_size", "translate", "plural",
                 "languages", "i18n_check", "ai_models", "parity",
                 "attribution")
        writes = ("noise", "codec", "pdf_write", "ai_suggest",
                  "ai_conformance", "ai_status", "ai_tools",
                  "ai_http", "ai_plan", "ai_bind", "ai_consent")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown craftlibs action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("decimals", 2)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        file_size = src.get("file_size")
        if isinstance(file_size, bool) \
                or isinstance(file_size, float):
            raise HttpError(400, "bad_input",
                            "file_size must be an integer")
        try:
            file_size = int(file_size) \
                if file_size not in (None, "") else None
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "file_size must be an integer") from None
        floats = {}
        for name_ in ("value", "count"):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) \
                    if raw not in (None, "") else None
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("function", "safe_url", "write", "title",
                      "locale", "text", "style", "prompt", "kind",
                      "key", "source", "context", "role", "base",
                      "connection", "model", "term"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["locale"]:
            text["locale"] = "en"
        if not text["style"]:
            text["style"] = "binary"
        if not text["kind"]:
            text["kind"] = "motion"
        args = src.get("args")
        if args is not None and not isinstance(args, list):
            raise HttpError(400, "bad_input",
                            "args must be a list")
        document = src.get("document")
        if document is not None and not isinstance(document, dict):
            raise HttpError(400, "bad_input",
                            "document must be a dict")
        app = src.get("app")
        if app is not None and not isinstance(app, str):
            raise HttpError(400, "bad_input",
                            "app must be a string")
        out = craftlibs_query(action=action, args=args,
                              document=document,
                              file_size=file_size, app=app,
                              **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "craftlibs_failed"),
                            str(out.get("error")
                                or "craftlibs failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_datasci(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 174: composed datasci query; GET reads only,
        # load/query/sql/aggregate/merge/clean/export/plot/drop/
        # rename POST-only. Home is NM_HOME so endpoint, brain
        # tool and chat share one datasci workspace.
        from types import SimpleNamespace

        from nomorals.core.config import Settings
        from nomorals.tools.datasci import datasci_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "formats",
                 "plot_kinds", "themes", "backends", "list",
                 "describe", "head", "tail", "sample", "counts",
                 "validate", "compare")
        writes = ("load", "query", "sql", "aggregate", "merge",
                  "clean", "export", "plot", "drop", "rename")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown datasci action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("seed", 0), ("bins", 30),
                               ("n", None), ("top_n", None)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        bools = {}
        for name_ in ("overwrite", "drop_duplicates", "trend"):
            raw = src.get(name_)
            if raw in (None, ""):
                bools[name_] = False
            elif isinstance(raw, bool):
                bools[name_] = raw
            elif str(raw).strip().lower() in ("true", "1", "yes"):
                bools[name_] = True
            elif str(raw).strip().lower() in ("false", "0", "no"):
                bools[name_] = False
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        text = {}
        for name_ in ("name", "path", "expr", "statement",
                      "column", "as_name", "by", "agg", "left",
                      "right", "on", "how", "a", "b", "old", "new",
                      "kind", "x", "y", "title", "theme", "format",
                      "coerce", "drop_na"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["how"]:
            text["how"] = "inner"
        if not text["theme"]:
            text["theme"] = "light"
        if not text["drop_na"]:
            text["drop_na"] = "none"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=Settings(home=home))
        out = datasci_query(action=action, context=context,
                            **text, **bools, **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "datasci_failed"),
                            str(out.get("error")
                                or "datasci failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_studio(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 175: composed studio query; GET reads only, renders/
        # writes POST-only, media confined to the workspace
        # (<NM_HOME>/workspace, shared with the brain tools).
        from types import SimpleNamespace

        from nomorals.tools.studio import studio_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "looks", "effects",
                 "formats", "templates", "easings", "detect_scenes",
                 "scopes", "keyframe", "fade", "zoom_ramp",
                 "timeline_new")
        writes = ("cut_silences", "split_scenes", "reframe",
                  "remove_background", "rough_cut", "batch",
                  "grade_lut", "grade_curves", "grade_wheels",
                  "auto_grade", "match_shot", "look",
                  "render_timeline", "apply_effect", "edit_template")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown studio action {action!r}")
        fields = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("noise_db", "min_duration", "padding",
                      "threshold", "min_length", "strength", "at",
                      "start", "duration", "end", "z0", "z1",
                      "still_duration", "lift_r", "lift_g", "lift_b",
                      "gamma_r", "gamma_g", "gamma_b", "gain_r",
                      "gain_g", "gain_b"):
            raw = src.get(name_)
            if raw in (None, ""):
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                fields[name_] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        for name_ in ("path", "lut", "reference", "image",
                      "background", "tier", "segmentation", "aspect",
                      "op", "look", "effect", "param", "clip_id",
                      "easing", "direction", "format", "template",
                      "name", "out_name", "master", "red", "green",
                      "blue"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        for name_ in ("paths", "keys", "params", "timeline",
                      "beats", "words"):
            raw = src.get(name_)
            if raw is not None:
                fields[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        workspace = os.path.join(home, "workspace")
        context = SimpleNamespace(workspace=workspace)
        out = studio_query(action=action, context=context,
                           confine_root=workspace, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "studio_failed"),
                            str(out.get("error")
                                or "studio failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_wiki(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 176: composed wiki query; GET reads only, writes
        # POST-only, backup confined to the workspace
        # (<NM_HOME>/workspace); the store is <NM_HOME>/wiki/wiki.json,
        # the same file the wiki tool and /wiki verb read.
        from types import SimpleNamespace

        from nomorals.tools.wiki import wiki_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        reads = ("status", "home", "actions", "types", "categories",
                 "list", "read", "search", "links", "backlinks",
                 "orphans", "broken", "history", "nav", "sitemap",
                 "sidebar", "canonical", "related", "duplicates",
                 "graph", "stale", "health", "doctor", "integrity",
                 "stats", "audit", "learning", "export")
        writes = ("create", "edit", "retitle", "revert", "template",
                  "import", "from_memory", "board", "remove",
                  "reparent", "move", "metadata", "canonical_new",
                  "backup", "repair", "restore")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown wiki action {action!r}")
        fields = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("rev", 0), ("days", 180)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw = src.get("order")
        if raw not in (None, ""):
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                "order must be an integer")
            try:
                fields["order"] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "order must be an integer") from None
        raw = src.get("threshold")
        if raw not in (None, ""):
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                "threshold must be a number")
            try:
                fields["threshold"] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "threshold must be a number") from None
        for name_ in ("slug", "title", "body", "query", "text",
                      "type", "category", "parent", "summary", "note",
                      "subcategory", "cover", "prev", "next", "path",
                      "new_slug", "tag"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        for name_ in ("tags", "payload"):
            raw = src.get(name_)
            if raw is not None:
                fields[name_] = raw
        for name_ in ("replace", "prefix"):
            raw = src.get(name_)
            if raw is None:
                continue
            if isinstance(raw, str):
                if raw.strip().lower() not in ("true", "false"):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be a boolean")
                fields[name_] = raw.strip().lower() == "true"
            elif isinstance(raw, bool):
                fields[name_] = raw
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        workspace = os.path.join(home, "workspace")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home), memory=None)
        out = wiki_query(action=action, context=context,
                         confine_root=workspace, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "wiki_failed"),
                            str(out.get("error")
                                or "wiki failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_pagewise(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 177: composed pagewise query; GET reads only, writes
        # POST-only (passwords never ride a query string), paths
        # confined to <NM_HOME>/workspace.
        from types import SimpleNamespace

        from nomorals.tools.pagewise import pagewise_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        reads = ("status", "home", "actions", "positions", "levels",
                 "info", "inspect", "pages", "fonts", "images",
                 "annotations", "parity", "attribution")
        writes = ("merge", "select", "delete", "reorder", "rotate",
                  "crop", "stamp", "compress", "repair", "protect",
                  "unlock", "archive", "scan", "sign", "annotate",
                  "metadata")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown pagewise action {action!r}")
        fields = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("page", 1), ("degrees", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("source", "output", "ranges", "pages", "order",
                      "box", "text", "position", "password",
                      "owner_password", "level", "rect", "title",
                      "author"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        for name_ in ("sources", "images"):
            raw = src.get(name_)
            if raw is not None:
                fields[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        workspace = os.path.join(home, "workspace")
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home), memory=None)
        out = pagewise_query(action=action, context=context,
                             confine_root=workspace, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "pagewise_failed"),
                            str(out.get("error")
                                or "pagewise failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_commerce(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 178: composed commerce query; GET reads only, writes
        # (money moves, provision, cart/dunning) POST-only so secrets
        # never ride a query string; store under NM_HOME.
        from nomorals.tools.commerce import (commerce_is_write,
                                             commerce_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        sub = str(src.get("sub") or "").strip().lower()
        if not is_post and commerce_is_write(action, sub):
            raise HttpError(400, "bad_input",
                            f"{action} {sub} is POST-only".strip())
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("price_minor", "amount_minor", "stock", "qty",
                      "days", "grace_days"):
            raw = src.get(name_)
            if raw in (None, ""):
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("weight_kg", "distance_km"):
            raw = src.get(name_)
            if raw in (None, ""):
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                fields[name_] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        for name_ in ("sub", "store_id", "engine", "business",
                      "base_url", "site_url", "admin_email",
                      "admin_password", "product_id", "name",
                      "currency", "category", "description", "tags",
                      "fmt", "provider", "reference", "customer",
                      "channel", "dispute_id", "outcome", "resolution",
                      "reason", "invoice_id", "payment_reference",
                      "interval", "subscription_id", "carrier",
                      "waybill", "order_ref", "recipient", "message",
                      "priority", "phone", "ticket_id", "assignee",
                      "template", "filter", "month", "jurisdiction",
                      "post_id", "kind", "product", "marketplace",
                      "listing_id", "url", "query"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        if src.get("event") is not None:
            fields["event"] = src["event"]
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = commerce_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "commerce_failed"),
                            str(out.get("error")
                                or "commerce failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_economy(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 179: composed economy query; GET reads only, money
        # moves (buy/use/claim/pay/convert, welcome claim) POST-only.
        # Context shares NM_HOME: Settings workspace for the group
        # surface, nomorals.db for the game ledger when it exists
        # (reads never create it — a missing db is unavailable).
        from types import SimpleNamespace

        from nomorals.tools.economy import (economy_is_write,
                                            economy_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and economy_is_write(
                action, str(src.get("quest") or "")):
            raise HttpError(400, "bad_input",
                            f"economy {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("amount", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("player", "name", "group", "item", "target",
                      "quest", "direction", "bot"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        context = getattr(self, "_economy_context", None)
        if context is None:
            from nomorals.core.config import Settings
            from nomorals.storage.db import Database
            home = os.environ.get("NM_HOME") or os.path.expanduser(
                "~/.nomorals")
            db_path = os.path.join(home, "nomorals.db")
            context = SimpleNamespace(
                db=Database(db_path) if os.path.exists(db_path)
                else None,
                settings=Settings(home=home))
            self._economy_context = context
        out = economy_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "economy_failed"),
                            str(out.get("error")
                                or "economy failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_connectors(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 180: composed connectors query; GET reads only,
        # call POST-only (network; params may carry a token).
        from nomorals.tools.connectors import (connectors_is_write,
                                               connectors_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and connectors_is_write(action):
            raise HttpError(400, "bad_input",
                            f"connectors {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_name = src.get("name")
        if raw_name is not None:
            if not isinstance(raw_name, str):
                raise HttpError(400, "bad_input",
                                "name must be a string")
            fields["name"] = raw_name
        if is_post and src.get("params") is not None:
            fields["params"] = src["params"]
        out = connectors_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "connectors_failed"),
                            str(out.get("error")
                                or "connectors failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_share(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 181: composed share query; GET reads only,
        # mint/revoke POST-only. Home is NM_HOME (same store the
        # brain tool and /share chat command drive); file paths
        # confined to <NM_HOME>/workspace, blob: refs for bytes
        # already in the house store.
        from types import SimpleNamespace

        from nomorals.tools.share import share_is_write, share_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and share_is_write(action):
            raise HttpError(400, "bad_input",
                            f"share {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("downloads", 1)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("file", "expire", "share_id", "filename"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home=home,
            workspace_dir=os.path.join(home, "workspace")))
        out = share_query(action=action, home=home, context=context,
                          **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "share_failed"),
                            str(out.get("error")
                                or "share failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_price_history(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 186: composed price-history query; GET reads only
        # (status/home/actions/marketplaces/list/show/history —
        # stored watches/journal, no fetcher built, nothing
        # created on a fresh home), parse/watch/unwatch/check/
        # check_all/chart POST-only. Home resolves through
        # NM_HOME inside the organ (the same store the brain tool
        # and chat hook use); the live fetcher is the organ
        # default, built only for a check.
        from nomorals.tools.price_history import (
            price_history_is_write, price_history_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and price_history_is_write(action):
            raise HttpError(400, "bad_input",
                            f"price-history {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("target_minor", 0), ("workers", 8)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_days = src.get("days")
        if raw_days in (None, ""):
            fields["days"] = None
        elif isinstance(raw_days, bool) \
                or isinstance(raw_days, float):
            raise HttpError(400, "bad_input",
                            "days must be an integer")
        else:
            try:
                fields["days"] = int(raw_days)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                "days must be an integer") from None
        for name_, default in (("threshold_pct", 10.0),
                               ("cooldown_hours", 24.0)):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                fields[name_] = float(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        for name_ in ("check_now", "include_inactive"):
            raw = src.get(name_)
            if raw in (None, ""):
                fields[name_] = False
            elif isinstance(raw, bool):
                fields[name_] = raw
            elif isinstance(raw, str) \
                    and raw.strip().lower() in ("true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true or false")
        for name_ in ("product_ref", "watch_id", "marketplace",
                      "series", "target_text", "currency", "text",
                      "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        out = price_history_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "price_history_failed"),
                            str(out.get("error")
                                or "price-history failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_watch_offers(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 185: composed watch-offers query; GET reads only
        # (status/home/actions/offers/list — stored state, no
        # catalogue check), where/watch/unwatch/reconcile/changes
        # POST-only. Home resolves through NM_HOME inside the
        # organ (the same store the brain tool uses); catalogue
        # adapters are the organ defaults (archive.org keyless,
        # TMDB keyed server-side, never echoed).
        from nomorals.tools.watch_offers import (
            watch_offers_is_write, watch_offers_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and watch_offers_is_write(action):
            raise HttpError(400, "bad_input",
                            f"watch-offers {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_refresh = src.get("refresh")
        if raw_refresh in (None, ""):
            fields["refresh"] = False
        elif isinstance(raw_refresh, bool):
            fields["refresh"] = raw_refresh
        elif isinstance(raw_refresh, str) \
                and raw_refresh.strip().lower() in ("true", "false"):
            fields["refresh"] = \
                raw_refresh.strip().lower() == "true"
        else:
            raise HttpError(400, "bad_input",
                            "refresh must be true or false")
        for name_ in ("title", "territory", "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        if not fields["territory"]:
            fields["territory"] = "NG"
        out = watch_offers_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "watch_offers_failed"),
                            str(out.get("error")
                                or "watch-offers failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_explain_command(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 184: composed explain query; GET reads only,
        # explain/ingest/explain_and_run POST-only so command
        # text never rides a query string. Home is NM_HOME (the
        # same store/corpus the brain tool uses); the tldr rung
        # is wired, the --help harvest and sandboxed runner are
        # brain-surface rungs named unavailable here, not faked.
        from nomorals.codews.man_corpus import fetch_tldr_page
        from nomorals.tools.explain_command import (explain_is_write,
                                                   explain_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and explain_is_write(action):
            raise HttpError(400, "bad_input",
                            f"explain {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_timeout = src.get("timeout")
        if isinstance(raw_timeout, bool):
            raise HttpError(400, "bad_input",
                            "timeout must be a positive number")
        try:
            fields["timeout"] = float(raw_timeout) \
                if raw_timeout not in (None, "") else 120.0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "timeout must be a positive number") \
                from None
        for name_, default in (("force", False),
                               ("auto_ingest", True)):
            raw = src.get(name_)
            if raw in (None, ""):
                fields[name_] = default
            elif isinstance(raw, bool):
                fields[name_] = raw
            elif isinstance(raw, str) and raw.strip().lower() in (
                    "true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true or false")
        for name_ in ("command", "explanation_id", "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        raw_roots = src.get("man_roots")
        if raw_roots is not None and not isinstance(
                raw_roots, (str, list)):
            raise HttpError(400, "bad_input",
                            "man_roots must be a string or list")
        fields["man_roots"] = raw_roots or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = explain_query(action=action, home=home,
                            tldr_fetcher=fetch_tldr_page, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "explain_failed"),
                            str(out.get("error")
                                or "explain failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_soundtrack(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 187: composed soundtrack query; GET reads only
        # (status/home/actions/catalogue/works/placements/lookup/
        # song — seed catalogue on a fresh home, nothing created),
        # clip/add/vote POST-only so a clip path never rides a
        # query string. Home is NM_HOME (the same store the brain
        # tool and /soundtrack chat command drive); clip uses the
        # production fingerprint leg.
        from nomorals.tools.soundtrack import (
            soundtrack_is_write, soundtrack_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and soundtrack_is_write(action):
            raise HttpError(400, "bad_input",
                            f"soundtrack {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("season", "episode"):
            raw = src.get(name_)
            if raw in (None, ""):
                fields[name_] = None
            elif isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            else:
                try:
                    fields[name_] = int(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
        raw_confirm = src.get("confirm")
        if raw_confirm in (None, ""):
            fields["confirm"] = True
        elif isinstance(raw_confirm, bool):
            fields["confirm"] = raw_confirm
        elif isinstance(raw_confirm, str) \
                and raw_confirm.strip().lower() in ("true", "false"):
            fields["confirm"] = \
                raw_confirm.strip().lower() == "true"
        else:
            raise HttpError(400, "bad_input",
                            "confirm must be true or false")
        for name_ in ("query", "track", "artist", "work", "kind",
                      "scene"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        # A clip path is POST-body only, never a query string.
        raw_path = src.get("path") if is_post else None
        if raw_path is not None and not isinstance(raw_path, str):
            raise HttpError(400, "bad_input",
                            "path must be a string")
        fields["path"] = raw_path or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = soundtrack_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "soundtrack_failed"),
                            str(out.get("error")
                                or "soundtrack failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_animato(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 188: composed animato query; GET reads only
        # (status/home/actions/projects/project/episodes/queue/
        # cast/templates/template/autopost_status/autopost_recent
        # — nothing created on a fresh home), writes POST-only so
        # an idea, face-reference path or export dest never rides
        # a query string. No home is passed: the organ resolves
        # the one shared studio root ($NM_ANIMATO_ROOT, then
        # $NM_HOME/animato-studio, honouring a legacy studio that
        # already holds projects) — the same store the brain
        # tools, /animato chat and nm animato drive, never the
        # endpoints job home.
        from nomorals.tools.animato import (
            animato_is_write, animato_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and animato_is_write(action):
            raise HttpError(400, "bad_input",
                            f"animato {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("count", 1), ("sweep_limit", 5)):
            raw = src.get(name_) if is_post or name_ in (
                "limit", "offset") else None
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("private", "force"):
            raw = src.get(name_) if is_post else None
            if raw in (None, ""):
                fields[name_] = False
            elif isinstance(raw, bool):
                fields[name_] = raw
            elif isinstance(raw, str) \
                    and raw.strip().lower() in ("true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true or false")
        # Read-safe fields may ride a query string; plain-words
        # and path fields are POST-body only.
        for name_ in ("project", "query", "niche", "genre",
                      "episode_status"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("name", "idea", "topic", "style", "voice",
                      "music", "channel", "schedule", "footage",
                      "cast_name", "face_ref", "character_id",
                      "episode", "publish", "dest", "seed"):
            raw = src.get(name_) if is_post else None
            if name_ == "cast_name" and is_post and raw is None:
                raw = src.get("member")
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        out = animato_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "animato_failed"),
                            str(out.get("error")
                                or "animato failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_verification(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 189: composed verification query; GET reads only
        # (status/home/actions/summary/domains/list/domain/row/
        # gaps/departments/qa/history/stats/export/report —
        # nothing created on a fresh home), record/compact/
        # import/diff POST-only so evidence text and ledger
        # bundles never ride a query string. No home is passed:
        # the organ resolves the one shared ledger
        # ($NM_HOME/verification/ledger.json) — the same store
        # the brain tool and nm verify-matrix drive, never the
        # endpoints job home.
        from nomorals.tools.verification import (
            verification_is_write, verification_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and verification_is_write(action):
            raise HttpError(400, "bad_input",
                            f"verification {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_, default in (("stale_only", False),
                               ("include_stale", True),
                               ("replace", False)):
            raw = src.get(name_) if is_post or name_ != "replace" \
                else None
            if raw in (None, ""):
                fields[name_] = default
            elif isinstance(raw, bool):
                fields[name_] = raw
            elif isinstance(raw, str) \
                    and raw.strip().lower() in ("true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true or false")
        # Read-safe fields may ride a query string; evidence and
        # bundle/matrix payloads are POST-body only.
        for name_ in ("query", "domain", "name", "status",
                      "format"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ("human" if name_ == "format"
                                    else "")
        for name_ in ("result", "evidence", "recorded_by",
                      "when"):
            raw = src.get(name_) if is_post else None
            if name_ == "recorded_by" and is_post and raw is None:
                raw = src.get("by")
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("bundle", "before", "after"):
            raw = src.get(name_) if is_post else None
            if raw is not None and not isinstance(raw, dict):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an object")
            fields[name_] = raw
        out = verification_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "verification_failed"),
                            str(out.get("error")
                                or "verification failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_parsers(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 191: composed parsers query; every action is a
        # read (status/home/actions/formats/kinds/detect/parse/
        # lines/meta/head), so path-bearing reads ride GET like
        # the documents read and codecard plan — the path is
        # confined to <NM_HOME>/workspace, the same tree the
        # brain parse_file/file_kind tools read. POST takes the
        # same fields as a JSON body.
        from types import SimpleNamespace

        from nomorals.tools.parsers import (parsers_is_write,
                                            parsers_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and parsers_is_write(action):
            raise HttpError(400, "bad_input",
                            f"parsers {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("max_chars", None)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        for name_ in ("path", "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            workspace=os.path.join(home, "workspace"),
            settings=SimpleNamespace(
                home=home,
                workspace_dir=os.path.join(home, "workspace")))
        out = parsers_query(action=action, home=home,
                            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "parsers_failed"),
                            str(out.get("error")
                                or "parsers failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_evidence(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 192: composed evidence query; GET reads only
        # (status/home/actions/sources/columns/criteria/reviews/
        # review/latest/papers/cells/decisions/synthesis — the
        # organ catalogues and stored reviews), ask/table/ris
        # POST-only so the research question never rides a
        # query string. The home is NM_HOME, the same store the
        # brain evidence tool and nm evidence drive.
        from nomorals.tools.evidence import (evidence_is_write,
                                             evidence_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and evidence_is_write(action):
            raise HttpError(400, "bad_input",
                            f"evidence {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        # Read-safe fields may ride a query string; the research
        # question and its paper cap are POST-body only.
        for name_ in ("review_id", "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        raw_question = src.get("question") if is_post else None
        if raw_question is not None \
                and not isinstance(raw_question, str):
            raise HttpError(400, "bad_input",
                            "question must be a string")
        fields["question"] = raw_question or ""
        raw_max = src.get("max_papers") if is_post else None
        if isinstance(raw_max, bool) or isinstance(raw_max, float):
            raise HttpError(400, "bad_input",
                            "max_papers must be an integer")
        try:
            fields["max_papers"] = int(raw_max) \
                if raw_max not in (None, "") else None
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "max_papers must be an integer") from None
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = evidence_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "evidence_failed"),
                            str(out.get("error")
                                or "evidence failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_scam(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 194: composed scam query; GET reads only
        # (status/home/actions/descriptors/kinds/checks/brands/
        # shorteners/thresholds/caps — the organ catalogues),
        # assess/listing/url/urls POST-only so a message or link
        # never rides a query string. Scoring is stateless: no
        # store is opened, and validation runs before any
        # scoring or feed-network touch.
        from nomorals.tools.scam import scam_is_write, scam_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and scam_is_write(action):
            raise HttpError(400, "bad_input",
                            f"scam {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_query = src.get("query")
        if raw_query is not None \
                and not isinstance(raw_query, str):
            raise HttpError(400, "bad_input",
                            "query must be a string")
        fields["query"] = raw_query or ""
        if is_post:
            for name_ in ("text", "url", "kind",
                          "threshold_mode", "link_mode"):
                raw = src.get(name_)
                if raw is not None \
                        and not isinstance(raw, str):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be a string")
                fields[name_] = raw
            raw_evidence = src.get("evidence")
            if raw_evidence is not None and (
                    not isinstance(raw_evidence, list)
                    or not all(isinstance(e, str)
                               for e in raw_evidence)):
                raise HttpError(
                    400, "bad_input",
                    "evidence must be a list of descriptor ids")
            fields["evidence"] = raw_evidence
            for name_ in ("max_text_chars", "max_urls",
                          "max_reasons"):
                raw = src.get(name_)
                if isinstance(raw, bool) \
                        or isinstance(raw, float):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be an integer")
                try:
                    fields[name_] = int(raw) \
                        if raw not in (None, "") else None
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
            for name_ in ("review_at", "suspicious_at",
                          "overlap_at"):
                raw = src.get(name_)
                if raw is not None and (
                        isinstance(raw, bool)
                        or not isinstance(raw, (int, float))):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be a number")
                fields[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = scam_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "scam_failed"),
                            str(out.get("error")
                                or "scam failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_breach(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 195: composed breach query; GET reads only
        # (status/home/actions/sources — catalogue + counts,
        # never addresses), watched/seen/password/account/
        # watch_add/watch_remove/check POST-only so an address
        # or password never rides a query string. The HIBP key
        # is server-side env only, never a request field; reads
        # create nothing and validation runs before the store
        # or network is touched.
        from nomorals.tools.breach import breach_is_write, breach_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and breach_is_write(action):
            raise HttpError(400, "bad_input",
                            f"breach {action} is POST-only")
        if "hibp_key" in src:
            raise HttpError(
                400, "bad_input",
                "hibp_key is server-side (NM_OSINT_HIBP_KEY), "
                "not a request field")
        if not is_post:
            for name_ in ("password", "target", "address"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_query = src.get("query")
        if raw_query is not None \
                and not isinstance(raw_query, str):
            raise HttpError(400, "bad_input",
                            "query must be a string")
        fields["query"] = raw_query or ""
        if is_post:
            for name_ in ("password", "target", "address"):
                if name_ in src:
                    fields[name_] = src.get(name_)
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = breach_query(
            action=action, home=home,
            hibp_key=os.environ.get("NM_OSINT_HIBP_KEY") or None,
            **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "breach_failed"),
                            str(out.get("error")
                                or "breach failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_union_catalog(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 196: composed union-catalogue query; GET reads
        # only (status/home/actions/sources/works/work/holdings/
        # merges — the stored merged records and source table),
        # find/refresh/export/unmerge/add_source POST-only so a
        # title, export path or source row never rides a query
        # string. The home is NM_HOME, the same store the brain
        # union_catalog tool and the plain-words hook drive;
        # reads create nothing and validation runs before the
        # store or any live leg is touched.
        from types import SimpleNamespace

        from nomorals.tools.union_catalog import (
            union_catalog_is_write, union_catalog_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "work_id", "id", "merged_id",
                   "source_id", "label", "licence", "legal_basis",
                   "health_url", "path", "live", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and union_catalog_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"union-catalog {action} is POST-only")
        if not is_post:
            for name_ in ("merged_id", "source_id", "label",
                          "licence", "legal_basis", "health_url",
                          "path", "live"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "work_id", "merged_id", "source_id",
                      "label", "licence", "legal_basis",
                      "health_url", "path"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        if src.get("id") is not None:
            if not isinstance(src.get("id"), str):
                raise HttpError(400, "bad_input",
                                "id must be a string")
            if fields["work_id"] or fields["source_id"]:
                raise HttpError(
                    400, "bad_input",
                    "give id or work_id/source_id, not both")
            if action == "add_source":
                fields["source_id"] = src["id"]
            else:
                fields["work_id"] = src["id"]
        if "live" in src:
            fields["live"] = src.get("live")
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            settings=SimpleNamespace(home=home))
        out = union_catalog_query(action=action, home=home,
                                  context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "union_catalog_failed"),
                            str(out.get("error")
                                or "union catalogue failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_paper_graph(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 197: composed paper-graph query; GET reads only
        # (status/home/actions/depths/reviews/review/latest/
        # nodes/edges/clusters/reading/prior/derivative/diagram
        # — the stored citation graphs), map POST-only so a seed
        # title or DOI never rides a query string. The home is
        # NM_HOME, the same store the brain paper_graph tool and
        # the plain-words hook drive; reads create nothing and
        # validation runs before the store or OpenAlex is touched.
        from nomorals.tools.paper_graph import (
            paper_graph_is_write, paper_graph_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "review_id", "depth",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and paper_graph_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"paper-graph {action} is POST-only")
        if not is_post:
            for name_ in ("depth",):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            # query on a GET is only a catalogue/list filter; the
            # seed itself rides POST map, refused above.
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "review_id", "depth"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            if name_ == "depth":
                if raw is not None:
                    fields[name_] = raw
            else:
                fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = paper_graph_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "paper_graph_failed"),
                            str(out.get("error")
                                or "paper graph failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_paper_reader(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 198: composed paper-reader query; GET reads only
        # (status/home/actions/styles/list/show/findings/
        # questions/cite — the stored readings; cite needs only
        # a reading_id and a style), read/explain/ask/paraphrase/
        # explain_span POST-only so pasted text, a question or a
        # span never rides a query string. The home is NM_HOME,
        # the same store the brain paper_reader tool and the
        # plain-words hook drive; reads create nothing and
        # validation runs before the store, a file or any paper
        # source is touched.
        from nomorals.tools.paper_reader import (
            paper_reader_is_write, paper_reader_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "reading_id", "question",
                   "text", "style", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and paper_reader_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"paper-reader {action} is POST-only")
        if not is_post:
            for name_ in ("question", "text"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            # query on a GET is only a catalogue/list/findings
            # filter; the paper itself rides POST read/explain,
            # refused above.
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "reading_id", "question", "text",
                      "style"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            if name_ == "style":
                if raw is not None:
                    fields[name_] = raw
            else:
                fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = paper_reader_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "paper_reader_failed"),
                            str(out.get("error")
                                or "paper reader failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_paper_record(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 199: composed paper-record query; GET reads only
        # (status/home/actions/intents/list/show/influential/
        # feeds — the stored records and watched topics),
        # record/search/watch/unwatch/check_feeds POST-only so
        # a title, DOI or topic never rides a query string. The
        # home is NM_HOME, the same store the brain paper_record
        # tool and the plain-words hook drive; reads create
        # nothing and validation runs before the store or any
        # paper source is touched.
        from nomorals.tools.paper_record import (
            paper_record_is_write, paper_record_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "record_id", "topic",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and paper_record_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"paper-record {action} is POST-only")
        if not is_post and "topic" in src:
            raise HttpError(
                400, "bad_input",
                "topic is POST-only and never rides a query "
                "string")
            # query on a GET is only a catalogue/list/feeds/
            # influential filter; the paper itself rides POST
            # record/search, refused above.
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "record_id", "topic"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = paper_record_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "paper_record_failed"),
                            str(out.get("error")
                                or "paper record failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_voicestudio(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 200: composed VoiceStudio query; GET reads only
        # (status/home/actions/formats/licenses/voices/recorded/
        # dub_status), speak/transcribe/clone/design/dub/narrate
        # POST-only so text, a description, a sample or a file
        # path never rides a query string. The backend base URL
        # stays environment-only; validation runs before the
        # client, backend or any file is touched.
        from nomorals.tools.voicestudio import (
            voicestudio_is_write, voicestudio_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "text", "voice", "model",
                   "response_format", "audio", "video", "language",
                   "name", "description", "sample_text", "out",
                   "job_id", "timeout", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and voicestudio_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"voicestudio {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "job_id", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        raw_timeout = src.get("timeout")
        if isinstance(raw_timeout, bool):
            raise HttpError(400, "bad_input",
                            "timeout must be a number")
        try:
            fields["timeout"] = float(raw_timeout) \
                if raw_timeout not in (None, "") else 0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "timeout must be a number") from None
        for name_ in ("query", "text", "voice", "model",
                      "response_format", "audio", "video",
                      "language", "name", "description",
                      "sample_text", "out", "job_id"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        out = voicestudio_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "voicestudio_failed"),
                            str(out.get("error")
                                or "voice studio failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_consensus(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 201: composed consensus query; GET reads only
        # (status/home/actions/stances/depths/list/latest/show/
        # meter/verdicts/papers/dissent), ask POST-only so a
        # research question never rides a query string.
        # Validation runs before the store or any scholarly
        # source is touched.
        from nomorals.tools.consensus import (
            consensus_is_write, consensus_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "question", "review_id",
                   "depth", "stance", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and consensus_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"consensus {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "review_id", "stance",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "question", "review_id", "depth",
                      "stance"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        out = consensus_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "consensus_failed"),
                            str(out.get("error")
                                or "consensus failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_video_brief(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 202: composed video-brief query; GET reads only
        # (status/home/actions/sources/ref_kinds/list/latest/
        # show/sections/key_points/limits), parse/brief POST-only
        # so a YouTube link or local path never rides a query
        # string. Validation runs before the store, any file or
        # any network rung is touched.
        from nomorals.tools.video_brief import (
            video_brief_is_write, video_brief_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "ref", "brief_id", "source",
                   "window_s", "abstractive", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and video_brief_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"video-brief {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "brief_id", "source",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "ref", "brief_id", "source"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        raw_window = src.get("window_s")
        if raw_window is not None and (
                isinstance(raw_window, bool)
                or not isinstance(raw_window, (int, float))):
            raise HttpError(400, "bad_input",
                            "window_s must be a number")
        fields["window_s"] = raw_window
        raw_abstractive = src.get("abstractive", False)
        if not isinstance(raw_abstractive, bool):
            raise HttpError(400, "bad_input",
                            "abstractive must be a boolean")
        fields["abstractive"] = raw_abstractive
        out = video_brief_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "video_brief_failed"),
                            str(out.get("error")
                                or "video brief failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_shorts(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 203: composed shorts query; GET reads only
        # (status/home/actions/niches/styles/footage/voices/
        # platforms/jobs/latest/show/rungs), plan/make/publish
        # POST-only so a topic or video path never rides a
        # query string. Validation runs before the job store,
        # any file or any render/publish rung is touched.
        from nomorals.tools.shorts import (
            shorts_is_write, shorts_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "topic", "niche", "style",
                   "footage", "voice", "platform", "job_id",
                   "job_status", "path", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and shorts_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"shorts {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "niche", "job_id",
                                         "job_status",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "topic", "niche", "style",
                      "footage", "voice", "platform", "job_id",
                      "job_status", "path"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        out = shorts_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "shorts_failed"),
                            str(out.get("error")
                                or "shorts failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_scriptgen(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 204: composed scriptgen query; GET reads only
        # (status/home/actions/kinds/fields/services/generated/
        # latest/show/lines), validate/generate POST-only so a
        # config that may carry a webhook token never rides a
        # query string. Workspace = <NM_HOME>/workspace, the
        # same generated folder the brain tools write.
        # Validation runs before the folder is touched.
        from types import SimpleNamespace
        from nomorals.tools.scriptgen import (
            scriptgen_is_write, scriptgen_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "kind", "name", "config",
                   "ext", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and scriptgen_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"scriptgen {action} is POST-only")
        if not is_post and src.get("config") is not None:
            raise HttpError(
                400, "bad_input",
                "config is POST-only and never rides a "
                "query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "kind", "name", "ext"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            workspace_dir=os.path.join(home, "workspace")))
        out = scriptgen_query(action=action, config=src.get("config"),
                              context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "scriptgen_failed"),
                            str(out.get("error")
                                or "scriptgen failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_soundscape(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 205: composed soundscape query; GET reads only
        # (status/home/actions/generators/presets/sliders/bands/
        # mixes/mix/hearing/latest), parse/render/save/tune/
        # calibrate/tone/delete POST-only so natural words and
        # slider maps never ride a query string. Home = NM_HOME
        # or ~/.nomorals, the same store chat /soundscape and
        # the brain tool drive. Validation runs before the store
        # or any file is touched.
        from types import SimpleNamespace
        from nomorals.tools.soundscape import (
            soundscape_is_write, soundscape_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "generator", "band",
                   "sliders", "duration_s", "timer_min", "animate",
                   "db", "freq", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and soundscape_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"soundscape {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query", "name",
                                         "generator", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "name", "generator"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            os.environ.get("NM_HOME") or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = soundscape_query(
            action=action, band=src.get("band"),
            sliders=src.get("sliders"),
            duration_s=src.get("duration_s"),
            timer_min=src.get("timer_min"),
            animate=src.get("animate"), db=src.get("db"),
            freq=src.get("freq"), context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "soundscape_failed"),
                            str(out.get("error")
                                or "soundscape failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_photo_editor(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 206: composed photo-editor query; GET reads only
        # (status/home/actions/ops/documents/document/layers/
        # info/history/latest), open/edit/layer/undo/redo/save/
        # render/page/delete POST-only so PSD paths and edit
        # params never ride a query string. Home = NM_HOME or
        # ~/.nomorals, the same store chat /photo and the brain
        # tool drive. Validation runs before the store or any
        # file is touched.
        from types import SimpleNamespace
        from nomorals.tools.photo_editor import (
            photo_editor_is_write, photo_editor_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "doc_id", "path", "op",
                   "params", "out", "layer", "visible", "opacity",
                   "title", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and photo_editor_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"photo editor {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "doc_id", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "doc_id"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            os.environ.get("NM_HOME") or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = photo_editor_query(
            action=action, path=src.get("path"), op=src.get("op"),
            params=src.get("params"), out=src.get("out"),
            layer=src.get("layer"), visible=src.get("visible"),
            opacity=src.get("opacity"), title=src.get("title"),
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "photo_editor_failed"),
                            str(out.get("error")
                                or "photo editor failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_optimize(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 207: composed optimize query; GET reads only
        # (status/home/actions/targets/target/codecs/codec/
        # rungs/outputs/latest), measure/optimize POST-only so
        # photo paths never ride a query string. Home = NM_HOME
        # or ~/.nomorals, the same generations folder chat and
        # the brain tool write. Validation runs before any file
        # is touched.
        from types import SimpleNamespace
        from nomorals.tools.optimize import (
            optimize_is_write, optimize_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "target", "codec", "path",
                   "out", "max_bytes", "codecs", "psnr_floor_db",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and optimize_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"optimize {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "target", "codec",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
        for name_ in ("query", "target", "codec"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        raw_max = src.get("max_bytes")
        if raw_max is None or raw_max == "":
            fields["max_bytes"] = None
        elif isinstance(raw_max, bool) or isinstance(
                raw_max, float):
            raise HttpError(400, "bad_input",
                            "max_bytes must be an integer")
        else:
            try:
                fields["max_bytes"] = int(raw_max)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    "max_bytes must be an integer") from None
            if isinstance(raw_max, str) and str(
                    fields["max_bytes"]) != raw_max.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                "max_bytes must be an integer")
        raw_psnr = src.get("psnr_floor_db")
        if raw_psnr is None or raw_psnr == "":
            fields["psnr_floor_db"] = None
        elif isinstance(raw_psnr, bool):
            raise HttpError(400, "bad_input",
                            "psnr_floor_db must be a number")
        else:
            try:
                fields["psnr_floor_db"] = float(raw_psnr)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    "psnr_floor_db must be a number") from None
        home = os.path.expanduser(
            os.environ.get("NM_HOME") or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = optimize_query(
            action=action, path=src.get("path"),
            out=src.get("out"), codecs=src.get("codecs"),
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "optimize_failed"),
                            str(out.get("error")
                                or "optimize failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_facemesh(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 208: composed facemesh query; GET reads only
        # (status/home/actions/model/blendshapes/takes/take/
        # frames/latest), capture/landmarks/camera/drop
        # POST-only so a recording path never rides a query
        # string. Home = NM_HOME or ~/.nomorals, the same
        # model folder chat and the brain tool use. Validation
        # runs before any file/camera/install is touched.
        from types import SimpleNamespace
        from nomorals.tools.facemesh import (
            facemesh_is_write, facemesh_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "path",
                   "max_frames", "device", "width", "height",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and facemesh_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"facemesh {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("max_frames", None),
                               ("device", None), ("width", None),
                               ("height", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "name"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            os.environ.get("NM_HOME") or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = facemesh_query(
            action=action, path=src.get("path"),
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "facemesh_failed"),
                            str(out.get("error")
                                or "facemesh failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_vtuber(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 209: composed vtuber query; GET reads only
        # (status/home/actions/characters/acts/beats/shows/
        # shots), load_character/load_act/perform/cue/live/
        # live_detach/tick/stop/drop/drop_character/drop_act
        # POST-only so a character/act path and a cue line
        # never ride a query string. Home = NM_HOME or
        # ~/.nomorals; characters/acts/shows are the shared
        # process registries. Validation runs before any
        # file, registry or show is touched.
        from types import SimpleNamespace
        from nomorals.tools.vtuber import (
            vtuber_is_write, vtuber_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "path", "act",
                   "character", "kind", "value", "duration_s",
                   "receiver", "detach", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and vtuber_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"vtuber {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        raw_duration = src.get("duration_s")
        if raw_duration is None or raw_duration == "":
            fields["duration_s"] = None
        elif isinstance(raw_duration, bool):
            raise HttpError(400, "bad_input",
                            "duration_s must be a number")
        else:
            try:
                fields["duration_s"] = float(raw_duration)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    "duration_s must be a number") from None
        raw_detach = src.get("detach")
        if raw_detach is not None \
                and not isinstance(raw_detach, bool):
            raise HttpError(
                400, "bad_input",
                "detach must be true or false")
        fields["detach"] = raw_detach
        for name_ in ("query", "name", "act", "character",
                      "kind", "value", "receiver"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = vtuber_query(
            action=action, path=src.get("path"),
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "vtuber_failed"),
                            str(out.get("error")
                                or "vtuber failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_camwall(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 210: composed camwall query; GET reads only
        # (status/home/actions/walls/cameras/served),
        # load/start/stop/drop/tick/pause/resume/focus/wall/
        # server/rows/add/snapshot/export/serve/unserve
        # POST-only so a cameras config (camera passwords), a
        # config/output path and a camera entry never ride a
        # query string. Home = NM_HOME or ~/.nomorals; walls
        # and servers are the shared process registries.
        # Validation runs before any wall, camera, file or
        # server is touched.
        from types import SimpleNamespace
        from nomorals.tools.camwall import (
            camwall_is_write, camwall_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "camera", "path",
                   "output", "config", "camera_entry", "rows",
                   "server", "host", "port", "title",
                   "overwrite", "wait", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and camwall_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"camwall {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("rows", None), ("port", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("overwrite", "wait"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, bool):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be true or false")
            fields[name_] = raw
        for name_ in ("query", "name", "camera", "server",
                      "host", "title"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = camwall_query(
            action=action, path=src.get("path"),
            output=src.get("output"), config=src.get("config"),
            camera_entry=src.get("camera_entry"),
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "camwall_failed"),
                            str(out.get("error")
                                or "camwall failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_mocap(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 211: composed mocap query; GET reads only
        # (status/home/actions/channels/engines/categories/
        # subscribers/route/read/snapshot/rig_list/rig_status/
        # ingest_status/mvn_status/mvn_names/kinect_status),
        # every write POST-only so a publish/subscriber payload,
        # a rig frame/face/text, a path/output and recording
        # tags never ride a query string. Home = NM_HOME or
        # ~/.nomorals; the store, router and rig/ingest/MVN
        # registries are the shared process ones. Validation
        # runs before any channel, session, file, device or
        # socket is touched.
        from types import SimpleNamespace
        from nomorals.tools.mocap import (
            mocap_is_write, mocap_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "value", "path",
                   "output", "params", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and mocap_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"mocap {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "value",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "name", "value"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        params = src.get("params")
        if params is not None and not isinstance(params, dict):
            raise HttpError(400, "bad_input",
                            "params must be an object")
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = mocap_query(
            action=action, path=src.get("path"),
            output=src.get("output"), params=params,
            context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "mocap_failed"),
                            str(out.get("error")
                                or "mocap failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_cloudcam(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 212: composed cloudcam query; GET reads only
        # (status/home/actions/sources/sessions/session/points/
        # bounds/latest), start/stop/tick/stage/export/render/
        # drop POST-only so a frames-file path, a ZeroMQ
        # endpoint and an output path never ride a query string.
        # Home = NM_HOME or ~/.nomorals; sessions are the shared
        # process registry. Validation runs before any session,
        # socket, file or thread is touched.
        from types import SimpleNamespace
        from nomorals.tools.cloudcam import (
            cloudcam_is_write, cloudcam_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "source",
                   "endpoint", "path", "output", "view", "width",
                   "height", "capacity", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and cloudcam_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"cloudcam {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("width", None), ("height", None),
                               ("capacity", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "name", "source", "endpoint",
                      "path", "output", "view"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = cloudcam_query(
            action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "cloudcam_failed"),
                            str(out.get("error")
                                or "cloudcam failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_facemcap(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 213: composed facemcap query; GET reads only
        # (status/home/actions/takes/take/frames/frame/morphs/
        # unmapped/latest), load/drive/export/render/attach/
        # drop POST-only so a recording path, a mapping path
        # and an output path never ride a query string.
        # Home = NM_HOME or ~/.nomorals; takes are the shared
        # process registry. Validation runs before any take,
        # file, rig or show is touched.
        from types import SimpleNamespace
        from nomorals.tools.facemcap import (
            facemcap_is_write, facemcap_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "path", "mapping",
                   "root", "fps", "rig", "render_dir", "export",
                   "output", "show", "index", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and facemcap_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"facemcap {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "index",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("index", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        raw_fps = src.get("fps")
        if raw_fps is None or raw_fps == "":
            fields["fps"] = None
        elif isinstance(raw_fps, bool) or not isinstance(
                raw_fps, (int, float)):
            raise HttpError(400, "bad_input",
                            "fps must be a number")
        else:
            fields["fps"] = raw_fps
        for name_ in ("query", "name", "path", "mapping", "root",
                      "rig", "render_dir", "export", "output",
                      "show"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = facemcap_query(
            action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "facemcap_failed"),
                            str(out.get("error")
                                or "facemcap failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_kinect(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 214: composed kinect query; GET reads only
        # (status/home/actions/info/devices/device/enums/enum/
        # config/libraries/parity/attribution), probe POST-only
        # so a frame count and a capture timeout never ride a
        # query string and cameras never start from a GET.
        # Home = NM_HOME or ~/.nomorals. Validation runs before
        # any library, device or file is touched; a missing
        # SDK/device is a 200 report, never a fake reading.
        from types import SimpleNamespace
        from nomorals.tools.kinect import (
            kinect_is_write, kinect_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "index", "frames",
                   "timeout_ms", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and kinect_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"kinect {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "index",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("index", None), ("frames", None),
                               ("timeout_ms", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "name"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = kinect_query(
            action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "kinect_failed"),
                            str(out.get("error")
                                or "kinect failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_robot(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 215: composed robot query; GET reads only
        # (status/home/actions/list/served/map/errors), every
        # daemon mutation POST-only so scan ranges, plan steps,
        # a serial device path and an export directory never
        # ride a query string and motors never move from a GET.
        # Home = NM_HOME or ~/.nomorals. Validation runs before
        # any daemon, device or file is touched; reads create
        # nothing and a missing robot is 404.
        from types import SimpleNamespace
        from nomorals.tools.robot import (
            robot_is_write, robot_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "m1", "m2",
                   "seconds", "dt", "source", "session",
                   "ranges", "depths", "fov", "max_range",
                   "beams", "steps", "host", "port", "l1", "l2",
                   "kind", "device", "baud", "output", "width",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and robot_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"robot {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "width",
                                         "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("m1", None), ("m2", None),
                               ("port", None), ("l1", None),
                               ("l2", None), ("baud", None),
                               ("beams", None), ("width", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("seconds", "dt", "fov", "max_range"):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = None
                continue
            if isinstance(raw, bool) or not isinstance(
                    raw, (int, float)):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            fields[name_] = raw
        for name_ in ("query", "name", "source", "session",
                      "host", "kind", "device", "output"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("ranges", "depths", "steps"):
            fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = robot_query(
            action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "robot_failed"),
                            str(out.get("error")
                                or "robot failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_mesh(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 216: composed mesh query; GET reads only
        # (status/home/actions/errors/nodes/all_nodes/suspect/
        # node/select/pending/live/dead/orphans/progress/result/
        # stats/ping/peers/shard_status/department), every
        # mutation POST-only so payloads, results, labels and
        # hub credentials never ride a query string and tasks
        # are never claimed from a GET. Home = NM_HOME or
        # ~/.nomorals. Validation runs before any database, hub
        # or peer file is touched; reads create nothing.
        from types import SimpleNamespace
        from nomorals.tools.mesh import mesh_is_write, mesh_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "node", "name", "platform",
                   "capabilities", "labels", "info", "task_type",
                   "payload", "payloads", "origin_node",
                   "target_node", "priority", "delay",
                   "max_attempts", "dedupe_key", "expire_after",
                   "target_capabilities", "target_labels",
                   "retry_policy", "max_depth", "batch", "wait",
                   "lease_seconds", "job_id", "result", "error",
                   "retry", "lease_token", "detail",
                   "extend_seconds", "stale_after", "prune_after",
                   "retarget", "to_node", "hub_url", "token",
                   "timeout", "peers", "peer_node", "peer_url",
                   "probe", "key", "owner", "force_owner", "force",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and mesh_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"mesh {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {
                "action", "query", "node", "job_id", "limit",
                "offset", "stale_after", "prune_after"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("priority", None),
                               ("max_attempts", None),
                               ("max_depth", None),
                               ("batch", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("delay", "expire_after", "wait",
                      "lease_seconds", "extend_seconds",
                      "stale_after", "prune_after", "timeout"):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = None
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            if isinstance(raw, str):
                try:
                    fields[name_] = float(raw)
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be a number") from None
            elif isinstance(raw, (int, float)):
                fields[name_] = raw
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
        for name_ in ("query", "node", "name", "platform",
                      "task_type", "origin_node", "target_node",
                      "dedupe_key", "job_id", "error",
                      "lease_token", "to_node", "hub_url",
                      "token", "peer_node", "peer_url", "key",
                      "force_owner"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("capabilities", "labels", "info", "payload",
                      "payloads", "target_capabilities",
                      "target_labels", "retry_policy", "result",
                      "retry", "detail", "retarget", "peers",
                      "probe", "owner", "force"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = mesh_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "mesh_failed"),
                            str(out.get("error")
                                or "mesh failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_show(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 217: composed live show query; GET reads only
        # (status/home/actions/states/phases/shows/show/events/
        # demos/latest), create/start/pause/resume/stop/tick/
        # run/export/web/serve/unserve/attach_rig/
        # attach_cloudcam/load_take/drop POST-only so a take
        # path, a frames-file path, an endpoint and an output
        # path never ride a query string. Home = NM_HOME or
        # ~/.nomorals; shows are the shared process registry.
        # Validation runs before any show, session, socket or
        # file is touched; reads create nothing. (The podcast
        # organ is /v1/devon/shows — a different department.)
        from types import SimpleNamespace
        from nomorals.tools.show import show_is_write, show_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "rig", "cloudcam",
                   "cloudcam_source", "endpoint", "path", "take",
                   "fps", "render_dir", "export_path", "output",
                   "title", "host", "port", "ticks",
                   "interval_s", "max_frames", "width", "height",
                   "overwrite", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and show_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"show {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {"action", "query",
                                         "name", "limit",
                                         "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("port", None), ("ticks", None),
                               ("max_frames", None),
                               ("width", None), ("height", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("fps", "interval_s"):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = None
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            if isinstance(raw, str):
                try:
                    fields[name_] = float(raw)
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be a number") from None
            elif isinstance(raw, (int, float)):
                fields[name_] = raw
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
        for name_ in ("query", "name", "rig", "cloudcam",
                      "cloudcam_source", "endpoint", "path",
                      "take", "render_dir", "export_path",
                      "output", "title", "host"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        if "overwrite" in src:
            fields["overwrite"] = src.get("overwrite")
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = show_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "show_failed"),
                            str(out.get("error")
                                or "show failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_requirements(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 218: composed requirements query; GET reads only
        # (status/home/actions/kinds/flags/link_kinds/analyses/
        # analysis/requirements/requirement/graph/clusters/
        # orphans/contradictions/flagged), analyze/corpus/report
        # POST-only so spec text and file paths never ride a
        # query string. Home = NM_HOME or ~/.nomorals.
        # Validation runs before any store or file is touched;
        # reads create nothing.
        from types import SimpleNamespace
        from nomorals.tools.requirements import (
            requirements_is_write, requirements_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "analysis_id",
                   "requirement_id", "kind", "flag", "text",
                   "path", "paths", "doc_ref", "use_lsa",
                   "min_score", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and requirements_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"requirements {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {
                "action", "query", "analysis_id",
                "requirement_id", "kind", "flag", "min_score",
                "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        raw_score = src.get("min_score")
        if raw_score is None or raw_score == "":
            fields["min_score"] = None
        elif isinstance(raw_score, bool):
            raise HttpError(400, "bad_input",
                            "min_score must be a number")
        elif isinstance(raw_score, str):
            try:
                fields["min_score"] = float(raw_score)
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    "min_score must be a number") from None
        elif isinstance(raw_score, (int, float)):
            fields["min_score"] = raw_score
        else:
            raise HttpError(400, "bad_input",
                            "min_score must be a number")
        for name_ in ("query", "analysis_id", "requirement_id",
                      "kind", "flag", "doc_ref"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("text", "path", "paths", "use_lsa"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = requirements_query(action=action, context=context,
                                 **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "requirements_failed"),
                            str(out.get("error")
                                or "requirements failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_scene_project(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 219: composed scene-project query; GET reads only
        # (status/home/actions/kinds/asset_kinds/modules/plugins/
        # projects/project/entries/entry/validate/config/
        # open_scene), create/open/import_uproject/add_*/remove/
        # set_default/export/bind_show/drop/save POST-only so
        # file paths never ride a query string. Home = NM_HOME
        # or ~/.nomorals; create/import default under
        # <home>/projects. Validation runs before any project,
        # file or registry entry is touched; reads create and
        # load nothing.
        from types import SimpleNamespace
        from nomorals.tools.scene_project import (
            scene_project_is_write, scene_project_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "name", "kind", "entry",
                   "scene", "take", "show", "description",
                   "category", "root", "path", "output", "copy",
                   "delete_file", "asset_kind", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and scene_project_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"scene_project {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {
                "action", "query", "name", "kind", "entry",
                "scene", "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "name", "kind", "entry", "scene",
                      "take", "show", "description", "category",
                      "asset_kind"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        for name_ in ("root", "path", "output", "copy",
                      "delete_file"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = scene_project_query(action=action, context=context,
                                  **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "scene_project_failed"),
                            str(out.get("error")
                                or "scene_project failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_publicface(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 220: composed publicface query; GET reads only
        # (status/home/actions/packs/pages/page/public),
        # draft/approve/publish/unpublish/remove/scan POST-only
        # so page content never rides a query string. Home =
        # NM_HOME or ~/.nomorals; the store is
        # <home>/data/publicface.json. Validation runs before
        # the store or the network is touched; reads create
        # nothing. Publishing still needs approve=true in the
        # call (the owner's explicit approval) and no
        # private-data markers.
        from types import SimpleNamespace
        from nomorals.tools.publicface import (
            publicface_is_write, publicface_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "target", "pack", "title",
                   "text", "slug", "page_status", "approve",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and publicface_is_write(action):
            raise HttpError(
                400, "bad_input",
                f"publicface {action} is POST-only")
        if not is_post:
            content = sorted(set(src) - {
                "action", "query", "target", "pack",
                "page_status", "limit", "offset"})
            if content:
                raise HttpError(
                    400, "bad_input",
                    f"{', '.join(content)} is POST-only and never "
                    "rides a query string")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "target", "pack", "title", "text",
                      "slug", "page_status"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        if "approve" in src:
            fields["approve"] = src.get("approve")
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = publicface_query(action=action, context=context,
                               **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "publicface_failed"),
                            str(out.get("error")
                                or "publicface failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_webgame(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 221: composed webgame query; GET reads only
        # (status/home/actions/counters and value-less setter
        # reads), setters with a value and start/stop/provision
        # POST-only so a target handle or a start never rides a
        # query string. Home = NM_HOME or ~/.nomorals; state is
        # <home>/data/webgames/state.json. Validation runs
        # before the runner/store/browser is touched; reads
        # create nothing.
        from types import SimpleNamespace
        from nomorals.tools.webgames import (
            webgame_is_write, webgame_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "value", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and "value" in src:
            raise HttpError(
                400, "bad_input",
                "value is POST-only and never rides a query string")
        if not is_post and webgame_is_write(action) and action in (
                "start", "stop", "provision"):
            raise HttpError(
                400, "bad_input",
                f"webgame {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        raw_query = src.get("query")
        if raw_query is not None and not isinstance(raw_query, str):
            raise HttpError(400, "bad_input",
                            "query must be a string")
        fields["query"] = raw_query or ""
        if "value" in src:
            fields["value"] = src.get("value")
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = webgame_query(action=action, context=context,
                            **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "webgame_failed"),
                            str(out.get("error")
                                or "webgame failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_focus(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 222: composed focus query; GET reads only
        # (status/home/actions/sessions/session/today/week/
        # month), start/pause/resume/stop/interrupt/attach
        # POST-only so a session label or note never rides a
        # query string. Home = NM_HOME (legacy NOMORALS_HOME
        # honoured) or ~/.nomorals; state is
        # <home>/data/focus.json. Validation runs before the
        # store is touched; reads create nothing.
        from types import SimpleNamespace
        from nomorals.tools.focus_standalone import (
            focus_is_write, focus_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "label", "note", "mix_id",
                   "mix_title", "session_id", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("label", "note", "mix_id", "mix_title"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if focus_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"focus {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "label", "note", "mix_id",
                      "mix_title", "session_id"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = focus_query(action=action, context=context,
                          **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "focus_failed"),
                            str(out.get("error")
                                or "focus failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_life(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 223: composed life query; GET reads only
        # (status/home/actions/list/show/search/kinds/sources),
        # add POST-only so event text/provenance never ride a
        # query string. Home = NM_HOME (legacy NOMORALS_HOME
        # honoured) or ~/.nomorals; state is
        # <home>/data/life.sqlite. Validation runs before the
        # store is touched; reads create nothing.
        from types import SimpleNamespace
        from nomorals.tools.life_standalone import (
            life_is_write, life_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "kind", "source", "text",
                   "provenance", "event_id", "date", "ts",
                   "private", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("text", "provenance", "date", "ts",
                          "private"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if life_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"life {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "kind", "source", "text",
                      "provenance", "event_id", "date", "ts",
                      "private"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = life_query(action=action, context=context,
                         **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "life_failed"),
                            str(out.get("error")
                                or "life failed")[:400])
        return 200, "application/json", _json_bytes(out)


    def h_devon_decisions(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 224: composed decisions query; GET reads only
        # (status/home/actions/list/search/show/tags/review/
        # calibration/whatif), add/resolve/rfc POST-only so
        # decision text, outcomes and RFC tails never ride a
        # query string. Home = NM_HOME (legacy NOMORALS_HOME
        # honoured) or ~/.nomorals; state is
        # <home>/data/decisions.json + <home>/data/rfcs.json.
        # Validation runs before either store is touched; reads
        # create nothing.
        from types import SimpleNamespace
        from nomorals.tools.decisions_standalone import (
            decisions_is_write, decisions_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "tag", "state",
                   "decision_id", "decision", "chosen",
                   "prediction", "predicted_outcome", "context",
                   "stakes", "options", "tags", "confidence",
                   "outcome", "success", "note", "period", "text",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("decision", "chosen", "prediction",
                          "predicted_outcome", "context", "stakes",
                          "options", "tags", "confidence",
                          "outcome", "success", "note", "text"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if decisions_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"decisions {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "tag", "state", "decision_id",
                      "decision", "chosen", "prediction",
                      "predicted_outcome", "stakes", "options",
                      "tags", "confidence", "outcome", "success",
                      "note", "period", "text"):
            if name_ in src:
                fields[name_] = src.get(name_)
        if "context" in src:
            fields["decision_context"] = src.get("context")
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = decisions_query(action=action, context=context,
                              **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "decisions_failed"),
                            str(out.get("error")
                                or "decisions failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_commitments(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 225: composed commitments query; GET reads only
        # (status/home/actions/list/search/show/overdue/due/
        # remind/reliability/verify/household/audit),
        # add/kept/broken/cancel/extract/supersede/correct/note
        # POST-only so promise text, evidence and extracted
        # messages never ride a query string. Home = NM_HOME
        # (legacy NOMORALS_HOME honoured) or ~/.nomorals; state
        # is <home>/data/commitments.json. Validation runs
        # before the store is touched; reads create nothing.
        from types import SimpleNamespace
        from nomorals.tools.commitments_standalone import (
            commitments_is_write, commitments_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "promisee", "state",
                   "commitment_id", "what", "deadline", "evidence",
                   "text", "sender", "hours", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("what", "deadline", "evidence", "text",
                          "sender"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if commitments_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"commitments {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "promisee", "state",
                      "commitment_id", "what", "deadline",
                      "evidence", "text", "sender", "hours"):
            if name_ in src:
                fields[name_] = src.get(name_)
        # GET numeric hours arrive as strings; parse exactly or
        # refuse — "false" never widens the reminder window.
        if not is_post and isinstance(fields.get("hours"), str):
            try:
                fields["hours"] = float(fields["hours"])
            except ValueError:
                raise HttpError(
                    400, "bad_input",
                    "hours must be a number >= 0") from None
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = commitments_query(action=action, context=context,
                                **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "commitments_failed"),
                            str(out.get("error")
                                or "commitments failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_household(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 226: composed household query; GET reads only
        # (status/home/actions/commitments/calendar/assets/
        # members/audit/visible/search), add/done/reopen/cancel
        # POST-only so shared text never rides a query string.
        # Owner-context only. Home = NM_HOME (legacy
        # NOMORALS_HOME honoured) or ~/.nomorals, root
        # <home>/family (NM_HOUSEHOLD_ROOT honoured by the
        # query). Validation before the store; reads create
        # nothing.
        from types import SimpleNamespace
        from nomorals.tools.household_standalone import (
            household_is_write, household_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "kind", "what", "title",
                   "name", "owner_person", "person_id",
                   "commitment_id", "due", "when", "actor",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("kind", "what", "title", "name",
                          "owner_person", "due", "when"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if household_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"household {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "kind", "what", "title", "name",
                      "owner_person", "person_id",
                      "commitment_id", "due", "when", "actor"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = household_query(action=action, context=context,
                              **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "household_failed"),
                            str(out.get("error")
                                or "household failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_museum(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 227: composed museum query; GET reads only
        # (status/home/actions/shelves/census/shelf/search/show/
        # companions/cite/health), zip/unzip/attach/detach
        # POST-only so a companion note never rides a query
        # string. Owner-context census; home = NM_HOME (legacy
        # NOMORALS_HOME honoured) or ~/.nomorals, store
        # <home>/museum (NM_MUSEUM_ROOT honoured by the query).
        # Validation before the museum; reads create nothing;
        # card/store filesystem paths never leave the endpoint.
        from types import SimpleNamespace
        from nomorals.museum.query import (
            museum_is_write, museum_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "shelf", "kind", "date",
                   "ref", "slug", "note", "dest_name",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("note", "dest_name"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if museum_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"museum {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "shelf", "kind", "date", "ref",
                      "slug", "note", "dest_name"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = museum_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "museum_failed"),
                            str(out.get("error")
                                or "museum failed")[:400])
        return 200, "application/json", _json_bytes(
            _museum_public(out))


    def h_devon_goals(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 228: composed goals query; GET reads only
        # (status/home/actions/list/board/search/show/progress/
        # classes/briefing/review/focus/checkins/milestones/due/
        # history/audit/health), add/update/complete/checkin/
        # class/define_class/remove_class/set_status/delete
        # POST-only so a title or note never rides a query
        # string. Owner-context; home = NM_HOME (legacy
        # NOMORALS_HOME honoured, blank never cwd) or
        # ~/.nomorals, store <home>/nomorals.db. Validation
        # before the store; reads create nothing; filesystem
        # paths and user ids never leave the endpoint.
        from types import SimpleNamespace
        from nomorals.goals.query import (
            goals_is_write, goals_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "ref", "title",
                   "description", "goal_class", "class_id",
                   "status", "kind", "tags", "priority",
                   "progress", "note", "notes", "target_date",
                   "clear_target_date", "milestone_templates",
                   "include_archived", "within_days", "confirm",
                   "user_id", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("title", "description", "note",
                          "notes", "tags", "priority",
                          "progress", "target_date",
                          "clear_target_date",
                          "milestone_templates", "confirm"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if goals_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"goals {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("priority", None),
                               ("within_days", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None:
                    fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("progress", "target_date"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                fields[name_] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be a number") from None
            if isinstance(raw, str) and raw.strip().lower() \
                    not in (str(fields[name_]),
                            str(int(fields[name_]))
                            if fields[name_].is_integer()
                            else ""):
                # "false"/"nan"/"1e999" never launder to a number.
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
        for name_ in ("clear_target_date", "include_archived",
                      "confirm"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool):
                fields[name_] = raw
            elif not is_post and isinstance(raw, str) \
                    and raw.strip().lower() in ("true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        for name_ in ("query", "ref", "title", "description",
                      "goal_class", "class_id", "status",
                      "kind", "note", "notes", "tags",
                      "milestone_templates", "user_id"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = goals_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "goals_failed"),
                            str(out.get("error")
                                or "goals failed")[:400])
        return 200, "application/json", _json_bytes(
            _goals_public(out))



    def h_devon_preferences(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 229: composed preferences query; GET reads only
        # (status/home/actions/list/search/show/weights/signals/
        # adapters/capabilities/config/health/metrics/learning/
        # department/qa/doctor), like/dislike/record/rank/
        # reader_rank/score/learn/clear/batch_record/batch_rank
        # POST-only so an item, candidate or ledger entry never
        # rides a query string. Owner-context; store =
        # NM_PREFS_STORE, else <home>/data/preferences.sqlite
        # with home = NM_HOME (legacy NOMORALS_HOME honoured,
        # blank never cwd) or ~/.nomorals. Validation before the
        # store; reads create nothing; filesystem paths and
        # person ids never leave the endpoint.
        from types import SimpleNamespace
        from nomorals.preferences.query import (
            preferences_is_write, preferences_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "domain", "axis", "value",
                   "item", "candidates", "entries", "batch",
                   "approve", "source", "confirm", "mode",
                   "weight", "include_zero", "person_id",
                   "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("item", "candidates", "entries",
                          "batch", "approve", "source",
                          "confirm", "mode", "weight"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if preferences_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"preferences {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        raw = src.get("weight")
        if raw is not None and raw != "":
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                "weight must be a number")
            try:
                fields["weight"] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    "weight must be a number") from None
            if isinstance(raw, str) and raw.strip().lower() \
                    not in (str(fields["weight"]),
                            str(int(fields["weight"]))
                            if fields["weight"].is_integer()
                            else ""):
                # "false"/"nan"/"1e999" never launder to a number.
                raise HttpError(400, "bad_input",
                                "weight must be a number")
        for name_ in ("approve", "confirm", "include_zero"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool):
                fields[name_] = raw
            elif not is_post and isinstance(raw, str) \
                    and raw.strip().lower() in ("true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be a boolean")
        for name_ in ("query", "domain", "axis", "value", "item",
                      "candidates", "entries", "batch", "source",
                      "mode", "person_id"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        explicit_store = (os.environ.get("NM_PREFS_STORE")
                          or "").strip()
        out = preferences_query(
            action=action, context=context,
            store_path=explicit_store or None, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "preferences_failed"),
                            str(out.get("error")
                                or "preferences failed")[:400])
        return 200, "application/json", _json_bytes(
            _preferences_public(out))

    def h_devon_profiles(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 230: composed profiles query; GET reads only
        # (status/home/actions/list/search/show/active/export/
        # capabilities/doctor/health/metrics/learning/lanes/
        # department/qa), create/update/set/delete/switch/
        # switch_many/import POST-only so a name, setting or
        # chat key never rides a query string. Owner-context;
        # store = <home>/data/profiles.json + family roster +
        # <home>/data/nomorals.db chat switches, with home =
        # NM_HOME (legacy NOMORALS_HOME honoured, blank never
        # cwd) or ~/.nomorals. Validation before the store;
        # reads create nothing; filesystem paths, chat keys and
        # person ids never leave the endpoint. Capability is
        # identical across profiles — preferences/sizing only.
        from types import SimpleNamespace
        from nomorals.profiles.query import (
            profiles_is_write, profiles_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "ref", "name", "kind",
                   "person_id", "locale", "timezone", "provider",
                   "verbosity", "fallback_chain", "field", "value",
                   "chat_key", "switches", "rows", "replace",
                   "confirm", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("name", "person_id", "locale",
                          "timezone", "provider", "verbosity",
                          "fallback_chain", "field", "value",
                          "chat_key", "switches", "rows",
                          "replace", "confirm"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if profiles_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"profiles {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("query", "ref", "name", "kind", "person_id",
                      "locale", "timezone", "provider",
                      "verbosity", "fallback_chain", "field",
                      "value", "chat_key", "switches", "rows",
                      "replace", "confirm"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = profiles_query(action=action, context=context,
                             **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "profiles_failed"),
                            str(out.get("error")
                                or "profiles failed")[:400])
        return 200, "application/json", _json_bytes(
            _profiles_public(out))

    def h_devon_identity(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 231: composed identity query; GET reads only
        # (status/home/actions/list/search/show/expiring/
        # overdue/renew/config/capabilities/doctor/health/
        # metrics/learning/lanes/department/qa), add/add_many/
        # update/delete/remind POST-only so a vault reference,
        # note or owner binding never rides a query string.
        # Owner-context; store =
        # <home>/data/identity_documents.sqlite, with home =
        # NM_HOME (legacy NOMORALS_HOME honoured, blank never
        # cwd) or ~/.nomorals. Validation before the store;
        # reads create nothing; filesystem paths and owner ids
        # never leave the endpoint, and a raw document number
        # is refused, never stored or echoed.
        from types import SimpleNamespace
        from nomorals.identity.query import (
            identity_is_write, identity_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "ref", "doc_type", "expiry",
                   "issued", "number_ref", "country", "notes",
                   "owner_id", "days", "state", "rows", "confirm",
                   "mark_sent", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("expiry", "issued", "number_ref",
                          "country", "notes", "owner_id", "rows",
                          "confirm", "mark_sent"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if identity_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"identity {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        if "days" in src and src.get("days") not in (None, ""):
            raw_days = src["days"]
            if isinstance(raw_days, bool):
                raise HttpError(400, "bad_input",
                                "days must be a number")
            if isinstance(raw_days, str):
                try:
                    fields["days"] = float(raw_days.strip())
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        "days must be a number") from None
            else:
                fields["days"] = raw_days
        for name_ in ("query", "ref", "doc_type", "expiry",
                      "issued", "number_ref", "country", "notes",
                      "owner_id", "state", "rows", "confirm",
                      "mark_sent"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = identity_query(action=action, context=context,
                             **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "identity_failed"),
                            str(out.get("error")
                                or "identity failed")[:400])
        return 200, "application/json", _json_bytes(
            _identity_public(out))

    def h_devon_people(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 232: composed people query; GET reads only
        # (status/home/actions/list/search/show/closeness/
        # distribution/reconnect/graph/neighbours/path/
        # duplicates/config/capabilities/doctor/health/
        # metrics/learning/lanes/department/qa), add/note/
        # link/gift/obligation/obligation_status/merge/import/
        # export POST-only so a name, note or obligation never
        # rides a query string. Owner-context; store =
        # <home>/data/people.sqlite, with home = NM_HOME
        # (legacy NOMORALS_HOME honoured, blank never cwd) or
        # ~/.nomorals. Validation before the store; reads
        # create nothing; filesystem paths never leave the
        # endpoint and note content never rides a GET.
        from types import SimpleNamespace
        from nomorals.people.query import (
            people_is_write, people_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "ref", "name", "person_id",
                   "text", "other_ref", "kind", "description",
                   "direction", "value_minor", "currency",
                   "date", "what", "deadline", "commitment_id",
                   "obligation_id", "status", "keep_id",
                   "merge_id", "confirm", "rows", "depth",
                   "days", "min_closeness", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("name", "person_id", "text",
                          "description", "direction",
                          "value_minor", "currency", "date",
                          "what", "deadline", "commitment_id",
                          "obligation_id", "status", "keep_id",
                          "merge_id", "confirm", "rows"):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if people_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"people {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("depth", "obligation_id", "value_minor"):
            if name_ in src and src.get(name_) not in (None, ""):
                raw = src[name_]
                if isinstance(raw, bool) or isinstance(raw, float):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
                try:
                    fields[name_] = int(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
                if isinstance(raw, str) and str(
                        fields[name_]) != raw.strip().lstrip("+"):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
        for name_ in ("days", "min_closeness"):
            if name_ in src and src.get(name_) not in (None, ""):
                raw = src[name_]
                if isinstance(raw, bool):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be a number")
                if isinstance(raw, str):
                    try:
                        fields[name_] = float(raw.strip())
                    except ValueError:
                        raise HttpError(
                            400, "bad_input",
                            f"{name_} must be a number") from None
                else:
                    fields[name_] = raw
        for name_ in ("query", "ref", "name", "person_id",
                      "text", "other_ref", "kind", "description",
                      "direction", "currency", "date", "what",
                      "deadline", "commitment_id", "status",
                      "keep_id", "merge_id", "confirm", "rows"):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = people_query(action=action, context=context,
                           **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "people_failed"),
                            str(out.get("error")
                                or "people failed")[:400])
        return 200, "application/json", _json_bytes(
            _people_public(out, include_content=is_post))

    def h_devon_hub(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 233: composed hub query; GET reads only, route/gateway_call/openapi_import/openapi_unregister/call_openapi/serve_skill/serve/stop POST-only so a goal, args, doc or token never rides a query string. Owner-context; home NM_HOME blank-never-cwd; reads create nothing; paths/secrets never leave.
        from types import SimpleNamespace
        from nomorals.hub.query import (
            hub_is_write, hub_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "kind", "name", "goal", "server", "tool", "args", "doc", "execute", "host", "port", "token", "confirm", "max_body_bytes", "pull_max_limit", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("goal", "server", "tool", "args", "doc", "execute", "host", "port", "token", "confirm", "max_body_bytes", "pull_max_limit",):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if hub_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"hub {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ("port", "max_body_bytes", "pull_max_limit",):
            if name_ in src and src.get(name_) not in (None, ""):
                raw = src[name_]
                if isinstance(raw, bool) or isinstance(raw, float):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
                try:
                    fields[name_] = int(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
                if isinstance(raw, str) and str(
                        fields[name_]) != raw.strip().lstrip("+"):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
        for name_ in ("query", "kind", "name", "goal", "server", "tool", "args", "doc", "execute", "host", "token", "confirm",):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = hub_query(action=action, context=context,
                           **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "hub_failed"),
                            str(out.get("error")
                                or "hub failed")[:400])
        return 200, "application/json", _json_bytes(
            _hub_public(out, include_content=is_post))

    def h_devon_birthdays(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 235: composed birthdays query; GET reads only,
        # writes/export/import/dispatch POST-only so a name, date,
        # message or card never rides a query string. Owner-context;
        # db <home>/birthdays.db; reads create nothing.
        from types import SimpleNamespace
        from nomorals.birthdays.query import (
            birthdays_is_write, birthdays_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "tenant_id", "actor_id", "contact_id", "name", "date", "consent", "share_in_groups", "show_age", "receive_wishes", "timezone", "leap_day_policy", "source", "source_detail", "evidence_ref", "within_days", "from_date", "group_id", "member_ids", "group_visible_only", "subscriber_id", "advance_days", "at_time", "enabled", "message", "send_at", "occurrence", "channel", "include_cake_sticker", "wish_id", "status_filter", "cards", "trust_consent_assertions", "confirm", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("name", "date", "consent", "share_in_groups", "show_age", "receive_wishes", "source_detail", "evidence_ref", "advance_days", "at_time", "enabled", "message", "send_at", "occurrence", "channel", "include_cake_sticker", "cards", "trust_consent_assertions", "confirm"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if birthdays_is_write(action):
                raise HttpError(400, "bad_input", f"birthdays {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("within_days", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None:
                    fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action", "limit", "offset", "within_days"}:
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = birthdays_query(action=action, context=context, actor="owner", **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404, "refused": 403, "unavailable": 503, "upstream": 502}.get(str(out.get("error_kind")), 502)
            raise HttpError(status, str(out.get("error_kind") or "birthdays_failed"), str(out.get("error") or "birthdays failed")[:400])
        return 200, "application/json", _json_bytes(_birthdays_public(out, include_content=is_post))

    def h_devon_careers(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 236: composed careers query; GET reads only,
        # writes/export/import POST-only so company/role/notes/csv
        # never ride a query string. Owner pipeline; store
        # <home>/careers/applications.json; reads create nothing.
        from types import SimpleNamespace
        from nomorals.careers.query import careers_is_write, careers_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","query","ref","id","company","role","source","link","stage","note","text","next_action","next_action_due","due","artifact_id","cv","keep","keep_id","merge","merge_id","format","csv","rows","applications","moves","include_closed","dedupe","workers","confirm","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("company","role","note","text","next_action","due","next_action_due","artifact_id","cv","keep","keep_id","merge","merge_id","format","csv","rows","applications","moves","dedupe","confirm"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if careers_is_write(action):
                raise HttpError(400, "bad_input", f"careers {action} is POST-only")
        if action == "remove" and src.get("confirm") is not True:
            raise HttpError(400, "bad_input", "remove needs confirm=true")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers"}:
            if name_ in src: fields[name_] = src.get(name_)
        # GET booleans arrive as strings; only true/false accepted
        if not is_post and "include_closed" in fields:
            v = fields["include_closed"]
            if v in ("true","1"): fields["include_closed"] = True
            elif v in ("false","0"): fields["include_closed"] = False
            else: raise HttpError(400, "bad_input", "include_closed must be a boolean")
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = careers_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "careers_failed"), str(out.get("error") or "careers failed")[:400])
        return 200, "application/json", _json_bytes(_careers_public(out, include_content=is_post))

    def h_devon_property(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 237: composed property query; GET reads only,
        # scamcheck/passport/truecost/value/valuepick/assess/batch
        # POST-only so listing/passport content never rides a query
        # string. Stores <home>/property/*; reads create nothing.
        from types import SimpleNamespace
        from nomorals.property.query import property_is_write, property_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","area","listings","workers","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("text","args","query","listings","workers"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if property_is_write(action):
                raise HttpError(400, "bad_input", f"property {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = property_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "property_failed"), str(out.get("error") or "property failed")[:400])
        return 200, "application/json", _json_bytes(_property_public(out, include_content=is_post))

    def h_devon_legal(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 238: composed legal query; GET reads only,
        # contract/portfolio/regulatory/aid/research POST-only so
        # contract/question content never rides a query string.
        # Stores <home>/legal/*; reads create nothing.
        from types import SimpleNamespace
        from nomorals.legal.query import legal_is_write, legal_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("text","args","query"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if legal_is_write(action):
                raise HttpError(400, "bad_input", f"legal {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = legal_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "legal_failed"), str(out.get("error") or "legal failed")[:400])
        return 200, "application/json", _json_bytes(_legal_public(out, include_content=is_post))


    def h_devon_reviews(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 239: composed reviews query; GET reads only,
        # archive/remove/prune/tick POST-only so search/id content
        # never rides a query string. Store <home>/reviews/archive.json;
        # reads create nothing.
        from types import SimpleNamespace
        from nomorals.reviews.query import reviews_is_write, reviews_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","id","kind","first","second","weeks","keep","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("text","args","query","id","first","second"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if reviews_is_write(action):
                raise HttpError(400, "bad_input", f"reviews {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("weeks", None), ("keep", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","weeks","keep"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = reviews_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "reviews_failed"), str(out.get("error") or "reviews failed")[:400])
        return 200, "application/json", _json_bytes(_reviews_public(out, include_content=is_post))


    def h_devon_learning(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 240: composed learning query; GET reads only,
        # teach/tick/reverify POST-only so area/skill content
        # never rides a query string. Registry <home>/data/learning.db;
        # reads create nothing.
        from types import SimpleNamespace
        from nomorals.learning.query import learning_is_write, learning_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","module","skill","status_filter","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("text","args","query","module","skill"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if learning_is_write(action):
                raise HttpError(400, "bad_input", f"learning {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = learning_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "learning_failed"), str(out.get("error") or "learning failed")[:400])
        return 200, "application/json", _json_bytes(_learning_public(out, include_content=is_post))

    def h_devon_assets(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.assets.query import assets_is_write, assets_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","asset_id","name","kind","status","search","description","vendor","receipt_ref","service_date","as_of","since","until","method","currency","pack","notes","purchase_date","last_service_date","assets_csv","service_csv","cost_minor","interval_days","upcoming_days","horizon_days","workers","annual_service_cost_minor","odometer_km","interval_km","last_service_km","current_km","km_per_day","retired","include_retired","include_expired","adjustment","replace_existing","fields","snapshot","metadata","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset","status","kind","upcoming_days","horizon_days","include_retired","include_expired","as_of"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if assets_is_write(action):
                raise HttpError(400, "bad_input", f"assets {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("upcoming_days", None), ("horizon_days", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("include_retired","include_expired"):
            if name_ in src:
                raw = src[name_]
                if isinstance(raw, bool): fields[name_] = raw
                elif raw in ("true","false"): fields[name_] = raw == "true"
                else: raise HttpError(400, "bad_input", f"{name_} must be a boolean")
        for name_ in allowed - {"action","limit","offset","upcoming_days","horizon_days","include_retired","include_expired"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = assets_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "assets_failed"), str(out.get("error") or "assets failed")[:400])
        return 200, "application/json", _json_bytes(_learning_public(out, include_content=is_post))

    def h_devon_matching(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.matching.query import matching_is_write, matching_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","surface","owner","n","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in ("text","args","query","owner"):
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if matching_is_write(action):
                raise HttpError(400, "bad_input", f"matching {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("n", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","n"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = matching_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "matching_failed"), str(out.get("error") or "matching failed")[:400])
        return 200, "application/json", _json_bytes(_learning_public(out, include_content=is_post))

    def h_devon_missions(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.missions.query import missions_is_write, missions_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","mission_id","name","goal","status_filter","tag","template","note","label","code","priority","tags","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset","status_filter"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if missions_is_write(action):
                raise HttpError(400, "bad_input", f"missions {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("priority", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","priority"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home))
        out = missions_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "missions_failed"), str(out.get("error") or "missions failed")[:400])
        return 200, "application/json", _json_bytes(_missions_public(out, include_content=is_post))

    def h_devon_skills(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.skills.query import skills_is_write, skills_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","name","version","to_version","v1","v2","tag","owner","description","tools","tags","manifest","package","inputs","ticket_id","note","status_filter","min_runs","min_success_rate","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset","status_filter"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if skills_is_write(action):
                raise HttpError(400, "bad_input", f"skills {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("min_runs", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        raw_rate = src.get("min_success_rate")
        if raw_rate is not None and raw_rate != "":
            if isinstance(raw_rate, bool):
                raise HttpError(400, "bad_input", "min_success_rate must be a number")
            try: fields["min_success_rate"] = float(raw_rate)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", "min_success_rate must be a number") from None
            if isinstance(raw_rate, str) and raw_rate.strip().lower() in ("nan","inf","+inf","-inf","infinity"):
                raise HttpError(400, "bad_input", "min_success_rate must be a number")
        for name_ in allowed - {"action","limit","offset","min_runs","min_success_rate"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = skills_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "skills_failed"), str(out.get("error") or "skills failed")[:400])
        return 200, "application/json", _json_bytes(_skills_public(out, include_content=is_post))

    def h_devon_themes(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.themes.query import GET_READS, themes_is_write, themes_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","name","preset","color","light","dark","doodle","dim","stock_id","animated_id","wallpaper_id","id","tenant_id","chat_id","chat_kind","actor_id","actor_role","is_system_owner","participants","sender_id","sender_role","edit_info","route","allow_discard_risk","image_b64","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if themes_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"themes {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        raw_dim = src.get("dim")
        if raw_dim is not None and raw_dim != "":
            if isinstance(raw_dim, bool):
                raise HttpError(400, "bad_input", "dim must be a number in [0, 1]")
            try: fields["dim"] = float(raw_dim)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", "dim must be a number in [0, 1]") from None
            if isinstance(raw_dim, str) and raw_dim.strip().lower() in ("nan","inf","+inf","-inf","infinity"):
                raise HttpError(400, "bad_input", "dim must be a number in [0, 1]")
        for name_ in allowed - {"action","limit","offset","dim"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = themes_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "themes_failed"), str(out.get("error") or "themes failed")[:400])
        return 200, "application/json", _json_bytes(_themes_public(out, include_content=is_post))

    def h_devon_richmsg(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.richmsg.query import GET_READS, richmsg_is_write, richmsg_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","kind","name","occasion","palette","typography","layout","motif","animation","seed","count","width","fields","spec","design","personal","tenant_id","chat_id","to","sender_id","sender_name","chat_kind","mode","relation","consent_context","owner_override","intent_id","idempotency_key","confirm_token","token","category","devon_status","currency","request_from","note","amount_minor","headline","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if richmsg_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"richmsg {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("count", None), ("width", None), ("amount_minor", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","count","width","amount_minor"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = richmsg_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "richmsg_failed"), str(out.get("error") or "richmsg failed")[:400])
        return 200, "application/json", _json_bytes(_richmsg_public(out, include_content=is_post))

    def h_devon_stickers(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.stickers.query import GET_READS, stickers_is_write, stickers_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","query","name","pack","tag","tags","ref","id","sticker_id","principal_kind","principal_id","tenant_id","actor_id","actor_role","is_system_owner","animated","data_b64","emoji","emojis","count","target","target_key","idempotency_key","sequence_id","event","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if stickers_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"stickers {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("count", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","count"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = stickers_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "stickers_failed"), str(out.get("error") or "stickers failed")[:400])
        return 200, "application/json", _json_bytes(_stickers_public(out, include_content=is_post))

    def h_devon_audiosticker(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.audiosticker.query import GET_READS, audiosticker_is_write, audiosticker_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","tenant_id","user_id","actor_id","chat_id","pack_name","pack_author","name","author","image_b64","audio_b64","video_b64","webp_b64","ogg_b64","pcm_b64","seconds","animated","platform","state_filter","session_id","emojis","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if audiosticker_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"audiosticker {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        raw_seconds = src.get("seconds")
        if raw_seconds is not None and raw_seconds != "":
            if isinstance(raw_seconds, bool):
                raise HttpError(400, "bad_input", "seconds must be a number")
            try: fields["seconds"] = float(raw_seconds)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", "seconds must be a number") from None
            if isinstance(raw_seconds, str) and raw_seconds.strip().lower() in ("nan","inf","+inf","-inf","infinity"):
                raise HttpError(400, "bad_input", "seconds must be a number")
        for name_ in allowed - {"action","limit","offset","seconds"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = audiosticker_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "audiosticker_failed"), str(out.get("error") or "audiosticker failed")[:400])
        return 200, "application/json", _json_bytes(_audiosticker_public(out, include_content=is_post))

    def h_devon_compat(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.compat.query import GET_READS, compat_is_write, compat_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","name","binary","module","purpose","install","fallback","dist_name","min_version","label","present","present_only","missing_only","versions","binary_versions","allow_import","extra_env","keep","workers","old_index","new_index","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if compat_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"compat {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("keep", None), ("workers", None), ("old_index", None), ("new_index", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","keep","workers","old_index","new_index"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = compat_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "compat_failed"), str(out.get("error") or "compat failed")[:400])
        return 200, "application/json", _json_bytes(_compat_public(out, include_content=is_post))

    def h_devon_organs_bus(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.organs_bus.query import (GET_READS, organs_bus_is_write, organs_bus_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","kind","kinds","src","dst","topic","payload","event","events","event_id","id","reason","priority","owner","workers","max_pending","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if organs_bus_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"organs_bus {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("max_pending", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        raw_priority = src.get("priority")
        if raw_priority is not None and raw_priority != "":
            if isinstance(raw_priority, bool):
                raise HttpError(400, "bad_input", "priority must be a finite number")
            try: fields["priority"] = float(raw_priority)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", "priority must be a finite number") from None
            if fields["priority"] != fields["priority"] or abs(fields["priority"]) == float("inf"):
                raise HttpError(400, "bad_input", "priority must be a finite number")
        for name_ in allowed - {"action","limit","offset","workers","max_pending","priority"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = organs_bus_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "organs_bus_failed"), str(out.get("error") or "organs_bus failed")[:400])
        return 200, "application/json", _json_bytes(_organs_bus_public(out, include_content=is_post))

    def h_devon_exporter(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.exporter.query import (GET_READS, exporter_is_write,
                                             exporter_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","dialogs","format","name","tenant_id","owner_id","actor_id","window_turns","min_turns","workers","owner_override_exclusions","dialog_keys","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if exporter_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"exporter {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("window_turns", None), ("min_turns", None), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","window_turns","min_turns","workers"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = exporter_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "exporter_failed"), str(out.get("error") or "exporter failed")[:400])
        return 200, "application/json", _json_bytes(_exporter_public(out, include_content=is_post))


    def h_devon_relay(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.relay.query import (GET_READS, relay_is_write,
                                          relay_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","ref","refs","repo","title","body","reporter","reporter_id","origin_platform","origin_chat","origin_thread","ticket_type","labels","tickets","comments","state","tenant_id","owner_id","actor_id","workers","owner_lane","stale_after_s","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if relay_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"relay {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("stale_after_s", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","stale_after_s"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = relay_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "relay_failed"), str(out.get("error") or "relay failed")[:400])
        return 200, "application/json", _json_bytes(_relay_public(out, include_content=is_post))


    def h_devon_triage(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.triage.query import (GET_READS, triage_is_write,
                                           triage_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","repo","key","number","decision_id","option","note","decision_status","issue","issues","prs","title","body","keep","fetch_limit","max_age_days","owner_lane","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if triage_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"triage {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("number", None), ("keep", None), ("fetch_limit", None), ("max_age_days", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","number","keep","fetch_limit","max_age_days"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = triage_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "triage_failed"), str(out.get("error") or "triage failed")[:400])
        return 200, "application/json", _json_bytes(_triage_public(out, include_content=is_post))

    def h_devon_triggers(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.triggers.query import (GET_READS,
                                             triggers_is_write,
                                             triggers_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","ref","name","source","condition","trigger_action","action_params","template","params","cooldown_s","poll_s","mode","conditions","enabled","workers","force","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if triggers_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"triggers {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("cooldown_s", "poll_s"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            try: fields[name_] = float(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be a number") from None
            if isinstance(raw, str) and raw.strip().lower() in ("nan","inf","+inf","-inf","infinity"):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
        for name_ in allowed - {"action","limit","offset","workers","cooldown_s","poll_s"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = triggers_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "triggers_failed"), str(out.get("error") or "triggers failed")[:400])
        return 200, "application/json", _json_bytes(_triggers_public(out, include_content=is_post))

    def h_devon_sync(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.sync.query import GET_READS, sync_is_write, sync_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","key","value","records","name","kind","amount","item_id","direction","peer_db","hub_url","hub","publish","apply","ping","workers","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if sync_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"sync {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("amount", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","amount"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = sync_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "sync_failed"), str(out.get("error") or "sync failed")[:400])
        return 200, "application/json", _json_bytes(_sync_public(out, include_content=is_post))


    def h_devon_marketing(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.marketing.query import GET_READS, marketing_is_write, marketing_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","name","kind","brand","account","platform","topic","template","provider","recipient","subject","body","rule","preset","rule_id","adset_id","draft_id","prompts","competitors","vars","metrics","rate_per_minute","workers","enabled","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if marketing_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"marketing {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("rate_per_minute", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","rate_per_minute"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = marketing_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "marketing_failed"), str(out.get("error") or "marketing failed")[:400])
        return 200, "application/json", _json_bytes(_marketing_public(out, include_content=is_post))

    def h_devon_immune(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.immune.query import GET_READS, immune_is_write, immune_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","pattern","reason","antibody_id","grant_id","process_id","artifact","kind","pathogen_class","casefile_id","seconds","spawned","growth","tokens","grants","errors","system","resolved","workers","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if immune_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"immune {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = immune_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "immune_failed"), str(out.get("error") or "immune failed")[:400])
        return 200, "application/json", _json_bytes(_immune_public(out, include_content=is_post))

    def h_devon_sources(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.sources.query import GET_READS, sources_is_write, sources_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","name","url","kind","note","subject","title","provider","format","level","description","provenance","slug","platform","license_tier","category","state","from_slug","to_slug","homepage","license_id","critical","open_source","discontinued","active_only","critical_only","owner","categories","platforms","signals","since_year","likes","comments","alternatives_count","workers","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if sources_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"sources {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("since_year", None), ("likes", None), ("comments", None), ("alternatives_count", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","since_year","likes","comments","alternatives_count"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = sources_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "sources_failed"), str(out.get("error") or "sources failed")[:400])
        return 200, "application/json", _json_bytes(_sources_public(out, include_content=is_post))

    def h_devon_polyglot(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.polyglot.query import GET_READS, polyglot_is_write, polyglot_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","language","work_kind","status","system","tool","argv","payload","weights","deadline_ms","timeout_s","nbytes","repeats","prefer_native","execute","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if polyglot_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"polyglot {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("deadline_ms", None), ("nbytes", None), ("repeats", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","deadline_ms","nbytes","repeats"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = polyglot_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "polyglot_failed"), str(out.get("error") or "polyglot failed")[:400])
        return 200, "application/json", _json_bytes(_polyglot_public(out, include_content=is_post))

    def h_devon_museum_failures(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.museum_failures.query import GET_READS, museum_failures_is_write, museum_failures_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","site","site_prefix","exc_type","contains","fingerprint","message","detail","rows","dedup","keep_last","total_ever","threshold","buckets","burst","since","until","bucket_s","window_s","now","older_than","timeout_s","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if museum_failures_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"museum_failures {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("keep_last", None), ("total_ever", None), ("threshold", None), ("buckets", None), ("burst", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","keep_last","total_ever","threshold","buckets","burst"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = museum_failures_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "museum_failures_failed"), str(out.get("error") or "museum_failures failed")[:400])
        return 200, "application/json", _json_bytes(_museum_failures_public(out, include_content=is_post))

    def h_devon_tier0_rollback(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.tier0_rollback.query import GET_READS, tier0_rollback_is_write, tier0_rollback_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","name","names","status","statuses","contains","description","metadata","depends_on","cascade","force","workers","timeout_s","attempts","backoff_s","max_backoff_s","keep_last","stuck_after_s","history_limit","jobs","sleep_s","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if tier0_rollback_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"tier0_rollback {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("attempts", None), ("keep_last", None), ("history_limit", None), ("jobs", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","attempts","keep_last","history_limit","jobs"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = tier0_rollback_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502,"rollback_failed":409}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "tier0_rollback_failed"), str(out.get("error") or "tier0_rollback failed")[:400])
        return 200, "application/json", _json_bytes(_tier0_rollback_public(out, include_content=is_post))

    def h_devon_execbox(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.execbox.query import GET_READS, execbox_is_write, execbox_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","code","stdin","lang","language","filename","contains","status","expected","argv","jobs","refresh","available_only","timeout_s","max_rounds","workers","proof_jobs","sleep_s","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if execbox_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"execbox {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("max_rounds", None), ("workers", None), ("proof_jobs", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","max_rounds","workers","proof_jobs"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = execbox_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "execbox_failed"), str(out.get("error") or "execbox failed")[:400])
        return 200, "application/json", _json_bytes(_execbox_public(out, include_content=is_post))

    def h_devon_self_improvement(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.self_improvement.query import GET_READS, self_improvement_is_write, self_improvement_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","status","department","outcome_action","detail","success","gate_passed","promoted","forced","measurable","threshold","timeout_s","workers","full","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if self_improvement_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"self_improvement {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = self_improvement_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "self_improvement_failed"), str(out.get("error") or "self_improvement failed")[:400])
        return 200, "application/json", _json_bytes(_self_improvement_public(out, include_content=is_post))

    def h_devon_anticipation(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.anticipation.query import GET_READS, anticipation_is_write, anticipation_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","mechanism","mechanisms","guards","components","detail","weight","budget","seed","profile","full","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if anticipation_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"anticipation {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("budget", None), ("seed", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","budget","seed"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = anticipation_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "anticipation_failed"), str(out.get("error") or "anticipation failed")[:400])
        return 200, "application/json", _json_bytes(_anticipation_public(out, include_content=is_post))

    def h_devon_tech_radar(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.tech_radar.query import GET_READS, tech_radar_is_write, tech_radar_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","name","kind","summary","department","departments","capabilities","maturity","trust","cost","breaking","budget","assumption_id","full","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if tech_radar_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"tech_radar {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("budget", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","budget"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = tech_radar_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "tech_radar_failed"), str(out.get("error") or "tech_radar failed")[:400])
        return 200, "application/json", _json_bytes(_tech_radar_public(out, include_content=is_post))

    def h_devon_meta(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.meta.query import GET_READS, meta_is_write, meta_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","keyword","status","full","workers","scan_limit","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if meta_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"meta {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("scan_limit", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in allowed - {"action","limit","offset","workers","scan_limit"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = meta_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "meta_failed"), str(out.get("error") or "meta failed")[:400])
        return 200, "application/json", _json_bytes(_meta_public(out, include_content=is_post))

    def h_devon_system_profile(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.system_profile.query import (
            GET_READS, system_profile_is_write, system_profile_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","query","configured_kind","public_ip","full","workers","max_age_s","probe_timeout_s","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if system_profile_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"system_profile {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("max_age_s", "probe_timeout_s"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action","limit","offset","workers","max_age_s","probe_timeout_s"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = system_profile_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "system_profile_failed"), str(out.get("error") or "system_profile failed")[:400])
        return 200, "application/json", _json_bytes(_system_profile_public(out, include_content=is_post))

    def h_devon_capability_ladder(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.capability_ladder.query import (
            GET_READS, capability_ladder_is_write,
            capability_ladder_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","query","name","mission","missions","seed","hour","minute","window_days","stale_assumptions","adoption_lags_days","department_score","provider_probe","live_proof_records","record_history","full","apply","now","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if capability_ladder_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"capability_ladder {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("seed", None), ("hour", None), ("minute", None), ("stale_assumptions", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("window_days", "department_score", "now"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action","limit","offset","seed","hour","minute","stale_assumptions","window_days","department_score","now"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = capability_ladder_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "capability_ladder_failed"), str(out.get("error") or "capability_ladder failed")[:400])
        return 200, "application/json", _json_bytes(_capability_ladder_public(out, include_content=is_post))

    def h_devon_godtier(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.godtier.query import (
            GET_READS, godtier_is_write, godtier_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","query","name","grade","layer","workers","min_modules","min_score","max_score","proof_modules","full","refresh","include_trivial","learning_stats","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if godtier_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"godtier {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("workers", None), ("min_modules", None), ("proof_modules", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("min_score", "max_score"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action","limit","offset","workers","min_modules","proof_modules","min_score","max_score"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = godtier_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "godtier_failed"), str(out.get("error") or "godtier failed")[:400])
        return 200, "application/json", _json_bytes(_godtier_public(out, include_content=is_post))

    def h_devon_autonomy(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.autonomy.query import (
            GET_READS, autonomy_is_write, autonomy_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","query","name","id","firing_id","item_id","what_fired","evidence","model","did","happened","victim","preempted_by","reason","victim_priority","incoming_priority","priority","current","incoming","kind","title","detail","note","organ","state","intensity","profile","quiet_hours","force","busy","quiet_start","quiet_end","now","ts","urgency","importance","interruptibility","deadline_ts","tz_offset","ceiling_tokens","ceiling_cost","ceiling_seconds","spent_tokens","spent_cost","spent_seconds","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if autonomy_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"autonomy {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("quiet_start", None), ("quiet_end", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("now","ts","urgency","importance","interruptibility","deadline_ts","tz_offset","ceiling_tokens","ceiling_cost","ceiling_seconds","spent_tokens","spent_cost","spent_seconds"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action","limit","offset","quiet_start","quiet_end","now","ts","urgency","importance","interruptibility","deadline_ts","tz_offset","ceiling_tokens","ceiling_cost","ceiling_seconds","spent_tokens","spent_cost","spent_seconds"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = autonomy_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "autonomy_failed"), str(out.get("error") or "autonomy failed")[:400])
        return 200, "application/json", _json_bytes(_autonomy_public(out, include_content=is_post))

    def h_devon_cognition(self, request: Request) -> tuple[int, str, bytes]:
        from types import SimpleNamespace
        from nomorals.cognition.query import (
            GET_READS, cognition_is_write, cognition_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action","text","args","contains","query","name","id","task","task_kind","capability","model","model_id","skill_id","tool","error","failure_class","cluster_key","note","candidates","kind","objective","strategy","success","confidence","predicted_confidence","latency_s","cost","ts","index","workers","tenant_id","owner_id","actor_id","limit","offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if cognition_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"cognition {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0), ("index", None), ("workers", None)):
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ("confidence","predicted_confidence","latency_s","cost","ts"):
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action","limit","offset","index","workers","confidence","predicted_confidence","latency_s","cost","ts"}:
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = cognition_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "cognition_failed"), str(out.get("error") or "cognition failed")[:400])
        return 200, "application/json", _json_bytes(_cognition_public(out, include_content=is_post))

    def h_devon_web(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 273: composed web query; GET catalog reads only,
        # content/filters/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.web.query import (
            GET_READS, web_is_write, web_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'title', 'heading', 'body', 'manage_line', 'name', 'detail', 'success', 'updated_at', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if web_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"web {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['updated_at', 'latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None]]} - set(['updated_at', 'latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = web_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "web_failed"), str(out.get("error") or "web failed")[:400])
        return 200, "application/json", _json_bytes(_web_public(out, include_content=is_post))

    def h_devon_tui(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 274: composed tui query; GET catalog reads only,
        # content/filters/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.tui.query import (
            GET_READS, tui_is_write, tui_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'name', 'theme', 'notation', 'detail', 'buffer', 'history', 'lines', 'colors', 'success', 'latency_ms', 'width', 'height', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if tui_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"tui {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['width', None], ['height', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['width', None], ['height', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = tui_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "tui_failed"), str(out.get("error") or "tui failed")[:400])
        return 200, "application/json", _json_bytes(_tui_public(out, include_content=is_post))

    def h_devon_retrieval(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 275: composed retrieval query; GET catalog reads only,
        # content/filters/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.retrieval.query import (
            GET_READS, retrieval_is_write, retrieval_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'name', 'detail', 'doc_id', 'id', 'doc', 'docs', 'queries', 'texts', 'qrels', 'rankings', 'weights', 'items', 'payload', 'mode', 'success', 'diversify', 'replace', 'chunk', 'latency_ms', 'min_score', 'mmr_lambda', 'top', 'k', 'chunk_chars', 'chunk_overlap', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if retrieval_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"retrieval {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['top', None], ['k', None], ['chunk_chars', None], ['chunk_overlap', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms', 'min_score', 'mmr_lambda']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['top', None], ['k', None], ['chunk_chars', None], ['chunk_overlap', None]]} - set(['latency_ms', 'min_score', 'mmr_lambda']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = retrieval_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "retrieval_failed"), str(out.get("error") or "retrieval failed")[:400])
        return 200, "application/json", _json_bytes(_retrieval_public(out, include_content=is_post))

    def h_devon_files(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 276: composed files query; GET catalog reads only,
        # content/filters/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.files.query import (
            GET_READS, files_is_write, files_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'name', 'detail', 'ref', 'refs', 'dest', 'shelf', 'title', 'container', 'platform', 'chat_id', 'caption', 'kind', 'extensions', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if files_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"files {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = files_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "files_failed"), str(out.get("error") or "files failed")[:400])
        return 200, "application/json", _json_bytes(_files_public(out, include_content=is_post))

    def h_devon_context(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 277: composed context query; GET catalog reads only,
        # content/records/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.context.query import (
            GET_READS, context_is_write, context_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'name', 'detail', 'other', 'profile', 'profile_kind', 'ordering', 'mode', 'chat_key', 'platform', 'kind', 'sender_id', 'focus', 'sections', 'records', 'history', 'rooms', 'keep', 'budget_tokens', 'max_tokens', 'keep_last_n', 'keep_n', 'breakpoints', 'workers', 'success', 'is_owner_chat', 'owner_override', 'latency_ms', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if context_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"context {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['budget_tokens', None], ['max_tokens', None], ['keep_last_n', None], ['keep_n', None], ['breakpoints', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['budget_tokens', None], ['max_tokens', None], ['keep_last_n', None], ['keep_n', None], ['breakpoints', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = context_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "context_failed"), str(out.get("error") or "context failed")[:400])
        return 200, "application/json", _json_bytes(_context_public(out, include_content=is_post))

    def h_devon_console(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 278: composed console query; GET catalog reads only,
        # content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.console.query import (
            GET_READS, console_is_write, console_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'args', 'contains', 'query', 'name', 'detail', 'mode', 'style', 'format', 'title', 'organ', 'severity', 'role', 'label', 'snapshot', 'state', 'events', 'entries', 'rows', 'values', 'commands', 'queries', 'prefixes', 'views', 'adapters', 'labels', 'headers', 'success', 'color', 'battery_low', 'owner', 'workers', 'width', 'seed', 'tokens', 'value', 'ngn', 'window_s', 'latency_ms', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if console_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"console {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['width', None], ['seed', None], ['tokens', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['value', 'ngn', 'window_s', 'latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['width', None], ['seed', None], ['tokens', None]]} - set(['value', 'ngn', 'window_s', 'latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = console_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "console_failed"), str(out.get("error") or "console failed")[:400])
        return 200, "application/json", _json_bytes(_console_public(out, include_content=is_post))

    def h_devon_vision(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 279: composed vision query; GET catalog reads only,
        # content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.vision.query import (
            GET_READS, vision_is_write, vision_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'mode', 'profile_kind', 'backend', 'kind', 'language', 'image_b64', 'image2_b64', 'images_b64', 'backends', 'ocr_text', 'answer', 'report', 'success', 'owner', 'parallel', 'use_cache', 'synthetic', 'seed', 'width', 'height', 'workers', 'psm', 'latency_ms', 'timeout_s', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if vision_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"vision {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['seed', None], ['width', None], ['height', None], ['workers', None], ['psm', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms', 'timeout_s']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['seed', None], ['width', None], ['height', None], ['workers', None], ['psm', None]]} - set(['latency_ms', 'timeout_s']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = vision_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "vision_failed"), str(out.get("error") or "vision failed")[:400])
        return 200, "application/json", _json_bytes(_vision_public(out, include_content=is_post))

    def h_devon_archives(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 280: composed archives query; GET catalog reads
        # only, content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.archives.query import (
            GET_READS, archives_is_write, archives_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'mode', 'kind', 'container', 'format', 'member', 'data_b64', 'members', 'member_names', 'before', 'after', 'success', 'owner', 'workers', 'count', 'size_kib', 'latency_ms', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if archives_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"archives {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None], ['count', None], ['size_kib', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None], ['count', None], ['size_kib', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = archives_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "archives_failed"), str(out.get("error") or "archives failed")[:400])
        return 200, "application/json", _json_bytes(_archives_public(out, include_content=is_post))

    def h_devon_plugins(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 284: composed plugins query; GET catalog reads
        # only, content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.plugins.query import (
            GET_READS, plugins_is_write, plugins_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'version', 'spec', 'manifest', 'manifests', 'theme', 'profile', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if plugins_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"plugins {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = plugins_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "plugins_failed"), str(out.get("error") or "plugins failed")[:400])
        return 200, "application/json", _json_bytes(_plugins_public(out, include_content=is_post))

    def h_devon_craft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 283: composed craft query; GET catalog reads
        # only, content/writes POST-only, tenant+owner fail-closed.
        from types import SimpleNamespace
        from nomorals.craft.query import (
            GET_READS, craft_is_write, craft_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = set(['action', 'text', 'contains', 'query', 'name', 'detail', 'goal', 'preset', 'domain', 'occupation', 'level', 'writes', 'live_knowledge', 'draft_knowledge', 'produced', 'tool_executed', 'operated', 'success', 'latency_ms', 'workers', 'tenant_id', 'owner_id', 'actor_id', 'limit', 'offset'])
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(400, "bad_input", f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input", "action must be a string")
        action = str(raw_action or "status").strip().lower().replace("-", "_")
        if not is_post:
            for name_ in allowed - {"action","limit","offset"}:
                if name_ in src:
                    raise HttpError(400, "bad_input", f"{name_} is POST-only and never rides a query string")
            if craft_is_write(action) or action not in GET_READS:
                raise HttpError(400, "bad_input", f"craft {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in [['limit', 20], ['offset', 0], ['workers', None]]:
            raw = src.get(name_)
            if raw is None or raw == "":
                if default is not None: fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
            try: fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input", f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input", f"{name_} must be an integer")
        for name_ in ['latency_ms']:
            raw = src.get(name_)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise HttpError(400, "bad_input", f"{name_} must be a number")
            fields[name_] = raw
        for name_ in allowed - {"action"} - {n for n,_ in [['limit', 20], ['offset', 0], ['workers', None]]} - set(['latency_ms']):
            if name_ in src: fields[name_] = src.get(name_)
        home = os.path.expanduser((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(home_path=home),
                                  actor="owner")
        out = craft_query(action=action, context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input":400,"not_found":404,"refused":403,"unavailable":503,"upstream":502}.get(str(out.get("error_kind")),502)
            raise HttpError(status, str(out.get("error_kind") or "craft_failed"), str(out.get("error") or "craft failed")[:400])
        return 200, "application/json", _json_bytes(_craft_public(out, include_content=is_post))

    def h_devon_family(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 234: composed family query; GET reads only, add/revoke/role/item_add/item_share/item_delete/check/safety_set/export POST-only so a name, body, check text, term or export never rides a query string. Owner-context roster authority; root <home>/family (NM_FAMILY_ROOT honoured); reads create nothing; paths/terms never leave on GET.
        from types import SimpleNamespace
        from nomorals.family.query import (
            family_is_write, family_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "query", "person_id", "name", "role", "locale", "reason", "item_id", "kind", "title", "body", "visibility", "text", "scope", "actor_id", "include_revoked", "confirm", "enabled", "child_mode", "teen_mode", "extra_terms", "removed_terms", "add_terms", "remove_terms", "limit", "offset"}
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post:
            for name_ in ("name", "reason", "kind", "title", "body", "visibility", "text", "confirm", "enabled", "child_mode", "teen_mode", "extra_terms", "removed_terms", "add_terms", "remove_terms",):
                if name_ in src:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} is POST-only and never rides "
                        "a query string")
            if family_is_write(action):
                raise HttpError(
                    400, "bad_input",
                    f"family {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if raw is None or raw == "":
                fields[name_] = default
                continue
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"{name_} must be an integer") from None
            if isinstance(raw, str) and str(
                    fields[name_]) != raw.strip().lstrip("+"):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
        for name_ in ():
            if name_ in src and src.get(name_) not in (None, ""):
                raw = src[name_]
                if isinstance(raw, bool) or isinstance(raw, float):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
                try:
                    fields[name_] = int(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
                if isinstance(raw, str) and str(
                        fields[name_]) != raw.strip().lstrip("+"):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer")
        for name_ in ("query", "person_id", "name", "role", "locale", "reason", "item_id", "kind", "title", "body", "visibility", "text", "scope", "actor_id", "include_revoked", "confirm", "enabled", "child_mode", "teen_mode", "extra_terms", "removed_terms", "add_terms", "remove_terms",):
            if name_ in src:
                fields[name_] = src.get(name_)
        home = os.path.expanduser(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=home))
        out = family_query(action=action, context=context,
                           **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "family_failed"),
                            str(out.get("error")
                                or "family failed")[:400])
        return 200, "application/json", _json_bytes(
            _family_public(out, include_content=is_post))

    def h_devon_hashcrack(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 193: composed hashcrack query; GET reads only
        # (status/home/actions/algorithms/modes/corpus — the
        # organ catalogues and corpus counts), detect/hash/
        # mutate/markov/crack/benchmark/corpus_list/learn/
        # forget/generate POST-only so a target digest or word
        # never rides a query string. The database opens via
        # factory after validation, so a bad request never
        # touches the learned-corpus store; wordlist/output
        # paths confine to <NM_HOME>/workspace.
        from nomorals.tools.hashcrack import (hashcrack_is_write,
                                              hashcrack_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and hashcrack_is_write(action):
            raise HttpError(400, "bad_input",
                            f"hashcrack {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        # The catalogue filter may ride a query string; every
        # content-bearing field is POST-body only.
        raw_query = src.get("query")
        if raw_query is not None \
                and not isinstance(raw_query, str):
            raise HttpError(400, "bad_input",
                            "query must be a string")
        fields["query"] = raw_query or ""
        if is_post:
            for name_ in ("target", "word", "algo", "mode",
                          "wordlist", "charset", "output"):
                raw = src.get(name_)
                if raw is not None \
                        and not isinstance(raw, str):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be a string")
                fields[name_] = raw
            fields["target"] = fields["target"] or ""
            fields["algo"] = fields["algo"] or ""
            fields["wordlist"] = fields["wordlist"] or ""
            fields["charset"] = fields["charset"] or ""
            fields["output"] = fields["output"] or ""
            for name_ in ("min_len", "max_len",
                          "max_candidates", "threads", "count"):
                raw = src.get(name_)
                if isinstance(raw, bool) \
                        or isinstance(raw, float):
                    raise HttpError(400, "bad_input",
                                    f"{name_} must be an integer")
                try:
                    fields[name_] = int(raw) \
                        if raw not in (None, "") else None
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
            raw_secs = src.get("secs")
            if raw_secs is not None and (
                    isinstance(raw_secs, bool)
                    or not isinstance(raw_secs, (int, float))):
                raise HttpError(400, "bad_input",
                                "secs must be a number")
            fields["secs"] = raw_secs
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")

        def _context() -> Any:
            from types import SimpleNamespace

            from nomorals.core.config import Settings
            from nomorals.storage.db import Database
            return SimpleNamespace(
                db=Database(os.path.join(home, "nomorals.db")),
                settings=Settings(home=home))

        out = hashcrack_query(action=action, home=home,
                              context_factory=_context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "hashcrack_failed"),
                            str(out.get("error")
                                or "hashcrack failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_datatools(
            self, request: Request) -> tuple[int, str, bytes]:
        # Wave 190: composed datatools query; GET reads only
        # (status/home/actions/formats/format/conversions/
        # diagnostics — the organ's catalogues), detect/validate/
        # beautify/minify/fix/convert POST-only so pasted text
        # never rides a query string.  No home is passed: the
        # organ is pure local work with no store — the same
        # textfmt the brain tools and nm fmt drive.
        from nomorals.tools.datatools import (
            datatools_is_write, datatools_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        raw_action = src.get("action")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            raise HttpError(400, "bad_input",
                            "action must be a string")
        action = str(raw_action or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and datatools_is_write(action):
            raise HttpError(400, "bad_input",
                            f"datatools {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        # Read-safe fields may ride a query string; the pasted
        # text itself is POST-body only.
        for name_ in ("query", "name", "format", "from_format",
                      "to_format"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ("auto" if name_ == "format"
                                    else "")
        raw_text = src.get("text") if is_post else None
        if raw_text is not None and not isinstance(raw_text, str):
            raise HttpError(400, "bad_input",
                            "text must be a string")
        fields["text"] = raw_text or ""
        out = datatools_query(action=action, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503,
                      "upstream": 502}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "datatools_failed"),
                            str(out.get("error")
                                or "datatools failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_codecard(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 183: composed codecard query; GET reads only,
        # render POST-only so code text never rides a query
        # string. Workspace is <NM_HOME>/workspace (same tree the
        # brain tool renders into); file/out confined there.
        from types import SimpleNamespace

        from nomorals.tools.codecard import (codecard_is_write,
                                             codecard_query)
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and codecard_is_write(action):
            raise HttpError(400, "bad_input",
                            f"codecard {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_font = src.get("font_size")
        if isinstance(raw_font, bool) or isinstance(raw_font, float):
            raise HttpError(400, "bad_input",
                            "font_size must be an integer")
        try:
            fields["font_size"] = int(raw_font) \
                if raw_font not in (None, "") else None
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "font_size must be an integer") from None
        for name_ in ("chrome", "watermark", "line_numbers"):
            raw = src.get(name_)
            if raw in (None, ""):
                fields[name_] = None
            elif isinstance(raw, bool):
                fields[name_] = raw
            elif isinstance(raw, str) and raw.strip().lower() in (
                    "true", "false"):
                fields[name_] = raw.strip().lower() == "true"
            else:
                raise HttpError(400, "bad_input",
                                f"{name_} must be true or false")
        for name_ in ("code", "file", "language", "theme",
                      "preset", "title", "out", "query"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        if not fields["preset"]:
            fields["preset"] = "carbon"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(
            workspace=os.path.join(home, "workspace"),
            settings=SimpleNamespace(
                home=home,
                workspace_dir=os.path.join(home, "workspace")))
        out = codecard_query(action=action, home=home,
                             context=context, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "codecard_failed"),
                            str(out.get("error")
                                or "codecard failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_fleet(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 182: composed fleet query; GET reads only,
        # create/dispatch/approve/cleanup/recover POST-only.
        # Home is NM_HOME (same store the brain tool and
        # `nm fleet` drive); repo paths confined to
        # <NM_HOME>/workspace. This surface carries no agent
        # context, so dispatch is honestly unavailable here —
        # dispatch from chat/CLI where the coding agent lives.
        from types import SimpleNamespace

        from nomorals.tools.fleet import fleet_is_write, fleet_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        action = str(src.get("action") or "status").strip().lower() \
            .replace("-", "_")
        if not is_post and fleet_is_write(action):
            raise HttpError(400, "bad_input",
                            f"fleet {action} is POST-only")
        fields: dict[str, Any] = {}
        for name_, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                fields[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        raw_wait = src.get("wait")
        if isinstance(raw_wait, bool):
            raise HttpError(400, "bad_input",
                            "wait must be a number of seconds")
        try:
            fields["wait"] = float(raw_wait) \
                if raw_wait not in (None, "") else 0
        except (TypeError, ValueError):
            raise HttpError(400, "bad_input",
                            "wait must be a number of seconds") \
                from None
        for name_ in ("fleet", "repo", "name", "brief", "key",
                      "task", "base", "state"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw or ""
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        context = SimpleNamespace(settings=SimpleNamespace(
            home=home,
            workspace_dir=os.path.join(home, "workspace")))
        out = fleet_query(action=action, home=home, context=context,
                          **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "fleet_failed"),
                            str(out.get("error")
                                or "fleet failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_figcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 170: composed figcraft query; GET reads only,
        # writes/render/collab POST-only, workspace-confined.
        from nomorals.tools.figcraft import figcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "inspect", "pages",
                 "nodes", "flows", "parity", "attribution")
        writes = ("create", "add", "set", "style", "text",
                  "component", "instance", "prototype", "render",
                  "collab")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown figcraft action {action!r}")
        nums = {}
        for name_, default in (("limit", 20), ("offset", 0),
                               ("node", 0), ("parent", 0),
                               ("source_id", 0), ("page", 0),
                               ("destination", 0)):
            raw = src.get(name_)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            try:
                nums[name_] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer") from None
        floats = {}
        for name_, default in (("x", 0.0), ("y", 0.0),
                               ("width", 0.0), ("height", 0.0),
                               ("opacity", None),
                               ("corner_radius", None)):
            raw = src.get(name_)
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            try:
                floats[name_] = float(raw) \
                    if raw not in (None, "") else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number") from None
        text = {}
        for name_ in ("source", "output", "kind", "name", "text",
                      "fill", "title", "trigger", "interaction"):
            raw = src.get(name_)
            if raw is not None and not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            text[name_] = raw or ""
        if not text["trigger"]:
            text["trigger"] = "on-click"
        if not text["interaction"]:
            text["interaction"] = "navigate"
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = figcraft_query(action=action, home=home,
                             **text, **nums, **floats)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "figcraft_failed"),
                            str(out.get("error")
                                or "figcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_filmcraft(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 169: composed filmcraft query; GET reads only,
        # writes POST-only, workspace-confined.
        from nomorals.tools.filmcraft import filmcraft_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        reads = ("status", "home", "actions", "projects", "show",
                 "tracks", "clips", "transitions", "markers",
                 "validate", "effects", "compositions", "comp_show",
                 "layers", "probe_aep")
        writes = ("create", "add_clip", "insert", "split", "trim",
                  "lift", "extract", "ripple_delete", "transition",
                  "title", "caption", "marker", "grade", "duck",
                  "export_srt", "render", "delete", "comp_create",
                  "comp_add_layer", "comp_keyframe",
                  "comp_expression", "comp_effect", "comp_camera",
                  "comp_preview", "comp_render", "comp_delete")
        if not is_post and action not in reads:
            raise HttpError(
                400, "bad_input",
                f"{action} is POST-only" if action in writes
                else f"unknown filmcraft action {action!r}")
        fields = {}
        for name_ in ("limit", "offset", "width", "height",
                      "font_size", "layer"):
            raw = src.get(name_)
            if raw in (None, ""):
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be an integer")
            if isinstance(raw, str):
                try:
                    raw = int(raw)
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be an integer") from None
            fields[name_] = raw
        for name_ in ("at", "duration", "start", "gain", "speed",
                      "delta", "time", "lift", "gamma",
                      "saturation", "duck_gain", "opacity",
                      "fov_y", "value", "fps"):
            raw = src.get(name_)
            if raw in (None, ""):
                continue
            if isinstance(raw, bool):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a number")
            if isinstance(raw, str):
                try:
                    raw = float(raw)
                except ValueError:
                    raise HttpError(
                        400, "bad_input",
                        f"{name_} must be a number") from None
            fields[name_] = raw
        for name_ in ("name", "track", "source", "kind", "clip",
                      "edge", "from_id", "to_id", "align", "text",
                      "label", "out", "narration_wav", "bed_wav",
                      "profile", "image_path", "blend", "shape",
                      "html", "property", "easing", "expr",
                      "effect", "audio"):
            raw = src.get(name_)
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise HttpError(400, "bad_input",
                                f"{name_} must be a string")
            fields[name_] = raw
        for name_ in ("words", "color", "size", "params",
                      "position", "rotation", "ripple",
                      "allow_full_res", "enabled"):
            raw = src.get(name_)
            if raw is not None:
                fields[name_] = raw
        home = os.environ.get("NM_HOME") or os.path.expanduser(
            "~/.nomorals")
        out = filmcraft_query(action=action, home=home, **fields)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403,
                      "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "filmcraft_failed"),
                            str(out.get("error")
                                or "filmcraft failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_offline(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 144: composed offline query; GET reads, queue drain
        # (sync) POST-only.
        from nomorals.tools.offline import offline_query
        is_post = request.handler.command == "POST"
        src = request.json() if is_post else request.query
        action = str(src.get("action") or "status").strip().lower()
        nums = {}
        for name, default in (("limit", 20), ("offset", 0)):
            raw = src.get(name)
            if isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer")
            try:
                nums[name] = int(raw) if raw not in (None, "") \
                    else default
            except (TypeError, ValueError):
                raise HttpError(400, "bad_input",
                                f"{name} must be an integer") from None
        if not is_post and action == "sync":
            raise HttpError(400, "bad_input", "sync is POST-only")
        out = offline_query(
            action=action, level=str(src.get("level") or ""),
            status=str(src.get("status") or ""),
            feature=str(src.get("feature") or ""), **nums)
        if not out.get("ok"):
            status = {"bad_input": 400, "not_found": 404,
                      "refused": 403, "unavailable": 503}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(status,
                            str(out.get("error_kind")
                                or "offline_failed"),
                            str(out.get("error")
                                or "offline failed")[:400])
        return 200, "application/json", _json_bytes(out)

    def h_devon_translate(self, request: Request) -> tuple[int, str, bytes]:
        # Wave 99: compose the translation ladder organ instead of a
        # raw chat-router bypass; legacy no-action shape kept.
        from nomorals.tools.translate import translate_query

        body = request.json()
        out = translate_query(
            str(body.get("action") or "translate"),
            text=str(body.get("text") or body.get("q") or ""),
            target=str(body.get("target") or body.get("to") or "en"),
            source=str(body.get("source") or body.get("from") or "auto"),
            limit=body.get("limit", 20), offset=body.get("offset", 0))
        if not out.get("ok"):
            raise HttpError(400, "bad_input",
                            str(out.get("error") or "bad translate query")[:400])
        if out.get("action") == "translate":
            out = {**out, "model": out.get("rung") or "devon"}
        return 200, "application/json", _json_bytes(out)

def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")


# ---------------------------------------------------------------------------
# unit conversion — organ lives in nomorals.tools.units (wave 97);
# re-exported here for the legacy import path.
# ---------------------------------------------------------------------------

from nomorals.tools.units import convert_units  # noqa: E402,F401


# ---------------------------------------------------------------------------
# HTTP plumbing + entry point
# ---------------------------------------------------------------------------


def _goals_public(value: Any) -> Any:
    """Endpoint view of a goals answer: user ids and filesystem
    paths stay on the owner's surfaces; goal content travels."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "user_id":
                continue
            if key in ("reply", "text") and isinstance(item, str):
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _goals_public(item)
        return out
    if isinstance(value, list):
        return [_goals_public(item) for item in value]
    return value



def _preferences_public(value: Any) -> Any:
    """Endpoint view of a preferences answer: person ids and
    filesystem paths stay on the owner's surfaces; learned taste
    travels."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("person_id", "home", "path",
                       "corrupt_backup"):
                continue
            if key in ("reply", "text") and isinstance(item, str):
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _preferences_public(item)
        return out
    if isinstance(value, list):
        return [_preferences_public(item) for item in value]
    return value


def _profiles_public(value: Any) -> Any:
    """Endpoint view of a profiles answer: person ids, chat
    keys and filesystem paths stay on the owner's surfaces;
    profile names/settings travel."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("person_id", "chat_key", "home", "path"):
                continue
            if key in ("reply", "text") and isinstance(item, str):
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _profiles_public(item)
        return out
    if isinstance(value, list):
        return [_profiles_public(item) for item in value]
    return value


def _identity_public(value: Any) -> Any:
    """Endpoint view of an identity answer: owner ids and
    filesystem paths stay on the owner's surfaces; document
    types, expiry state and vault references travel (a raw
    document number is never stored, so none can leave)."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("owner_id", "home", "path"):
                continue
            if key in ("reply", "text", "message") \
                    and isinstance(item, str):
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _identity_public(item)
        return out
    if isinstance(value, list):
        return [_identity_public(item) for item in value]
    return value


def _people_public(value: Any, *, include_content: bool) -> Any:
    """Endpoint view of a people answer: filesystem paths
    never leave; on GET, note/topic/gift/obligation content
    and the rendered reply stay off the query-string surface
    (POST reads carry the full record)."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "path"):
                continue
            if not include_content and key in (
                    "notes", "last_topic", "note", "description",
                    "what", "reply", "message"):
                continue
            if key in ("reply", "text", "message") \
                    and isinstance(item, str):
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _people_public(
                    item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_people_public(item,
                                include_content=include_content)
                for item in value]
    return value


def _hub_public(value: Any, *, include_content: bool) -> Any:
    """Endpoint view: paths/secrets never leave; on GET content
    fields and the rendered reply stay off the query surface."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "path", "token", "password",
                       "secret", "api_key", "authorization"):
                continue
            if not include_content and key in (
                    "reply", "body", "text", "detail", "result",
                    "package", "export", "terms", "extra_terms",
                    "removed_terms"):
                continue
            out[key] = _hub_public(
                item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_hub_public(item,
                                include_content=include_content)
                for item in value]
    return value


def _birthdays_public(value: Any, *, include_content: bool) -> Any:
    """Endpoint view: paths never leave; on GET message/export/
    reply content stays off the query surface."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "path", "token", "password", "secret", "api_key", "authorization"):
                continue
            if not include_content and key in ("reply", "message", "cards", "source_detail", "evidence_ref"):
                continue
            out[key] = _birthdays_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_birthdays_public(item, include_content=include_content) for item in value]
    return value


def _careers_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path"):
                continue
            if not include_content and key in ("notes", "csv", "link", "cv_artifact_id"):
                continue
            out[key] = _careers_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_careers_public(item, include_content=include_content) for item in value]
    return value


def _property_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home"):
                continue
            if not include_content and key in ("reply", "assessment"):
                continue
            out[key] = _property_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_property_public(item, include_content=include_content) for item in value]
    return value

def _legal_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "doc_text"):
                continue
            if not include_content and key in ("reply",):
                continue
            out[key] = _legal_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_legal_public(item, include_content=include_content) for item in value]
    return value


def _reviews_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "doc_text"):
                continue
            if not include_content and key in ("reply",):
                continue
            out[key] = _reviews_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_reviews_public(item, include_content=include_content) for item in value]
    return value


def _learning_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "doc_text"):
                continue
            if not include_content and key in ("reply",):
                continue
            out[key] = _learning_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_learning_public(item, include_content=include_content) for item in value]
    return value

def _missions_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "state", "metadata"):
                continue
            if not include_content and key in ("reply", "goal", "name", "results", "detail", "tree", "mission", "stall"):
                continue
            out[key] = _missions_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_missions_public(item, include_content=include_content) for item in value]
    return value

def _skills_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "bundle_dir", "moved_to", "store_path", "db_path", "home"):
                continue
            if not include_content and key in ("reply", "description", "manifest", "package", "result", "skill", "changes", "ticket", "compiled", "report", "errors", "warnings"):
                continue
            out[key] = _skills_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_skills_public(item, include_content=include_content) for item in value]
    return value

def _themes_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "tenant_id",
                       "chat_id", "actor_id", "sender_id", "recorded_by",
                       "media_key", "media_key_b64", "receipt"):
                continue
            if not include_content and key in ("reply", "describe",
                    "recorded_theme", "current", "intent", "spec",
                    "preflight", "last_attempt", "warnings", "remedies"):
                continue
            out[key] = _themes_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_themes_public(item, include_content=include_content) for item in value]
    return value

def _richmsg_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "tenant_id",
                       "chat_id", "sender_id", "to", "token", "token_hash",
                       "password", "secret", "api_key", "authorization",
                       "mediaKey", "attachmentMediaKey", "media_key"):
                continue
            if not include_content and key in ("reply", "spec",
                    "preview_text", "preview_html", "telegram",
                    "confirm_token", "summary", "entry", "occasion",
                    "contrast", "animation", "intent_id"):
                continue
            out[key] = _richmsg_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_richmsg_public(item, include_content=include_content) for item in value]
    return value

def _stickers_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "scope",
                       "saved_by", "source", "sha256", "principal_id",
                       "actor_id", "target", "target_key", "receipts"):
                continue
            if not include_content and key in ("reply", "items", "sticker",
                    "usage", "sequence", "intent", "meta"):
                continue
            out[key] = _stickers_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_stickers_public(item, include_content=include_content) for item in value]
    return value

def _audiosticker_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "db_path", "home", "tenant_id",
                       "user_id", "chat_id", "image_ref", "audio_ref",
                       "video_ref", "result_ref", "media_key"):
                continue
            if not include_content and key in ("reply", "items", "session",
                    "pack", "intent", "webp_b64", "waveform"):
                continue
            out[key] = _audiosticker_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_audiosticker_public(item, include_content=include_content) for item in value]
    return value

def _compat_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "executable",
                       "home", "root"):
                continue
            if not include_content and key in ("reply", "items",
                    "report", "environment", "plan", "health",
                    "metrics", "learning", "feature", "binary",
                    "diff", "qa", "readiness"):
                continue
            out[key] = _compat_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_compat_public(item, include_content=include_content) for item in value]
    return value

def _organs_bus_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root"):
                continue
            if not include_content and key in ("reply", "items",
                    "event", "events", "dead_letter", "health",
                    "metrics", "learning", "audit", "triage",
                    "retention", "replay_plan", "capabilities",
                    "qa", "dispatch", "compact"):
                continue
            out[key] = _organs_bus_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_organs_bus_public(item, include_content=include_content) for item in value]
    return value

def _exporter_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "manifest_path"):
                continue
            if not include_content and key in ("reply", "items",
                    "ledger", "health", "qa", "metrics", "learning"):
                continue
            out[key] = _exporter_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_exporter_public(item, include_content=include_content) for item in value]
    return value


def _relay_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "reporter_id",
                       "origin_chat", "origin_thread"):
                continue
            if not include_content and key in ("reply", "items",
                    "ticket", "audit", "health", "qa", "metrics",
                    "learning"):
                continue
            out[key] = _relay_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_relay_public(item, include_content=include_content) for item in value]
    return value


def _triage_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "body",
                       "corrupt_backup"):
                continue
            if not include_content and key in ("reply", "items",
                    "item", "decision", "groups", "stale", "health",
                    "qa", "metrics", "learning"):
                continue
            out[key] = _triage_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_triage_public(item, include_content=include_content) for item in value]
    return value

def _triggers_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "secret",
                       "corrupt_backup"):
                continue
            if not include_content and key in ("reply", "items",
                    "trigger", "generated_secret", "health", "qa",
                    "metrics", "learning", "condition",
                    "action_params"):
                continue
            out[key] = _triggers_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_triggers_public(item, include_content=include_content) for item in value]
    return value

def _sync_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "peer_db", "hub_url",
                       "device_id", "peer_id", "describe", "config",
                       "corrupt_backup"):
                continue
            if not include_content and key in ("reply", "items",
                    "record", "value", "health", "qa", "metrics",
                    "learning", "preview", "result"):
                continue
            out[key] = _sync_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_sync_public(item, include_content=include_content) for item in value]
    return value


def _marketing_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "recipient",
                       "api_key", "secret", "token", "password",
                       "describe", "config", "corrupt_backup"):
                continue
            if not include_content and key in ("reply", "items",
                    "brief", "rule", "report", "score", "queue",
                    "health", "qa", "metrics", "learning",
                    "result"):
                continue
            out[key] = _marketing_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_marketing_public(item, include_content=include_content) for item in value]
    return value


def _immune_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "grant_id",
                       "process_id", "api_key", "secret", "token",
                       "password", "describe", "config",
                       "corrupt_backup", "load_error",
                       "degraded_reason"):
                continue
            if not include_content and key in ("reply", "items",
                    "antibody", "antibody_hits", "innate_hits",
                    "gate", "fever", "drift", "harvest", "feeds",
                    "health", "qa", "metrics", "learning",
                    "receipt", "constitution"):
                continue
            out[key] = _immune_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_immune_public(item, include_content=include_content) for item in value]
    return value

def _sources_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "api_key", "secret",
                       "token", "password", "recovery",
                       "quarantined", "last_save_error"):
                continue
            if not include_content and key in ("reply", "items",
                    "record", "target", "verdict", "check", "tick",
                    "refresh", "learn", "bands", "entry", "edge",
                    "health", "qa", "metrics", "learning",
                    "vantage", "commands", "surfaces"):
                continue
            out[key] = _sources_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_sources_public(item, include_content=include_content) for item in value]
    return value

def _polyglot_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "api_key", "secret",
                       "token", "password", "lib_path"):
                continue
            if not include_content and key in ("reply", "items",
                    "toolchain", "contract", "schema", "plan",
                    "request", "health", "qa", "scan", "impl",
                    "parity", "benchmark", "build", "tool_result",
                    "valid", "commands", "surfaces"):
                continue
            out[key] = _polyglot_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_polyglot_public(item, include_content=include_content) for item in value]
    return value

def _museum_failures_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "store", "home", "root",
                       "tenant_id", "owner_id", "api_key", "secret",
                       "token", "password", "store_last_error",
                       "last_error"):
                continue
            if not include_content and key in ("reply", "items",
                    "failure", "bundle", "metrics", "trend",
                    "alert", "report", "plan", "learning",
                    "health", "qa", "writer", "proof",
                    "commands", "surfaces"):
                continue
            out[key] = _museum_failures_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_museum_failures_public(item, include_content=include_content) for item in value]
    return value

def _tier0_rollback_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "journal_path", "journal", "backup",
                       "home", "root", "tenant_id", "owner_id",
                       "api_key", "secret", "token", "password",
                       "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "promotion", "orphans", "recovery", "plan",
                    "audit", "graph", "edges", "metrics",
                    "learning", "health", "qa", "export",
                    "compaction", "proof", "commands",
                    "surfaces"):
                continue
            out[key] = _tier0_rollback_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_tier0_rollback_public(item, include_content=include_content) for item in value]
    return value

def _execbox_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "workdir", "binary", "home", "root",
                       "store", "tenant_id", "owner_id",
                       "api_key", "secret", "token", "password",
                       "authorization", "env"):
                continue
            if not include_content and key in ("reply", "items",
                    "language", "result", "batch", "metrics",
                    "learning", "health", "qa", "caps",
                    "proof", "commands", "surfaces"):
                continue
            out[key] = _execbox_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_execbox_public(item, include_content=include_content) for item in value]
    return value

def _self_improvement_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store", "home", "root", "detail",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "brief", "deep_eval", "verification",
                    "metrics", "learning", "health", "qa",
                    "recorded", "search", "regression",
                    "proof", "commands", "surfaces"):
                continue
            out[key] = _self_improvement_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_self_improvement_public(item, include_content=include_content) for item in value]
    return value

def _anticipation_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "proof_path", "store", "home", "root",
                       "detail", "description", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization",
                       "quarantined_store"):
                continue
            if not include_content and key in ("reply", "items",
                    "claims", "claim", "health", "evaluate",
                    "pre_mortem", "drill", "tick", "proof",
                    "commands", "surfaces"):
                continue
            out[key] = _anticipation_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_anticipation_public(item, include_content=include_content) for item in value]
    return value

def _tech_radar_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "state_dir", "store", "home", "root",
                       "summary", "statement", "goal",
                       "invented_route", "url", "evidence", "raw",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "health", "ladder", "scan", "producers",
                    "evaluation", "proof", "jobs", "commands",
                    "surfaces"):
                continue
            out[key] = _tech_radar_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_tech_radar_public(item, include_content=include_content) for item in value]
    return value

def _meta_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "scan_root", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "health", "metrics", "learning", "store",
                    "diff", "scan", "reconcile", "snapshot",
                    "proof", "commands", "surfaces"):
                continue
            out[key] = _meta_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_meta_public(item, include_content=include_content) for item in value]
    return value

def _system_profile_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization", "hostname",
                       "public_ip", "local_ips", "resolvers",
                       "mac", "macs", "serial", "serials"):
                continue
            if not include_content and key in ("reply", "items",
                    "profile", "line", "text", "gaps", "health",
                    "metrics", "learning", "store", "audit",
                    "snapshot_history", "proof", "changed",
                    "changes", "cache", "commands", "surfaces"):
                continue
            out[key] = _system_profile_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_system_profile_public(item, include_content=include_content) for item in value]
    return value

def _capability_ladder_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "state_dir",
                       "target_dir", "ledger_path", "work_root",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization", "provider", "model",
                       "environment", "version", "surface",
                       "account_label", "evidence_sha256"):
                continue
            if not include_content and key in ("reply", "items",
                    "mission_detail", "gates",
                    "provider_gate", "live_proof", "velocity",
                    "store", "schedule_spec", "schedule_install",
                    "tech_radar", "health", "baseline", "totals",
                    "report", "daily_run", "evolution",
                    "commands", "surfaces"):
                continue
            out[key] = _capability_ladder_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_capability_ladder_public(item, include_content=include_content) for item in value]
    return value

def _godtier_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "scorecard", "departments_report",
                    "department_detail", "package_detail",
                    "module_detail", "totals", "grades",
                    "layers", "work_queue", "weakest", "text",
                    "health", "departments_health", "metrics",
                    "learning", "store", "cache", "qa",
                    "proof", "commands", "surfaces"):
                continue
            out[key] = _godtier_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_godtier_public(item, include_content=include_content) for item in value]
    return value

def _autonomy_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "why", "preemption", "item", "usage_rate",
                    "rhythm", "budget", "interruption", "power",
                    "department_status", "health", "metrics",
                    "learning", "sizing", "qa", "store",
                    "commands", "surfaces"):
                continue
            out[key] = _autonomy_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_autonomy_public(item, include_content=include_content) for item in value]
    return value

def _cognition_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "db_path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ("reply", "items",
                    "data", "trend", "rank", "recommend",
                    "strategy_detail", "catalog", "health",
                    "doctor", "metrics", "learning", "qa",
                    "store", "proof", "proposal",
                    "calibration_record", "commands",
                    "surfaces", "tool_actions"):
                continue
            out[key] = _cognition_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_cognition_public(item, include_content=include_content) for item in value]
    return value

def _web_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'html', 'escaped', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands']:
                continue
            out[key] = _web_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_web_public(item, include_content=include_content) for item in value]
    return value

def _tui_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'transcript', 'session', 'theme_detail', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands']:
                continue
            out[key] = _tui_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_tui_public(item, include_content=include_content) for item in value]
    return value

def _retrieval_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'document', 'results', 'evaluation', 'export', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'backends', 'vectors']:
                continue
            out[key] = _retrieval_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_retrieval_public(item, include_content=include_content) for item in value]
    return value

def _files_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'file', 'pack', 'unpack', 'result', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'duplicates', 'verify']:
                continue
            out[key] = _files_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_files_public(item, include_content=include_content) for item in value]
    return value

def _context_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'text', 'lines', 'build', 'dashboard', 'cache_plan', 'render', 'waste', 'compressed', 'boundary', 'scope', 'leakage', 'snapshot', 'diff', 'deleted', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'sizing', 'table']:
                continue
            out[key] = _context_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_context_public(item, include_content=include_content) for item in value]
    return value

def _console_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'output', 'render', 'help', 'describe', 'preview', 'transcript', 'tool_spec', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'lanes', 'events', 'proof', 'outcome', 'tip', 'debug']:
                continue
            out[key] = _console_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_console_public(item, include_content=include_content) for item in value]
    return value

def _vision_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'report', 'metadata', 'exif', 'colors', 'quality', 'hashes', 'compare', 'ocr', 'qr', 'faces', 'layout', 'marks', 'image_b64', 'prompt', 'classification', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'sizing', 'native_capabilities', 'department_status', 'proof', 'outcome', 'adapted_order']:
                continue
            out[key] = _vision_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_vision_public(item, include_content=include_content) for item in value]
    return value

def _archives_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "dest", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'manifest', 'comparison', 'audit', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'files', 'problems', 'caps_env']:
                continue
            out[key] = _archives_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_archives_public(item, include_content=include_content) for item in value]
    return value


def _craft_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'plan', 'domain', 'occupation', 'basis', 'notes', 'catalog', 'health', 'doctor', 'backends', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands']:
                continue
            out[key] = _craft_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_craft_public(item, include_content=include_content) for item in value]
    return value

def _plugins_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization"):
                continue
            if not include_content and key in ['reply', 'items', 'manifest', 'card', 'report', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'posture']:
                continue
            out[key] = _plugins_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_plugins_public(item, include_content=include_content) for item in value]
    return value
def _legacy_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization", "sealed_blob",
                       "plaintext_hash", "plaintext", "content",
                       "owner_name", "executor", "contact"):
                continue
            if not include_content and key in ['reply', 'items', 'will', 'watch', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing']:
                continue
            out[key] = _legacy_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_legacy_public(item, include_content=include_content) for item in value]
    return value
def _builders_proxy_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization", "cert",
                       "key", "checksum"):
                continue
            if not include_content and key in ['reply', 'items', 'route', 'breaker', 'deployment', 'preview', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing']:
                continue
            out[key] = _builders_proxy_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_builders_proxy_public(item, include_content=include_content) for item in value]
    return value
def _native_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization", "store",
                       "lib_dir", "library", "compiler",
                       "checksum"):
                continue
            if not include_content and key in ['reply', 'items', 'kernels', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'verification', 'benchmark', 'outcome', 'commands', 'sizing']:
                continue
            out[key] = _native_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_native_public(item, include_content=include_content) for item in value]
    return value
def _computer_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "root", "path", "tenant_id",
                       "owner_id", "api_key", "secret", "token",
                       "password", "authorization", "auth_path",
                       "frame_path", "frame_hash", "display",
                       "mission", "note", "takeover_by", "session",
                       "session_id", "goal", "summary", "windows",
                       "last_error", "message", "text", "keys",
                       "argv", "xvfb_pid"):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'speed_proof', 'outcome', 'commands', 'sizing', 'availability', 'session_summary', 'perception', 'windows_summary', 'by_state']:
                continue
            out[key] = _computer_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_computer_public(item, include_content=include_content) for item in value]
    return value
def _codews_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'appid', 'app_id'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'computation', 'transform', 'totals', 'operations']:
                continue
            out[key] = _codews_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_codews_public(item, include_content=include_content) for item in value]
    return value
def _health_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'db_override', 'db_path', 'last_error'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'sleep', 'readiness', 'note', 'sparkline', 'plan', 'limits']:
                continue
            out[key] = _health_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_health_public(item, include_content=include_content) for item in value]
    return value
def _learn_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'last_error'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'grade', 'diagnose', 'fsrs']:
                continue
            out[key] = _learn_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_learn_public(item, include_content=include_content) for item in value]
    return value
def _training_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'last_error'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'gate', 'wilson', 'caps']:
                continue
            out[key] = _training_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_training_public(item, include_content=include_content) for item in value]
    return value
def _agency_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'last_error'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'gig', 'deal', 'social']:
                continue
            out[key] = _agency_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_agency_public(item, include_content=include_content) for item in value]
    return value
def _builders_public(value: Any, *, include_content: bool) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('home', 'root', 'path', 'tenant_id', 'owner_id', 'api_key', 'secret', 'token', 'password', 'authorization', 'store', 'last_error'):
                continue
            if not include_content and key in ['reply', 'items', 'catalog', 'health', 'doctor', 'metrics', 'learning', 'qa', 'store', 'proof', 'outcome', 'commands', 'sizing', 'describe', 'banner', 'spinner']:
                continue
            out[key] = _builders_public(item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_builders_public(item, include_content=include_content) for item in value]
    return value
def _family_public(value: Any, *, include_content: bool) -> Any:
    """Endpoint view: paths/secrets never leave; on GET content
    fields and the rendered reply stay off the query surface."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("home", "path", "token", "password",
                       "secret", "api_key", "authorization"):
                continue
            if not include_content and key in (
                    "reply", "body", "text", "detail", "result",
                    "package", "export", "terms", "extra_terms",
                    "removed_terms"):
                continue
            out[key] = _family_public(
                item, include_content=include_content)
        return out
    if isinstance(value, list):
        return [_family_public(item,
                                include_content=include_content)
                for item in value]
    return value


def _museum_public(value: Any) -> Any:
    """Endpoint view of a museum answer: card/store filesystem
    paths stay on the owner's surfaces; names travel."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "path":
                continue
            if key in ("zip", "destination", "archive") \
                    and isinstance(item, str):
                out[key] = os.path.basename(item.rstrip("/"))
            elif key in ("card_text", "reply") \
                    and isinstance(item, str):
                # Absolute paths (2+ segments; /museum commands
                # are one) collapse to their final name.
                out[key] = re.sub(
                    r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                    lambda m: m.group(0).rsplit("/", 1)[-1],
                    item)
            else:
                out[key] = _museum_public(item)
        return out
    if isinstance(value, list):
        return [_museum_public(item) for item in value]
    return value

def _make_handler(service: DevonEndpoints) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:  # keep stdout clean
            pass

        def _handle(self, method: str) -> None:
            try:
                request = Request(self)
                if (service.config.max_body_mb and
                        int(self.headers.get("Content-Length") or 0) >
                        service.config.max_body_mb * 1024 * 1024):
                    raise HttpError(413, "body_too_large",
                                    "request body over the configured cap")
                status, ctype, body = service.dispatch(
                    "GET" if method == "HEAD" else method, request)
            except HttpError as err:
                status, ctype, body = err.status, "application/json", \
                    _json_bytes(_err_body(err))
            except Exception as exc:  # noqa: BLE001 - never hang a caller
                traceback.print_exc()
                status, ctype, body = 500, "application/json", _json_bytes(
                    _err_body(HttpError(500, "internal_error", str(exc)[:300])))
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

        def do_HEAD(self) -> None:
            self._handle("HEAD")

    return Handler


def serve(config: Config | None = None) -> ThreadingHTTPServer:
    """Start the service in a background thread; returns the server."""
    service = DevonEndpoints(config)
    server = ThreadingHTTPServer(
        (service.config.host, service.config.port),
        _make_handler(service))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True,
                              name="devon-endpoints")
    thread.start()
    return server


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="devon-endpoints",
        description="Devon's own standalone endpoints (chat, video, "
                    "images, bot utilities) — no full Devon body needed.")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    config = Config.from_env()
    if args.host:
        config.host = args.host
    if args.port:
        config.port = args.port
    if args.home:
        config.home = Path(args.home)
    try:
        config.check_bind()
    except HttpError as err:
        print(f"refusing to start: {err.message}")
        return 2
    server = serve(config)
    print(f"Devon endpoints listening on "
          f"http://{config.host}:{config.port}/ "
          f"(home {config.home})")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
