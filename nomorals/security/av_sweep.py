"""Scheduled antivirus sweep (AV wiring bundle).

The scanner itself (``core/antivirus.py``, register §11(1)) and the
``av_scan`` tool shipped 2026-11-15 — but nothing ever ran a scan on
its own clock. This module is the scheduled half: a durable daily job
(03:00 local) whose tick scans the media dir, quarantines hits,
publishes through the Notifier only when there is something to
report, and writes durable last-sweep state for ``nm av status``.

Guarantees, in order:

* never raises — the tick is a scheduler routine; any failure is
  returned as ``ok: False`` with the error named, never raised into
  the scheduler;
* routine and silent — a clean sweep publishes nothing (the state
  file still records it);
* the quarantine dir itself is never re-scanned (``scan_path`` skips
  it), and a missing media dir is a skip, not an unknown verdict.

Boot wiring lives beside the other jobs in
``agents/partner/runtime.py``; the tool itself is registered in
``tools/autonomy.py`` beside the weekly-review tick.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from ..scheduler.ensure import ensure_job

__all__ = [
    "AV_SWEEP_JOB",
    "AV_SWEEP_SPEC",
    "AV_SWEEP_TOOL",
    "ensure_av_sweep_job",
    "list_quarantine",
    "purge_quarantine",
    "read_sweep_state",
    "restore_quarantine",
    "run_av_sweep_tick_once",
]

AV_SWEEP_JOB = "av sweep"
AV_SWEEP_TOOL = "__av_sweep_tick__"
#: Daily 03:00 local — the box is quiet, and a Defender custom scan
#: of a fresh download dir is not competing with the owner's use.
AV_SWEEP_SPEC = "cron 0 3 * * *"
_STATE_NAME = "av_sweep.json"


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def _media_roots(context: Any) -> list[Path]:
    """Where downloads land — the media dir under the workspace.

    Resolved from ``settings.workspace_dir`` directly: the literal
    "media" can never escape the workspace, so the tools-layer
    ``safe_path`` (L4 — this module is L3 and must not import
    upward) adds nothing here.

    ``NM_AV_SWEEP_ROOTS`` (``os.pathsep``-separated absolute paths)
    overrides the default when set: the owner decides what the daily
    sweep covers — downloads, a shared drive, the whole home dir.
    Unset means the media dir only.
    """
    env = (os.environ.get("NM_AV_SWEEP_ROOTS", "") or "").strip()
    if env:
        roots: list[Path] = []
        for part in env.split(os.pathsep):
            part = part.strip()
            if not part:
                continue
            try:
                roots.append(Path(part).expanduser().resolve())
            except Exception:  # noqa: BLE001 - a bad root is skipped
                continue
        return roots
    if context is None:
        return []
    try:
        settings = getattr(context, "settings", None)
        if settings is None:
            return []
        root = Path(settings.workspace_dir).resolve()
        return [root / "media"]
    except Exception:  # noqa: BLE001 - no resolvable media dir
        return []


def _state_path(context: Any) -> Path | None:
    home = _home_path(context)
    if home is None:
        return None
    return home / "data" / _STATE_NAME


def _write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(path)


def read_sweep_state(context: Any) -> dict[str, Any] | None:
    """The last sweep's durable state, or None when never run."""
    path = _state_path(context)
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - no state is a fact, not an error
        return None
    return raw if isinstance(raw, dict) else None


