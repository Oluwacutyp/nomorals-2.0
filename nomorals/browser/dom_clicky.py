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
import inspect
import math
import time
import re
from typing import Any, Callable

__all__ = ["point_at_ref", "click_ref_gated", "DomClickyError",
           "ground_a11y", "point_at_a11y", "click_a11y_gated",
           "snap_point_to_a11y", "PointClaims", "point_at_ref_as",
           "parse_voice_command", "execute_voice_command"]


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
    return _box_dict(driver.box_for_ref(ref))


def _box_dict(box: Any) -> dict[str, float]:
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


def _identity_norm(raw: Any, field: str = "identity") -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise DomClickyError(field)
    role, name = raw.get("role"), raw.get("name")
    if not isinstance(role, str) or not isinstance(name, str) \
            or not name.strip():
        raise DomClickyError(field)
    frame = raw.get("frame") or []
    if not isinstance(frame, (list, tuple)) or not all(
            isinstance(f, str) for f in frame):
        raise DomClickyError(field)
    return {"role": role.strip().lower(),
            "name": " ".join(name.split()).casefold(),
            "frame": [str(f) for f in frame]}


def _driver_identity(driver: Any, ref: str) -> dict[str, Any] | None:
    """Identity at action time via driver hook, else None.

    A ref is a snapshot slot, not an identity: the same ref/box can
    be reused by a different element after a re-render. Drivers that
    can re-resolve expose ``identity_for_ref(ref) -> {role, name,
    frame?}``; without the hook identity is unverifiable (named,
    never assumed) when a pointed identity was supplied.
    """
    hook = getattr(driver, "identity_for_ref", None)
    if not callable(hook):
        return None
    raw = hook(ref)
    if raw is None:
        return None
    return _identity_norm(raw)


def _layout_norm(raw: Any, field: str = "layout") -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise DomClickyError(field)
    out: dict[str, Any] = {}
    epoch = raw.get("epoch")
    if epoch is not None:
        if isinstance(epoch, bool) or not isinstance(epoch, (int, str)) \
                or (isinstance(epoch, str) and not epoch.strip()):
            raise DomClickyError(field)
        out["epoch"] = epoch
    dpr = raw.get("dpr")
    if dpr is not None:
        if isinstance(dpr, bool) or not isinstance(dpr, (int, float)) \
                or not math.isfinite(dpr) or dpr <= 0:
            raise DomClickyError(field)
        out["dpr"] = float(dpr)
    return out


def _driver_layout(driver: Any) -> dict[str, Any]:
    """Layout epoch + DPR via driver hooks/attrs (either may absent).

    Frame/DPR changes between pointing and clicking silently move
    what a CSS-pixel centre means; capturing both lets the click
    verb refuse ``stale_layout`` instead of clicking the new layout.
    """
    raw: dict[str, Any] = {}
    for key, attr in (("epoch", "layout_epoch"),
                      ("dpr", "device_pixel_ratio")):
        val = getattr(driver, attr, None)
        if callable(val):
            val = val()
        if val is not None:
            raw[key] = val
    return _layout_norm(raw)


