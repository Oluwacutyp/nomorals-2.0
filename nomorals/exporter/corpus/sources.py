"""Source-import department: every chat history the owner owns.

Telegram harvest is one source; the owner's voice also lives in
WhatsApp exports, Discord data packages, and generic JSONL/CSV
chat logs.  Each importer here turns a local export file into the
department's one dialog shape — ``(title, [(is_owner, text), …])``
— so windowing, PII scrub, dedup, exclusions and registration
apply identically whatever the source.  Importers are pure local
parsers: no network, no credentials, malformed rows are counted
and reported (never silently dropped, never fatal to the file).

Owner identity is explicit (``owner_names``): messages from the
owner become assistant-voice material, everyone else user turns —
the same contract as the Telegram harvest.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "SOURCES",
    "ImportResult",
    "import_csv",
    "import_discord_json",
    "import_file",
    "import_jsonl",
    "import_whatsapp",
    "merge_imports",
]

SOURCES = ("whatsapp", "discord", "jsonl", "csv")

Dialog = tuple[str, list[tuple[bool, str]]]


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


class ImportResult:
    """Imported dialogs plus honest parse accounting."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.dialogs: list[Dialog] = []
        self.messages = 0
        self.skipped_rows = 0
        self.errors: list[str] = []

    def add_dialog(self, title: str,
                   entries: list[tuple[bool, str]]) -> None:
        """Append a dialog when it carries any message."""
        clean = [(owner, text.strip()) for owner, text in entries
                 if text and text.strip()]
        if clean:
            self.dialogs.append((title or self.source, clean))
            self.messages += len(clean)

    def to_dict(self) -> dict[str, Any]:
        """Summary without raw text (safe to persist/log)."""
        return {"source": self.source,
                "dialogs": len(self.dialogs),
                "messages": self.messages,
                "skipped_rows": self.skipped_rows,
                "errors": list(self.errors),
                "titles": [title for title, _ in self.dialogs]}


def _is_owner(sender: str, owner_names: Sequence[str]) -> bool:
    lowered = {name.strip().lower() for name in owner_names}
    return sender.strip().lower() in lowered


_WHATSAPP_LINE = re.compile(
    r"^\[?\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4},?\s+"
    r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?\]?\s*[-–]?\s*"
    r"([^:]{1,80}):\s?(.*)$")
_WHATSAPP_SYSTEM = re.compile(
    r"(Messages and calls are end-to-end encrypted|"
    r"created group|added you|changed the subject|"
    r"security code changed)", re.IGNORECASE)


def import_whatsapp(text: str, *, owner_names: Sequence[str],
                    title: str = "whatsapp") -> ImportResult:
    """Parse a WhatsApp ``Export chat`` .txt into one dialog.

    Handles ``[12/03/2024, 09:41:22] Name: msg`` and
    ``12/03/2024, 09:41 - Name: msg`` shapes plus multi-line
    continuations; system notices are skipped and counted.
    """
    result = ImportResult("whatsapp")
    entries: list[tuple[bool, str]] = []
    for line in text.splitlines():
        match = _WHATSAPP_LINE.match(line)
        if match:
            sender, message = match.groups()
            if _WHATSAPP_SYSTEM.search(message) or \
                    _WHATSAPP_SYSTEM.search(sender):
                result.skipped_rows += 1
                continue
            if message.strip() in ("<Media omitted>",
                                   "This message was deleted"):
                result.skipped_rows += 1
                continue
            entries.append((_is_owner(sender, owner_names), message))
        elif entries and line.strip():
            owner, prior = entries[-1]
            entries[-1] = (owner, f"{prior}\n{line.strip()}")
        elif line.strip():
            result.skipped_rows += 1
    result.add_dialog(title, entries)
    _record("import_source", bool(result.dialogs),
            detail=f"whatsapp messages={result.messages} "
                   f"skipped={result.skipped_rows}",
            status=None if result.dialogs else "errored")
    return result


def import_discord_json(text: str, *, owner_names: Sequence[str],
                        title: str = "discord") -> ImportResult:
    """Parse Discord export JSON (array or {messages: [...]}).

    Accepts the common shapes: top-level list, ``{"messages":
    [...]}``, and DiscordChatExporter ``{"channel": {...},
    "messages": [{"author": {"name": …}, "content": …}]}``.
    """
    result = ImportResult("discord")
    try:
        raw = json.loads(text)
    except ValueError as exc:
        result.errors.append(f"unparseable JSON: {exc}")
        _record("import_source", False,
                detail=f"discord {exc}", status="errored")
        return result
    messages: list[Any] = []
    channel_title = title
    if isinstance(raw, list):
        messages = raw
    elif isinstance(raw, dict):
        messages = raw.get("messages") or []
        channel = raw.get("channel") or {}
        if isinstance(channel, dict) and channel.get("name"):
            channel_title = str(channel["name"])
    entries: list[tuple[bool, str]] = []
    for row in messages:
        if not isinstance(row, dict):
            result.skipped_rows += 1
            continue
        author = row.get("author") or {}
        sender = (author.get("name") if isinstance(author, dict)
                  else str(author)) or row.get("sender") or ""
        content = row.get("content") or row.get("text") or ""
        if not str(content).strip():
            result.skipped_rows += 1
            continue
        entries.append((_is_owner(str(sender), owner_names),
                        str(content)))
    result.add_dialog(channel_title, entries)
    _record("import_source", bool(result.dialogs),
            detail=f"discord messages={result.messages} "
                   f"skipped={result.skipped_rows}",
            status=None if result.dialogs else "errored")
    return result