def list_quarantine(context: Any) -> list[dict[str, Any]]:
    """Quarantined files, newest first — from the sidecar records."""
    from ..core.antivirus import quarantine_dir_for

    qdir = quarantine_dir_for(context)
    if qdir is None or not qdir.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for sidecar in sorted(qdir.glob("*.json"), reverse=True):
        if sidecar.name == "scan-journal.jsonl":
            continue
        try:
            raw = json.loads(sidecar.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - a bad sidecar is skipped
            continue
        if isinstance(raw, dict):
            rows.append(raw)
    rows.sort(key=lambda r: float(r.get("scanned_at") or 0.0),
              reverse=True)
    return rows


def _find_quarantine_entry(context: Any,
                           file_id: str) -> tuple[Path | None, Path | None,
                                                  dict[str, Any] | None]:
    """Match a quarantine entry by id.

    ``file_id`` matches the quarantined filename, the sha256 prefix,
    or the original filename. Returns (quarantined_path, sidecar_path,
    record) or (None, None, None). Never raises.
    """
    from ..core.antivirus import quarantine_dir_for

    file_id = (file_id or "").strip()
    if not file_id:
        return None, None, None
    try:
        qdir = quarantine_dir_for(context)
        if qdir is None or not qdir.is_dir():
            return None, None, None
        for sidecar in sorted(qdir.glob("*.json")):
            if sidecar.name == "scan-journal.jsonl":
                continue
            try:
                raw = json.loads(sidecar.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - a bad sidecar is skipped
                continue
            if not isinstance(raw, dict):
                continue
            qpath = Path(str(raw.get("quarantined_to") or ""))
            candidates = {
                qpath.name,
                str(raw.get("sha256") or "")[:len(file_id)]
                if file_id else "",
                Path(str(raw.get("original_path") or "")).name,
                sidecar.name[:-len(".json")],
            }
            if file_id in candidates or str(
                    raw.get("sha256") or "").startswith(file_id):
                return qpath, sidecar, raw
    except Exception:  # noqa: BLE001 - lookup never raises
        return None, None, None
    return None, None, None


def restore_quarantine(context: Any, file_id: str) -> dict[str, Any]:
    """Move a quarantined file back to its original path.

    The operator's false-positive escape hatch: quarantine is a
    holding pen, not a deletion. The file is moved back (never
    copied — one copy exists at a time) and the sidecar removed.
    When something already occupies the original path, the restore
    lands beside it as ``<name>.restored`` instead of overwriting.
    Returns ``{\"ok\", \"restored_to\"}`` or ``{\"ok\": False, \"error\"}``.
    Never raises.
    """
    try:
        qpath, sidecar, record = _find_quarantine_entry(context, file_id)
        if qpath is None or record is None:
            return {"ok": False,
                    "error": f"no quarantined file matches {file_id!r}"}
        if not qpath.exists():
            return {"ok": False,
                    "error": f"quarantined file is gone: {qpath}"}
        dest = Path(str(record.get("original_path") or qpath.name))
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"ok": False,
                    "error": f"cannot recreate {dest.parent}: {exc}"}
        if dest.exists():
            dest = dest.with_name(dest.name + ".restored")
            n = 2
            while dest.exists():
                dest = dest.with_name(
                    dest.name.rsplit(".restored", 1)[0]
                    + f".restored-{n}")
                n += 1
        shutil.move(str(qpath), str(dest))
        try:
            if sidecar is not None and sidecar.exists():
                sidecar.unlink()
        except OSError:
            pass
        return {"ok": True, "restored_to": str(dest),
                "threat": str(record.get("threat") or ""),
                "note": ("restored file was quarantined as infected — "
                         "re-scan it before opening if unsure")}
    except Exception as exc:  # noqa: BLE001 - restore never raises
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def purge_quarantine(context: Any, file_id: str) -> dict[str, Any]:
    """Permanently delete a quarantined file and its sidecar.

    The only delete in the quarantine system, and it is explicit:
    the operator names the file. Returns ``{\"ok\", \"purged\"}`` or
    ``{\"ok\": False, \"error\"}``. Never raises.
    """
    try:
        qpath, sidecar, record = _find_quarantine_entry(context, file_id)
        if qpath is None or record is None:
            return {"ok": False,
                    "error": f"no quarantined file matches {file_id!r}"}
        purged = str(qpath)
        try:
            if qpath.exists():
                qpath.unlink()
        except OSError as exc:
            return {"ok": False,
                    "error": f"cannot delete {qpath}: {exc}"}
        try:
            if sidecar is not None and sidecar.exists():
                sidecar.unlink()
        except OSError:
            pass
        return {"ok": True, "purged": purged,
                "threat": str(record.get("threat") or "")}
    except Exception as exc:  # noqa: BLE001 - purge never raises
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def ensure_av_sweep_job(scheduler: Any, *,
                        spec: str = AV_SWEEP_SPEC) -> Any | None:
    """Register the daily AV sweep job; idempotent by name.

    A job with the same name but a stale spec is replaced; a job that
    already matches is returned untouched. Best-effort — a scheduler
    that cannot store the job returns None rather than raising.
    """
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler,
            AV_SWEEP_JOB, spec, "tool",
            {"tool": AV_SWEEP_TOOL, "args": {}}, routine=True)
    except Exception:
        return None