def _occlusion(driver: Any, ref: str, box: dict[str, float]) -> str | None:
    """Hit-test the centre; refusal code or None when clear/no hook.

    ``hit_test(x, y, ref)`` / ``element_at_point(x, y)`` may return
    ``{ref|hit_ref, occluded}``, a hit ref string, True (target hit),
    False/None (nothing/target not hit). The ref is passed when the
    hook accepts it (elementFromPoint alone cannot name the target
    it should clear); two-arg hooks keep working. An overlay
    covering the centre is ``occluded`` — the pixel click would
    land on it, so it is refused, never clicked through or chased
    to an edge.
    """
    hook = getattr(driver, "hit_test", None) or getattr(
        driver, "element_at_point", None)
    if not callable(hook):
        return None
    try:
        try:
            params = inspect.signature(hook).parameters.values()
            takes_ref = any(
                q.kind is inspect.Parameter.VAR_POSITIONAL
                or q.kind in (inspect.Parameter.POSITIONAL_ONLY,
                              inspect.Parameter.POSITIONAL_OR_KEYWORD)
                for q in list(params)[2:])
        except (TypeError, ValueError):
            takes_ref = False
        hit = (hook(box["center_x"], box["center_y"], ref) if takes_ref
               else hook(box["center_x"], box["center_y"]))
    except Exception:  # noqa: BLE001 - named refusal, no echo
        return "occlusion_unverifiable"
    if hit is True:
        return None
    if hit is False or hit is None:
        return "occluded"
    if isinstance(hit, str):
        hit_ref = hit.strip()
    elif isinstance(hit, dict):
        if hit.get("occluded") is True:
            return "occluded"
        hit_ref = str(hit.get("hit_ref") or hit.get("ref") or "").strip()
        if not hit_ref:
            return "occlusion_unverifiable"
    else:
        return "occlusion_unverifiable"
    norm = lambda r: r[4:] if r.startswith("ref:") else r  # noqa: E731
    return None if norm(hit_ref) == norm(ref) else "occluded"


def _capture_identity_layout(driver: Any, ref: str,
                             out: dict[str, Any]) -> dict[str, Any]:
    """Attach pointed identity/layout when the driver can prove them.

    A hook that fails or returns garbage leaves the field absent —
    pointing still stands, and a later click that was handed a
    pointed identity/layout refuses unverifiable by name instead
    of assuming. Nothing is invented here.
    """
    try:
        identity = _driver_identity(driver, ref)
    except Exception:  # noqa: BLE001 - absent, never assumed
        identity = None
    if identity is not None:
        out["identity"] = identity
    try:
        layout = _driver_layout(driver)
    except Exception:  # noqa: BLE001 - absent, never assumed
        layout = {}
    if layout:
        out["layout"] = layout
    return out


def point_at_ref(driver: Any, ref: str, *, label: str = "",
                 viewport: Any = None) -> dict[str, Any]:
    """Overlay spec for a ref. Points only; nothing is clicked."""
    ref = _ref(ref)
    out = {"ok": True, **_overlay(ref, _box(driver, ref),
                                  _label(label),
                                  _viewport(driver, viewport))}
    return _capture_identity_layout(driver, ref, out)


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
                    pointed_identity: dict[str, Any] | None = None,
                    pointed_layout: dict[str, Any] | None = None,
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
    if pointed_identity is not None:
        want = _identity_norm(pointed_identity, "pointed_identity")
        try:
            current = _driver_identity(driver, ref)
        except Exception:  # noqa: BLE001 - named, never assumed
            current = None
        if current is None:
            return refuse("identity_unverifiable",
                          "pointed identity cannot be re-resolved "
                          "at click time; re-point first")
        if (current["role"] != want["role"]
                or current["name"] != want["name"]
                or (want["frame"] and current["frame"] != want["frame"])):
            return refuse("identity_changed",
                          "ref now resolves to a different element "
                          "than pointed at; refusing, never clicking "
                          "the replacement")
        audit["identity"] = current
    if pointed_layout is not None:
        want_layout = _layout_norm(pointed_layout, "pointed_layout")
        try:
            current_layout = _driver_layout(driver)
        except Exception:  # noqa: BLE001 - named, never assumed
            current_layout = {}
        for key in ("epoch", "dpr"):
            if key in want_layout and current_layout.get(key) != want_layout[key]:
                return refuse("stale_layout",
                              "layout epoch/DPR changed since "
                              "pointing; re-point in the new layout")
        audit["layout"] = current_layout
    occluded = _occlusion(driver, ref, box)
    if occluded is not None:
        return refuse(occluded,
                      "centre is covered by another element; "
                      "refusing to click through the overlay"
                      if occluded == "occluded" else
                      "occlusion cannot be verified at click time; "
                      "refusing rather than guessing")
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

# -- a11y grounding -------------------------------------------------------
# DomDriver.find() is substring first-match: "Save" also matches
# "Save draft" / "Unsaved", and duplicates silently pick the first.
# Grounding is the strict twin for pointing/clicking: exact
# accessible name (whitespace/case normalised), exact role when
# given, and ambiguous / missing / disabled / ref-less targets are
# refused by name — coordinates are never guessed.

