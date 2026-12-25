"""Compressor: make big files sendable.

Two real strategies, chosen by content:

* **video** (mp4/mov/mkv/avi/webm) — re-encode with ffmpeg when it's
  installed (CRF 28, capped at 720p, audio at 96k). Without ffmpeg there is
  no honest video compression to offer, and the tool says so instead of
  pretending a zip helped.
* **everything else** — zip with maximum deflate (already-compressed formats
  like jpg/zip/mp4 report a low ratio and the caller can skip sending).

The gateway uses this automatically on outbound files bigger than
``chat.max_send_mb`` (``compress_on_send``), so a 40MB video becomes a
~6MB file before it hits Telegram's limits.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

__all__ = ["compress_file", "compress_query", "format_compress_query", "register"]

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def _ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _compress_video(src: Path, dest: Path, *, crf: int = 28,
                    preset: str = "veryfast", audio_bitrate: str = "96k") -> bool:
    if not _ffmpeg_available():
        return False
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(src),
        "-c:v", "libx264", "-crf", str(crf), "-preset", preset,
        "-vf", "scale='min(1280,iw)':'-2'",
        "-c:a", "aac", "-b:a", audio_bitrate,
        "-movflags", "+faststart",
        str(dest),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except Exception:  # noqa: BLE001
        return False
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        return False
    return True


def _compress_zip(src: Path, dest: Path) -> bool:
    try:
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.write(src, arcname=src.name)
        return True
    except Exception:  # noqa: BLE001
        return False


def compress_file(path: str | Path, *, video_crf: int = 28,
                  video_preset: str = "veryfast",
                  audio_bitrate: str = "96k") -> dict[str, Any]:
    """Compress one file. Returns a report; ``ok`` False means 'don't send
    the original either if you can avoid it' is the caller's call — the
    report always includes the original size for the decision.

    Video knobs (ffmpeg): ``video_crf`` (default 28), ``video_preset``
    (default "veryfast", capped at 1280px wide), ``audio_bitrate``
    (default "96k" for the video's audio track).
    """
    src = Path(path)
    if not src.exists():
        return {"ok": False, "error": f"no such file: {src}", "path": str(src)}
    original = src.stat().st_size
    ext = src.suffix.lower()
    # NOTE: the compressed copy must never share the source path — ffmpeg
    # reads and writes concurrently, so an in-place "re-encode" would
    # truncate the input mid-read and destroy it.
    dest = src.with_name(src.stem + ".compressed" + (ext if ext in VIDEO_EXTS else ".zip"))

    method = ""
    ok = False
    if ext in VIDEO_EXTS:
        ok = _compress_video(src, dest, crf=video_crf, preset=video_preset,
                             audio_bitrate=audio_bitrate)
        method = "ffmpeg" if ok else ""
    if not ok:
        if ext in {".jpg", ".jpeg", ".png", ".zip", ".gz", ".7z", ".webp", ".mp3", ".mp4"}:
            # already compressed: a zip wrap is near-useless — say so
            return {
                "ok": False, "method": "none",
                "reason": f"{ext} is already compressed — zip/ffmpeg would not help",
                "path": str(src), "original_bytes": original, "new_bytes": original, "ratio": 1.0,
            }
        ok = _compress_zip(src, dest)
        method = "zip" if ok else ""
    if not ok:
        dest.unlink(missing_ok=True)
        return {"ok": False, "method": "none",
                "reason": "no compressor available for this file type"
                          + ("" if ext not in VIDEO_EXTS else " (install ffmpeg for video)"),
                "path": str(src), "original_bytes": original, "new_bytes": original, "ratio": 1.0}
    new = dest.stat().st_size
    report = {
        "ok": True,
        "method": method,
        "path": str(dest),
        "original_bytes": original,
        "new_bytes": new,
        "ratio": round(new / original, 3) if original else 1.0,
    }
    if new >= original:
        dest.unlink(missing_ok=True)
        report.update(ok=False, method="none", path=str(src),
                      reason="compression made it bigger — sending the original",
                      new_bytes=original, ratio=1.0)
    return report


def register(registry: Any) -> None:
    """Attach the compress_file tool to a registry."""

    @registry.register(
        "compress_file",
        description="Compress a file (ffmpeg for video when installed, else zip). "
                    "Returns the smaller path to send.",
        capability="fs.read",
    )
    def compress(path: str) -> dict[str, Any]:
        return compress_file(path)

# --- Wave 136: composed parity query ---
COMPRESS_QUERY_ACTIONS = ("status", "home", "strategies", "plan", "compress")
_PRESETS = ("ultrafast","superfast","veryfast","faster","fast","medium","slow","slower","veryslow")
_ALREADY = {".jpg",".jpeg",".png",".zip",".gz",".7z",".webp",".mp3",".mp4"}
def _cq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg, "error_kind": kind,
            "source": "local compressor organ (ffmpeg when installed, else zip deflate-9)"}
def _cq_rows():
    return [
      {"strategy":"ffmpeg-video","extensions":sorted(VIDEO_EXTS),"available":_ffmpeg_available(),"detail":"H.264 CRF, capped 1280px wide, AAC audio, faststart"},
      {"strategy":"zip-deflate","extensions":["* (other)"],"available":True,"detail":"zipfile ZIP_DEFLATED level 9, output .zip"},
      {"strategy":"none-already-compressed","extensions":sorted(_ALREADY),"available":True,"detail":"honest no-op: wrapping would not help (video still tries ffmpeg first)"},
    ]
def _cq_resolve(source, context):
    p = Path(source)
    ws = None
    try: ws = context.settings.workspace_dir
    except Exception: ws = None
    if ws:
        root = Path(ws).resolve(); cand = p if p.is_absolute() else root/p
        cand = cand.resolve()
        if root != cand and root not in cand.parents:
            return None, _cq_err("source escapes the workspace")
        return cand, None
    return p, None
def compress_query(action="status", *, source="", context=None, limit=20, offset=0,
                   video_crf=28, video_preset="veryfast", audio_bitrate="96k"):
    """Composed surface over compress_file exactly; validation before file touch."""
    action = str(action or "status").strip().lower()
    if action not in COMPRESS_QUERY_ACTIONS:
        return _cq_err(f"unknown compress action {action!r} — one of {', '.join(COMPRESS_QUERY_ACTIONS)}", action=action)
    for n,v in (("limit",limit),("offset",offset),("video_crf",video_crf)):
        if isinstance(v,bool) or not isinstance(v,int): return _cq_err(f"{n} must be an integer", action=action)
    if limit<1 or offset<0: return _cq_err("limit must be >= 1 and offset >= 0", action=action)
    if not 0<=video_crf<=51: return _cq_err("video_crf must be 0..51", action=action)
    if video_preset not in _PRESETS: return _cq_err(f"video_preset must be one of {', '.join(_PRESETS)}", action=action)
    import re
    if not isinstance(audio_bitrate,str) or not re.fullmatch(r"[1-9]\d{0,3}k", audio_bitrate or ""):
        return _cq_err("audio_bitrate must look like 96k", action=action)
    if source is not None and not isinstance(source,str): return _cq_err("source must be a string", action=action)
    source=(source or "").strip()
    base={"ok":True,"action":action,"actions":list(COMPRESS_QUERY_ACTIONS),
          "ffmpeg_available":_ffmpeg_available(),
          "source":"local compressor organ (ffmpeg when installed, else zip deflate-9)"}
    if action in ("status","home"):
        return {**base,"strategies":[r["strategy"] for r in _cq_rows()],
                "note":"give a workspace file, plan names the strategy, compress makes the sendable copy; original never overwritten"}
    if action=="strategies":
        rows=_cq_rows(); page=rows[offset:offset+limit]
        return {**base,"strategies":page,"count":len(page),"total":len(rows),"has_more":offset+len(page)<len(rows)}
    if not source: return _cq_err("source is required", action=action)
    path,err=_cq_resolve(source,context)
    if err: err["action"]=action; return err
    if not path.exists() or not path.is_file():
        return _cq_err(f"no such file: {source}", kind="not_found", action=action)
    ext=path.suffix.lower(); size=path.stat().st_size
    strategy = "ffmpeg-video" if ext in VIDEO_EXTS and _ffmpeg_available() else ("none-already-compressed" if ext in _ALREADY else "zip-deflate")
    if action=="plan":
        return {**base,"path":str(path),"extension":ext,"original_bytes":size,"strategy":strategy,
                "ffmpeg_available":_ffmpeg_available(),
                "note":("video without ffmpeg: no honest compression" if ext in VIDEO_EXTS and not _ffmpeg_available() else "plan only, nothing written")}
    report=compress_file(path, video_crf=video_crf, video_preset=video_preset, audio_bitrate=audio_bitrate)
    if not report.get("ok"):
        return {**base,"ok":False,"error":report.get("reason") or report.get("error") or "compression did not help",
                "error_kind":"unavailable","report":report}
    return {**base,"report":report,"path":report["path"],"method":report["method"],
            "original_bytes":report["original_bytes"],"new_bytes":report["new_bytes"],"ratio":report["ratio"]}
def format_compress_query(out):
    if not out.get("ok"): return f"Compress: {out.get('error','failed')}"
    a=out.get("action")
    if a in ("status","home"): return "Compress: "+", ".join(out["strategies"])+(f" (ffmpeg {'ready' if out['ffmpeg_available'] else 'not installed'})")
    if a=="strategies": return "\n".join(f"{r['strategy']}: {r['detail']}" for r in out["strategies"])
    if a=="plan": return f"{out['path']}: {out['original_bytes']} bytes → {out['strategy']}"
    return f"Compressed via {out['method']}: {out['original_bytes']} → {out['new_bytes']} bytes ({out['ratio']}) at {out['path']}"