def import_jsonl(text: str, *, owner_names: Sequence[str] = (),
                 title: str = "jsonl") -> ImportResult:
    """Parse generic JSONL chat rows into per-dialog groups.

    Row shapes: ``{"sender"|"role"|"author", "text"|"content",
    "dialog"|"chat"|"title"}``; role ``assistant``/``owner``
    marks owner voice directly when names are not given.
    """
    result = ImportResult("jsonl")
    grouped: dict[str, list[tuple[bool, str]]] = {}
    order: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            result.skipped_rows += 1
            continue
        if not isinstance(row, dict):
            result.skipped_rows += 1
            continue
        content = row.get("text") or row.get("content") or ""
        if not str(content).strip():
            result.skipped_rows += 1
            continue
        sender = str(row.get("sender") or row.get("author")
                     or row.get("role") or "")
        owner = sender.lower() in ("assistant", "owner", "me") or \
            _is_owner(sender, owner_names)
        dialog = str(row.get("dialog") or row.get("chat")
                     or row.get("title") or title)
        if dialog not in grouped:
            grouped[dialog] = []
            order.append(dialog)
        grouped[dialog].append((owner, str(content)))
    for dialog in order:
        result.add_dialog(dialog, grouped[dialog])
    _record("import_source", bool(result.dialogs),
            detail=f"jsonl dialogs={len(result.dialogs)} "
                   f"messages={result.messages}",
            status=None if result.dialogs else "errored")
    return result


def import_csv(text: str, *, owner_names: Sequence[str] = (),
               title: str = "csv") -> ImportResult:
    """Parse CSV chat logs (sender/text[/dialog] columns).

    Header names are matched case-insensitively across the common
    spellings; a file without a recognisable text column is an
    honest error, not an empty import.
    """
    result = ImportResult("csv")
    reader = csv.DictReader(io.StringIO(text))
    fields = {f.lower(): f for f in (reader.fieldnames or [])}
    text_col = next((fields[k] for k in
                     ("text", "content", "message", "body")
                     if k in fields), None)
    sender_col = next((fields[k] for k in
                       ("sender", "author", "role", "from", "name")
                       if k in fields), None)
    dialog_col = next((fields[k] for k in
                       ("dialog", "chat", "title", "channel")
                       if k in fields), None)
    if text_col is None:
        result.errors.append(
            f"no text column in CSV header {reader.fieldnames}")
        _record("import_source", False,
                detail="csv no text column", status="errored")
        return result
    grouped: dict[str, list[tuple[bool, str]]] = {}
    order: list[str] = []
    for row in reader:
        content = (row.get(text_col) or "").strip()
        if not content:
            result.skipped_rows += 1
            continue
        sender = (row.get(sender_col) or "") if sender_col else ""
        owner = sender.lower() in ("assistant", "owner", "me") or \
            _is_owner(sender, owner_names)
        dialog = (row.get(dialog_col) or title) if dialog_col \
            else title
        if dialog not in grouped:
            grouped[dialog] = []
            order.append(dialog)
        grouped[dialog].append((owner, content))
    for dialog in order:
        result.add_dialog(dialog, grouped[dialog])
    _record("import_source", bool(result.dialogs),
            detail=f"csv dialogs={len(result.dialogs)} "
                   f"messages={result.messages}",
            status=None if result.dialogs else "errored")
    return result


_IMPORTERS = {
    "whatsapp": import_whatsapp,
    "discord": import_discord_json,
    "jsonl": import_jsonl,
    "csv": import_csv,
}


def import_file(path: str | Path, *, source: str = "",
                owner_names: Sequence[str] = ()) -> ImportResult:
    """Import a local export file, detecting source by extension.

    ``.txt`` -> whatsapp, ``.json`` -> discord, ``.jsonl`` ->
    jsonl, ``.csv`` -> csv.  An explicit ``source`` always wins;
    unknown shapes are a loud ``ValueError``.
    """
    target = Path(path)
    chosen = source or {
        ".txt": "whatsapp", ".json": "discord",
        ".jsonl": "jsonl", ".csv": "csv",
    }.get(target.suffix.lower(), "")
    importer = _IMPORTERS.get(chosen)
    if importer is None:
        raise ValueError(
            f"cannot detect import source for {target.name!r}; "
            f"pass source= one of {SOURCES}")
    text = target.read_text(encoding="utf-8", errors="replace")
    return importer(text, owner_names=owner_names,
                    title=target.stem)


def merge_imports(results: Iterable[ImportResult]
                  ) -> list[Dialog]:
    """All dialogs from several imports, source order preserved."""
    dialogs: list[Dialog] = []
    for result in results:
        dialogs.extend(result.dialogs)
    return dialogs