def _norm_name(raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DomClickyError(field)
    return " ".join(raw.split()).casefold()


def _node_field(node: Any, key: str) -> Any:
    if isinstance(node, dict):
        return node.get(key)
    return getattr(node, key, None)


def _flatten_nodes(nodes: Any) -> list[Any]:
    if not isinstance(nodes, (list, tuple)):
        raise DomClickyError("nodes")
    out: list[Any] = []
    stack = list(nodes)
    while stack:
        node = stack.pop(0)
        out.append(node)
        children = _node_field(node, "children") or []
        if isinstance(children, (list, tuple)):
            stack[0:0] = list(children)
    return out


def _node_summary(node: Any) -> dict[str, Any]:
    ref = _node_field(node, "ref") or ""
    return {"role": str(_node_field(node, "role") or ""),
            "name": str(_node_field(node, "name") or "")[:80],
            "ref": f"ref:{ref}" if ref and not str(ref).startswith("ref:") else str(ref),
            "disabled": bool(_node_field(node, "disabled"))}


def ground_a11y(nodes: Any, name: str, *, role: str = "") -> dict[str, Any]:
    """Exact role+accessible-name grounding over an a11y node list.

    Returns ``{ok: True, node, match: "exact", candidates: 1}`` or a
    named refusal: ``not_found`` (substring near-misses counted,
    never promoted), ``ambiguous`` (every exact candidate listed,
    capped), ``disabled``, or ``no_ref`` (grounded in the tree but
    no snapshot ref to snap a box to). Garbage is ``bad_input``.
    """
    want_name = _norm_name(name, "name")
    want_role = ""
    if role:
        if not isinstance(role, str) or not role.strip():
            raise DomClickyError("role")
        want_role = role.strip().lower()
    flat = _flatten_nodes(nodes)
    exact, near = [], 0
    for node in flat:
        node_role = str(_node_field(node, "role") or "").lower()
        if want_role and node_role != want_role:
            continue
        node_name = " ".join(str(_node_field(node, "name") or "").split()).casefold()
        if node_name == want_name:
            exact.append(node)
        elif want_name in node_name:
            near += 1
    if not exact:
        return {"ok": False, "refused": True, "code": "not_found",
                "error": "no exact accessible-name match; substring "
                         "near-misses are never promoted",
                "near_misses": near, "actuated": False}
    if len(exact) > 1:
        return {"ok": False, "refused": True, "code": "ambiguous",
                "error": f"{len(exact)} exact matches; refusing to "
                         "pick the first — narrow by role or ref",
                "candidates": [_node_summary(n) for n in exact[:10]],
                "candidate_count": len(exact), "actuated": False}
    node = exact[0]
    summary = _node_summary(node)
    if summary["disabled"]:
        return {"ok": False, "refused": True, "code": "disabled",
                "error": "grounded element is disabled; not pointed "
                         "at as clickable, never clicked",
                "node": summary, "actuated": False}
    if not summary["ref"]:
        return {"ok": False, "refused": True, "code": "no_ref",
                "error": "grounded element has no snapshot ref to "
                         "snap a box to; re-observe first",
                "node": summary, "actuated": False}
    return {"ok": True, "refused": False, "match": "exact",
            "candidates": 1, "node": summary, "actuated": False}


def _observed_nodes(driver: Any) -> list[Any]:
    observed = driver.observe()
    if not isinstance(observed, dict):
        raise DomClickyError("nodes")
    return observed.get("nodes") or []


def _visible_box(driver: Any, ref: str) -> dict[str, float] | dict[str, Any]:
    raw = driver.box_for_ref(ref)
    if isinstance(raw, dict) and raw.get("visible") is False:
        return {"ok": False, "refused": True, "code": "hidden",
                "error": "grounded element has no visible box; "
                         "refusing hidden target", "actuated": False}
    return _box_dict(raw)


def point_at_a11y(driver: Any, name: str, *, role: str = "",
                  viewport: Any = None) -> dict[str, Any]:
    """Ground by exact role/name, then point. Actuates nothing."""
    grounded = ground_a11y(_observed_nodes(driver), name, role=role)
    if not grounded["ok"]:
        return grounded
    node = grounded["node"]
    box = _visible_box(driver, node["ref"])
    if box.get("ok") is False:
        return {**box, "node": node}
    label = f"{node['role']} {node['name']}".strip()
    out = {"ok": True, "grounding": grounded,
           **_overlay(node["ref"], box, _label(label),
                      _viewport(driver, viewport))}
    return _capture_identity_layout(driver, node["ref"], out)


def click_a11y_gated(driver: Any, name: str, *, role: str = "",
                     viewport: Any = None,
                     pointed_layout: dict[str, Any] | None = None,
                     degraded: bool = False,
                     owner_stop: bool = False,
                     journal: Callable[[dict[str, Any]], Any] | None = None,
                     ) -> dict[str, Any]:
    """Ground exactly, then the gated click verb on the snapped ref.

    The grounded box is passed as ``pointed_box`` so a target that
    moved between grounding and clicking is ``stale_target``,
    never chased. Grounding refusals actuate nothing.
    """
    grounded = ground_a11y(_observed_nodes(driver), name, role=role)
    if not grounded["ok"]:
        if journal is not None:
            journal({"verb": "dom_clicky_a11y_click", "ok": False,
                     "refused": True, "code": grounded["code"]})
        return grounded
    node = grounded["node"]
    box = _visible_box(driver, node["ref"])
    if box.get("ok") is False:
        return {**box, "node": node}
    out = click_ref_gated(
        driver, node["ref"], label=f"{node['role']} {node['name']}",
        viewport=viewport, pointed_box=box,
        pointed_identity={"role": node["role"], "name": node["name"]}
        if callable(getattr(driver, "identity_for_ref", None)) else None,
        pointed_layout=pointed_layout,
        degraded=degraded, owner_stop=owner_stop, journal=journal)
    out["grounding"] = grounded
    return out


def snap_point_to_a11y(driver: Any, x: Any, y: Any, *,
                       max_distance: float = 48.0,
                       viewport: Any = None) -> dict[str, Any]:
    """Snap a raw (e.g. vision) point to an a11y element box.

    Smallest containing enabled box wins; otherwise the nearest
    centre within ``max_distance``; otherwise ``no_snap`` — the
    raw point is never clicked as-is. Disabled containing boxes
    are named ``disabled``, not silently skipped to a neighbour.
    Points only; nothing is clicked.
    """
    for field, val in (("x", x), ("y", y), ("max_distance", max_distance)):
        if (isinstance(val, bool) or not isinstance(val, (int, float))
                or not math.isfinite(val) or (field == "max_distance" and val < 0)):
            raise DomClickyError(field)
    containing, nearest, disabled_hit = [], None, None
    for node in _flatten_nodes(_observed_nodes(driver)):
        summary = _node_summary(node)
        if not summary["ref"]:
            continue
        try:
            raw = driver.box_for_ref(summary["ref"])
        except Exception:  # noqa: BLE001 - stale ref, named by absence
            continue
        if not isinstance(raw, dict) or raw.get("visible") is False:
            continue
        try:
            box = _box_dict(raw)
        except DomClickyError:
            continue
        inside = (box["x"] <= x < box["x"] + box["width"]
                  and box["y"] <= y < box["y"] + box["height"])
        if inside and summary["disabled"]:
            disabled_hit = summary
            continue
        if summary["disabled"]:
            continue
        if inside:
            containing.append((box["width"] * box["height"], summary, box))
        dist = math.hypot(box["center_x"] - x, box["center_y"] - y)
        if nearest is None or dist < nearest[0]:
            nearest = (dist, summary, box)
    if containing:
        _, summary, box = min(containing, key=lambda t: t[0])
        snap = "containing"
    elif disabled_hit is not None:
        return {"ok": False, "refused": True, "code": "disabled",
                "error": "point lands on a disabled element; not "
                         "snapped to a neighbour", "node": disabled_hit,
                "actuated": False}
    elif nearest is not None and nearest[0] <= max_distance:
        _, summary, box = nearest
        snap = "nearest_centre"
    else:
        return {"ok": False, "refused": True, "code": "no_snap",
                "error": "no enabled a11y box contains the point or "
                         "lies within max_distance; raw point refused",
                "actuated": False}
    label = f"{summary['role']} {summary['name']}".strip()
    out = {"ok": True, "snap": snap, "node": summary,
           **_overlay(summary["ref"], box, _label(label),
                      _viewport(driver, viewport))}
    return _capture_identity_layout(driver, summary["ref"], out)



_AGENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def _agent(raw: Any, field: str = "agent") -> str:
    if not isinstance(raw, str) or not _AGENT_RE.match(raw.strip()):
        raise DomClickyError(field)
    return raw.strip()


class PointClaims:
    """Per-agent pointing namespace: identity, claim, handoff, expiry.

    Pointing used to be single-agent last-write-wins: a second agent's
    point silently replaced the first, unnamed. Here each agent owns
    its own point slot (slots coexist), a ref is claimed by one agent
    at a time, handoff is holder-only, and a claim past its TTL is
    expired by name -- never silently reused or stolen. Pointing
    still actuates nothing; the gated click verbs are unchanged.
    """

    def __init__(self, ttl_s: Any = 120.0) -> None:
        if (isinstance(ttl_s, bool)
                or not isinstance(ttl_s, (int, float))
                or not math.isfinite(ttl_s)
                or not 1 <= ttl_s <= 3600):
            raise DomClickyError("ttl_s")
        self.ttl_s = float(ttl_s)
        self._slots: dict[str, dict[str, Any]] = {}
        self._claims: dict[str, dict[str, Any]] = {}

    def _now(self, now: Any) -> float:
        if now is None:
            return time.monotonic()
        if (isinstance(now, bool)
                or not isinstance(now, (int, float))
                or not math.isfinite(now)):
            raise DomClickyError("now")
        return float(now)

    def _prune(self, now: float) -> list[dict[str, Any]]:
        expired = []
        for ref, claim in list(self._claims.items()):
            if claim["expires_at"] <= now:
                expired.append({"ref": ref, "agent": claim["agent"],
                                "code": "claim_expired"})
                del self._claims[ref]
                slot = self._slots.get(claim["agent"])
                if slot is not None and slot.get("ref") == ref:
                    del self._slots[claim["agent"]]
        return expired

    def point(self, agent: Any, overlay: Any, *,
              now: Any = None) -> dict[str, Any]:
        """Register an overlay as ``agent``'s point + claim its ref."""
        agent = _agent(agent)
        if not isinstance(overlay, dict):
            raise DomClickyError("overlay")
        ref = _ref(overlay.get("ref"))
        moment = self._now(now)
        expired = self._prune(moment)
        holder = self._claims.get(ref)
        if holder is not None and holder["agent"] != agent:
            return {"ok": False, "refused": True,
                    "code": "point_claimed", "ref": ref,
                    "holder": holder["agent"], "actuated": False,
                    "error": "ref is claimed by another agent; "
                             "handoff or expiry first, never stolen"}
        record = {"agent": agent, "ref": ref,
                  "label": _label(overlay.get("label")),
                  "point_tag": str(overlay.get("point_tag") or ""),
                  "rect_tag": str(overlay.get("rect_tag") or ""),
                  "box": overlay.get("box"),
                  "claimed_at": moment,
                  "expires_at": moment + self.ttl_s,
                  "actuated": False}
        self._slots[agent] = record
        self._claims[ref] = {"agent": agent,
                             "expires_at": record["expires_at"]}
        out = {"ok": True, **record, "expired": expired}
        return out

    def handoff(self, agent: Any, to_agent: Any, ref: Any, *,
                now: Any = None) -> dict[str, Any]:
        """Transfer a claim; holder-only, stale claims refused named."""
        agent = _agent(agent)
        to_agent = _agent(to_agent, "to_agent")
        ref = _ref(ref)
        moment = self._now(now)
        expired = self._prune(moment)
        claim = self._claims.get(ref)
        if claim is None:
            code = ("stale_claim" if any(e["ref"] == ref
                                         for e in expired)
                    else "no_claim")
            return {"ok": False, "refused": True, "code": code,
                    "ref": ref, "actuated": False,
                    "error": "no live claim to hand off; re-point first"}
        if claim["agent"] != agent:
            return {"ok": False, "refused": True, "code": "not_holder",
                    "ref": ref, "holder": claim["agent"],
                    "actuated": False,
                    "error": "only the claim holder can hand off"}
        record = dict(self._slots.get(agent) or {"ref": ref})
        record.update({"agent": to_agent,
                       "claimed_at": moment,
                       "expires_at": moment + self.ttl_s,
                       "handed_off_from": agent, "actuated": False})
        if (self._slots.get(agent) or {}).get("ref") == ref:
            del self._slots[agent]
        self._slots[to_agent] = record
        self._claims[ref] = {"agent": to_agent,
                             "expires_at": record["expires_at"]}
        return {"ok": True, **record, "expired": expired}

    def release(self, agent: Any, ref: Any, *,
                now: Any = None) -> dict[str, Any]:
        agent = _agent(agent)
        ref = _ref(ref)
        expired = self._prune(self._now(now))
        claim = self._claims.get(ref)
        if claim is None:
            return {"ok": False, "refused": True, "code": "no_claim",
                    "ref": ref, "actuated": False, "expired": expired,
                    "error": "no live claim to release"}
        if claim["agent"] != agent:
            return {"ok": False, "refused": True, "code": "not_holder",
                    "ref": ref, "holder": claim["agent"],
                    "actuated": False,
                    "error": "only the claim holder can release"}
        del self._claims[ref]
        if (self._slots.get(agent) or {}).get("ref") == ref:
            del self._slots[agent]
        return {"ok": True, "released": ref, "agent": agent,
                "actuated": False, "expired": expired}

    def list(self, *, now: Any = None) -> dict[str, Any]:
        moment = self._now(now)
        expired = self._prune(moment)
        points = []
        for agent in sorted(self._slots):
            record = dict(self._slots[agent])
            record["expires_in_s"] = round(
                record["expires_at"] - moment, 3)
            points.append(record)
        return {"ok": True, "points": points, "expired": expired,
                "actuated": False}


def point_at_ref_as(driver: Any, ref: str, agent: Any,
                    claims: PointClaims, *, label: str = "",
                    viewport: Any = None,
                    now: Any = None) -> dict[str, Any]:
    """Point at a ref as a named agent; claims it, actuates nothing."""
    if not isinstance(claims, PointClaims):
        raise DomClickyError("claims")
    _agent(agent)
    overlay = point_at_ref(driver, ref, label=label, viewport=viewport)
    return claims.point(agent, overlay, now=now)


# -- voice parity ----------------------------------------------------------
# Voice organs (STT/TTS) exist elsewhere; what was missing is the
# transcript -> Clicky path with the same discipline as typed steps:
# pointing verbs actuate nothing, only an explicit click verb may
# reach the gated click, and pronoun/ambiguous/garbage transcripts
# are refused by name instead of guessed at.

_VOICE_ROLES = ("button", "link", "textbox", "checkbox", "radio",
                "combobox", "listbox", "heading", "searchbox",
                "slider", "spinbutton", "switch", "tab", "menuitem")
_VOICE_POINT = ("point at", "point to", "show me", "where is",
                "highlight")
_VOICE_CLICK = ("click", "tap", "press", "activate")
_REF_TOKEN = re.compile(r"^(?:ref:)?([A-Za-z]\d{1,6})$")


def parse_voice_command(utterance: Any) -> dict[str, Any]:
    """Strict transcript grammar -> point/click intent (no actuation).

    ``point at button Buy now`` / ``where is link Learn more`` /
    ``point at ref e3`` point only; ``click button Buy now`` /
    ``tap ref e3`` are the explicit click intent. Pronouns
    (``click it``), missing verbs/targets, and garbage are
    ``bad_input: utterance`` — the transcript is never echoed.
    """
    if not isinstance(utterance, str) or not utterance.strip() \
            or len(utterance) > 200 or any(
                ord(c) < 32 for c in utterance):
        raise DomClickyError("utterance")
    text = " ".join(utterance.strip().rstrip(".!?").split())
    low = text.casefold()
    for wake in ("devon ", "please "):
        if low.startswith(wake):
            text, low = text[len(wake):], low[len(wake):]
    intent, rest = None, ""
    for verb in _VOICE_POINT:
        if low == verb or low.startswith(verb + " "):
            intent, rest = "point", text[len(verb):].strip()
            break
    if intent is None:
        for verb in _VOICE_CLICK:
            if low == verb or low.startswith(verb + " "):
                intent, rest = "click", text[len(verb):].strip()
                break
    if intent is None or not rest:
        raise DomClickyError("utterance")
    if rest.casefold() in ("the", "a", "an"):
        raise DomClickyError("utterance")
    if rest.casefold().startswith(("the ", "a ", "an ")):
        rest = rest.split(None, 1)[1]
    if not rest or rest.casefold() in ("it", "that", "this", "there"):
        raise DomClickyError("utterance")
    words = rest.split()
    if words[0].casefold() == "ref" and len(words) == 2:
        m = _REF_TOKEN.match(words[1])
        if not m:
            raise DomClickyError("utterance")
        return {"ok": True, "intent": intent, "target_kind": "ref",
                "ref": f"ref:{m.group(1)}", "role": "", "name": "",
                "actuated": False}
    if len(words) == 1 and _REF_TOKEN.match(words[0]):
        return {"ok": True, "intent": intent, "target_kind": "ref",
                "ref": f"ref:{_REF_TOKEN.match(words[0]).group(1)}",
                "role": "", "name": "", "actuated": False}
    role, name = "", rest
    if words[0].casefold() in _VOICE_ROLES:
        role, name = words[0].casefold(), " ".join(words[1:])
    if not name or name.casefold() in ("it", "that", "this"):
        raise DomClickyError("utterance")
    return {"ok": True, "intent": intent, "target_kind": "a11y",
            "ref": "", "role": role, "name": name[:80],
            "actuated": False}


def execute_voice_command(driver: Any, utterance: Any, *,
                          viewport: Any = None,
                          pointed: dict[str, Any] | None = None,
                          degraded: bool = False,
                          owner_stop: bool = False,
                          journal: Callable[[dict[str, Any]], Any] | None = None,
                          ) -> dict[str, Any]:
    """Run a voice transcript through the same gated verbs as typing.

    Point intent actuates nothing; click intent is the explicit
    second verb and inherits every gate (degraded/owner-stop/wall/
    stale/occluded/identity/layout) from the click path.
    """
    parsed = parse_voice_command(utterance)
    # A prior point (same session) carries its box/identity/layout
    # into the click verb; a mismatched ref carries nothing.
    prior = pointed if isinstance(pointed, dict) else {}
    if parsed["target_kind"] == "ref":
        same = str(prior.get("ref") or "") == parsed["ref"]
        out = (point_at_ref(driver, parsed["ref"], viewport=viewport)
               if parsed["intent"] == "point" else
               click_ref_gated(
                   driver, parsed["ref"], viewport=viewport,
                   pointed_box=prior.get("box") if same else None,
                   pointed_identity=prior.get("identity") if same else None,
                   pointed_layout=prior.get("layout") if same else None,
                   degraded=degraded, owner_stop=owner_stop,
                   journal=journal))
    else:
        out = (point_at_a11y(driver, parsed["name"],
                             role=parsed["role"], viewport=viewport)
               if parsed["intent"] == "point" else
               click_a11y_gated(driver, parsed["name"],
                                role=parsed["role"], viewport=viewport,
                                pointed_layout=prior.get("layout"),
                                degraded=degraded,
                                owner_stop=owner_stop, journal=journal))
    return {**out, "voice": parsed}