def run_av_sweep_tick_once(
    *,
    context: Any = None,
    notifier: Any = None,
    now: float | None = None,
    roots: list[str | Path] | None = None,
    quarantine_dir: str | Path | None = None,
    state_path: str | Path | None = None,
    max_files: int | None = None,
) -> dict[str, Any]:
    """One AV sweep tick. Never raises.

    Scans every root (default: the media dir), quarantines hits, and
    writes durable state. Publishes through the Notifier only when
    something was found (infected or unknown files); a clean sweep is
    silent. A root that does not exist is skipped, not counted.
    """
    now_f = float(now if now is not None else time.time())
    summary: dict[str, Any] = {"ok": True, "scanned": 0, "clean": 0,
                               "infected": 0, "unknown": 0,
                               "quarantined": [], "skipped": "",
                               "error": ""}
    try:
        from ..core.antivirus import quarantine_dir_for, scan_path

        if roots is None:
            if context is None:
                return {"ok": False, "scanned": 0, "clean": 0,
                        "infected": 0, "unknown": 0, "quarantined": [],
                        "skipped": "",
                        "error": "no context and no scan roots"}
            scan_roots = _media_roots(context)
        else:
            scan_roots = [Path(r) for r in roots]
        qdir = (Path(quarantine_dir) if quarantine_dir is not None
                else quarantine_dir_for(context))
        live = [r for r in scan_roots if r.exists()]
        if not live:
            summary["skipped"] = "no media dir to sweep yet"
            return summary
        threats: list[str] = []
        for root in live:
            verdict = scan_path(
                root, quarantine_dir=qdir,
                **({"max_files": max_files} if max_files else {}))
            results = verdict.results or [verdict.to_dict()]
            for row in results:
                summary["scanned"] += 1
                v = row.get("verdict")
                if v == "infected":
                    summary["infected"] += 1
                    if row.get("quarantined_to"):
                        summary["quarantined"].append(
                            row["quarantined_to"])
                    if row.get("threat"):
                        threats.append(str(row["threat"]))
                elif v == "unknown":
                    summary["unknown"] += 1
                else:
                    summary["clean"] += 1
        state = {"ran_at": now_f, "scanned": summary["scanned"],
                 "clean": summary["clean"],
                 "infected": summary["infected"],
                 "unknown": summary["unknown"],
                 "quarantined": summary["quarantined"],
                 "roots": [str(r) for r in live]}
        mark = (Path(state_path) if state_path is not None
                else _state_path(context))
        if mark is not None:
            _write_state(mark, state)
        if notifier is not None and (summary["infected"]
                                     or summary["unknown"]):
            lines = [f"antivirus sweep: {summary['scanned']} file(s), "
                     f"{summary['infected']} infected, "
                     f"{summary['unknown']} unknown"]
            for threat in sorted(set(threats)):
                lines.append(f"  threat: {threat}")
            for dest in summary["quarantined"]:
                lines.append(f"  quarantined: {dest}")
            notifier.publish("av_sweep",
                             title="antivirus sweep",
                             body="\n".join(lines))
        return summary
    except Exception as exc:  # noqa: BLE001 - tick must never raise
        return {"ok": False, "scanned": 0, "clean": 0, "infected": 0,
                "unknown": 0, "quarantined": [], "skipped": "",
                "error": f"{type(exc).__name__}: {exc}"}
