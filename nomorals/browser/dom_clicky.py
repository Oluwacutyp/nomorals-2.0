"""DOM Clicky join: point at a ref, then gated pixel-click it.

The desktop join (``computer/screen_join.py``) already separates
pointing from clicking. This is the browser twin over the DomDriver
bridge (``box_for_ref`` / ``click_at``): ``point_at_ref`` turns a
snapshot ref into a [POINT]/[RECT] overlay spec and actuates
nothing; ``click_ref_gated`` is the explicit second verb — it
re-reads the box fresh (a target that moved since pointing is
refused, never chased), refuses out-of-viewport centres instead of
clamping, honours degraded / owner-stop / wall gates, clicks at
pixels (the canvas-control path the AX tree cannot reach), then
verifies by re-observing and naming what changed. Every outcome
carries an audit record; an optional journal callable receives it.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Callable

__all__ = ["point_at_ref", "click_ref_gated", "DomClickyError"]


class DomClickyError(ValueError):
    """Garbage input, named by field; the value is never echoed."""

    def __init__(self, field: str) -> None:
        super().__init__(f"bad_input: {field}")
        self.code = "bad_input"
        self.field = field


def _label(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise DomClickyError("label")
    return re.sub(r"[\[\]:\r\n]+", " ", raw).strip()[:80]


def _ref(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DomClickyError("ref")
    return raw.strip()


def _viewport(driver: Any, given: Any) -> tuple[float, float] | None:
    vp = given
    if vp is None:
        vp = getattr(driver, "viewport_size", None)
        if callable(vp):
            vp = vp()
    if vp is None:
        return None
    if isinstance(vp, dict):
        w, h = vp.get("width"), vp.get("height")
    elif isinstance(vp, (tuple, list)) and len(vp) == 2:
        w, h = vp
    else:
        raise DomClickyError("viewport")
    if (isinstance(w, bool) or isinstance(h, bool)
            or not isinstance(w, (int, float))
            or not isinstance(h, (int, float))
            or not math.isfinite(w) or not math.isfinite(h)
            or w <= 0 or h <= 0):
        raise DomClickyError("viewport")
    return float(w), float(h)


def _box(driver: Any, ref: str) -> dict[str, float]:
    box = driver.box_for_ref(ref)
    if not isinstance(box, dict):
        raise DomClickyError("box")
    out: dict[str, float] = {}
    for key in ("x", "y", "width", "height", "center_x", "center_y"):
        val = box.get(key)
        if (isinstance(val, bool) or not isinstance(val, (int, float))
                or not math.isfinite(val)):
            raise DomClickyError("box")
        out[key] = float(val)
    if out["width"] <= 0 or out["height"] <= 0:
        raise DomClickyError("box")
    return out


def _overlay(ref: str, box: dict[str, float], label: str,
             vp: tuple[float, float] | None) -> dict[str, Any]:
    if vp is not None:
        w, h = vp
        px, py = box["center_x"] / w, box["center_y"] / h
        rx, ry = box["x"] / w, box["y"] / h
        rw, rh = box["width"] / w, box["height"] / h
        frame: dict[str, Any] = {"width": w, "height": h, "normalized": True}
    else:
        px, py = box["center_x"], box["center_y"]
        rx, ry, rw, rh = box["x"], box["y"], box["width"], box["height"]
        frame = {"width": None, "height": None, "normalized": False}
    suffix = f":{label}" if label else ""
    return {
        "ref": ref, "label": label, "box": box, "frame": frame,
        "point_tag": f"[POINT:{px:.4f},{py:.4f}{suffix}]",
        "rect_tag": f"[RECT:{rx:.4f},{ry:.4f},{rw:.4f},{rh:.4f}{suffix}]",
        "actuated": False,
    }


def point_at_ref(driver: Any, ref: str, *, label: str = "",
                 viewport: Any = None) -> dict[str, Any]:
    """Overlay spec for a ref. Points only; nothing is clicked."""
    ref = _ref(ref)
    return {"ok": True, **_overlay(ref, _box(driver, ref),
                                   _label(label),
                                   _viewport(driver, viewport))}


def _fingerprint(driver: Any) -> dict[str, str]:
    observed = driver.observe()
    text = str(observed.get("text") or "") if isinstance(observed, dict) else ""
    url = str(getattr(driver, "url", "") or "")
    title = str(getattr(driver, "title", "") or "")
    wall = str(observed.get("wall") or "") if isinstance(observed, dict) else ""
    digest = hashlib.sha256(
        f"{url}\n{title}\n{text}".encode("utf-8", "replace")).hexdigest()
    return {"url": url, "title": title, "wall": wall, "sha256": digest}


def click_ref_gated(driver: Any, ref: str, *, label: str = "",
                    viewport: Any = None,
                    pointed_box: dict[str, Any] | None = None,
                    degraded: bool = False, owner_stop: bool = False,
                    journal: Callable[[dict[str, Any]], Any] | None = None,
                    ) -> dict[str, Any]:
    """Explicit gated pixel click at a ref's fresh centre + verify."""
    ref = _ref(ref)
    label = _label(label)
    vp = _viewport(driver, viewport)
    audit: dict[str, Any] = {"verb": "dom_clicky_click", "ref": ref,
                             "label": label}

    def refuse(code: str, error: str) -> dict[str, Any]:
        audit.update({"ok": False, "refused": True, "code": code})
        if journal is not None:
            journal(dict(audit))
        return {"ok": False, "refused": True, "code": code,
                "error": error, "actuated": False, "audit": audit}

    if degraded:
        return refuse("degraded", "degraded brain is observe-only; "
                                  "pointing stands, clicking refused")
    if owner_stop:
        return refuse("owner_stop", "owner takeover/stop is active; "
                                    "click refused")
    before = _fingerprint(driver)
    audit["before"] = before
    if before["wall"]:
        return refuse(before["wall"],
                      f"page is a {before['wall']}; named, never crossed")
    box = _box(driver, ref)
    audit["box"] = box
    if pointed_box is not None:
        old = _box_values(pointed_box)
        tol = max(4.0, 0.1 * max(box["width"], box["height"]))
        if (abs(box["center_x"] - old["center_x"]) > tol
                or abs(box["center_y"] - old["center_y"]) > tol):
            return refuse("stale_target",
                          "target moved since pointing; re-point, "
                          "refusing to chase it")
    if vp is not None:
        w, h = vp
        if not (0 <= box["center_x"] < w and 0 <= box["center_y"] < h):
            return refuse("out_of_bounds",
                          "centre is outside the viewport; refusing "
                          "rather than clamping to an edge")
    overlay = _overlay(ref, box, label, vp)
    clicked = driver.click_at(box["center_x"], box["center_y"])
    if isinstance(clicked, dict) and clicked.get("ok") is False:
        return refuse(str(clicked.get("code") or "action_failed"),
                      str(clicked.get("error") or "pixel click failed"))
    try:
        after = _fingerprint(driver)
        changed = [k for k in ("url", "title", "sha256")
                   if after[k] != before[k]]
        verified = bool(changed)
        verification = ("changed: " + ",".join(changed)) if changed \
            else "no observable change after click"
    except Exception as exc:  # noqa: BLE001 - named, never silent
        after, verified = {}, False
        verification = f"unverified: re-observe failed ({type(exc).__name__})"
    audit.update({"ok": True, "refused": False, "after": after,
                  "verified": verified, "verification": verification})
    if journal is not None:
        journal(dict(audit))
    return {"ok": True, "refused": False, "actuated": True,
            "x": box["center_x"], "y": box["center_y"],
            "overlay": overlay, "verified": verified,
            "verification": verification, "audit": audit}


def _box_values(box: dict[str, Any]) -> dict[str, float]:
    if not isinstance(box, dict):
        raise DomClickyError("pointed_box")
    out: dict[str, float] = {}
    for key in ("center_x", "center_y"):
        val = box.get(key)
        if (isinstance(val, bool) or not isinstance(val, (int, float))
                or not math.isfinite(val)):
            raise DomClickyError("pointed_box")
        out[key] = float(val)
    return out
