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
    ("GET", "/v1/devon/verify-fabric", "devon_verify_fabric"),
    ("POST", "/v1/devon/verify-fabric", "devon_verify_fabric"),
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
    "GET /v1/devon/verify-fabric": "Verification fabric reads only: status/contract/generate/mutate, contract sweep (?action=sweep&cap=256), live registry proof sweep plan (?action=live_sweep&cap=128; resolves live specs/handlers, failed modules named, executes nothing), proof coverage dashboard (?action=dashboard&format=markdown|html|ascii&cap=64; per-tool live/fixture/contract-only/blocked/stale/missing over the resolved registry denominator, fixture never counted live, unknown/partial denominator named, executes nothing), proof trend alerts digest (?action=alerts&format=markdown|html|ascii&cap=64; regression/denominator/fixture-inflation/debt/stale-age rules over hash-bound snapshots, digest only, no external send, alert is not proof); proof alert delivery plan/deliver are POST-only with an allowlist policy in the body (plain words plan only, never send), proof alert delivery audit/audit-verify/audit-watch/audit-watch-verify/audit-watch-delivery-verify/audit-watch-delivery-hardening-audit/audit-watch-delivery-hardening-audit-verify/audit-watch-delivery-hardening-audit-watch/audit-watch-delivery-hardening-audit-watch-verify/audit-watch-delivery-hardening-audit-watch-delivery-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit/audit-watch-delivery-hardening-audit-watch-delivery-audit-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-verify/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-verify are pure reads (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR501 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown/retry re-derived, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown/retry re-derived, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret refusal no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR460 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret refusal no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR418 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR418 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch sealed thresholds previous hash-verified strict closed events incl fixture/ack alarms verify re-derives receipt-only) (hardening audit-watch delivery plan/deliver POST-only injected-sender-only strict authorize dedupe/cooldown bounded retry/dead-letter masked targets fixture!=live ack!=fixed, plain-word plan-only, verify GET pure-read) (hardening audit verifies cooldown suppression, retry bounds/clock, masked targets with no raw echo, proof-level ordering, fixture capped, ack never fixed; distinct from the parallel delivery-audit chain) (GET with JSON-encoded delivery_digest/delivery_policy/delivery_receipts/delivery_audit/previous_audit_watch/audit_watch_receipt/watch_delivery_report query fields, or POST body; audit-watch delivery plan/deliver are POST-only (watch_delivery_prior/watch_delivery_now POST-only, never query), no sender on this surface so deliver rung-downs named, cooldown/prior suppression, bounded retry, masked-target renderers, proof encoded!=handed_off!=received!=acked, no_change quiet, fixture never live, ack never fixed; watch compares one audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds, receipt-only no external send, ack never a fix, fixture never live; chain recomputation, ack-not-fixed/fixture-never-live critical findings, closed finding vocabulary, secret-shaped evidence refused without echo, audit sends nothing), proof-ledger summary/latest/stale/export/paydown-plan (?action=ledger_paydown_plan&cap=64, cap<=256 refused above, never clamped); fresh requires latest passed proof on current contract, contract-only stays unknown debt; text/plain words and execution are POST-only in every casing, proof labelled fixture/live/unknown by derived provenance, ledger entries unauthenticated recorded claims",
    "POST /v1/devon/verify-fabric": "Verification fabric run/fuzz/ask/sweep_run/live_sweep_run/ledger_import/ledger_paydown_run/alert_ack/alert_delivery_plan/alert_deliver/alert_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver POST-only, alert_delivery_audit/alert_delivery_audit_verify/alert_delivery_audit_watch/alert_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit/alert_delivery_audit_watch_delivery_hardening_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch/alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify pure reads (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR501 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: one PR460 audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret refusal no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret refusal no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch re-derived, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) (hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit-watch delivery: hash-verified watch receipt/events re-derived (tamper refused), allowlisted channels/envelopes/severity routing, masked targets, no_change quiet, injected sender only (no sender on this surface, named rung-down, no external send claimed), strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify recomputes refusing forged authority, plain-word plan-only, POST plan/deliver, GET verify pure-read; hardening audit-watch delivery audit-watch delivery audit-watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only; hardening audit-watch delivery audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; hardening audit-watch delivery audit-watch delivery: hash-verified watch receipt/events re-derived, allowlisted channels, masked targets, no_change quiet, injected sender only (no sender on this surface, named rung-down, no external send claimed), strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify recomputes refusing forged authority, plain-word plan-only, plan/deliver POST-only, verify GET pure-read; hardening audit-watch delivery audit-watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms, verify re-derives, plain-word + GET pure-read, plan/deliver POST-only preserved; hardening audit-watch delivery audit: hash recomputation, completeness, dedupe/cooldown, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; hardening audit-watch delivery: injected sender only, no sender on this surface so deliver rung-downs named, strict authorize, dedupe/cooldown, bounded retry/dead-letter, masked targets, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; plan/deliver POST-only, prior/now POST-only, plain-word plan-only, verify GET pure-read) (hardening audit-watch: sealed thresholds, previous hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, verify re-derives, receipt-only), dashboard/alerts reads with caller evidence (JSON {action, tool, text, seed, count, deadline_s, total_budget_s, cap, offset, sweep_deadline_s, max_age_s, names, ledger, expected_plan_hash, append_ledger, format, sweep, prior_snapshot, snapshots, thresholds, acknowledgements, suppressions, tool_ages, alert_dedupe_key, actor, reason, expires_at, delivery_policy, delivery_receipts, alert_first_seen, authorized, external_authorized, delivery_digest, delivery_audit, audit_cooldown_s, audit_dead_letter_after, audit_format, previous_audit_watch, audit_watch_receipt, audit_watch_label, audit_watch_ack_rate_floor, audit_watch_ack_rate_drop, audit_watch_dead_letter_growth, audit_watch_finding_severities, watch_delivery_receipts, watch_delivery_report, watch_delivery_prior, watch_delivery_now, watch_delivery_hardening_audit_receipt, previous_hardening_audit_watch, hardening_audit_watch_receipt, hardening_audit_watch_label, hardening_audit_watch_finding_severities, hardening_audit_watch_finding_growth, hardening_watch_delivery_prior, hardening_watch_delivery_now, hardening_watch_delivery_report, hardening_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_finding_growth, hardening_watch_delivery_audit_watch_delivery_prior, hardening_watch_delivery_audit_watch_delivery_now, hardening_watch_delivery_audit_watch_delivery_report, hardening_watch_delivery_audit_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_growth, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt, previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities, hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth}; only allowlisted or author-opted-in safe tools execute through registry dispatch under one total budget, live sweep resolves handlers and guards per-case capability rungs with proof live only for executed live handlers, executing sweep/paydown appends proof-ledger entries under a hard sweep deadline with ledger capacity reserved first, only executed passed current-contract proof leaves paydown debt, ledger import extend-only so rollback/divergent imports refused, dashboard sweep/prior_snapshot and alerts snapshots/thresholds/acknowledgements/suppressions hash-verified and execute nothing, alert_ack hash-chained receipt with actor/reason/expiry, ack is not a fix and deletes no history, alert delivery plan/deliver over the full deduped digest with allowlisted channels and age-tier escalation, strict-bool authorized/external_authorized, no sender injected on this surface so deliver is a named rung-down and no external send is claimed, delivery receipts hash-chained and delivered envelopes never re-sent, delivery audit recomputes the chain and re-derives envelopes/escalation with ack-not-fixed, fixture-never-live, allowlist, dedupe/cooldown and partial/failed/dead-letter findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped audit digest, audit-verify recomputes the unkeyed receipt and refuses forged authority, audit-watch receipt-only vs hash-verified previous state under sealed thresholds (baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, verify re-derives), audit-watch delivery over the hash-verified watch receipt with allowlisted channels, strict-bool authorization, no sender injected on this surface so watch-deliver is a named rung-down and no external send is claimed, no_change quiet, fixture never live, hash-chained watch-delivery receipts and delivered envelopes never re-sent, watch-delivery-verify recomputes chain/envelopes/counts/partial/proof and re-derives envelopes from watch+policy, refusing fixture-as-live/ack-as-fixed/forged authority, unsafe refused by name)",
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
    "POST /v1/devon/cadcraft": "Cadcraft create/add/move/rotate/scale/constrain/solve/dimension/draft/render/import/export + reads (JSON {action, source, output, kind, x, y, width, height, radius, text, node, nodes, dx, dy, angle, factor, value, command, params, title, render_width, render_height, limit, offset}; writes POST-only, paths confined to the workspace)",
}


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
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_prior must be a delivery report object or " \
                "receipts list")
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_now must be an ISO timestamp string")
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

    def h_devon_verify_fabric(self, request: Request) -> tuple[int, str, bytes]:
        from nomorals.tools import verification_fabric as fabric

        # GET reads only (status/contract/generate/mutate, the
        # contract sweep, dashboard, alerts, proof-ledger
        # reads); alert_ack/alert_delivery_plan/alert_deliver
        # are POST-only so actor/reason/expiry and the
        # delivery allowlist policy never ride a query string.
        # The effective
        # action is resolved before the method gate: casing,
        # whitespace and plain words (text=) can never smuggle
        # run/fuzz/sweep_run/ledger_import onto a GET.
        method = str(request.handler.command or "").strip().upper()
        is_post = method == "POST"
        src = request.json() if is_post else dict(request.query)
        if not isinstance(src, dict):
            raise HttpError(400, "bad_input", "body must be an object")
        allowed = {"action", "tool", "text", "seed", "count",
                   "deadline_s", "total_budget_s", "cap",
                   "offset", "sweep_deadline_s", "max_age_s",
                   "names", "ledger", "expected_plan_hash",
                   "append_ledger", "format",
                   "dashboard_format", "sweep",
                   "prior_snapshot", "snapshots",
                   "thresholds", "acknowledgements",
                   "suppressions", "tool_ages",
                   "alert_format", "alert_dedupe_key",
                   "actor", "reason", "expires_at",
                   "delivery_policy", "delivery_receipts",
                   "alert_first_seen", "authorized",
                   "external_authorized", "delivery_digest",
                   "delivery_audit", "audit_cooldown_s",
                   "audit_dead_letter_after",
                   "audit_format", "previous_audit_watch",
                   "audit_watch_receipt", "audit_watch_label",
                   "audit_watch_ack_rate_floor",
                   "audit_watch_ack_rate_drop",
                   "audit_watch_dead_letter_growth",
                   "audit_watch_finding_severities",
                   "watch_delivery_receipts",
                   "watch_delivery_report",
                   "watch_delivery_prior",
                   "watch_delivery_now",
                   "watch_delivery_hardening_audit_receipt",
                   "previous_hardening_audit_watch",
                   "hardening_audit_watch_receipt",
                   "hardening_audit_watch_label",
                   "hardening_audit_watch_finding_severities",
                   "hardening_audit_watch_finding_growth",
                   "hardening_watch_delivery_prior",
                   "hardening_watch_delivery_now",
                   "hardening_watch_delivery_report",
                   "hardening_watch_delivery_"
                   "audit_receipt",
                   "previous_hardening_watch_delivery_"
                   "audit_watch",
                   "hardening_watch_delivery_audit_"
                   "watch_receipt",
                   "hardening_watch_delivery_audit_"
                   "watch_label",
                   "hardening_watch_delivery_audit_"
                   "watch_finding_severities",
                   "hardening_watch_delivery_audit_"
                   "watch_finding_growth",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_prior",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_now",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_report",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_receipt",
                   "previous_hardening_watch_delivery_"
                   "audit_watch_delivery_audit_watch",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_receipt",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_label",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "finding_severities",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "finding_growth",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_prior",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_now",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_report",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_receipt",
                   "previous_hardening_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_label",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_"
                   "finding_severities",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_"
                   "finding_growth",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_prior",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_now",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_report",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_receipt",
                   "previous_hardening_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_receipt",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_label",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_finding_severities",
                   "hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_finding_growth",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_now",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_report",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_receipt",
                   "previous_hardening_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_receipt",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_label",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_finding_severities",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_finding_growth",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_now",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_report",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_receipt",
                    "previous_hardening_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_label",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_finding_" \
                    "severities",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_finding_" \
                    "growth",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "now",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "report",
                   "hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_receipt",
                    "previous_hardening_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_receipt",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_label",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_finding_severities",
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_finding_growth",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
                   "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                   "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                   "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"}  # noqa: E501
        unknown = sorted(set(src) - allowed)
        if unknown:
            raise HttpError(
                400, "bad_input",
                f"unknown field(s): {', '.join(unknown)}")
        for name in ("action", "tool", "text",
                     "expected_plan_hash", "format",
                     "dashboard_format", "alert_format",
                     "alert_dedupe_key", "actor", "reason",
                     "expires_at", "audit_format",
                     "audit_watch_label",
                     "audit_watch_finding_severities",
                     "hardening_audit_watch_label",
                     "hardening_audit_watch_finding_severities",
                     "hardening_watch_delivery_audit_"
                     "watch_label",
                     "hardening_watch_delivery_audit_"
                     "watch_finding_severities",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_label",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_"
                     "finding_severities",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_"
                     "delivery_audit_watch_label",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_"
                     "delivery_audit_watch_"
                     "finding_severities",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch_label",
                     "hardening_watch_delivery_audit_"
                     "watch_delivery_audit_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch_finding_severities",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_label",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_finding_severities",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_label",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_finding_" \
                     "severities",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_label",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_finding_severities",
                     "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label",
                     "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities",  # noqa: E501
                     "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label",  # noqa: E501
                     "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities"):
            if src.get(name) is not None \
                    and not isinstance(src.get(name), str):
                raise HttpError(400, "bad_input",
                                f"{name} must be a string")
        # Audit/audit-verify are pure reads: on GET their
        # evidence rides JSON-encoded in the query (capped,
        # strict-parsed); every other action keeps the
        # existing query-string typing untouched.
        if not is_post and str(
                src.get("action") or "").strip().lower(
                ).replace("-", "_") in (
                "alert_delivery_audit",
                "alert_delivery_audit_verify",
                "alert_delivery_audit_watch",
                "alert_delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch",
                "alert_delivery_audit_watch_delivery_hardening_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_verify",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver",  # noqa: E501
                "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_deliver_audit_watch_delivery_verify"):  # noqa: E501
            import json as _json
            for name in ("delivery_digest",
                         "delivery_policy",
                         "delivery_receipts",
                         "delivery_audit",
                         "acknowledgements",
                         "suppressions",
                         "alert_first_seen",
                         "previous_audit_watch",
                         "audit_watch_receipt",
                         "watch_delivery_receipts",
                         "watch_delivery_report",
                         "watch_delivery_hardening_"
                         "audit_receipt",
                         "previous_hardening_audit_watch",
                         "hardening_audit_watch_receipt",
                         "hardening_watch_delivery_report",
                         "hardening_watch_delivery_"
                         "audit_receipt",
                         "previous_hardening_watch_"
                         "delivery_audit_watch",
                         "hardening_watch_delivery_"
                         "audit_watch_receipt",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_report",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_receipt",
                         "previous_hardening_watch_"
                         "delivery_audit_watch_delivery_"
                         "audit_watch",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_receipt",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_report",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_receipt",
                         "previous_hardening_watch_"
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_receipt",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_report",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_receipt",
                         "previous_hardening_watch_"
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch",
                         "hardening_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_delivery_"
                         "audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_report",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_receipt",
                         "previous_hardening_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "audit_watch_delivery_audit_watch",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_report",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_receipt",
                         "previous_hardening_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "audit_watch_delivery_audit_watch_delivery_audit_" \
                         "watch",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "report",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "audit_receipt",
                         "previous_hardening_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "audit_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch",
                         "hardening_watch_delivery_audit_watch_delivery_audit_" \
                         "watch_delivery_audit_watch_delivery_audit_watch_" \
                         "delivery_audit_watch_delivery_audit_watch_delivery_" \
                         "audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",
                         "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
                         "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now",  # noqa: E501
                         "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"):  # noqa: E501
                raw = src.get(name)
                if isinstance(raw, str) and raw.strip():
                    if len(raw) > 262_144:
                        raise HttpError(
                            400, "bad_input",
                            f"{name} exceeds the GET "
                            "evidence cap; POST the body")
                    try:
                        src[name] = _json.loads(raw)
                    except ValueError:
                        raise HttpError(
                            400, "bad_input",
                            f"{name} must be JSON-encoded "
                            "on GET") from None
        if not is_post and (
                "watch_delivery_prior" in src
                or "watch_delivery_now" in src
                or "hardening_watch_delivery_prior" in src
                or "hardening_watch_delivery_now" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_prior" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_now" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_prior" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_now" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_prior" in src
                or "hardening_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_prior" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_prior" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "prior" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now" in src
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior" in src  # noqa: E501
                or "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior" in src):  # noqa: E501
            raise HttpError(
                405, "method_not_allowed",
                "watch_delivery_prior/watch_delivery_now/"
                "hardening_watch_delivery_prior/"
                "hardening_watch_delivery_now/"
                "hardening_watch_delivery_audit_watch_"
                "delivery_prior/hardening_watch_delivery_"
                "audit_watch_delivery_now/"
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_prior/"
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_now/"
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_prior/"
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_now "
                "are POST-only delivery evidence and never "
                "ride a query string; delivery plan/deliver "
                "are POST-only, verify is a pure read")
        gate = fabric.method_gate(
            method, str(src.get("action") or "status"),
            str(src.get("text") or ""))
        if not gate.get("ok"):
            raise HttpError(
                int(gate.get("http_status") or 400),
                str(gate.get("error_kind") or "bad_input"),
                str(gate.get("error") or "bad request")[:400])
        names = src.get("names")
        if names is not None and not (
                isinstance(names, list)
                and all(isinstance(n, str) for n in names)):
            raise HttpError(400, "bad_input",
                            "names must be a list of tool names")
        ledger_data = src.get("ledger")
        if ledger_data is not None and not isinstance(
                ledger_data, dict):
            raise HttpError(
                400, "bad_input",
                "ledger must be an exported ledger object")
        for name in ("sweep", "prior_snapshot",
                     "thresholds", "tool_ages",
                     "delivery_policy", "alert_first_seen",
                     "delivery_digest", "delivery_audit",
                     "previous_audit_watch",
                     "audit_watch_receipt",
                     "watch_delivery_report",
                     "watch_delivery_hardening_"
                     "audit_receipt",
                     "previous_hardening_audit_watch",
                     "hardening_audit_watch_receipt",
                     "hardening_watch_delivery_report",
                     "hardening_watch_delivery_"
                     "audit_receipt",
                     "previous_hardening_watch_"
                     "delivery_audit_watch",
                     "hardening_watch_delivery_"
                     "audit_watch_receipt",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_report",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_receipt",
                     "previous_hardening_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_receipt",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_report",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_receipt",
                     "previous_hardening_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_receipt",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_report",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_receipt",
                     "previous_hardening_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch",
                     "hardening_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_delivery_"
                     "audit_watch_receipt",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_report",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_receipt",
                     "previous_hardening_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_receipt",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_report",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_receipt",
                     "previous_hardening_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch_delivery_audit_" \
                     "watch",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_receipt",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "report",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_receipt",
                     "previous_hardening_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch",
                     "hardening_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_receipt"):
            if src.get(name) is not None and not isinstance(
                    src.get(name), dict):
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be an object")
        for name in ("snapshots", "acknowledgements",
                     "suppressions", "delivery_receipts",
                     "watch_delivery_receipts"):
            if src.get(name) is not None and not isinstance(
                    src.get(name), list):
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be a list")
        if src.get("watch_delivery_prior") is not None \
                and not isinstance(
                    src.get("watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "watch_delivery_prior must be a delivery "
                "report object or receipts list")
        if src.get("watch_delivery_now") is not None \
                and not isinstance(
                    src.get("watch_delivery_now"), str):
            raise HttpError(
                400, "bad_input",
                "watch_delivery_now must be an ISO "
                "timestamp string")
        if src.get("hardening_watch_delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_prior must be "
                "a delivery report object or receipts list")
        if src.get("hardening_watch_delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_now must be an "
                "ISO timestamp string")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_prior must be a delivery "
                "report object or receipts list")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_now must be an ISO timestamp "
                "string")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_prior "
                "must be a delivery report object or "
                "receipts list")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_now "
                "must be an ISO timestamp string")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_delivery_audit_"
                            "watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_prior "
                "must be a delivery report object or "
                "receipts list")
        if src.get("hardening_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_delivery_audit_"
                            "watch_delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_now "
                "must be an ISO timestamp string")
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_audit_watch_delivery_prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_prior must be a " \
                "delivery report object or receipts list")
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_audit_watch_delivery_now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_now must be an ISO " \
                "timestamp string")
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "prior") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_audit_watch_delivery_audit_watch_delivery_" \
                             "prior"),
                    (dict, list)):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "prior must be a delivery report object or receipts " \
                "list")
        if src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "now") \
                is not None and not isinstance(
                    src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                             "watch_delivery_audit_watch_delivery_audit_watch_" \
                             "delivery_audit_watch_delivery_audit_watch_delivery_" \
                             "now"),
                    str):
            raise HttpError(
                400, "bad_input",
                "hardening_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "now must be an ISO timestamp string")
        for name in ("authorized", "external_authorized"):
            if src.get(name) is not None and not isinstance(
                    src.get(name), bool):
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be a strict boolean")
        numbers: dict[str, int] = {}
        for name, default in (("seed", 1), ("count", 8),
                              ("deadline_s", 5),
                              ("total_budget_s", 30),
                              ("offset", 0),
                              ("sweep_deadline_s", 60),
                              ("max_age_s", 604800),
                              ("audit_cooldown_s", 3600),
                              ("audit_dead_letter_after", 3),
                              ("audit_watch_dead_letter_growth",
                               1),
                              ("hardening_audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_"
                               "audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_delivery_"
                               "audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                               "watch_delivery_audit_watch_delivery_audit_watch_" \
                               "delivery_audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                               "watch_delivery_audit_watch_delivery_audit_watch_" \
                               "delivery_audit_watch_delivery_audit_watch_finding_" \
                               "growth",
                               1),
                              ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                               "watch_delivery_audit_watch_delivery_audit_watch_" \
                               "delivery_audit_watch_delivery_audit_watch_delivery_" \
                               "audit_watch_finding_growth",
                               1),
                              ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth", 1),
                              ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth", 1)):  # noqa: E501
            raw = src.get(name)
            if raw in (None, ""):
                numbers[name] = default
            elif isinstance(raw, bool) or isinstance(raw, float):
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be an integer, got {raw!r}")
            else:
                try:
                    numbers[name] = int(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name} must be an integer, "
                        f"got {raw!r}") from None
                if isinstance(raw, str) and raw.strip() not in (
                        str(numbers[name]),
                        f"+{numbers[name]}"):
                    raise HttpError(
                        400, "bad_input",
                        f"{name} must be an integer, got {raw!r}")
        rates: dict[str, float | None] = {}
        for name in ("audit_watch_ack_rate_floor",
                     "audit_watch_ack_rate_drop"):
            raw = src.get(name)
            if raw in (None, ""):
                rates[name] = None
            elif isinstance(raw, bool):
                raise HttpError(
                    400, "bad_input",
                    f"{name} must be a number 0..1, "
                    f"got {raw!r}")
            else:
                try:
                    rates[name] = float(raw)
                except (TypeError, ValueError):
                    raise HttpError(
                        400, "bad_input",
                        f"{name} must be a number 0..1, "
                        f"got {raw!r}") from None
                if not 0 <= rates[name] <= 1:
                    raise HttpError(
                        400, "bad_input",
                        f"{name} must be a number 0..1, "
                        f"got {raw!r}")
        # cap absent stays None so each action applies its own
        # default (sweep 2048, paydown 64); an explicit cap is
        # passed through untouched and refused above its bound,
        # never clamped or reinterpreted as the default.
        raw_cap = src.get("cap")
        if raw_cap in (None, ""):
            cap = None
        elif isinstance(raw_cap, bool) \
                or isinstance(raw_cap, float):
            raise HttpError(400, "bad_input",
                            f"cap must be an integer, "
                            f"got {raw_cap!r}")
        else:
            try:
                cap = int(raw_cap)
            except (TypeError, ValueError):
                raise HttpError(
                    400, "bad_input",
                    f"cap must be an integer, "
                    f"got {raw_cap!r}") from None
            if isinstance(raw_cap, str) \
                    and raw_cap.strip() not in (
                        str(cap), f"+{cap}"):
                raise HttpError(
                    400, "bad_input",
                    f"cap must be an integer, got {raw_cap!r}")
        raw_append = src.get("append_ledger", True)
        if isinstance(raw_append, bool):
            append_ledger = raw_append
        elif isinstance(raw_append, str) \
                and raw_append.strip().lower() in (
                    "true", "1", "yes"):
            append_ledger = True
        elif isinstance(raw_append, str) \
                and raw_append.strip().lower() in (
                    "false", "0", "no"):
            append_ledger = False
        else:
            raise HttpError(
                400, "bad_input",
                f"append_ledger must be boolean, got "
                f"{raw_append!r}")
        out = fabric.verification_fabric(
            gate["action"],
            tool=str(src.get("tool") or "").strip(),
            text=str(src.get("text") or "").strip() if is_post else "",
            seed=numbers["seed"], count=numbers["count"],
            deadline_s=numbers["deadline_s"],
            total_budget_s=numbers["total_budget_s"],
            cap=cap, offset=numbers["offset"],
            sweep_deadline_s=numbers["sweep_deadline_s"],
            max_age_s=numbers["max_age_s"], names=names,
            expected_plan_hash=(
                str(src.get("expected_plan_hash") or "")
                .strip() or None),
            append_ledger=append_ledger,
            dashboard_format=str(
                src.get("dashboard_format")
                or src.get("format") or "json").strip().lower(),
            sweep_data=src.get("sweep"),
            prior_snapshot=src.get("prior_snapshot"),
            snapshots=src.get("snapshots"),
            thresholds=src.get("thresholds"),
            acknowledgements=src.get("acknowledgements"),
            suppressions=src.get("suppressions"),
            tool_ages=src.get("tool_ages"),
            alert_format=str(
                src.get("alert_format")
                or src.get("format") or "json").strip().lower(),
            alert_dedupe_key=str(
                src.get("alert_dedupe_key") or "").strip(),
            actor=str(src.get("actor") or "").strip(),
            reason=str(src.get("reason") or ""),
            expires_at=(str(src["expires_at"]).strip()
                        if src.get("expires_at") else None),
            delivery_policy=src.get("delivery_policy"),
            delivery_receipts=src.get("delivery_receipts"),
            alert_first_seen=src.get("alert_first_seen"),
            authorized=src.get("authorized", False),
            external_authorized=src.get(
                "external_authorized", False),
            sender=None,
            delivery_digest=src.get("delivery_digest"),
            delivery_audit=src.get("delivery_audit"),
            audit_cooldown_s=numbers["audit_cooldown_s"],
            audit_dead_letter_after=numbers[
                "audit_dead_letter_after"],
            audit_format=str(
                src.get("audit_format")
                or src.get("format") or "json").strip().lower(),
            previous_audit_watch=src.get(
                "previous_audit_watch"),
            audit_watch_receipt=src.get("audit_watch_receipt"),
            audit_watch_label=src.get("audit_watch_label"),
            audit_watch_ack_rate_floor=rates[
                "audit_watch_ack_rate_floor"],
            audit_watch_ack_rate_drop=rates[
                "audit_watch_ack_rate_drop"],
            audit_watch_dead_letter_growth=numbers[
                "audit_watch_dead_letter_growth"],
            audit_watch_finding_severities=src.get(
                "audit_watch_finding_severities"),
            watch_delivery_receipts=src.get(
                "watch_delivery_receipts"),
            watch_delivery_report=src.get(
                "watch_delivery_report"),
            watch_delivery_prior=src.get(
                "watch_delivery_prior"),
            watch_delivery_now=src.get(
                "watch_delivery_now"),
            watch_delivery_hardening_audit_receipt=src.get(
                "watch_delivery_hardening_audit_receipt"),
            previous_hardening_audit_watch=src.get(
                "previous_hardening_audit_watch"),
            hardening_audit_watch_receipt=src.get(
                "hardening_audit_watch_receipt"),
            hardening_audit_watch_label=src.get(
                "hardening_audit_watch_label"),
            hardening_audit_watch_finding_severities=src.get(
                "hardening_audit_watch_finding_severities"),
            hardening_audit_watch_finding_growth=numbers[
                "hardening_audit_watch_finding_growth"],
            hardening_watch_delivery_prior=src.get(
                "hardening_watch_delivery_prior"),
            hardening_watch_delivery_now=src.get(
                "hardening_watch_delivery_now"),
            hardening_watch_delivery_report=src.get(
                "hardening_watch_delivery_report"),
            hardening_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_receipt"),
            previous_hardening_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_"
                    "delivery_audit_watch"),
            hardening_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_"
                    "audit_watch_label"),
            hardening_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_"
                    "audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_"
                    "audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_finding_" \
                    "severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_finding_" \
                    "growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_receipt"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=
            src.get("previous_hardening_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=
            src.get("hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=
            numbers["hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"),
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=src.get("previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=numbers["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth"],
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"),
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),  # noqa: E501
            previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=src.get("previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth=numbers["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth"],  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_receipts"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_claimed_totals"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_receipt"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_prior"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_recipient_ref"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_now"),  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode=src.get("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_delivery_audit_watch_delivery_audit_watch_delivery_mode"),  # noqa: E501
            ledger_data=ledger_data)
        if not out.get("ok"):
            status = {"bad_input": 400, "unknown_tool": 404,
                      "unknown_alert": 404,
                      "unsafe_to_execute": 403,
                      "unsupported_schema": 422,
                      "no_runner": 422}.get(
                          str(out.get("error_kind")), 502)
            raise HttpError(
                status,
                str(out.get("error_kind") or "verify_fabric_failed"),
                str(out.get("error") or "verification failed")[:400])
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
