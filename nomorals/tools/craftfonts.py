"""Craft-Fonts: the craft-fonts catalog as a brain tool (Craft-Fonts port
of storytold/craft-fonts — reusable OFL fonts for the Crafting Apps).

A thin surface over :mod:`nomorals.media.typography.craftfonts` —
the organ owns the manifest format, the three catalog tables,
checkout loading, install and the embed bundle; the tool only
routes arguments and shapes the reply. Devon already had a
typography organ (catalogue parsed from host fonts, stocked
library, selection, service); this tool adds what it lacked: the
craft-fonts catalog for the scripts the stocked core does not
cover, checkout loading from ``CRAFT_FONTS_DIR``, install into
the font store, and embed bundles. Pure local work, no upload.
Installs and bundles write files, so FS_WRITE.

Wave 167 composes the same organ into ``craftfonts_query`` +
``format_craftfonts_query``: a paged, validated, plain-words
surface so TG/WA/endpoint share one door. No second catalog,
no second manifest parser, no second font store.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.typography.craftfonts import (
    LoadError,
    build_embed,
    check_checkout,
    default_catalog,
    dir_from_env,
    install_checkout,
    load,
    run_parity,
    verify_attribution,
)

__all__ = ["register", "craftfonts_query",
           "format_craftfonts_query", "CRAFTFONTS_QUERY_ACTIONS"]

_ACTIONS = ("catalog", "for_script", "check", "load", "install",
            "installed", "bundle", "render", "preview", "health",
            "parity", "attribution")
_PREVIEW_STYLES = ("regular", "bold", "italic", "bold-italic")
_TABLES = ("default", "latin", "chinese")


def _home(params: dict[str, Any]) -> Path:
    override = params.get("home") or os.environ.get("NM_HOME", "")
    if override:
        return Path(str(override)).expanduser()
    return Path.home() / ".nomorals"


def _store(params: dict[str, Any]) -> Path:
    return _home(params) / "fonts" / "craftfonts"


def _checkout(params: dict[str, Any],
              sources: list[str] | None) -> Path:
    if sources:
        return Path(sources[0]).expanduser()
    override = params.get("checkout") or ""
    if override:
        return Path(str(override)).expanduser()
    found = dir_from_env()
    if found is not None:
        return found
    raise ValueError("craftfonts needs a checkout path "
                     "(sources=[<dir>] or CRAFT_FONTS_DIR)")


def _installed_faces(store: Path) -> list[dict[str, Any]]:
    """Install-record rows from the organ's own store record.

    A corrupt record (non-dict, non-list ``installed``, non-dict
    rows) reads as no installs rather than crashing the caller —
    the record is a cache of what install wrote, never truth
    worth dying over.
    """
    record_path = store / "install-record.json"
    if not record_path.is_file():
        return []
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(record, dict):
        return []
    rows = record.get("installed")
    if not isinstance(rows, list):
        return []
    return [dict(row) for row in rows if isinstance(row, dict)]


def _installed_face(store: Path, family: str) -> dict[str, Any] | None:
    want = " ".join(str(family).split()).casefold()
    for entry in _installed_faces(store):
        if " ".join(str(entry.get("family", "")).split()).casefold() == want:
            return entry
    return None


def _preview_service(params: dict[str, Any]):
    """The font-preview service for this call.

    A ``home`` override (tests, alternate homes) gets a fresh
    service rooted at that home; otherwise the process-wide one
    — its catalogue build is the expensive part and is cached
    per instance.
    """
    from ..media.typography.preview import (
        FontPreviewService,
        get_preview_service,
    )
    if params.get("home"):
        from ..media.typography.service import TypographyService
        return FontPreviewService(
            TypographyService(store_dir=_home(params) / "typography"))
    return get_preview_service()


def _write_output(target: str, payload: bytes) -> None:
    """Write a deliverable, creating its parent dirs first.

    Bundle/render/preview all write owner-named paths; a nested
    output whose parent does not exist yet is normal phone use,
    not an error (same root-fix class as the craft renders).
    """
    path = Path(target).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _norm_script(raw: str) -> str:
    """ISO 15924 shape: four letters, title case (``jpan`` ->
    ``Jpan``), so a plain-words script name reaches the organ in
    the case its manifest rows carry."""
    text = str(raw or "").strip()
    return text[:1].upper() + text[1:].lower() if text else ""


def _catalog_rows(catalog: Any) -> dict[str, Any]:
    """Paged-list rows derived from the organ catalog, in
    manifest order — the query pages these, never re-parses."""
    tables = (("default", catalog.default_faces),
              ("latin", catalog.latin_faces),
              ("chinese", catalog.chinese_faces))
    face_rows = []
    for table, faces in tables:
        for face in faces:
            row = face.to_dict()
            row["table"] = table
            face_rows.append(row)
    table_rows = [
        {"name": table, "faces": len(faces),
         "families": len({f.family for f in faces})}
        for table, faces in tables]
    by_family: dict[str, dict[str, Any]] = {}
    for row in face_rows:
        fam = by_family.setdefault(
            row["family"],
            {"name": row["family"], "faces": 0, "styles": [],
             "scripts": [], "tables": []})
        fam["faces"] += 1
        for key, val in (("styles", row["style"]),
                         ("tables", row["table"])):
            if val not in fam[key]:
                fam[key].append(val)
        for script in row["scripts"]:
            if script not in fam["scripts"]:
                fam["scripts"].append(script)
    family_rows = [by_family[name] for name in catalog.families()
                   if name in by_family]
    script_rows = []
    for script in sorted({s for row in face_rows
                          for s in row["scripts"]}):
        script_rows.append({
            "name": script,
            "default_faces": sum(
                1 for f in catalog.default_faces
                if script in f.scripts),
            "faces": sum(1 for row in face_rows
                         if script in row["scripts"])})
    return {"face_rows": face_rows, "table_rows": table_rows,
            "family_rows": family_rows, "script_rows": script_rows}


def _craftfonts_run(action: str = "catalog",
                    sources: list[str] | None = None,
                    output: str = "", value: str = "",
                    params: dict | None = None) -> dict[str, Any]:
    """Exact organ the brain tool runs; the query delegates here."""
    opts = dict(params or {})
    action = (action or "catalog").strip().lower()
    if action == "catalog":
        catalog = default_catalog()
        return {"ok": True,
                "default_faces": len(catalog.default_faces),
                "latin_faces": len(catalog.latin_faces),
                "chinese_faces": len(catalog.chinese_faces),
                "default_families": len(
                    {f.family for f in catalog.default_faces}),
                "families": catalog.families(),
                **_catalog_rows(catalog),
                "reply": (
                    f"craft-fonts catalog: "
                    f"{len(catalog.default_faces)} default, "
                    f"{len(catalog.latin_faces)} Latin, "
                    f"{len(catalog.chinese_faces)} Simplified "
                    f"Chinese face(s), "
                    f"{len(catalog.families())} families.")}
    if action == "for_script":
        catalog = default_catalog()
        script = _norm_script(
            value or str(opts.get("script", "")))
        faces = catalog.for_script(script)
        return {"ok": True, "script": script,
                "faces": [entry.to_dict() for entry in faces],
                "reply": (f"{len(faces)} default face(s) for "
                          f"script {script}.")}
    if action == "parity":
        result = run_parity()
        result["reply"] = (
            f"craftfonts parity: {result['passed']} passed, "
            f"{result['failed']} failed.")
        return result
    if action == "attribution":
        result = verify_attribution()
        result["reply"] = (
            f"craftfonts attribution: {result['checked']} "
            f"verified, {result['failed']} failed, "
            f"{result['skipped']} skipped, "
            f"{result['noted']} noted.")
        return result
    if action in ("check", "load", "install", "bundle"):
        # A missing checkout is an honest refusal dict, never an
        # exception escaping the tool (sibling root-fix: check /
        # load / install / bundle all resolved the checkout
        # outside their LoadError handling).
        try:
            checkout = _checkout(opts, sources)
        except ValueError as exc:
            return {"ok": False, "error": str(exc),
                    "error_kind": "NoCheckout"}
        if action == "check":
            result = check_checkout(checkout)
            result["reply"] = (
                f"checkout {checkout}: {result['verified']} of "
                f"{result['faces']} face(s) verified"
                + (f"; failures: {'; '.join(result['failures'])}"
                   if result["failures"] else "") + ".")
            return result
        if action == "load":
            try:
                loaded = load(checkout)
            except LoadError as exc:
                return {"ok": False, "error": str(exc),
                        "error_kind": type(exc).__name__,
                        "load_kind": exc.kind}
            return {"ok": True, "faces": len(loaded),
                    "families": sorted({e.family for e, _ in loaded}),
                    "reply": (f"loaded {len(loaded)} verified "
                              f"face(s) from {checkout}.")}
        if action == "install":
            try:
                installed = install_checkout(checkout, _store(opts))
            except LoadError as exc:
                return {"ok": False, "error": str(exc),
                        "error_kind": type(exc).__name__,
                        "load_kind": exc.kind}
            return {"ok": True, "installed": len(installed),
                    "store": str(_store(opts)),
                    "families": sorted({e.family for e in installed}),
                    "reply": (f"installed {len(installed)} face(s) "
                              f"into {_store(opts)}.")}
        # bundle
        allowlist = opts.get("allowlist")
        pairs: list[tuple[str, str]] | None = None
        if allowlist is not None:
            # A string allowlist used to splat into characters and
            # a non-iterable raised TypeError past the handler;
            # both are named bad input now.
            if not isinstance(allowlist, (list, tuple)) or any(
                    not isinstance(item, (list, tuple))
                    or len(item) != 2
                    or not all(isinstance(part, str) and part.strip()
                               for part in item)
                    for item in allowlist):
                return {"ok": False,
                        "error": "craftfonts bundle allowlist must "
                                 "be [[family, style], ...]",
                        "error_kind": "BadAllowlist"}
            pairs = [(str(item[0]).strip(), str(item[1]).strip())
                     for item in allowlist] or None
        try:
            loaded = load(checkout)
            payload = build_embed(loaded, root=checkout,
                                  allowlist=pairs)
        except (LoadError, ValueError) as exc:
            return {"ok": False, "error": str(exc),
                    "error_kind": type(exc).__name__,
                    "load_kind": getattr(exc, "kind", "")}
        digest = hashlib.sha256(payload).hexdigest()
        target = output or str(opts.get("output", ""))
        if target:
            _write_output(target, payload)
        return {"ok": True, "bytes": len(payload),
                "sha256": digest,
                "output": target or None,
                "reply": (f"embed bundle: {len(payload)} byte(s)"
                          + (f" written to {target}" if target
                             else "") + ".")}
    if action == "installed":
        store = _store(opts)
        rows = _installed_faces(store)
        return {"ok": True, "store": str(store),
                "installed": len(rows), "face_rows": rows,
                "reply": (f"{len(rows)} craft-font face(s) "
                          f"installed in {store}.")}
    if action == "render":
        family = str(opts.get("family", "") or "Noto Sans Hebrew")
        raw_size = opts.get("size", 32)
        if isinstance(raw_size, bool) \
                or not isinstance(raw_size, (int, float)) \
                or int(raw_size) != raw_size:
            return {"ok": False,
                    "error": f"craftfonts render: size "
                             f"{raw_size!r} is not a whole number",
                    "error_kind": "BadSize"}
        size = max(8, int(raw_size))
        store = _store(opts)
        entry = _installed_face(store, family)
        if entry is None:
            return {"ok": False,
                    "error": f"craftfonts: family {family!r} is not "
                    f"installed in {store} — install a checkout "
                    "first (action=install)",
                    "error_kind": "FontNotInstalled"}
        font_path = store / str(entry.get("file", ""))
        if not entry.get("file") or not font_path.is_file():
            return {"ok": False,
                    "error": f"craftfonts: installed face file "
                    f"{font_path} is missing",
                    "error_kind": "FontNotInstalled"}
        from PIL import Image, ImageDraw, ImageFont

        font = ImageFont.truetype(str(font_path), size)
        text = value or "Hello"
        bbox = font.getbbox(text)
        width = max(1, bbox[2] - bbox[0] + 16)
        height = max(1, bbox[3] - bbox[1] + 16)
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        draw.text((8 - bbox[0], 8 - bbox[1]), text, font=font,
                  fill="black")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        png = buffer.getvalue()
        target = output or str(opts.get("output", ""))
        if target:
            _write_output(target, png)
        return {"ok": True, "family": entry["family"],
                "style": entry["style"],
                "licence": entry["licence"],
                "png_bytes": len(png),
                "png_sha256": hashlib.sha256(png).hexdigest(),
                "output": target or None,
                "reply": (f"rendered {text!r} in "
                          f"{entry['family']} {entry['style']} "
                          f"at {size}px"
                          + (f" to {target}" if target else "")
                          + ".")}
    if action == "health":
        result = {"ok": True, **_preview_service(opts).health()}
        result["reply"] = (
            f"font preview service: "
            f"{result.get('status', 'unknown')}, "
            f"{result.get('fonts_indexed', '?')} font(s) indexed.")
        return result
    if action == "preview":
        from ..media.typography.fontlib import FontNotStocked
        from ..media.typography.preview import (
            PreviewBusy,
            PreviewError,
            PreviewRequest,
        )

        def _as_int(raw: Any, name: str) -> int | None:
            if raw is None:
                return None
            if isinstance(raw, bool):
                raise PreviewError(
                    "craftfonts preview: "
                    f"{name} {raw!r} is not a number")
            try:
                return int(raw)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise PreviewError(
                    "craftfonts preview: "
                    f"{name} {raw!r} is not a number") from None

        try:
            request = PreviewRequest(
                family=str(opts.get("family", "") or ""),
                text=value or str(opts.get("text", "")),
                size=_as_int(opts.get("size", 48), "size"),
                weight=_as_int(opts.get("weight"), "weight"),
                style=str(opts.get("style", "regular") or "regular"),
                format=str(opts.get("format", "png") or "png"),
                max_width=_as_int(opts.get("max_width"), "max_width"))
            result = _preview_service(opts).preview(request)
        except (FontNotStocked, PreviewError, PreviewBusy,
                RuntimeError, TypeError, ValueError) as exc:
            return {"ok": False, "error": str(exc),
                    "error_kind": type(exc).__name__}
        payload = result.to_dict()
        target = output or str(opts.get("output", ""))
        if target:
            _write_output(target, Path(result.path).read_bytes())
        payload["output"] = target or None
        payload["ok"] = True
        payload["reply"] = (
            f"previewed {request.text!r} in "
            f"{payload.get('family', '')} "
            f"{payload.get('subfamily', '')} at "
            f"{payload.get('size', '?')}px"
            + (f" to {target}" if target else "") + ".")
        return payload
    raise ValueError(f"unknown craftfonts action: {action}")


def register(registry: Any) -> None:
    """Attach the craftfonts family to a registry."""
    @registry.register(
        "craftfonts",
        description=(
            "Reusable OFL fonts for the Crafting Apps — the craft-fonts "
            "catalog (default 13 faces for Japanese / Chinese / Korean / "
            "Arabic / Thai / Georgian / Hebrew / symbols, opt-in Latin "
            "51 faces, opt-in Simplified Chinese 1 face), checkout "
            "loading from CRAFT_FONTS_DIR, install into the font store, "
            "and embed bundles. Craft-Fonts actions: catalog=<the three "
            "tables and their families>; for_script=<faces for an ISO "
            "15924 script, value=<script>>; check=<verify a checkout's "
            "files against its manifest, sources=[<dir>]>; load=<load a "
            "checkout, sources=[<dir>]>; install=<verify then install a "
            "checkout into the font store, sources=[<dir>], params=<"
            "{home: <dir>}>>; installed=<faces in the font store, "
            "params=<{home: <dir>}>>; bundle=<build an embed payload zip, "
            "sources=[<dir>], params=<{allowlist: [[family, style], ...], "
            "output: <path>}>>; render=<render text with an installed "
            "face, value=<text>, params=<{family, size, home, output: "
            "<path>}>>; preview=<render a text sample in a named font "
            "at a size/style into a PNG preview through the "
            "font-preview service (any catalogue family, not just "
            "installed craft-fonts faces), value=<text>, params=<"
            "{family, size, weight, style: regular|bold|italic|"
            "bold-italic, format: png, max_width, home, output: "
            "<path>}>>; health=<preview-service health: status, fonts "
            "indexed, cache stats, shaping engine>; parity=<run the "
            "machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>. action=<catalog|for_script|check|"
            "load|install|installed|bundle|render|preview|health|parity|"
            "attribution>; sources=<list of checkout paths>; output=<"
            "path to write>; value=<script code or text>; params=<dict>."
        ),
        capability=Capability.FS_WRITE,
    )
    def craftfonts_tool(action: str = "catalog",
                        sources: list[str] | None = None,
                        output: str = "", kind: str = "",
                        node: str = "", nodes: str | list[str] | None = None,
                        value: str = "", x: float = 0.0, y: float = 0.0,
                        command: str = "",
                        params: dict | None = None) -> dict[str, Any]:
        return _craftfonts_run(action=action, sources=sources,
                               output=output, value=value,
                               params=params)


# --- Wave 167: composed parity query -------------------------------------
# Same organ the brain tool runs (craft-fonts catalog tables,
# checkout loader, install store, embed builder, installed-face
# renderer, font-preview service), composed into a paged,
# validated query + plain-words format so TG/WA/endpoint share
# one surface. No second catalog, no second store.

CRAFTFONTS_QUERY_ACTIONS = (
    "status", "home", "actions", "tables", "scripts", "catalog",
    "families", "faces", "for_script", "installed", "check",
    "load", "health", "parity", "attribution", "install",
    "bundle", "render", "preview",
)
_CF_CATALOGUE = (
    ("status", "actions/tables/styles named, no file touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("tables", "paged catalog tables: default/latin/chinese"),
    ("scripts", "paged ISO 15924 scripts with face counts"),
    ("catalog", "catalog inventory: faces and families per table"),
    ("families", "paged families with styles/scripts/tables"),
    ("faces", "paged faces, optional family/table filter"),
    ("for_script", "paged default faces for an ISO 15924 script"),
    ("installed", "paged faces installed in the font store"),
    ("check", "verify a checkout against its manifest"),
    ("load", "load a checkout, every SHA-256 verified"),
    ("health", "font-preview service health"),
    ("parity", "machine-checked parity TOML"),
    ("attribution", "verify SHA-256 attribution DB"),
    ("install", "verify then install a checkout (write)"),
    ("bundle", "build an embed payload zip (write)"),
    ("render", "render text with an installed face (write)"),
    ("preview", "PNG preview in any catalogue family (write)"),
)
_CF_TABLE_ROWS = (
    ("default", "13 faces: Japanese/Chinese/Korean/Arabic/Thai/"
                "Georgian/Hebrew/Devanagari/symbols"),
    ("latin", "51 opt-in Latin presentation faces"),
    ("chinese", "1 opt-in Simplified Chinese face"),
)
_CF_PATH_ACTIONS = ("check", "load", "install", "bundle")
_CF_WRITE_ACTIONS = ("install", "bundle", "render", "preview")
_CF_ROW_ACTIONS = ("tables", "scripts", "families", "faces",
                   "for_script", "installed")
_CF_PROVENANCE = ("local craft-fonts organ: shipped OFL catalog "
                  "tables, manifest checkout loader with SHA-256 "
                  "verification, install store, embed builder, "
                  "font-preview service; counts as parsed, "
                  "never invented")


def _cf_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _CF_PROVENANCE}


def _cf_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def craftfonts_query(action="status", *, home="", path="",
                     output="", script="", family="", table="",
                     text="", style="regular", size=0, weight=0,
                     max_width=0, allowlist=None,
                     limit=20, offset=0, runner=None):
    """Composed craft-fonts surface; validation before any touch.

    ``home`` confines checkout ``path``/``output`` to
    ``<home>/workspace`` (endpoint passes NM_HOME); the install
    store and preview service root under ``home`` itself, as the
    organ owns them. ``runner(kwargs)`` injectable; default
    delegates to the exact brain-tool organ.
    """
    import os
    if not isinstance(action, str):
        return _cf_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in CRAFTFONTS_QUERY_ACTIONS:
        return _cf_err(
            f"unknown craftfonts action {action!r} — one of "
            f"{', '.join(CRAFTFONTS_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("size", size), ("weight", weight),
                    ("max_width", max_width)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _cf_err(f"{nm} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _cf_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if size < 0 or weight < 0 or max_width < 0:
        return _cf_err("size/weight/max_width must be >= 0 "
                       "(0 means the organ default)", action=action)
    texts = {}
    for nm, val in (("home", home), ("path", path),
                    ("output", output), ("script", script),
                    ("family", family), ("table", table),
                    ("text", text), ("style", style)):
        if val is not None and not isinstance(val, str):
            return _cf_err(f"{nm} must be a string", action=action)
        texts[nm] = (val or "").strip()
    table = texts["table"].lower()
    if table and table not in _TABLES:
        return _cf_err(f"table must be one of {_TABLES}",
                       action=action)
    style = texts["style"].lower() or "regular"
    if action == "preview" and style not in _PREVIEW_STYLES:
        return _cf_err(
            f"preview style must be one of {_PREVIEW_STYLES}",
            action=action)
    script = _norm_script(texts["script"])
    if action == "for_script":
        if len(script) != 4 or not script.isalpha():
            return _cf_err(
                "for_script needs a 4-letter ISO 15924 script "
                "code, e.g. Jpan", action=action)
    if action in _CF_PATH_ACTIONS and not texts["path"]:
        return _cf_err(f"{action} needs a checkout path",
                       action=action)
    if action == "bundle" and not texts["output"]:
        return _cf_err("bundle needs an output path", action=action)
    if action == "bundle" \
            and not texts["output"].lower().endswith(".zip"):
        return _cf_err("bundle output must end .zip", action=action)
    if action in ("render", "preview"):
        if not texts["output"]:
            return _cf_err(f"{action} needs an output path",
                           action=action)
        if not texts["output"].lower().endswith(".png"):
            return _cf_err(f"{action} output must end .png",
                           action=action)
    if action == "preview" and not texts["text"]:
        return _cf_err("preview needs text", action=action)
    pairs = None
    if allowlist is not None:
        if action != "bundle":
            return _cf_err("allowlist only applies to bundle",
                           action=action)
        if not isinstance(allowlist, (list, tuple)) or any(
                not isinstance(item, (list, tuple))
                or len(item) != 2
                or not all(isinstance(part, str) and part.strip()
                           for part in item)
                for item in allowlist):
            return _cf_err(
                "allowlist must be [[family, style], ...]",
                action=action)
        pairs = [[str(item[0]).strip(), str(item[1]).strip()]
                 for item in allowlist] or None
    if texts["home"]:
        base = os.path.realpath(
            os.path.join(texts["home"], "workspace"))
        for nm in ("path", "output"):
            raw = texts[nm]
            if not raw:
                continue
            cand = raw if os.path.isabs(raw) else os.path.join(
                base, raw)
            cand = os.path.realpath(cand)
            if cand != base and not cand.startswith(base + os.sep):
                return _cf_err(f"{nm} path escapes the workspace",
                               action=action)
            texts[nm] = cand
    base_out = {"ok": True, "action": action,
                "provenance": _CF_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(CRAFTFONTS_QUERY_ACTIONS),
                "tables": list(_TABLES),
                "styles": list(_PREVIEW_STYLES),
                "note": "catalog/families/faces/for_script read "
                        "the shipped tables; check/load read a "
                        "checkout; install/bundle/render/preview "
                        "write."}
    if action == "actions":
        rows = [{"name": n, "detail": dt} for n, dt in _CF_CATALOGUE]
        page, meta = _cf_page(rows, limit, offset)
        return {**base_out, "catalogue": page, **meta}
    run = runner or (lambda kw: _craftfonts_run(**kw))
    organ_action = {
        "tables": "catalog", "scripts": "catalog",
        "families": "catalog", "faces": "catalog",
    }.get(action, action)
    params: dict[str, Any] = {}
    if texts["home"]:
        params["home"] = texts["home"]
    if action == "bundle" and pairs is not None:
        params["allowlist"] = pairs
    if action == "render":
        if texts["family"]:
            params["family"] = texts["family"]
        if size:
            params["size"] = size
    if action == "preview":
        if texts["family"]:
            params["family"] = texts["family"]
        if size:
            params["size"] = size
        if weight:
            params["weight"] = weight
        if max_width:
            params["max_width"] = max_width
        params["style"] = style
        params["format"] = "png"
    value = script if action == "for_script" else texts["text"]
    kw = {"action": organ_action,
          "sources": [texts["path"]] if texts["path"] else [],
          "output": texts["output"], "value": value,
          "params": params}
    try:
        res = run(kw)
    except FileNotFoundError as exc:
        return _cf_err(f"craftfonts {action}: {exc}",
                       kind="not_found", action=action)
    except ValueError as exc:
        msg = str(exc)
        low = msg.lower()
        return _cf_err(msg,
                       kind="not_found" if "not found" in low
                       or "not installed" in low
                       or "not stocked" in low
                       else "bad_input", action=action)
    except Exception as exc:  # noqa: BLE001 - honest mapping
        msg = str(exc)
        low = msg.lower()
        kind_err = getattr(exc, "kind", "")
        mapped = "not_found" if kind_err in ("io", "not_found") \
            or "not found" in low or "not installed" in low \
            else "bad_input" if kind_err in ("manifest",
                                             "checksum",
                                             "parse",
                                             "invalid_argument",
                                             "unsupported") \
            or "unknown" in low else "upstream"
        return _cf_err(f"craftfonts {action} failed: {exc}",
                       kind=mapped, action=action)
    if not isinstance(res, dict):
        return _cf_err(f"craftfonts {action} returned no result",
                       kind="upstream", action=action)
    if not res.get("ok", True):
        organ_kind = str(res.get("error_kind") or "")
        load_kind = str(res.get("load_kind") or "")
        failures = res.get("failures") or []
        detail = str(res.get("error") or res.get("reply")
                     or f"craftfonts {action} failed")
        if action == "attribution" and res.get("skipped") \
                and not res.get("failed"):
            return _cf_err(
                f"{detail} — upstream clone not present, "
                "hashes not verified", kind="unavailable",
                action=action)
        if action == "check" and failures:
            joined = " ".join(str(f) for f in failures).lower()
            kind = "not_found" if joined.startswith("io:") \
                or ": io:" in joined else "bad_input"
            return _cf_err(detail, kind=kind, action=action)
        mapped = {
            "FontNotInstalled": "not_found",
            "FontNotStocked": "not_found",
            "NoCheckout": "bad_input",
            "BadAllowlist": "bad_input",
            "BadSize": "bad_input",
            "PreviewError": "bad_input",
            "PreviewBusy": "unavailable",
        }.get(organ_kind)
        if mapped is None and load_kind:
            mapped = "not_found" if load_kind == "io" \
                else "bad_input"
        return _cf_err(detail, kind=mapped or "upstream",
                       action=action)
    if action in _CF_ROW_ACTIONS:
        if action == "tables":
            rows = [dict(r) for r in res.get("table_rows") or []]
        elif action == "scripts":
            rows = [dict(r) for r in res.get("script_rows") or []]
        elif action == "families":
            rows = [dict(r) for r in res.get("family_rows") or []]
        elif action == "faces":
            rows = [dict(r) for r in res.get("face_rows") or []]
            if table:
                rows = [r for r in rows if r.get("table") == table]
            if texts["family"]:
                want = " ".join(texts["family"].split()).casefold()
                rows = [r for r in rows
                        if " ".join(str(r.get("family", ""))
                                    .split()).casefold() == want]
                if not rows:
                    return _cf_err(
                        f"no craft-font face for family "
                        f"{texts['family']!r}", kind="not_found",
                        action=action)
        elif action == "for_script":
            rows = [dict(r) for r in res.get("faces") or []]
            if not rows:
                return _cf_err(
                    f"no default craft-font face for script "
                    f"{script}", kind="not_found", action=action)
        else:  # installed
            rows = [dict(r) for r in res.get("face_rows") or []]
        page, meta = _cf_page(rows, limit, offset)
        out = {**base_out, "items": page, **meta,
               "text": str(res.get("reply") or "")}
        if action == "for_script":
            out["script"] = script
        if action == "installed":
            out["store"] = res.get("store", "")
        return out
    return {**base_out,
            **{k: v for k, v in res.items()
               if k not in ("reply", "face_rows", "table_rows",
                            "family_rows", "script_rows")},
            "text": str(res.get("reply") or "")}


def format_craftfonts_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"CraftFonts: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("CraftFonts: " + ", ".join(out["actions"])
                + ". Tables: " + ", ".join(out["tables"])
                + ". Preview styles: " + ", ".join(out["styles"])
                + ". " + out["note"])
    if action == "actions":
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action in _CF_ROW_ACTIONS:
        lines = []
        for r in out["items"]:
            if action == "tables":
                lines.append(
                    f"{r.get('name', '')}: {r.get('faces', 0)} "
                    f"face(s), {r.get('families', 0)} famil(ies)")
            elif action == "scripts":
                lines.append(
                    f"{r.get('name', '')}: "
                    f"{r.get('default_faces', 0)} default, "
                    f"{r.get('faces', 0)} total face(s)")
            elif action == "families":
                lines.append(
                    f"{r.get('name', '')}: {r.get('faces', 0)} "
                    f"face(s), styles "
                    f"{', '.join(r.get('styles') or [])}, scripts "
                    f"{', '.join(r.get('scripts') or [])}")
            else:
                lines.append(
                    f"{r.get('family', '')} {r.get('style', '')}: "
                    f"{', '.join(r.get('scripts') or [])}, "
                    f"{r.get('licence', '')}"
                    + (f", {r['table']} table"
                       if r.get("table") else ""))
        return "\n".join(lines) or f"No {action} on this page."
    return out.get("text") or f"CraftFonts {action}: ok"
