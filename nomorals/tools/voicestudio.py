"""VoiceStudio tool — drive a locally-running VoiceStudio backend.

VoiceStudio (debpalash/VoiceStudio, AGPL-3.0) is a fully-local voice
studio: clone, design, dub, transcribe, narrate. Devon talks to it
as an external tool over its local HTTP API (see
``nomorals.voice.voicestudio``); no VoiceStudio code is vendored
anywhere in this repo.

One tool, ``voicestudio``, with an ``action`` verb. When the backend
is not running, every action returns ``{"ok": False, ...}`` naming
how to start it — never a fake voice, never a silent fallback. The
base URL is environment-only (NM_VOICESTUDIO_URL); there is no
``base_url`` parameter, so no caller can point this tool at an
arbitrary host.

Wave 200 composes the organ into one validated query surface —
``voicestudio_query`` + ``format_voicestudio_query`` — for
endpoint / brain / plain-words parity: status/home/actions/
formats/licenses/voices/recorded/dub_status reads paged, and
speak/transcribe/clone/design/dub/narrate POST-only so text, a
description, a sample or a file path never rides a query string.
Validation runs before the client, backend or any file is
touched; a missing file is not_found, auth or an unexposed
operation is refused, a down backend or unwritable store is
unavailable, a backend failure is upstream, and the API key is
never echoed.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..voice.voicestudio import VoiceStudioClient, VoiceStudioError

__all__ = ["register", "VOICESTUDIO_QUERY_ACTIONS",
           "voicestudio_is_write", "voicestudio_query",
           "format_voicestudio_query"]

_CLIENT: VoiceStudioClient | None = None


def _get_client() -> VoiceStudioClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = VoiceStudioClient()
    return _CLIENT


def _set_client_for_tests(client: VoiceStudioClient | None) -> None:
    global _CLIENT
    _CLIENT = client


def register(registry: Any) -> None:
    """Attach the voicestudio tool to a registry."""

    @registry.register(
        "voicestudio",
        description=(
            "VoiceStudio — the local voice studio (clone, design, dub, "
            "transcribe, narrate) via a locally-running VoiceStudio "
            "backend (http://127.0.0.1:3900). Actions: status (backend "
            "health + transports), voices (saved profiles + engines), "
            "speak <text> [voice] [model] [response_format] (text to an "
            "audio file), transcribe <audio> (audio to text, "
            "verbose_json by default), clone <name> <audio> [language] "
            "(clone a voice from a reference recording; the reference "
            "is recorded as the receipt), design <description> [name] "
            "[language] (design "
            "a voice from words), dub <video> <language> [voice] (dub a "
            "video into another language; waits for the job, returns "
            "the job id on timeout), dub_status <job_id> (resume a dub "
            "job), narrate <text> [voice] (long text to one wav). When "
            "the backend is down every action says so plainly with the "
            "start command — never a fake voice."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "action": "str — status|voices|speak|transcribe|clone|"
                      "design|dub|dub_status|narrate (default status)",
            "text": "str — text for speak|narrate",
            "voice": "str — VoiceStudio voice profile id for speak|"
                     "narrate|dub",
            "model": "str — engine/model id (default tts-1)",
            "response_format": "str — wav|mp3|opus|aac|flac|pcm for "
                               "speak; json|text|verbose_json|srt|vtt "
                               "for transcribe",
            "audio": "str — audio file path for transcribe|clone",
            "video": "str — video file path for dub",
            "language": "str — language for clone|design|dub",
            "name": "str — voice name for clone|design",
            "description": "str — voice description for design",
            "sample_text": "str — sample text for design",
            "out": "str — output file path for speak|narrate",
            "job_id": "str — dub job id for dub_status",
            "timeout": "int — seconds to wait for a dub job "
                       "(0 = default 600)",
        },
    )
    def voicestudio(action: str = "status", text: str = "",
                    voice: str = "", model: str = "tts-1",
                    response_format: str = "", audio: str = "",
                    video: str = "", language: str = "",
                    name: str = "", description: str = "",
                    sample_text: str = "", out: str = "",
                    job_id: str = "", timeout: int = 0) -> dict[str, Any]:
        # Brain parity: the same validated query the endpoint
        # drives. Only fields the action takes are forwarded, so
        # registry defaults never trip relevance validation.
        act = action.strip().lower() \
            if isinstance(action, str) else action
        given = {"text": text, "voice": voice, "model": model,
                 "response_format": response_format, "audio": audio,
                 "video": video, "language": language, "name": name,
                 "description": description,
                 "sample_text": sample_text, "out": out,
                 "job_id": job_id}
        canonical = _VS_ALIASES.get(
            act.replace("-", "_") if isinstance(act, str) else "",
            act.replace("-", "_") if isinstance(act, str) else act)
        forwarded = {k: v for k, v in given.items()
                     if v and canonical in _VS_RELEVANCE.get(k, ())}
        if canonical == "voices":
            # The brain tool's voices reply also carries the
            # locally recorded profiles (pre-Wave-200 shape).
            result = voicestudio_query(
                "voices", client=_get_client(), limit=1000000)
            if result.get("ok"):
                recorded = voicestudio_query(
                    "recorded", client=_get_client(),
                    limit=1000000)
                result["recorded"] = recorded.get("recorded", [])
            return _legacy_shape(result)
        result = voicestudio_query(
            act, timeout=timeout if canonical in
            ("dub", "dub_status") else 0,
            client=_get_client(), **forwarded)
        return _legacy_shape(result)


def _legacy_shape(result: dict[str, Any]) -> dict[str, Any]:
    """Query result in the brain tool's long-standing shape:
    ``kind`` beside ``error_kind``, and a hint naming the actions
    on an unknown verb."""
    if not result.get("ok"):
        result.setdefault("kind", result.get("error_kind", "error"))
        if str(result.get("error", "")).startswith(
                "unknown action"):
            result.setdefault(
                "hint", "Use one of: "
                + ", ".join(VOICESTUDIO_QUERY_ACTIONS) + ".")
            result["kind"] = "error"
    return result


# ── voicestudio_query: parity composition (Wave 200) ─────────────
# Composes the VoiceStudio organ exactly — the same client, local
# backend, profile store and output paths the brain tool drives.
# No second store or parser. Validation (unknown action, enum,
# bool/non-int paging, non-finite timeout, garbage-typed or
# irrelevant fields, a missing required field) runs before the
# client, the backend or any file is touched. Content actions are
# POST-only (text, a description, a sample, a file path never
# rides a query string). Catalogue reads touch nothing; recorded
# reads only the local profile store; status/voices/dub_status
# read the backend. A missing file is not_found, auth or an
# operation the backend version does not expose is refused, a
# down backend or unwritable store is unavailable, and a backend
# failure is upstream — never a fake voice. The API key is never
# echoed.

import math as _math
import os as _os

VOICESTUDIO_QUERY_ACTIONS = (
    "status", "home", "actions", "formats", "licenses", "voices",
    "recorded", "dub_status", "speak", "transcribe", "clone",
    "design", "dub", "narrate")
_VS_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "profiles": "recorded", "voice_list": "voices",
               "tts": "speak", "stt": "transcribe",
               "job": "dub_status"}
_VS_WRITE_ACTIONS = frozenset(
    ("speak", "transcribe", "clone", "design", "dub", "narrate"))
_VS_SOURCE = (
    "Devon VoiceStudio organ (nomorals.voice.voicestudio — the "
    "client for a locally-running VoiceStudio backend over its "
    "local HTTP API; clone, design, dub, transcribe, narrate, "
    "with native clone/design/dub operations discovered from the "
    "running backend's /openapi.json, never guessed)")
_VS_SPEAK_FORMATS = ("wav", "mp3", "opus", "aac", "flac", "pcm")
_VS_TRANSCRIBE_FORMATS = ("json", "text", "verbose_json", "srt",
                          "vtt")
_VS_RELEVANCE = {
    "query": ("actions", "formats", "licenses", "voices",
              "recorded"),
    "text": ("speak", "narrate"),
    "voice": ("speak", "dub", "narrate"),
    "model": ("speak", "transcribe", "narrate"),
    "response_format": ("speak", "transcribe"),
    "audio": ("transcribe", "clone"),
    "video": ("dub",),
    "language": ("clone", "design", "dub"),
    "name": ("clone", "design"),
    "description": ("clone", "design"),
    "sample_text": ("design",),
    "out": ("speak", "narrate"),
    "job_id": ("dub_status",),
}
_VS_REQUIRED = {
    "speak": ("text",), "narrate": ("text",),
    "transcribe": ("audio",), "clone": ("name", "audio"),
    "design": ("description",), "dub": ("video", "language"),
    "dub_status": ("job_id",),
}


def voicestudio_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    speak/transcribe/clone/design/dub/narrate carry text, a
    description, a sample or a file path and write audio, a
    profile record or a dub job."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _VS_ALIASES.get(act, act) in _VS_WRITE_ACTIONS


def _vs_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _VS_SOURCE, **extra}
    out["reply"] = format_voicestudio_query(out)
    return out


def _vs_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _vs_scrub(value: Any, secret: str) -> Any:
    if isinstance(value, dict):
        return {k: _vs_scrub(v, secret) for k, v in value.items()
                if not any(t in str(k).lower() for t in
                           ("api_key", "apikey", "password",
                            "secret", "token", "authorization"))}
    if isinstance(value, (list, tuple)):
        return [_vs_scrub(v, secret) for v in value]
    if isinstance(value, str) and secret and secret in value:
        return value.replace(secret, "[redacted]")
    if isinstance(value, float) and not _math.isfinite(value):
        return None
    return value


def _vs_home_rows(client: Any) -> dict[str, Any]:
    from ..voice.voicestudio import (
        DEFAULT_BASE_URL, _default_out_dir, _default_voices_dir)
    if client is not None:
        base_url = str(getattr(client, "base_url", "") or "")
        voices_dir = str(getattr(client, "voices_dir", "") or "")
        out_dir = str(getattr(client, "out_dir", "") or "")
        key_set = bool(getattr(client, "api_key", ""))
    else:
        base_url = (_os.environ.get("NM_VOICESTUDIO_URL", "")
                    .strip() or DEFAULT_BASE_URL)
        voices_dir = _default_voices_dir()
        out_dir = _default_out_dir()
        key_set = bool(_os.environ.get(
            "NM_VOICESTUDIO_API_KEY", "").strip())
    # A base URL may carry userinfo; never echo credentials.
    if "://" in base_url and "@" in base_url.split("://", 1)[1]:
        scheme, rest = base_url.split("://", 1)
        base_url = f"{scheme}://{rest.split('@', 1)[1]}"
    return {"base_url": base_url, "voices_dir": voices_dir,
            "out_dir": out_dir, "api_key_configured": key_set,
            "note": "base URL is environment-only "
                    "(NM_VOICESTUDIO_URL); no caller can point "
                    "this at an arbitrary host"}


def voicestudio_query(action: str = "status", *, query: str = "",
                      text: str = "", voice: str = "",
                      model: str = "", response_format: str = "",
                      audio: str = "", video: str = "",
                      language: str = "", name: str = "",
                      description: str = "", sample_text: str = "",
                      out: str = "", job_id: str = "",
                      timeout: Any = 0, limit: Any = 20,
                      offset: Any = 0,
                      client: Any = None) -> dict[str, Any]:
    """Compose VoiceStudio exactly. ``limit``/``offset`` page every
    list with count/total/has_more and no repeat or skip;
    ``timeout`` 0 means the organ default (dub 600s, dub_status
    60s)."""
    if action is not None and not isinstance(action, str):
        return _vs_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _VS_ALIASES.get(raw, raw)
    if action not in VOICESTUDIO_QUERY_ACTIONS:
        return _vs_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(VOICESTUDIO_QUERY_ACTIONS)}",
            action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _vs_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _vs_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if isinstance(timeout, bool) or not isinstance(
            timeout, (int, float)) or not _math.isfinite(
            float(timeout)) or float(timeout) < 0:
        return _vs_err("timeout must be a finite number >= 0 "
                       "(0 = organ default)", action=action)
    if timeout and action not in ("dub", "dub_status"):
        return _vs_err("timeout belongs to dub/dub_status; "
                       f"{action} does not take it", action=action)
    fields = {"query": query, "text": text, "voice": voice,
              "model": model, "response_format": response_format,
              "audio": audio, "video": video, "language": language,
              "name": name, "description": description,
              "sample_text": sample_text, "out": out,
              "job_id": job_id}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _vs_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip() \
            if fname != "text" else (value or "")
    if fields["text"]:
        fields["text"] = fields["text"].strip()
    for fname, actions in _VS_RELEVANCE.items():
        if fields[fname] and action not in actions:
            return _vs_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _VS_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _vs_err(f"{action} needs {fname}=", action=action)
    fmt = fields["response_format"].lower()
    if action == "speak" and fmt and fmt not in _VS_SPEAK_FORMATS:
        return _vs_err("response_format must be one of "
                       + "|".join(_VS_SPEAK_FORMATS), action=action)
    if action == "transcribe" and fmt \
            and fmt not in _VS_TRANSCRIBE_FORMATS:
        return _vs_err("response_format must be one of "
                       + "|".join(_VS_TRANSCRIBE_FORMATS),
                       action=action)
    fields["response_format"] = fmt

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(VOICESTUDIO_QUERY_ACTIONS),
        "post_only": [a for a in VOICESTUDIO_QUERY_ACTIONS
                      if voicestudio_is_write(a)],
        "source": _VS_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _vs_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_voicestudio_query(out)
        return out

    # Catalogue reads touch no client, backend or file.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": voicestudio_is_write(a)}
             for a in VOICESTUDIO_QUERY_ACTIONS], "catalogue")
    if action == "formats":
        rows = ([{"name": f, "for": "speak"}
                 for f in _VS_SPEAK_FORMATS]
                + [{"name": f, "for": "transcribe"}
                   for f in _VS_TRANSCRIBE_FORMATS])
        return _catalogue(rows, "formats")
    if action == "licenses":
        from ..voice.voicestudio import ENGINE_LICENSES
        return _catalogue(
            [{"engine": e, "license": lic}
             for e, lic in sorted(ENGINE_LICENSES.items())],
            "licenses")
    if action == "home":
        out = {**base, **_vs_home_rows(client)}
        out["reply"] = format_voicestudio_query(out)
        return out

    if client is None:
        client = _get_client()
    secret = getattr(client, "api_key", "")
    secret = secret if isinstance(secret, str) else ""

    def _finish(result: Any) -> dict[str, Any]:
        if not isinstance(result, dict):
            return _vs_err("VoiceStudio organ returned an "
                           "unexpected shape", kind="upstream",
                           action=action)
        result = _vs_scrub(result, secret)
        if not result.get("ok", True):
            kind_map = {"unavailable": "unavailable",
                        "auth": "refused",
                        "unsupported": "refused",
                        "not_found": "not_found",
                        "bad_response": "upstream",
                        "engine": "upstream", "timeout": "upstream",
                        "error": "bad_input"}
            kind = kind_map.get(str(result.get("kind") or ""),
                                "upstream")
            extra = {k: v for k, v in result.items()
                     if k not in ("ok", "error", "kind")}
            return _vs_err(str(result.get("error")
                               or "VoiceStudio failed"),
                           kind=kind, action=action, **extra)
        out = {**base, **result, "ok": True, "action": action}
        out["reply"] = format_voicestudio_query(out)
        return out

    try:
        if action == "status":
            return _finish(client.status())
        if action == "voices":
            result = client.list_voices()
            if not isinstance(result, dict) or not isinstance(
                    result.get("voices"), list):
                return _vs_err("VoiceStudio voices returned an "
                               "unexpected shape", kind="upstream",
                               action=action)
            rows = [r for r in result["voices"]
                    if isinstance(r, dict) and (not q or q in
                    " ".join(str(r.get(k, "")) for k in
                             ("id", "name", "engine",
                              "language")).lower())]
            page, meta = _vs_page(rows, limit, offset)
            out = {**base, "voices": page, **meta,
                   "engines": _vs_scrub(result.get("engines") or [],
                                        secret)}
            out["reply"] = format_voicestudio_query(out)
            return out
        if action == "recorded":
            rows = client.recorded_profiles()
            if not isinstance(rows, list):
                return _vs_err("VoiceStudio profile store returned "
                               "an unexpected shape",
                               kind="upstream", action=action)
            rows = [r for r in rows if isinstance(r, dict)
                    and (not q or q in " ".join(
                        str(r.get(k, "")) for k in
                        ("profile_id", "name", "kind",
                         "engine")).lower())]
            page, meta = _vs_page(_vs_scrub(rows, secret),
                                  limit, offset)
            out = {**base, "recorded": page, **meta}
            out["reply"] = format_voicestudio_query(out)
            return out
        if action == "speak":
            return _finish(client.speak(
                fields["text"], voice=fields["voice"],
                model=fields["model"] or "tts-1",
                response_format=fmt or "wav",
                out_path=fields["out"] or None))
        if action == "transcribe":
            return _finish(client.transcribe(
                fields["audio"],
                model=fields["model"] or "whisper-1",
                response_format=fmt or "verbose_json"))
        if action == "clone":
            return _finish(client.clone_voice(
                fields["name"], fields["audio"],
                language=fields["language"],
                description=fields["description"]))
        if action == "design":
            return _finish(client.design_voice(
                fields["description"], name=fields["name"],
                language=fields["language"],
                sample_text=fields["sample_text"]))
        if action == "dub":
            return _finish(client.dub_video(
                fields["video"], fields["language"],
                voice=fields["voice"],
                timeout_s=float(timeout or 600)))
        if action == "dub_status":
            return _finish(client.poll_dub(
                fields["job_id"],
                timeout_s=float(timeout or 60)))
        if action == "narrate":
            return _finish(client.narrate(
                fields["text"], voice=fields["voice"],
                model=fields["model"] or "tts-1",
                out_path=fields["out"] or None))
    except VoiceStudioError as exc:
        return _finish(exc.as_dict())
    except Exception as exc:  # noqa: BLE001 — honest upstream
        message = str(exc)
        if secret and secret in message:
            message = message.replace(secret, "[redacted]")
        return _vs_err(f"VoiceStudio {action} failed: {message}",
                       kind="upstream", action=action)
    return _vs_err(f"unhandled action {action!r}", action=action)


def format_voicestudio_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Voice studio: no result."
    if not out.get("ok"):
        lines = [f"Voice studio: {out.get('error') or 'failed'}"]
        if out.get("hint"):
            lines.append(str(out["hint"]))
        if out.get("job_id"):
            lines.append(f"Job: {out['job_id']} — ask dub_status "
                         "with that id to collect it.")
        return "\n".join(lines)
    action = out.get("action", "status")
    if action == "home":
        return (f"Voice studio home: backend {out.get('base_url')}"
                f"\nProfiles: {out.get('voices_dir')}"
                f"\nAudio out: {out.get('out_dir')}"
                f"\nAPI key configured: "
                f"{'yes' if out.get('api_key_configured') else 'no'}"
                f"\n{out.get('note', '')}")
    if action == "status":
        lines = [f"Voice studio is up at {out.get('base_url')}"]
        if out.get("version"):
            lines.append(f"Version: {out['version']}")
        if out.get("status"):
            lines.append(f"Status: {out['status']}")
        return "\n".join(lines)
    for key, label in (("catalogue", "actions"),
                       ("formats", "formats"),
                       ("licenses", "engine licences"),
                       ("voices", "voices"),
                       ("recorded", "recorded profiles")):
        if key in out:
            rows = out[key] or []
            lines = [f"Voice studio {label}: {out.get('count', 0)}"
                     f" of {out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "voices":
                    lines.append(
                        f"• {row.get('name') or row.get('id')} "
                        f"({row.get('id')}) — "
                        f"{row.get('engine') or 'engine unknown'}, "
                        f"{row.get('license') or ''}")
                elif key == "recorded":
                    lines.append(
                        f"• {row.get('name')} "
                        f"({row.get('profile_id')}) — "
                        f"{row.get('kind')}, "
                        f"{row.get('engine') or 'engine unknown'}")
                elif key == "licenses":
                    lines.append(f"• {row.get('engine')}: "
                                 f"{row.get('license')}")
                elif key == "formats":
                    lines.append(f"• {row.get('name')} "
                                 f"(for {row.get('for')})")
                else:
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    if action in ("speak", "narrate"):
        return (f"Voice studio {action}: wrote {out.get('path')} "
                f"({out.get('format')}"
                + (f", {out['bytes']} bytes" if out.get("bytes")
                   else "")
                + (f", {out['chunks']} chunks, "
                   f"{out.get('seconds')}s"
                   if out.get("chunks") else "") + ")")
    if action == "transcribe":
        return f"Transcript: {out.get('text') or '(empty)'}"
    if action in ("clone", "design"):
        return (f"Voice studio {action}: profile "
                f"{out.get('name')} ({out.get('profile_id')}) — "
                f"{out.get('engine') or 'engine unknown'}, "
                f"{out.get('license') or ''}")
    if action in ("dub", "dub_status"):
        lines = [f"Voice studio dub: {out.get('status') or 'done'}"]
        if out.get("job_id"):
            lines.append(f"Job: {out['job_id']}")
        if out.get("path"):
            lines.append(f"Video: {out['path']}")
        if out.get("note"):
            lines.append(str(out["note"]))
        return "\n".join(lines)
    return f"Voice studio {action}: done."
