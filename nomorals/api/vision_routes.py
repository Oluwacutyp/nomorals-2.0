"""Vision department REST surface (wave 5).

The vision department was reachable from chat, CLI and brain tools
but had no API routes — the one surface gap in an otherwise complete
corporation.  This module registers the full department surface on
the API server, following the control-routes pattern exactly:
guarded registration (a vision problem never breaks the API server),
every route honors the resolved principal's capability grant, and
handlers delegate to the same public functions the tools ride
(``nomorals.tools.vision`` / ``nomorals.vision.department``) — no
parallel implementation, one system.

Image intake per request — exactly one source:
``image_base64`` (raw or ``data:`` URL), ``path`` (workspace-safe,
needs ``fs.read``), ``url`` (needs ``net.out``), or ``reference``
(``inbox:<id>`` / ``room:<slug>:<path>`` / ``attachment:<n>``, needs
``fs.read``).  Model actions need ``model.call``; native actions
(analyze/metadata/layout/template-locate/native compare) need only
``fs.read``; department reads need ``db.read``.  The owner principal
holds every capability, as everywhere in this API.

Batch analysis rides the department's parallel pipeline lanes
(per-key FIFO, reserved owner lane) — independent images never queue
behind each other, and one bad image never sinks the batch.
"""

from __future__ import annotations

import base64
import binascii
import time
from typing import Any

from ..core.errors import CapabilityDenied
from ..core.policy import Capability

_VISION_ROUTES = [
    ("GET", "/vision", "Vision surface index"),
    ("GET", "/vision/status",
     "Department status: registry, sizing, store, learning"),
    ("GET", "/vision/capabilities",
     "Honest capability report for this machine"),
    ("GET", "/vision/doctor", "Department doctor checks"),
    ("GET", "/vision/metrics", "Store metrics + learning stats"),
    ("POST", "/vision/analyze",
     "Native deep analysis (no model): EXIF, colors, hashes, faces, QR"),
    ("POST", "/vision/analyze/batch",
     "Parallel batch native analysis on department lanes"),
    ("POST", "/vision/metadata",
     "Format/dimensions/size from headers (no model)"),
    ("POST", "/vision/describe", "Describe an image (vision model)"),
    ("POST", "/vision/read-text",
     "Transcribe text: native OCR first, model fallback"),
    ("POST", "/vision/locate",
     "Locate a target: template match (native) or model region"),
    ("POST", "/vision/compare",
     "Compare two images: native pixel diff + semantic reading"),
    ("POST", "/vision/extract",
     "Structured extraction: summary, key text, elements, scene"),
    ("POST", "/vision/layout",
     "Document layout blocks/lines/words (tesseract TSV, no model)"),
    ("POST", "/vision/screen",
     "Screen-reader narration + verbatim OCR leg"),
    ("POST", "/vision/screenshot",
     "PRIVILEGED display capture + describe (settings gate + confirm)"),
]


def _decode_base64(value: Any, field: str) -> bytes:
    text = str(value or "").strip()
    if text.startswith("data:"):
        _head, _sep, text = text.partition(",")
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{field} is not valid base64: {exc}") from exc


