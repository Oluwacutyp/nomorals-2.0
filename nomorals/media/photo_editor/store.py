"""Durable photo sessions — the BoardStore shape, for photos.

One directory per open document under ``<home>/data/photo_editor/``:

* ``doc.psd`` — the document itself, as PSD (the current pixels +
  layers; a save writes the whole document, so a load never has to
  replay the journal through a ladder that may have changed).
* ``meta.json`` — id, title, size, layer list, the op journal
  (audit, not replay), and timestamps.
* ``undo/`` / ``redo/`` — checkpoint stacks of prior
  ``doc.psd`` + ``meta.json`` pairs, so undo/redo survive a
  reload (the document's own snapshots are in-memory only and a
  reloaded journal used to crash undo). Capped at
  ``CHECKPOINT_CAP`` pairs each, oldest dropped first.

``matches(ref)`` is prefix matching over ids, like BoardStore:
an ambiguous prefix names its matches instead of guessing.

Wave 206 root-fixes: reads create nothing (``create=False`` and
missing roots read as empty); a corrupt ``meta.json`` is named
damaged in listings instead of silently dropping the document,
and saving over one quarantines the owner's bytes aside first
instead of overwriting them; garbage-typed meta (a bare-string
history char-splitting into notes, a numeric title) is refused
by name; document ids cannot traverse out of the store; a
symlinked store/document folder is refused rather than followed
into someone else's tree on delete.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import time
from pathlib import Path

from ...core.ids import new_id
from .document import PhotoDocument, PhotoEditorError

__all__ = ["CHECKPOINT_CAP", "PhotoStore", "default_photo_dir"]

#: Checkpoint pairs kept per stack — reliability bound on disk,
#: oldest dropped first; never a limit on editing itself.
CHECKPOINT_CAP = 20


def default_photo_dir(home: str | None = None) -> str:
    from ...core.failure_store import home_dir as _devon_home_dir

    base = home or _devon_home_dir()
    return str(Path(base) / "data" / "photo_editor")


def _check_id(doc_id: object, *, mint_ok: bool = False) -> str:
    """A document id is one path component, exactly — traversal
    (``../../x``) used to reach outside the store on load/save."""
    if doc_id is None and mint_ok:
        return ""
    if not isinstance(doc_id, str):
        raise PhotoEditorError(
            "document id must be a string", kind="bad_input")
    ident = doc_id.strip()
    if not ident:
        if mint_ok:
            return ""
        raise PhotoEditorError(
            "document id must not be empty", kind="bad_input")
    if ident in (".", "..") or "/" in ident or "\\" in ident \
            or "\x00" in ident:
        raise PhotoEditorError(
            "document id must be a single name, not a path",
            kind="bad_input")
    return ident


def _validate_meta(data: object, doc_id: str) -> dict:
    """Meta exactly as written, or named corrupt — never laundered
    (a bare-string history used to char-split, a numeric title
    silently became the document title)."""
    def corrupt(why: str) -> PhotoEditorError:
        return PhotoEditorError(
            f"photo {doc_id[:8]} metadata is damaged ({why}) — "
            "the file is preserved, not overwritten",
            kind="unavailable")

    if not isinstance(data, dict):
        raise corrupt("not an object")
    title = data.get("title", "")
    if not isinstance(title, str):
        raise corrupt("title is not a string")
    for field in ("width", "height"):
        value = data.get(field)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int) or value < 0):
            raise corrupt(f"{field} is not a usable size")
    layers = data.get("layers", [])
    if not isinstance(layers, list) or any(
            not isinstance(row, dict) for row in layers):
        raise corrupt("layers is not a list of objects")
    history = data.get("history", [])
    if not isinstance(history, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("op"), str)
            or not isinstance(row.get("params", {}), dict)
            for row in history):
        raise corrupt("history is not a list of edits")
    notes = data.get("notes", [])
    if not isinstance(notes, list) or any(
            not isinstance(note, str) for note in notes):
        raise corrupt("notes is not a list of strings")
    updated = data.get("updated_at")
    if updated is not None and (
            isinstance(updated, bool)
            or not isinstance(updated, (int, float))
            or not math.isfinite(float(updated))):
        raise corrupt("updated_at is not a usable time")
    return data


class PhotoStore:
    """Open photo documents, durable under a home directory."""

    def __init__(self, home: str | None = None,
                 root: str | None = None, *,
                 create: bool = True) -> None:
        if home is not None and not (
                isinstance(home, (str, os.PathLike))
                and str(home).strip()):
            raise PhotoEditorError(
                "home must be a path string", kind="bad_input")
        if root is not None and not (
                isinstance(root, (str, os.PathLike))
                and str(root).strip()):
            raise PhotoEditorError(
                "store root must be a path string",
                kind="bad_input")
        self.root = Path(root or default_photo_dir(
            str(home) if home else None)).expanduser()
        #: set when a save quarantined a corrupt meta aside
        self.last_quarantine: str | None = None
        if create:
            self._ensure_root()

    # -- paths ---------------------------------------------------------
    def _ensure_root(self) -> None:
        if self.root.is_symlink():
            raise PhotoEditorError(
                "the photo store is a symlink — refusing to "
                "follow it", kind="refused")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PhotoEditorError(
                f"photo store is not writable: "
                f"{exc.strerror or exc}",
                kind="unavailable") from exc
        if not self.root.is_dir():
            raise PhotoEditorError(
                "the photo store path is not a directory",
                kind="unavailable")

    def _readable_root(self) -> bool:
        """True when the store exists to read; reads create
        nothing and a missing store reads as empty."""
        if self.root.is_symlink():
            raise PhotoEditorError(
                "the photo store is a symlink — refusing to "
                "follow it", kind="refused")
        if not self.root.exists():
            return False
        if not self.root.is_dir():
            raise PhotoEditorError(
                "the photo store path is not a directory",
                kind="unavailable")
        return True

    def _dir(self, doc_id: str) -> Path:
        return self.root / _check_id(doc_id)

    def _psd_path(self, doc_id: str) -> Path:
        return self._dir(doc_id) / "doc.psd"

    def _meta_path(self, doc_id: str) -> Path:
        return self._dir(doc_id) / "meta.json"

    def psd_path(self, doc_id: str) -> Path:
        """The stored PSD for a document id."""
        return self._psd_path(doc_id)

    def _folder(self, doc_id: str, *, create: bool) -> Path:
        folder = self._dir(doc_id)
        if folder.is_symlink():
            raise PhotoEditorError(
                "that photo folder is a symlink — refusing to "
                "follow it", kind="refused")
        if create:
            self._ensure_root()
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise PhotoEditorError(
                    f"photo store is not writable: "
                    f"{exc.strerror or exc}",
                    kind="unavailable") from exc
            if folder.is_symlink() or not folder.is_dir():
                raise PhotoEditorError(
                    "that photo folder is not a directory",
                    kind="unavailable")
        return folder

    # -- write -----------------------------------------------------------
    def save(self, doc: PhotoDocument, title: str = "",
             doc_id: str = "") -> str:
        """Persist a document; return its id (minted when new)."""
        if title is not None and not isinstance(title, str):
            raise PhotoEditorError(
                "title must be a string", kind="bad_input")
        ident = _check_id(doc_id, mint_ok=True) or new_id()
        folder = self._folder(ident, create=True)
        meta_path = self._meta_path(ident)
        if meta_path.exists() and not meta_path.is_symlink():
            try:
                self.meta(ident)
            except PhotoEditorError:
                # Corrupt owner bytes are quarantined aside by
                # name, never silently overwritten.
                stamp = time.strftime("%Y%m%d-%H%M%S")
                aside = folder / f"meta.json.corrupt-{stamp}"
                counter = 1
                while aside.exists():
                    counter += 1
                    aside = folder / (
                        f"meta.json.corrupt-{stamp}-{counter}")
                os.replace(meta_path, aside)
                self.last_quarantine = str(aside)
        doc.save_psd(self._psd_path(ident))
        meta = {
            "id": ident,
            "title": title or doc.title or "untitled",
            "width": doc.width,
            "height": doc.height,
            "layers": [layer.to_dict() for layer in doc.layers],
            "history": list(doc.history),
            "notes": list(doc.notes),
            "updated_at": time.time(),
        }
        tmp = folder / "meta.json.tmp"
        try:
            tmp.write_text(json.dumps(meta, indent=1),
                           encoding="utf-8")
            os.replace(tmp, meta_path)
        except (OSError, TypeError, ValueError) as exc:
            raise PhotoEditorError(
                "photo metadata could not be written",
                kind="unavailable") from exc
        return ident

    # -- checkpoints (cross-reload undo/redo) -------------------------
    def _stack_dir(self, doc_id: str, stack: str) -> Path:
        return self._dir(doc_id) / stack

    def _stack_entries(self, doc_id: str,
                       stack: str) -> list[Path]:
        folder = self._stack_dir(doc_id, stack)
        if folder.is_symlink():
            raise PhotoEditorError(
                "that photo checkpoint folder is a symlink — "
                "refusing to follow it", kind="refused")
        if not folder.is_dir():
            return []
        return sorted(
            entry for entry in folder.iterdir()
            if entry.is_file() and not entry.is_symlink()
            and entry.suffix == ".psd")

    def _push_checkpoint(self, doc_id: str, stack: str) -> None:
        folder = self._stack_dir(doc_id, stack)
        folder.mkdir(parents=True, exist_ok=True)
        entries = self._stack_entries(doc_id, stack)
        seq = 0
        if entries:
            try:
                seq = int(entries[-1].stem) + 1
            except ValueError:
                seq = len(entries)
        stem = f"{seq:04d}"
        shutil.copyfile(self._psd_path(doc_id),
                        folder / f"{stem}.psd")
        meta = self._meta_path(doc_id)
        if meta.exists():
            shutil.copyfile(meta, folder / f"{stem}.json")
        entries = self._stack_entries(doc_id, stack)
        while len(entries) > CHECKPOINT_CAP:
            oldest = entries.pop(0)
            oldest.unlink(missing_ok=True)
            oldest.with_suffix(".json").unlink(missing_ok=True)

    def _clear_stack(self, doc_id: str, stack: str) -> None:
        folder = self._stack_dir(doc_id, stack)
        if folder.is_symlink():
            raise PhotoEditorError(
                "that photo checkpoint folder is a symlink — "
                "refusing to follow it", kind="refused")
        if folder.is_dir():
            shutil.rmtree(folder)

    def checkpoint(self, doc_id: str) -> None:
        """Archive the stored state before an edit lands, and
        clear redo (a new edit forks history)."""
        ident = _check_id(doc_id)
        self._folder(ident, create=False)
        if not self._psd_path(ident).is_file():
            raise PhotoEditorError(
                "no such open photo", kind="not_found")
        self._push_checkpoint(ident, "undo")
        self._clear_stack(ident, "redo")

    def _step(self, doc_id: str, source: str,
              target: str) -> PhotoDocument | None:
        ident = _check_id(doc_id)
        self._folder(ident, create=False)
        entries = self._stack_entries(ident, source)
        if not entries:
            return None
        top = entries[-1]
        # Validate the checkpoint BEFORE swapping anything: a
        # damaged checkpoint is named and the live document and
        # both stacks stay exactly as they were.
        candidate = PhotoDocument.open_psd(top)
        meta_file = top.with_suffix(".json")
        meta = None
        if meta_file.exists():
            try:
                meta = _validate_meta(
                    json.loads(meta_file.read_text(
                        encoding="utf-8")), ident)
            except PhotoEditorError:
                raise
            except (json.JSONDecodeError, UnicodeDecodeError,
                    OSError) as exc:
                raise PhotoEditorError(
                    f"photo {ident[:8]} checkpoint metadata is "
                    "damaged — nothing was stepped",
                    kind="unavailable") from exc
        self._push_checkpoint(ident, target)
        os.replace(top, self._psd_path(ident))
        if meta_file.exists():
            os.replace(meta_file, self._meta_path(ident))
        elif self._meta_path(ident).exists():
            self._meta_path(ident).unlink()
        if meta is not None:
            candidate.title = meta.get("title") or candidate.title
            candidate.history = list(meta.get("history") or [])
            candidate.notes = list(meta.get("notes") or [])
        return candidate

    def undo(self, doc_id: str) -> PhotoDocument | None:
        """Step to the last checkpoint; None when there is none."""
        return self._step(doc_id, "undo", "redo")

    def redo(self, doc_id: str) -> PhotoDocument | None:
        """Step forward again; None when there is nothing."""
        return self._step(doc_id, "redo", "undo")

    def can_undo(self, doc_id: str) -> bool:
        return bool(self._stack_entries(_check_id(doc_id), "undo"))

    def can_redo(self, doc_id: str) -> bool:
        return bool(self._stack_entries(_check_id(doc_id), "redo"))

    # -- read ------------------------------------------------------------
    def matches(self, ref: str) -> list[str]:
        """Ids starting with ``ref`` (prefix match, like boards)."""
        if not isinstance(ref, str):
            raise PhotoEditorError(
                "document id must be a string", kind="bad_input")
        needle = ref.strip()
        if not needle:
            return []
        _check_id(needle)
        if not self._readable_root():
            return []
        found = []
        for entry in sorted(self.root.iterdir()):
            if entry.is_symlink() or not entry.is_dir():
                continue
            if entry.name.startswith(needle) \
                    and self._psd_path(entry.name).is_file():
                found.append(entry.name)
        return found

    def resolve(self, ref: str) -> str | None:
        """One id for a ref, None when missing, named when
        ambiguous."""
        found = self.matches(ref)
        if not found:
            return None
        if len(found) > 1:
            raise PhotoEditorError(
                f"photo {ref.strip()[:8]} is ambiguous: "
                f"{len(found)} documents match "
                f"({', '.join(f[:8] for f in found)}) — use the "
                "full id", kind="bad_input")
        return found[0]

    def load(self, ref: str) -> PhotoDocument | None:
        """Load by id or unambiguous prefix; None when missing,
        an error when ambiguous or damaged."""
        doc_id = self.resolve(ref)
        if doc_id is None:
            return None
        doc = PhotoDocument.open_psd(self._psd_path(doc_id))
        meta = self.meta(doc_id)
        if meta is not None:
            doc.title = meta.get("title") or doc.title
            doc.history = list(meta.get("history") or [])
            doc.notes = list(meta.get("notes") or [])
        return doc

    def meta(self, doc_id: str) -> dict | None:
        """Validated meta, None when absent, named error when
        corrupt (it used to read as absent and then be silently
        overwritten by the next save)."""
        ident = _check_id(doc_id)
        if not self._readable_root():
            return None
        path = self._meta_path(ident)
        if path.is_symlink():
            raise PhotoEditorError(
                f"photo {ident[:8]} metadata is a symlink — "
                "refusing to follow it", kind="refused")
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PhotoEditorError(
                f"photo {ident[:8]} metadata is damaged "
                "(not readable JSON) — the file is preserved, "
                "not overwritten", kind="unavailable") from exc
        except OSError as exc:
            raise PhotoEditorError(
                f"photo {ident[:8]} metadata cannot be read",
                kind="unavailable") from exc
        return _validate_meta(data, ident)

    def list_docs(self) -> list[dict]:
        """Every open document; a damaged one is a named damaged
        row, never silently dropped from the listing."""
        if not self._readable_root():
            return []
        out = []
        for entry in sorted(self.root.iterdir()):
            if entry.is_symlink():
                out.append({
                    "id": entry.name, "title": "", "damaged": True,
                    "error": "photo folder is a symlink — "
                             "refusing to follow it"})
                continue
            if not entry.is_dir():
                continue
            if not self._psd_path(entry.name).is_file():
                out.append({
                    "id": entry.name, "title": "", "damaged": True,
                    "error": "no stored PSD in this photo folder"})
                continue
            try:
                meta = self.meta(entry.name)
            except PhotoEditorError as exc:
                out.append({
                    "id": entry.name, "title": "", "damaged": True,
                    "error": str(exc)})
                continue
            if meta is None:
                out.append({
                    "id": entry.name, "title": "", "damaged": True,
                    "error": "metadata is missing — the PSD is "
                             "preserved"})
                continue
            row = dict(meta)
            row["id"] = entry.name
            out.append(row)
        return out

    def delete(self, ref: str) -> bool:
        doc_id = self.resolve(ref)
        if doc_id is None:
            return False
        folder = self._folder(doc_id, create=False)
        # rmtree never follows symlinks inside the folder, and
        # the folder itself was refused above if symlinked.
        shutil.rmtree(folder)
        return True
