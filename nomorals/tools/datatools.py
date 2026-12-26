"""Datatools: ``format_text`` / ``validate_text`` / ``convert_data``.

The brain's text-transformation family (CodeBeautify core). A thin
surface over :mod:`nomorals.codews.textfmt` — the organ owns the
parse -> validate -> transform loop with located errors; the tools
only route arguments and shape the reply. Pure local work, no
network, no writes: text in, text out, nothing stored.

Wave 190 composes the whole organ into one validated query surface
— ``datatools_query`` + ``format_datatools_query`` — for endpoint /
brain / plain-words parity.  No second parser or store (there is no
store: nothing is kept, so ``home`` reports exactly that):
status/home/actions/formats/format/conversions/diagnostics page the
organ's own catalogues, detect/validate/beautify/minify/fix/convert
run its ``transform`` exactly.  The text-bearing actions are
POST-only so pasted text never rides a query string.  A validate
that finds defects is a successful answer (``valid: false`` with
located diagnostics), never a faked pass; a missing yaml/prettier
rung is unavailable, an undetectable format or unknown format name
is not_found, an unsupported conversion pair is refused by name.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Any

from ..codews.textfmt import (
    CODE_TARGETS,
    DATA_FORMATS,
    EXTRA_CONVERTS,
    FORMATS,
    TEXT_DIAGNOSTIC_KINDS,
    convert,
    format_transform_reply,
    transform,
    validate,
)
from ..core.policy import Capability

DATATOOLS_QUERY_ACTIONS = (
    "status", "home", "actions", "formats", "format",
    "conversions", "diagnostics", "detect", "validate",
    "beautify", "minify", "fix", "convert")
_DATATOOLS_ALIASES = {
    "catalogue": "actions", "catalog": "actions",
    "pairs": "conversions", "kinds": "diagnostics",
    "show": "format", "identify": "detect", "check": "validate",
    "pretty": "beautify", "compact": "minify", "repair": "fix",
}
# Every text-bearing action is POST-only: pasted text (which may be
# a secret-bearing config) never rides a query string.  Detect and
# validate write nothing, but they carry the text, so they ride
# with the writes.
_DATATOOLS_POST_ONLY = frozenset((
    "detect", "validate", "beautify", "minify", "fix", "convert"))
_CATALOGUE_ACTIONS = frozenset((
    "status", "home", "actions", "formats", "conversions",
    "diagnostics"))
# Conversion-only names beyond FORMATS: code targets and the
# hex/utf8 + jsx rungs.
_EXTRA_NAMES = CODE_TARGETS + ("jsx", "hex", "utf8")
_ALL_NAMES = FORMATS + _EXTRA_NAMES
_DIAGNOSTIC_DESCRIPTIONS = {
    "parse": "input could not be parsed by the real parser",
    "unsupported_format": "format (or format pair) not recognized",
    "missing_dependency": "optional package or binary absent",
    "empty": "input has no content for the operation",
    "invalid_argument": "caller passed a bad argument",
    "fixed": "a repair the fixer applied (with position)",
    "warning": "non-fatal note (valid input, worth naming)",
}
_DATATOOLS_SOURCE = (
    "Devon datatools organ (nomorals.codews.textfmt — real parsers "
    "per format: stdlib json/xml/tomllib/csv, PyYAML when installed, "
    "prettier for js when installed; pure local work, nothing "
    "stored, no network)")

__all__ = ["register", "DATATOOLS_QUERY_ACTIONS",
           "datatools_is_write", "datatools_query",
           "format_datatools_query"]


def datatools_is_write(action: Any) -> bool:
    """True when the action is POST-only (every text-bearing one)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _DATATOOLS_ALIASES.get(act, act) in _DATATOOLS_POST_ONLY


def _dt_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message, "text": message,
            "source": _DATATOOLS_SOURCE, **extra}


def _dt_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _conversion_pairs() -> list[tuple[str, str]]:
    """Every pair the organ's convert actually supports, derived
    from its own constants — never a second hand-kept list."""
    pairs = [(src, dst) for src in DATA_FORMATS
             for dst in DATA_FORMATS]
    pairs += [(src, dst) for src in DATA_FORMATS
              for dst in CODE_TARGETS]
    pairs += sorted(EXTRA_CONVERTS)
    # Same-format convert beautifies (hex/utf8 normalize/echo).
    pairs += [(name, name) for name in
              ("sql", "css", "html", "js", "hex", "utf8")]
    return pairs


