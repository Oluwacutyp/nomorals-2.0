"""Documents: the universal document engine as one Devon brain tool.

A thin surface over :mod:`nomorals.documents` and its facade
:mod:`nomorals.documents.expose` — the organ owns parsing (16 formats,
stdlib-only), conversion, summarising, diffing, the index, OCR and
pagewise surgery; the tool only routes arguments and shapes the reply.
Pure local work, no upload, no retention. Snapshot/restore/convert
write files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..documents.limits import max_read_chars as _max_read_chars
from ..documents import compare_documents as _compare_documents
from ..documents import full_text as _full_text
from ..documents.citations import (
    format_citation_reply as _format_citation_reply,
)
from ..documents.contracts import (
    format_contract_reply as _format_contract_reply,
)
from ..documents.expose import (
    convert_document as _convert_document,
)
from ..documents.expose import (
    convert_file as _convert_file,
)
from ..documents.expose import (
    diff_document_versions as _diff_document_versions,
)
from ..documents.expose import (
    document_capabilities as _document_capabilities,
)
from ..documents.expose import (
    list_document_versions as _list_document_versions,
)
from ..documents.expose import (
    list_formats as _list_formats,
)
from ..documents.expose import (
    prune_document_versions as _prune_document_versions,
)
from ..documents.expose import (
    read_document as _read_document,
)
from ..documents.expose import (
    restore_document_version as _restore_document_version,
)
from ..documents.expose import (
    review_document_contract as _review_document_contract,
)
from ..documents.expose import (
    snapshot_document as _snapshot_document,
)
from ..documents.expose import (
    summarize_document as _summarize_document,
)
from ..documents.expose import (
    verify_document_citations as _verify_document_citations,
)

__all__ = ["register", "documents_query", "format_documents_query"]

_ACTIONS = ("read", "convert", "formats", "summarize", "compare",
            "citations", "contract", "versions", "capabilities",
            "health", "metrics", "learning", "targets", "qa",
            "status", "specialists", "doctor", "demo", "speed-proof",
            "fairness", "department")

_DEPARTMENT_ACTIONS = frozenset({
    "health", "metrics", "learning", "targets", "qa", "status",
    "specialists", "doctor", "demo", "speed-proof", "fairness"})


def register(registry: Any) -> None:
    """Attach the documents family to a registry."""
    @registry.register(
        "documents",
        description=(
            "Universal document engine, local and offline — read any of "
            "16 formats (PDF, DOCX, XLSX/XLS, PPTX, HTML, Markdown, "
            "CSV/TSV, TXT, RTF, EPUB, ODT/ODS, JSON, XML) into one "
            "model, convert between them, summarize, diff two "
            "documents, verify a document's citations against its "
            "bibliography, review a contract against the legal "
            "playbook, and keep per-document version histories "
            "(snapshot/list/diff/restore/prune). "
            "action=<read|convert|formats|summarize|compare|citations|"
            "contract|versions|capabilities|health|metrics|learning|"
            "targets|qa|status|specialists|doctor|demo|speed-proof|"
            "fairness|department>; "
            "source=<path to read/convert/summarize/cite/review/"
            "snapshot>; text=<raw text to verify citations for>; "
            "target=<convert target: markdown|text|html|pdf|csv|csv_all|"
            "json|epub|docx|xlsx|pptx>; output=<path to write converted "
            "bytes or a restored version>; other=<second path for "
            "compare>; subaction=<versions operation: snapshot|list|"
            "diff|restore|prune>; version=<version id for versions "
            "restore>; version_a=<first id for versions diff>; "
            "version_b=<second id for versions diff>; label=<label for "
            "versions snapshot>; keep=<newest versions to keep on "
            "prune, 0 = keep all>; contract_type=<auto|tenancy|"
            "employment|freelance|generic>; style=<full|compact|triage "
            "for contract>; home=<version store home, default "
            "~/.nomorals>. read returns the full text unless "
            "NM_DOCUMENTS_READ_MAX_CHARS caps it (0 = unlimited, the "
            "default)."
        ),
        capability=Capability.FS_WRITE,
    )
    def documents_tool(action: str = "read",
                       source: str = "", text: str = "",
                       target: str = "", output: str = "",
                       other: str = "", subaction: str = "",
                       version: str = "",
                       version_a: str = "", version_b: str = "",
                       label: str = "", keep: int = 0,
                       contract_type: str = "auto",
                       style: str = "full",
                       home: str = "") -> dict[str, Any]:
        action = (action or "read").lower()
        if action == "department":
            from ..documents.department import run_documents_department
            return run_documents_department(subaction or "health")
        if action in _DEPARTMENT_ACTIONS:
            from ..documents.department import run_documents_department
            return run_documents_department(action)
        if action not in _ACTIONS:
            raise ValueError(f"unknown documents action {action!r}; use "
                             f"one of {', '.join(_ACTIONS)}")
        if action == "capabilities":
            caps = _document_capabilities()
            caps["reply"] = (
                f"documents: {caps['format_count']} formats, "
                f"{len(caps['convert_targets'])} convert targets; "
                f"versions, citation check and contract review available.")
            return caps
        if action == "formats":
            formats = _list_formats()
            return {"formats": formats,
                    "reply": f"{len(formats)} formats: "
                             f"{', '.join(f['format'] for f in formats)}."}
        if action == "citations":
            if source:
                report = _verify_document_citations(source)
            elif text:
                report = _verify_document_citations(text)
            else:
                raise ValueError("documents citations needs source=<path> "
                                 "or text=<raw text>")
            result = report.to_dict()
            result["reply"] = _format_citation_reply(report)
            return result
        if action == "contract":
            if not source:
                raise ValueError("documents contract needs source=<path>")
            review = _review_document_contract(
                source, contract_type=contract_type or "auto")
            return {"contract_type": review.contract_type,
                    "score": review.score, "grade": review.grade,
                    "findings": [f.headline() for f in review.findings],
                    "clauses_seen": review.clauses_seen,
                    "rights": list(review.rights),
                    "reply": _format_contract_reply(
                        review, style=style or "full", title=source)}
        if action == "versions":
            return _versions_action(source=source, output=output,
                                    subaction=subaction, version=version,
                                    version_a=version_a,
                                    version_b=version_b, label=label,
                                    keep=keep, home=home or None)
        if not source:
            raise ValueError(f"documents {action} needs source=<path>")
        if action == "read":
            doc = _read_document(path=source)
            full = _full_text(doc)
            cap = _max_read_chars()
            text = full if not cap else full[:cap]
            return {"format": doc.format, "title": doc.title,
                    "author": doc.author,
                    "sections": len(doc.sections),
                    "tables": len(doc.tables),
                    "text": text,
                    "chars": len(full),
                    "truncated": len(text) < len(full),
                    "reply": f"{source}: {doc.format or '?'} — "
                             f"{doc.title or '(untitled)'}, "
                             f"{len(doc.sections)} section(s), "
                             f"{len(doc.tables)} table(s)."}
        if action == "convert":
            if not target:
                raise ValueError("documents convert needs target=<format>")
            out = _convert_file(source, target)
            if isinstance(out, bytes):
                if not output:
                    raise ValueError("documents convert to a binary "
                                     "target needs output=<path to write>")
                Path(output).expanduser().write_bytes(out)
                return {"bytes": len(out), "output": output,
                        "reply": f"converted {source} -> {target}: "
                                 f"{len(out)} bytes -> {output}."}
            if output:
                Path(output).expanduser().write_text(out, encoding="utf-8")
                return {"chars": len(out), "output": output,
                        "reply": f"converted {source} -> {target}: "
                                 f"{len(out)} chars -> {output}."}
            return {"text": out,
                    "reply": f"converted {source} -> {target} "
                             f"({len(out)} chars)."}
        if action == "summarize":
            doc = _read_document(path=source)
            lines = _summarize_document(doc)
            return {"sentences": list(lines),
                    "reply": "Summary:\n" + "\n".join(f"- {line}"
                                                       for line in lines)}
        if action == "compare":
            if not other:
                raise ValueError("documents compare needs other=<path>")
            first = _read_document(path=source)
            second = _read_document(path=other)
            comparison = _compare_documents(first, second)
            result = comparison.to_dict()
            result["reply"] = comparison.summary
            return result
        raise ValueError(f"unhandled documents action {action!r}")


def _versions_action(*, source: str, output: str, subaction: str,
                     version: str, version_a: str, version_b: str,
                     label: str, keep: int,
                     home: str | None = None) -> dict[str, Any]:
    """The ``versions`` sub-dispatch: snapshot/list/diff/restore/prune,
    selected by ``subaction`` (default ``list``)."""
    verb = (subaction or "list").lower()
    if verb == "snapshot":
        if not source:
            raise ValueError("documents versions snapshot needs "
                             "source=<path>")
        snap = _snapshot_document(source, label=label or "", home=home)
        return {"id": snap.id, "sha256": snap.sha256,
                "size": snap.size, "source": snap.source,
                "reply": f"snapshotted {snap.id} ({snap.size} bytes) "
                         f"for {snap.source!r}."}
    if not source:
        raise ValueError("documents versions needs source=<path or "
                         "document label>")
    if verb == "list":
        versions = _list_document_versions(source, home=home)
        return {"versions": [v.to_dict() for v in versions],
                "reply": f"{len(versions)} version(s) of {source!r}."}
    if verb == "diff":
        if not version_a or not version_b:
            raise ValueError("documents versions diff needs version_a=<id> "
                             "and version_b=<id>")
        comparison = _diff_document_versions(source, version_a, version_b,
                                             home=home)
        result = comparison.to_dict()
        result["reply"] = comparison.summary
        return result
    if verb == "restore":
        if not version:
            raise ValueError("documents versions restore needs "
                             "version=<id>")
        data = _restore_document_version(source, version, home=home)
        if not output:
            raise ValueError("documents versions restore needs "
                             "output=<path to write>")
        Path(output).expanduser().write_bytes(data)
        return {"bytes": len(data), "output": output,
                "reply": f"restored {version} of {source!r}: "
                         f"{len(data)} bytes -> {output}."}
    if verb == "prune":
        removed = _prune_document_versions(source, keep=int(keep or 0),
                                           home=home)
        return {"removed": removed,
                "reply": f"pruned {removed} version(s) of {source!r}."}
    raise ValueError(f"unknown documents versions operation {verb!r}; use "
                     "snapshot|list|diff|restore|prune")


# --- documents_query: composed parity surface (wave 126) ---
_QUERY_ACTIONS = ("status", "home") + _ACTIONS
_TARGETS = ("markdown", "text", "html", "pdf", "csv", "csv_all",
            "json", "epub", "docx", "xlsx", "pptx")
_SOURCE = "Devon documents organ (local, stdlib parsers, offline)"


def _qbad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _SOURCE}


def _qpage(rows, limit, offset):
    rows = list(rows or [])
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def documents_query(action="status", *, source="", text="",
                    target="", output="", other="", subaction="",
                    version="", version_a="", version_b="", label="",
                    keep=0, contract_type="auto", style="full",
                    home="", limit=20, offset=0):
    """Composed documents surface: paged formats/lines/sentences/
    versions, validation before any file/store touch, provenance
    named, honest not_found/unavailable — never a faked parse.
    Mutations delegate to the organ/version store exactly."""
    action = str(action or "status").strip().lower()
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown documents action {action!r}")
    for name, val in (("limit", limit), ("offset", offset),
                      ("keep", keep)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0 or keep < 0:
        return _qbad("limit >= 1, offset >= 0, keep >= 0")
    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(_QUERY_ACTIONS),
                "targets": list(_TARGETS), "source": _SOURCE,
                "note": "read/convert/summarize/compare/citations/"
                        "contract/versions run locally; writes "
                        "only where output/snapshot names them"}
    if action == "convert" and str(target).strip().lower() \
            not in _TARGETS:
        return _qbad(f"target must be among {', '.join(_TARGETS)}")
    if action == "contract":
        if str(contract_type or "auto").strip().lower() not in (
                "auto", "tenancy", "employment", "freelance",
                "generic"):
            return _qbad("unknown contract_type")
        if str(style or "full").strip().lower() not in (
                "full", "compact", "triage"):
            return _qbad("style must be full|compact|triage")
    if action == "versions" and str(subaction or "list").strip() \
            .lower() not in ("snapshot", "list", "diff",
                             "restore", "prune"):
        return _qbad("versions subaction must be snapshot|list|"
                     "diff|restore|prune")
    if action == "citations" and not (source or text):
        return _qbad("documents citations needs source or text")
    if action not in ("formats", "capabilities", "citations",
                      "department") and action not in \
            _DEPARTMENT_ACTIONS and not source:
        return _qbad(f"documents {action} needs source")
    if action == "compare" and not other:
        return _qbad("documents compare needs other")
    if action == "versions":
        verb = str(subaction or "list").strip().lower()
        if verb == "diff" and not (version_a and version_b):
            return _qbad("versions diff needs version_a/version_b")
        if verb == "restore" and not (version and output):
            return _qbad("versions restore needs version/output")
    try:
        if action == "formats":
            rows, meta = _qpage(_list_formats(), limit, offset)
            return {"ok": True, "action": action,
                    "formats": rows, **meta, "source": _SOURCE}
        if action == "capabilities":
            return {"ok": True, "action": action,
                    **_document_capabilities(), "source": _SOURCE}
        if action == "department" or action in _DEPARTMENT_ACTIONS:
            from ..documents.department import (
                run_documents_department)
            sub = subaction if action == "department" else action
            return {"ok": True, "action": action,
                    "department": run_documents_department(
                        sub or "health"), "source": _SOURCE}
        if action == "citations":
            report = _verify_document_citations(source or text)
            return {"ok": True, "action": action,
                    **report.to_dict(),
                    "reply": _format_citation_reply(report),
                    "source": _SOURCE}
        if action == "contract":
            review = _review_document_contract(
                source,
                contract_type=str(contract_type or "auto").lower())
            rows, meta = _qpage(
                [f.headline() for f in review.findings],
                limit, offset)
            return {"ok": True, "action": action,
                    "contract_type": review.contract_type,
                    "score": review.score, "grade": review.grade,
                    "findings": rows, **meta,
                    "clauses_seen": review.clauses_seen,
                    "rights": list(review.rights),
                    "reply": _format_contract_reply(
                        review, style=str(style or "full").lower(),
                        title=source), "source": _SOURCE}
        if action == "versions":
            verb = str(subaction or "list").strip().lower()
            if verb == "list":
                rows, meta = _qpage(
                    [v.to_dict() for v in _list_document_versions(
                        source, home=home or None)], limit, offset)
                return {"ok": True, "action": action,
                        "subaction": verb, "versions": rows,
                        **meta, "source": _SOURCE}
            out = _versions_action(
                source=source, output=output, subaction=verb,
                version=version, version_a=version_a,
                version_b=version_b, label=label, keep=keep,
                home=home or None)
            return {"ok": True, "action": action,
                    "subaction": verb, **out, "source": _SOURCE}
        if action == "read":
            doc = _read_document(path=source)
            full = _full_text(doc)
            cap = _max_read_chars()
            capped = full if not cap else full[:cap]
            rows, meta = _qpage(capped.splitlines(), limit, offset)
            return {"ok": True, "action": action,
                    "format": doc.format, "title": doc.title,
                    "author": doc.author,
                    "sections": len(doc.sections),
                    "tables": len(doc.tables), "lines": rows,
                    **meta, "chars": len(full),
                    "truncated": len(capped) < len(full),
                    "source": _SOURCE}
        if action == "summarize":
            doc = _read_document(path=source)
            rows, meta = _qpage(
                list(_summarize_document(doc)), limit, offset)
            return {"ok": True, "action": action,
                    "sentences": rows, **meta, "source": _SOURCE}
        if action == "compare":
            comparison = _compare_documents(
                _read_document(path=source),
                _read_document(path=other))
            return {"ok": True, "action": action,
                    **comparison.to_dict(),
                    "reply": comparison.summary,
                    "source": _SOURCE}
        # convert
        out = _convert_file(source, str(target).strip().lower())
        if isinstance(out, bytes):
            if not output:
                return _qbad("binary convert target needs output")
            Path(output).expanduser().write_bytes(out)
            return {"ok": True, "action": action,
                    "target": target, "bytes": len(out),
                    "output": output, "source": _SOURCE}
        if output:
            Path(output).expanduser().write_text(
                out, encoding="utf-8")
            return {"ok": True, "action": action,
                    "target": target, "chars": len(out),
                    "output": output, "source": _SOURCE}
        rows, meta = _qpage(out.splitlines(), limit, offset)
        return {"ok": True, "action": action, "target": target,
                "lines": rows, **meta, "chars": len(out),
                "source": _SOURCE}
    except FileNotFoundError as exc:
        return {"ok": False, "error_kind": "not_found",
                "error": str(exc)[:400], "source": _SOURCE}
    except Exception as exc:
        kind = str(getattr(exc, "kind", "") or "")
        error_kind = ("unavailable" if kind in (
            "missing_dependency", "permission") else
            "bad_input" if isinstance(exc, ValueError)
            else "upstream")
        return {"ok": False, "error_kind": error_kind,
                "error": f"{type(exc).__name__}: {exc}"[:400],
                "source": _SOURCE}


def format_documents_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Documents: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Documents ready — read/convert/summarize/"
                "compare/citations/contract/versions, local "
                "and offline.")
    if out.get("reply"):
        return str(out["reply"])
    for key in ("formats", "lines", "sentences", "findings",
                "versions"):
        if key in out:
            rows = out.get(key) or []
            lines = [f"Documents {action}: "
                     f"{out.get('count', len(rows))} shown"
                     + (" (more available)"
                        if out.get("has_more") else "")]
            for row in rows[:10]:
                lines.append("- " + str(
                    row.get("format") or row.get("id")
                    if isinstance(row, dict) else row))
            return "\n".join(lines)
    return f"Documents {action}: done (source: {out.get('source')})."
