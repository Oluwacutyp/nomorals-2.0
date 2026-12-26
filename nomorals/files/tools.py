"""The ``file`` brain tool — the file class for the brain.

One tool, one ``action``: info | list | shelve | unshelve | pack |
unpack | packinfo | send | ingest | exhibit | index | search |
dedupe | verify | health | stats | kinds. Every action runs the
same ``file_action`` control chat (``/files``) and the console
(``nm file``) run, over the same FileStore — a file shelved by the
brain shows in chat, and vice versa. Packing resolves human refs
(paths, ``museum:<id>``, ``library:<slug>``,
``archive:<path>::<member>``); sending rides the live ``file_send``
tool; ingesting rides the Library.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from .chat import file_action

__all__ = ["register"]


def register(registry: Any) -> None:
    @registry.register(
        "file",
        description=(
            "The file class: one addressable file across the system — "
            "info | list | shelve | unshelve | pack | unpack | packinfo "
            "| send | ingest | exhibit | index (parallel scan/hash "
            "lanes, durable index) | search (query) | dedupe | "
            "verify (integrity audit) | health | stats (metrics + "
            "learning) | kinds. Refs are plain paths, "
            "museum:<id>, library:<slug>, or archive:<path>::<member>. "
            "Pack builds a manifest-carrying artifact archive (SHA-256 "
            "per member, file cards inside); unpack verifies the "
            "manifest first and reports bad/missing members honestly. "
            "Shelve moves a file onto its kind's shelf under "
            "<home>/data/files; ingest puts a book/document into the "
            "Library; exhibit shows the shelved files in the Museum "
            "census. Refs are plain paths, downloads:<name>, "
            "files:<shelf>/<name>, museum:<id>, library:<slug>, or "
            "archive:<path>::<member>."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": ("str — info | list | shelve | unshelve | pack | "
                       "unpack | packinfo | send | ingest | exhibit | "
                       "index | search | dedupe | verify | health | "
                       "stats | kinds"),
            "query": "str — search query (name/kind/shelf/hash prefix)",
            "kind": "str — search kind filter",
            "workers": "int — parallel lane width (0 = unlimited, owner override)",
            "limit": "int — search result limit (0 = unlimited)",
            "ref": ("str — one file ref: plain path, downloads:<name>, "
                    "files:<shelf>/<name>, museum:<id>, library:<slug>, "
                    "or archive:<path>::<member>"),
            "refs": "list[str] — file refs to pack",
            "dest": "str — pack destination, unpack destination, or unshelve directory",
            "shelf": "str — shelf name (list|shelve|unpack|exhibit; 'downloads' lists the intake)",
            "title": "str — pack title",
            "container": "str — pack container: zip (default) | tar.gz",
            "platform": "str — send platform (telegram | discord | whatsapp | console)",
            "chat_id": "str — send target chat id",
            "caption": "str — send caption",
        },
    )
    def file(context: Any = None, action: str = "list", ref: str = "",
             refs: Any = None, dest: str = "", shelf: str = "",
             title: str = "", container: str = "zip", platform: str = "",
             chat_id: str = "", caption: str = "", query: str = "",
             kind: str = "", workers: Any = None,
             limit: int = 0) -> dict[str, Any]:
        # Registry calls consume ``context=`` as the per-call
        # context override (profile-runtime Track B) instead of
        # forwarding it; read it back through the registry so the
        # tool sees the caller's context either way.
        effective = context if context is not None \
            else getattr(registry, "context", None)
        if isinstance(refs, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "refs must be a list of strings, "
                             "never a bare string"}
        if workers is not None and (isinstance(workers, bool)
                                    or not isinstance(workers, int)):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "workers must be an integer"}
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "limit must be an integer"}
        return file_action(
            effective, action, ref=ref,
            refs=tuple(refs or ()), dest=dest, shelf=shelf,
            title=title, container=container, platform=platform,
            chat_id=chat_id, caption=caption, query=query, kind=kind,
            workers=workers, limit=limit)