def _format_rows() -> list[dict[str, Any]]:
    pairs = _conversion_pairs()
    rows = []
    for name in _ALL_NAMES:
        if name in DATA_FORMATS:
            kind = "data"
        elif name in CODE_TARGETS:
            kind = "code_target"
        elif name in ("hex", "utf8"):
            kind = "encoding"
        elif name == "jsx":
            kind = "markup_target"
        else:
            kind = "text"
        rows.append({
            "name": name, "kind": kind,
            "data_format": name in DATA_FORMATS,
            "beautify": name in FORMATS,
            "minify": name in FORMATS,
            "validate": name in FORMATS,
            "convert_from": [dst for src, dst in pairs
                             if src == name],
            "convert_to": [src for src, dst in pairs
                           if dst == name],
        })
    return rows


def _rung_status() -> dict[str, Any]:
    return {
        "yaml_available": importlib.util.find_spec("yaml")
        is not None,
        "prettier_available": shutil.which("prettier") is not None,
        "tomllib_available": importlib.util.find_spec("tomllib")
        is not None,
        "store": None,
        "note": ("pure local transforms — nothing is stored, no "
                 "home or NM_HOME state is read or written"),
    }


def datatools_query(action: str = "status", *, text: str = "",
                    format: str = "auto", from_format: str = "",
                    to_format: str = "", name: str = "",
                    query: str = "", limit: Any = 20,
                    offset: Any = 0, home: Any = None,
                    context: Any = None) -> dict[str, Any]:
    """Compose the datatools organ exactly.  All validation
    (unknown action/format/pair, bool or non-int paging, non-string
    fields, missing text/from/to/name for the action that needs
    it, fields that do not belong to the action) runs before any
    parser touches the text; an unknown format name or
    undetectable text is not_found, an unsupported conversion pair
    is refused, a missing yaml/prettier rung is unavailable, and a
    prettier timeout is upstream — never an invented transform."""
    if action is not None and not isinstance(action, str):
        return _dt_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _DATATOOLS_ALIASES.get(raw, raw)
    if action not in DATATOOLS_QUERY_ACTIONS:
        return _dt_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(DATATOOLS_QUERY_ACTIONS)}; I can beautify, "
            "minify, validate, fix or convert your text, or list "
            "the formats and conversion pairs",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _dt_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _dt_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("text", text), ("format", format),
                         ("from_format", from_format),
                         ("to_format", to_format), ("name", name),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _dt_err(f"{label} must be a string",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _dt_err("home must be a string", action=action)
    text = text or ""
    format = (format or "auto").strip().lower()
    from_format = (from_format or "").strip().lower()
    to_format = (to_format or "").strip().lower()
    name = (name or "").strip().lower()
    query = (query or "").strip()

    # Field relevance: a field the action cannot use is refused by
    # name, never silently dropped (the caller believed it did
    # something).
    if text and action not in _DATATOOLS_POST_ONLY:
        return _dt_err(
            f"{action} takes no text — text-bearing actions "
            f"({', '.join(sorted(_DATATOOLS_POST_ONLY))}) are "
            "POST-only so text never rides a query string",
            action=action)
    if (from_format or to_format) and action != "convert":
        return _dt_err(
            "from_format/to_format belong to convert; "
            f"{action} uses format=<name>", action=action)
    if name and action != "format":
        return _dt_err(
            "name belongs to format (one format in full); "
            f"{action} does not take it", action=action)
    if query and action not in _CATALOGUE_ACTIONS:
        return _dt_err(
            "query filters the catalogues (actions/formats/"
            f"conversions/diagnostics); {action} does not take it",
            action=action)
    if format != "auto" and action in _CATALOGUE_ACTIONS | {"format"}:
        return _dt_err(
            f"{action} takes no format — name one with "
            "action=format&name=<format>", action=action)

    if action in ("beautify", "minify", "validate"):
        if format != "auto" and format not in FORMATS:
            return _dt_err(
                f"format must be auto or one of "
                f"{', '.join(FORMATS)}, not {format!r}",
                action=action)
    elif action == "fix" and format not in ("auto", "json"):
        return _dt_err(
            f"fix repairs json, not {format!r}", action=action)
    elif action == "detect" and format != "auto":
        return _dt_err(
            "detect names the format itself — "
            f"format={format!r} contradicts it", action=action)
    elif action == "convert" and format != "auto":
        return _dt_err(
            "convert takes from_format/to_format, not "
            f"format={format!r}", action=action)

    if action in _DATATOOLS_POST_ONLY:
        # Whitespace is real utf8 content for utf8->hex; every
        # other rung needs non-blank text.
        blank = text == "" if (action == "convert"
                               and (from_format, to_format)
                               == ("utf8", "hex")) \
            else not text.strip()
        if blank:
            return _dt_err(
                f"{action} needs text=<the text to {action}>",
                action=action)
    if action == "format" and not name:
        return _dt_err(
            "format needs name=<format> — one of "
            + ", ".join(_ALL_NAMES), action=action)
    if action == "convert":
        missing = [label for label, value in
                   (("from_format", from_format),
                    ("to_format", to_format)) if not value]
        if missing:
            return _dt_err(
                "convert needs " + " and ".join(
                    f"{label}=<format>" for label in missing),
                action=action)
        for label, value in (("from_format", from_format),
                             ("to_format", to_format)):
            if value not in _ALL_NAMES:
                return _dt_err(
                    f"unknown {label} {value!r} — one of "
                    + ", ".join(_ALL_NAMES), action=action)
        if (from_format, to_format) not in _conversion_pairs():
            return _dt_err(
                f"cannot convert {from_format} to {to_format} — "
                "no real conversion exists for that pair; "
                "action=conversions lists every supported pair",
                kind="refused", action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(DATATOOLS_QUERY_ACTIONS),
        "post_only": [a for a in DATATOOLS_QUERY_ACTIONS
                      if datatools_is_write(a)],
        "source": _DATATOOLS_SOURCE}

    def done(out: dict[str, Any]) -> dict[str, Any]:
        out.setdefault("text", out.get("reply", ""))
        return out

    if action in ("status", "home", "actions"):
        catalogue = [{"name": a,
                      "post_only": datatools_is_write(a)}
                     for a in DATATOOLS_QUERY_ACTIONS]
        if query:
            catalogue = [r for r in catalogue
                         if query.lower() in r["name"]]
        page, meta = _dt_page(catalogue, limit, offset)
        rungs = _rung_status()
        return done({**base, "catalogue": page, **meta,
                     "formats": list(FORMATS),
                     "data_formats": list(DATA_FORMATS),
                     "code_targets": list(CODE_TARGETS),
                     "conversions_total": len(_conversion_pairs()),
                     "diagnostic_kinds": sorted(
                         TEXT_DIAGNOSTIC_KINDS),
                     **rungs,
                     "reply": (
                         "Datatools actions: " + ", ".join(
                             r["name"] + (" (POST-only)"
                                          if r["post_only"]
                                          else "")
                             for r in page)
                         + f"\nFormats: {', '.join(FORMATS)}; "
                         f"{len(_conversion_pairs())} conversion "
                         "pairs; pure local, nothing stored"
                         + ("" if rungs["yaml_available"]
                            else "; yaml rung unavailable "
                                 "(PyYAML absent)")
                         + ("" if rungs["prettier_available"]
                            else "; js rung unavailable "
                                 "(prettier absent)") + ".")})
    if action == "formats":
        rows = _format_rows()
        if query:
            rows = [r for r in rows if query.lower() in r["name"]
                    or query.lower() in r["kind"]]
        page, meta = _dt_page(rows, limit, offset)
        return done({**base, "formats": page, **meta,
                     "reply": "Formats: " + ", ".join(
                         f"{r['name']} ({r['kind']})" for r in page)})
    if action == "format":
        row = next((r for r in _format_rows()
                    if r["name"] == name), None)
        if row is None:
            return _dt_err(
                f"unknown format {name!r} — one of "
                + ", ".join(_ALL_NAMES)
                + "; nothing invented", kind="not_found",
                action=action)
        return done({**base, "format": row, "count": 1, "total": 1,
                     "has_more": False,
                     "reply": (
                         f"{row['name']} ({row['kind']}): "
                         + ("beautify/minify/validate; "
                            if row["beautify"] else "")
                         + "converts to "
                         + (", ".join(row["convert_from"])
                            or "nothing")
                         + "; converts from "
                         + (", ".join(row["convert_to"])
                            or "nothing"))})
    if action == "conversions":
        rows = [{"from_format": src, "to_format": dst}
                for src, dst in _conversion_pairs()]
        if query:
            needle = query.lower()
            rows = [r for r in rows
                    if needle in r["from_format"]
                    or needle in r["to_format"]]
        page, meta = _dt_page(rows, limit, offset)
        return done({**base, "conversions": page, **meta,
                     "reply": "Conversions: " + ", ".join(
                         f"{r['from_format']}→{r['to_format']}"
                         for r in page)})
    if action == "diagnostics":
        rows = [{"kind": kind,
                 "description": _DIAGNOSTIC_DESCRIPTIONS[kind]}
                for kind in sorted(TEXT_DIAGNOSTIC_KINDS)]
        if query:
            rows = [r for r in rows if query.lower() in r["kind"]
                    or query.lower() in r["description"]]
        page, meta = _dt_page(rows, limit, offset)
        return done({**base, "diagnostics": page, **meta,
                     "reply": "Diagnostic kinds: " + ", ".join(
                         r["kind"] for r in page)})

    # Text-bearing actions run the organ's transform exactly — the
    # same entry the chat and CLI surfaces share.
    if action == "convert":
        result = transform(text, operation="convert",
                           format_in=from_format,
                           format_out=to_format)
    elif action in ("fix", "detect"):
        result = transform(text, operation=action)
    else:
        result = transform(text, operation=action,
                           format_in=format)
    diagnostics = [d.to_dict() for d in result.diagnostics]
    page, meta = _dt_page(diagnostics, limit, offset)
    payload = {**base, "result": result.to_dict(),
               "format_in": result.format_in,
               "format_out": result.format_out,
               "diagnostics": page, **meta}

    if action == "detect":
        if result.text == "unknown":
            return _dt_err(
                "could not detect the format by real parsing — "
                "name it explicitly (format=json and friends); "
                "never guessed", kind="not_found", action=action,
                detected="unknown", diagnostics=page, **meta)
        return done({**payload, "detected": result.text,
                     "reply": f"detected format: {result.text}"})
    if action == "validate":
        kinds = {d["kind"] for d in diagnostics}
        if "missing_dependency" in kinds:
            return _dt_err(result.error, kind="unavailable",
                           action=action, valid=None,
                           diagnostics=page, **meta)
        if result.format_in == "auto":
            return _dt_err(result.error, kind="not_found",
                           action=action, valid=None,
                           diagnostics=page, **meta)
        valid = bool(result.ok)
        return done({**payload, "valid": valid,
                     "text": result.text,
                     "reply": (
                         f"valid {result.format_in} — parsed by "
                         "the real parser, no diagnostics"
                         if valid else
                         format_transform_reply(result))})
    if not result.ok:
        kinds = [d["kind"] for d in diagnostics]
        if "timed out" in result.error:
            kind = "upstream"
        elif "missing_dependency" in kinds:
            kind = "unavailable"
        elif result.format_in == "auto":
            kind = "not_found"
        elif "unsupported_format" in kinds:
            kind = "refused"
        else:
            kind = "bad_input"
        return _dt_err(result.error or f"{action} failed",
                       kind=kind, action=action,
                       diagnostics=page, **meta)
    return done({**payload, "text": result.text,
                 "reply": format_transform_reply(result)})


def format_datatools_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else ""
        return f"Datatools: {error or 'failed'}"
    lines: list[str] = []
    action = out.get("action")
    if action in ("status", "home", "actions"):
        lines.append("Datatools actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("post_only") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Formats: {', '.join(out.get('formats') or [])}; "
            f"{out.get('conversions_total')} conversion pairs; "
            "pure local, nothing stored.")
    elif out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def _reply(result: Any) -> dict[str, Any]:
    row = result.to_dict()
    row["reply"] = format_transform_reply(result)
    return row


def _brain_text(text: Any, tool: str) -> str:
    """Brain arguments are refused by name, never coerced: an int
    or bytes text silently str()-ed was the old laundering."""
    if not isinstance(text, str):
        raise ValueError(
            f"{tool} needs text as a string, got "
            f"{type(text).__name__}")
    if not text.strip():
        raise ValueError(f"{tool} needs text")
    return text


def register(registry: Any) -> None:
    """Attach the datatools family to a registry."""
    @registry.register(
        "format_text",
        description=(
            "Format text for real — beautify or minify JSON, JSONL, "
            "YAML, TOML, XML, CSV, SQL, CSS, HTML (and JS via prettier "
            "when installed). The input is parsed by a real parser "
            "first, so a malformed input returns a located error "
            "(line, column, machine-readable kind), never a guess. "
            "text=<the text>; format=<json|jsonl|yaml|toml|xml|csv|sql|"
            "css|html|js> or auto to detect; operation=<beautify|minify>. "
            "Same organ as datatools_query / POST /v1/devon/datatools."
        ),
        capability=Capability.FS_READ,
    )
    def format_text_tool(text: str = "", format: str = "auto",
                         operation: str = "beautify") -> dict[str, Any]:
        text = _brain_text(text, "format_text")
        if not isinstance(format, str):
            raise ValueError("format_text needs format as a string")
        if not isinstance(operation, str) \
                or operation.strip().lower() \
                not in ("beautify", "minify"):
            raise ValueError(
                "format_text needs operation beautify or minify, "
                f"not {operation!r}")
        result = transform(text,
                           operation=operation.strip().lower(),
                           format_in=format.strip().lower() or "auto")
        return _reply(result)

    @registry.register(
        "validate_text",
        description=(
            "Validate text as a format — JSON, JSONL, YAML, TOML, XML, "
            "CSV, SQL, CSS, HTML, JS — with the real parser, returning "
            "located diagnostics (line, column, kind) for every defect. "
            "The text is echoed back unchanged; nothing is transformed. "
            "text=<the text>; format=<the format to check>. "
            "Same organ as datatools_query / POST /v1/devon/datatools."
        ),
        capability=Capability.FS_READ,
    )
    def validate_text_tool(text: str = "", format: str = "") -> dict[str, Any]:
        text = _brain_text(text, "validate_text")
        if not isinstance(format, str) \
                or format.strip().lower() not in FORMATS:
            raise ValueError(
                "validate_text needs format, one of: "
                + ", ".join(FORMATS))
        result = validate(text, format.strip().lower())
        return _reply(result)

    @registry.register(
        "convert_data",
        description=(
            "Convert data between formats through a real shared data "
            "model — JSON, JSONL, YAML, TOML, XML, CSV — plus JSON to "
            "TypeScript interfaces or PHP types, hex to UTF-8 and back, "
            "and HTML to JSX. convert∘convert-back returns equal data. "
            "A pair with no real conversion is refused by name. "
            "text=<the data>; from_format=<source>; to_format=<target>. "
            "Same organ as datatools_query / POST /v1/devon/datatools."
        ),
        capability=Capability.FS_READ,
    )
    def convert_data_tool(text: str = "", from_format: str = "",
                          to_format: str = "") -> dict[str, Any]:
        # Whitespace is real utf8 content for utf8->hex; the
        # generic blank check would refuse converting a space.
        if isinstance(text, str) and text != "" \
                and isinstance(from_format, str) \
                and isinstance(to_format, str) \
                and (from_format.strip().lower(),
                     to_format.strip().lower()) == ("utf8", "hex"):
            return _reply(convert(text, "utf8", "hex"))
        text = _brain_text(text, "convert_data")
        for label, value in (("from_format", from_format),
                             ("to_format", to_format)):
            if not isinstance(value, str):
                raise ValueError(
                    f"convert_data needs {label} as a string")
        result = convert(text, from_format.strip(),
                         to_format.strip())
        return _reply(result)