def register_vision_routes(server: Any, context: Any) -> Any:
    """Register the /vision/* routes on an API server instance."""

    from .server import _require_capability

    # Content-hash result cache shared across requests, same shape
    # the tool registry uses: describing the same screenshot twice
    # must not cost two model calls.
    cache: dict[str, dict[str, Any]] = {}

    def _principal() -> Any:
        return server._current_principal()  # noqa: SLF001

    def _require(capability: str) -> None:
        _require_capability(_principal(), capability)

    def _image(body: dict[str, Any], prefix: str = "") -> tuple[bytes, str]:
        """Resolve one image source from the request body.

        ``prefix`` selects the field family (``""`` → image_base64/
        path/url/reference; ``"a_"``/``"b_"`` for compare;
        ``"template_"`` for locate).  Source capabilities are checked
        here so every action inherits them.
        """
        from ..tools.vision import resolve_image

        data = body.get(f"{prefix}image_base64")
        if data is None and not prefix:
            data = body.get("image")  # friendly alias
        path = str(body.get(f"{prefix}path") or "")
        url = str(body.get(f"{prefix}url") or "")
        reference = str(body.get(f"{prefix}reference") or "")
        if path or reference:
            _require(Capability.FS_READ)
        if url:
            _require(Capability.NET_OUT)
        raw = (_decode_base64(data, f"{prefix}image_base64")
               if data is not None else None)
        return resolve_image(context, path=path, url=url, data=raw,
                             reference=reference)

    def _run(action: str, fn: Any) -> dict[str, Any]:
        """Execute one vision action: timing, ok envelope, honest
        error shape (never a traceback, never a fake success)."""
        started = time.perf_counter()
        try:
            result = fn()
        except CapabilityDenied:
            raise  # dispatch maps this to 403 — never mask as 200
        except ValueError as exc:
            return {"ok": False, "action": action, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - API error envelope
            return {"ok": False, "action": action,
                    "error": f"{type(exc).__name__}: {exc}",
                    "kind": type(exc).__name__}
        if isinstance(result, dict):
            result = dict(result)
            result.setdefault("ok", True)
            result.setdefault("action", action)
            result.setdefault(
                "api_seconds",
                round(time.perf_counter() - started, 4))
            return result
        return {"ok": True, "action": action, "result": result}

    # ── department reads ─────────────────────────────────────────────

    @server.route("GET", "/vision", description=_VISION_ROUTES[0][2])
    def vision_index(body: dict[str, Any],
                     query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.DB_READ)
        return {"ok": True, "department": "vision",
                "routes": [{"method": m, "path": p, "description": d}
                           for m, p, d in _VISION_ROUTES]}

    @server.route("GET", "/vision/status",
                  description=_VISION_ROUTES[1][2])
    def vision_status(body: dict[str, Any],
                      query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.DB_READ)
        from ..vision.department import department_status

        return {"ok": True, **department_status()}

    @server.route("GET", "/vision/capabilities",
                  description=_VISION_ROUTES[2][2])
    def vision_capabilities_route(body: dict[str, Any],
                                  query: dict[str, str]
                                  ) -> dict[str, Any]:
        _require(Capability.DB_READ)
        from ..tools.vision import vision_capabilities

        return {"ok": True, **vision_capabilities(context)}

    @server.route("GET", "/vision/doctor",
                  description=_VISION_ROUTES[3][2])
    def vision_doctor(body: dict[str, Any],
                      query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.DB_READ)
        from ..vision.department import doctor

        return doctor()

    @server.route("GET", "/vision/metrics",
                  description=_VISION_ROUTES[4][2])
    def vision_metrics(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.DB_READ)
        from ..vision.learning import vision_learning_stats
        from ..vision.store import get_store

        return {"ok": True, "department": "vision",
                "store": get_store().health(),
                "metrics": get_store().metrics(),
                "learning": vision_learning_stats()}

    # ── native actions (no model, no network) ────────────────────────

    @server.route("POST", "/vision/analyze",
                  description=_VISION_ROUTES[5][2])
    def vision_analyze(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.FS_READ)
        from ..tools.vision import analyze

        def work() -> dict[str, Any]:
            data, source = _image(body or {})
            return analyze(context, data, source=source)

        return _run("analyze", work)

    @server.route("POST", "/vision/analyze/batch",
                  description=_VISION_ROUTES[6][2])
    def vision_analyze_batch(body: dict[str, Any],
                             query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.FS_READ)
        data = body or {}
        items = data.get("images")
        if not isinstance(items, list) or not items:
            return {"ok": False, "action": "analyze/batch",
                    "error": "analyze/batch needs images: "
                             "[{image_base64|path|url|reference}, ...]"}
        owner = bool(data.get("owner", True))

        def work() -> dict[str, Any]:
            from ..vision.department import analyze_many

            images: list[bytes] = []
            keys: list[str] = []
            for i, item in enumerate(items):
                if isinstance(item, str):
                    item = {"image_base64": item}
                if not isinstance(item, dict):
                    raise ValueError(
                        f"images[{i}] must be an object or base64 "
                        "string")
                raw, _source = _image(item)
                images.append(raw)
                keys.append(str(item.get("key") or f"api-{i}"))
            results = analyze_many(images, keys=keys, owner=owner)
            return {"count": len(results),
                    "ok_count": sum(1 for r in results
                                    if r.get("ok")),
                    "results": results}

        return _run("analyze/batch", work)

    @server.route("POST", "/vision/metadata",
                  description=_VISION_ROUTES[7][2])
    def vision_metadata(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.FS_READ)
        from ..tools.vision import image_metadata

        def work() -> dict[str, Any]:
            data, source = _image(body or {})
            return {**image_metadata(data), "source": source}

        return _run("metadata", work)

    @server.route("POST", "/vision/layout",
                  description=_VISION_ROUTES[13][2])
    def vision_layout(body: dict[str, Any],
                      query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.FS_READ)
        from ..tools.vision import layout

        def work() -> dict[str, Any]:
            data, source = _image(body or {})
            return layout(context, data, source=source)

        return _run("layout", work)

    # ── model actions ────────────────────────────────────────────────

    @server.route("POST", "/vision/describe",
                  description=_VISION_ROUTES[8][2])
    def vision_describe(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.MODEL_CALL)
        from ..tools.vision import describe

        data = body or {}

        def work() -> dict[str, Any]:
            raw, source = _image(data)
            return describe(context, raw,
                            str(data.get("prompt") or ""),
                            cache=cache,
                            strict=bool(data.get("strict", False)),
                            source=source)

        return _run("describe", work)

    @server.route("POST", "/vision/read-text",
                  description=_VISION_ROUTES[9][2])
    def vision_read_text(body: dict[str, Any],
                         query: dict[str, str]) -> dict[str, Any]:
        data = body or {}
        strategy = str(data.get("strategy") or "auto").lower()
        # Native OCR never leaves the machine; auto/model may call
        # the vision model, so they carry the model capability.
        _require(Capability.FS_READ if strategy == "native"
                 else Capability.MODEL_CALL)
        from ..tools.vision import read_text

        def work() -> dict[str, Any]:
            raw, source = _image(data)
            return read_text(context, raw, cache=cache,
                             strict=bool(data.get("strict", False)),
                             source=source, strategy=strategy)

        return _run("read_text", work)

    @server.route("POST", "/vision/locate",
                  description=_VISION_ROUTES[10][2])
    def vision_locate(body: dict[str, Any],
                      query: dict[str, str]) -> dict[str, Any]:
        data = body or {}
        has_template = data.get("template_image_base64") is not None
        _require(Capability.FS_READ if has_template
                 else Capability.MODEL_CALL)
        from ..tools.vision import locate

        def work() -> dict[str, Any]:
            target = str(data.get("target") or "")
            if not target.strip():
                raise ValueError("locate needs a target")
            raw, source = _image(data)
            template = None
            if has_template:
                template, _tsource = _image(data, prefix="template_")
            return locate(context, raw, target,
                          strict=bool(data.get("strict", False)),
                          source=source, template=template)

        return _run("locate", work)

    @server.route("POST", "/vision/compare",
                  description=_VISION_ROUTES[11][2])
    def vision_compare(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
        data = body or {}
        semantic = bool(data.get("semantic", True))
        _require(Capability.MODEL_CALL if semantic
                 else Capability.FS_READ)
        from ..tools.vision import compare

        def work() -> dict[str, Any]:
            raw_a, _sa = _image(data, prefix="a_")
            raw_b, _sb = _image(data, prefix="b_")
            return compare(context, raw_a, raw_b,
                           str(data.get("prompt") or ""),
                           strict=bool(data.get("strict", False)),
                           semantic=semantic)

        return _run("compare", work)

    @server.route("POST", "/vision/extract",
                  description=_VISION_ROUTES[12][2])
    def vision_extract(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.MODEL_CALL)
        from ..tools.vision import extract

        data = body or {}

        def work() -> dict[str, Any]:
            raw, source = _image(data)
            return extract(context, raw,
                           str(data.get("prompt") or ""),
                           cache=cache, source=source)

        return _run("extract", work)

    @server.route("POST", "/vision/screen",
                  description=_VISION_ROUTES[14][2])
    def vision_screen(body: dict[str, Any],
                      query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.MODEL_CALL)
        from ..tools.vision import screen

        data = body or {}

        def work() -> dict[str, Any]:
            raw, source = _image(data)
            return screen(context, raw,
                          str(data.get("focus") or ""),
                          cache=cache, source=source)

        return _run("screen", work)

    @server.route("POST", "/vision/screenshot",
                  description=_VISION_ROUTES[15][2])
    def vision_screenshot(body: dict[str, Any],
                          query: dict[str, str]) -> dict[str, Any]:
        _require(Capability.MODEL_CALL)
        from ..tools.vision import screenshot

        data = body or {}

        def work() -> dict[str, Any]:
            return screenshot(
                context,
                confirm=bool(data.get("confirm", False)),
                prompt=str(data.get("prompt") or ""),
                display=int(data.get("display", 0) or 0),
                cache=cache)

        return _run("screenshot", work)

    return server
