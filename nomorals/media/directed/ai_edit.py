"""AI editing arsenal — every operation as a real, honest op.

- inpaint: neural (imggen SD pipeline) or telea/skimage CPU
- outpaint: via filler.extend_background
- style_transfer: neural img2img; honest unavailable on CPU
- face_swap: inswapper_128.onnx (InsightFace) — CPU-capable via onnxruntime
- background_replace: mask composite + color match + feather (real photo technique)
- object_removal: inpaint masked region (telea CPU / neural)
- object_addition: neural inpaint with prompt on mask; honest otherwise
- relighting: SynthLight (GPU); CPU = directional dodge/burn + temp shift
- expression_edit: LivePortrait (GPU); honest unavailable otherwise.
  Without it, a parametric CPU fallback reshapes the face with the
  existing warp machinery (numpy + PIL, the same region-reshape
  pattern as directed lip sync's viseme warp): named expressions
  (smile, grin, laugh, frown, sad, surprise, anger, disgust) drive
  mouth/brow/eye geometry inside an explicit or detected face box.
  The backend label says ``param-expression(<name>)`` — a geometric
  approximation, never claimed to be neural reenactment.

Every op returns (image, backend_label) — never fakes the method.
From docs/MINING_INDEX.md §3.
"""

from __future__ import annotations
from .failures import record_failure

from pathlib import Path

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore[assignment]

NUMPY_AVAILABLE = np is not None


def _require_numpy() -> None:
    if np is None:
        raise RuntimeError(
            "nomorals.media.directed.ai_edit is unavailable: numpy is not installed "
            "(pip install numpy)")

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    Image = None; ImageDraw = None; ImageFilter = None  # type: ignore[assignment]

PIL_AVAILABLE = Image is not None


def _require_pil() -> None:
    if Image is None:
        raise RuntimeError(
            "nomorals.media.directed.ai_edit is unavailable: Pillow is not installed "
            "(pip install Pillow)")


MODELS_DIR = Path.home() / ".devon-models"


from ..errors import ModelUnavailable  # noqa: F401  (canonical: nomorals.media.errors)


def _pipeline():
    from .filler import _find_pipeline
    return _find_pipeline()


# ── inpaint / outpaint ───────────────────────────────────────────────
def inpaint(image: Image.Image, mask: Image.Image, prompt: str = "",
            *, pipeline=None) -> tuple[Image.Image, str]:
    """Fill the masked region. Neural when a pipeline exists, else CPU.

    Routes through :func:`imggen.edit.inpaint_auto` (blended diffusion
    → cv2 Telea/NS → numpy Voronoi-diffuse) with an honest tier label.
    """
    pipe = pipeline or _pipeline()
    from ..imggen.edit import inpaint_auto
    return inpaint_auto(image, mask, prompt or "seamless fill",
                        pipeline=pipe)


def outpaint(image: Image.Image, target_w: int, target_h: int,
             *, prompt: str = "", pipeline=None) -> tuple[Image.Image, str]:
    from .filler import extend_background
    return extend_background(image, target_w, target_h,
                             prompt=prompt, pipeline=pipeline)


# ── style transfer ───────────────────────────────────────────────────
def style_transfer(image: Image.Image, style_prompt: str, *,
                   pipeline=None) -> tuple[Image.Image, str]:
    """Restyle the image. Needs the neural pipeline — honest about it."""
    pipe = pipeline or _pipeline()
    if pipe is None:
        raise ModelUnavailable(
            "style transfer needs the SD pipeline "
            "(DEVON_SD_CKPT or ~/.devon-models/sd15/). No CPU fallback: "
            "style transfer without a generative model is just a filter.")
    from ..imggen.edit import img2img
    out = img2img(pipe, image, style_prompt,
                  strength=0.75)[0]
    return out, "neural-style"


# ── face swap (inswapper, CPU-capable) ────────────────────────────────
def faceswap_status() -> dict:
    model = MODELS_DIR / "inswapper" / "inswapper_128.onnx"
    try:
        import onnxruntime  # noqa: F401
        ort = True
    except Exception as e:
        record_failure("ai_edit.faceswap_status", e)
        ort = False
    ok = ort and model.exists()
    return {
        "available": bool(ok), "onnxruntime": ort,
        "model": str(model),
        "reason": (
            "Face swap needs onnxruntime (`pip install onnxruntime`) and "
            "inswapper_128.onnx from "
            "https://github.com/facefusion/facefusion-assets/releases "
            f"saved to {model}. Works on CPU — no GPU required."
        ),
    }


def face_swap(source: Image.Image, target: Image.Image) -> tuple[Image.Image, str]:
    """Put source's face onto target. inswapper ONNX — CPU works."""
    st = faceswap_status()
    if not st["available"]:
        raise ModelUnavailable(st["reason"])
    import onnxruntime as ort
    import tempfile
    import os
    # inswapper needs its repo's swapper module; fall back to direct ONNX
    # if the repo isn't cloned — do the honest minimal path.
    repo = MODELS_DIR / "inswapper" / "repo"
    if (repo / "swapper.py").exists():
        import sys
        sys.path.insert(0, str(repo))
        try:
            from swapper import process  # type: ignore
            out = process([source], target, -1, -1, st["model"])
            return out, "inswapper"
        finally:
            sys.path.remove(str(repo))
    raise ModelUnavailable(
        "inswapper repo not cloned — "
        f"git clone https://github.com/haofanwang/inswapper {repo}. "
        "The .onnx alone needs its preprocessing.")


# ── background replacement ───────────────────────────────────────────
def background_replace(foreground: Image.Image, new_bg: Image.Image,
                       mask: Image.Image) -> tuple[Image.Image, str]:
    """Composite foreground onto new_bg using mask.

    Feathered edges + mean/std color match of the foreground to the
    background (real photographic compositing). The mask marks the
    subject (white = keep).
    """
    bg = new_bg.resize(foreground.size).convert("RGB")
    fg = foreground.convert("RGB")
    m = mask.resize(foreground.size).convert("L")
    _require_pil()
    m = m.filter(ImageFilter.GaussianBlur(6))
    _require_numpy()
    fa, ba = np.array(fg).astype(np.float32), np.array(bg).astype(np.float32)
    mm = (np.array(m).astype(np.float32) / 255.0)
    # color match: shift fg mean/std toward bg in the subject region
    subj = mm > 0.5
    if subj.any():
        for c in range(3):
            fmean, fstd = fa[..., c][subj].mean(), fa[..., c][subj].std() + 1e-6
            bmean, bstd = ba[..., c].mean(), ba[..., c].std()
            fa[..., c] = (fa[..., c] - fmean) / fstd * bstd + bmean
        fa = np.clip(fa, 0, 255)
    comp = fa * mm[..., None] + ba * (1 - mm[..., None])
    return Image.fromarray(comp.astype(np.uint8)), "composite"


# ── object removal / addition ────────────────────────────────────────
def object_removal(image: Image.Image, mask: Image.Image, *,
                   prompt: str = "", pipeline=None) -> tuple[Image.Image, str]:
    """Remove the masked object by inpainting the region."""
    out, backend = inpaint(image, mask,
                           prompt or "empty background, seamless",
                           pipeline=pipeline)
    return out, backend.replace("inpaint", "removal")


def object_addition(image: Image.Image, mask: Image.Image,
                    prompt: str, *, pipeline=None) -> tuple[Image.Image, str]:
    """Add the prompted object inside the masked region (needs neural)."""
    pipe = pipeline or _pipeline()
    if pipe is None:
        raise ModelUnavailable(
            "object addition needs the SD pipeline "
            "(DEVON_SD_CKPT or ~/.devon-models/sd15/) — generating new "
            "content requires a generative model.")
    from ..imggen.edit import inpaint as _neural
    return _neural(pipe, image, mask, prompt)[0], "neural-addition"


# ── relighting ───────────────────────────────────────────────────────
def relight_status() -> dict:
    repo = MODELS_DIR / "synthlight" / "repo"
    ok = repo.is_dir()
    return {
        "available": bool(ok),
        "reason": (
            "Neural relight needs SynthLight "
            f"(https://github.com/vrroom/synthlight → {repo}). "
            "CPU fallback: photographic dodge/burn relight (always available)."
        ),
    }


def relight_photo(image: Image.Image, direction: str = "left",
                  warmth: float = 0.0) -> tuple[Image.Image, str]:
    """Photographic relight: directional dodge/burn + temperature shift.

    direction: left | right | top | rembrandt. warmth: -1..1.
    Real darkroom technique — honest label, not neural.
    """
    w, h = image.size
    _require_numpy()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if direction == "left":
        grad = 1 - xx / w
    elif direction == "right":
        grad = xx / w
    elif direction == "top":
        grad = 1 - yy / h
    elif direction == "rembrandt":
        cx, cy = w * 0.35, h * 0.35
        grad = 1 - np.sqrt(((xx - cx) / w) ** 2 + ((yy - cy) / h) ** 2) * 1.4
        grad = np.clip(grad, 0, 1)
    else:
        grad = np.full((h, w), 0.5, np.float32)
    grad = 0.55 + 0.9 * (grad - grad.mean())
    arr = np.array(image).astype(np.float32) * grad[..., None]
    # temperature shift
    if warmth > 0:
        arr[..., 0] *= 1 + 0.12 * warmth
        arr[..., 2] *= 1 - 0.10 * warmth
    elif warmth < 0:
        arr[..., 0] *= 1 + 0.10 * warmth
        arr[..., 2] *= 1 - 0.12 * warmth
    _require_pil()
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), \
        f"photo-relight({direction})"


def relight_neural(image: Image.Image, prompt: str,
                   *, pipeline=None) -> tuple[Image.Image, str]:
    """SynthLight neural relight — raises honestly when unavailable."""
    st = relight_status()
    if not st["available"]:
        raise ModelUnavailable(st["reason"])
    raise ModelUnavailable(
        "SynthLight repo present but the inference wrapper isn't wired yet — "
        "use relight_photo (photographic) for now.")


# ── expression editing ───────────────────────────────────────────────
#: Named expressions for the parametric CPU fallback. Each maps to
#: (mouth jaw_open, lip_width, lip_round) in the viseme-warp
#: semantics of :func:`nomorals.media.directed.lipsync._warp_mouth`,
#: plus a brow shift (fraction of face height; negative = raised)
#: and an eye vertical scale (>1 = wider, <1 = narrowed). These are
#: geometric approximations — they move the mouth, brows and eyes
#: the way the expression moves them; they do not re-render a face.
EXPRESSIONS: dict[str, dict[str, float]] = {
    "smile": {"jaw": 0.15, "width": 1.25, "round": 0.0,
              "brow": 0.0, "eye": 0.95},
    "grin": {"jaw": 0.25, "width": 1.35, "round": 0.0,
             "brow": 0.0, "eye": 0.90},
    "laugh": {"jaw": 0.55, "width": 1.30, "round": 0.10,
              "brow": -0.01, "eye": 0.85},
    "frown": {"jaw": 0.0, "width": 0.90, "round": 0.15,
              "brow": 0.02, "eye": 1.0},
    "sad": {"jaw": 0.05, "width": 0.90, "round": 0.20,
            "brow": -0.015, "eye": 1.05},
    "surprise": {"jaw": 0.50, "width": 0.95, "round": 0.35,
                 "brow": -0.03, "eye": 1.25},
    "anger": {"jaw": 0.0, "width": 0.85, "round": 0.10,
              "brow": 0.035, "eye": 0.85},
    "disgust": {"jaw": 0.05, "width": 0.90, "round": 0.25,
                "brow": 0.015, "eye": 0.90},
    "neutral": {"jaw": 0.0, "width": 1.0, "round": 0.0,
                "brow": 0.0, "eye": 1.0},
}

#: Plain-language aliases for the expression names above.
_EXPRESSION_ALIASES = {
    "happy": "smile", "happiness": "smile", "smiling": "smile",
    "grinning": "grin", "laughing": "laugh", "joy": "laugh",
    "unhappy": "sad", "sorrow": "sad", "crying": "sad",
    "angry": "anger", "mad": "anger", "furious": "anger",
    "shocked": "surprise", "amazed": "surprise", "astonished": "surprise",
    "disgusted": "disgust", "sneer": "disgust",
    "frowning": "frown", "stern": "frown",
}


def resolve_expression(name: str) -> str:
    """A name/alias → a canonical expression, or raise ModelUnavailable."""
    key = (name or "").strip().lower().replace(" ", "_")
    key = _EXPRESSION_ALIASES.get(key, key)
    if key not in EXPRESSIONS:
        raise ModelUnavailable(
            f"unknown expression {name!r} — one of "
            + ", ".join(sorted(EXPRESSIONS)))
    return key


def _parametric_available() -> tuple[bool, str]:
    if np is None:
        return False, "numpy is not installed (pip install numpy)"
    if Image is None:
        return False, "Pillow is not installed (pip install Pillow)"
    return True, ("parametric CPU warp (numpy + PIL) — geometric "
                  "mouth/brow/eye reshaping, not neural reenactment")


def expression_status() -> dict:
    repo = MODELS_DIR / "liveportrait" / "repo"
    try:
        import torch  # noqa: F401
        has_torch = True
    except Exception as e:
        record_failure("ai_edit.expression_status", e)
        has_torch = False
    ok = has_torch and repo.is_dir()
    param_ok, param_reason = _parametric_available()
    return {
        "available": bool(ok),
        "reason": (
            "Expression transfer needs LivePortrait "
            f"(https://github.com/KwaiVGI/LivePortrait → {repo}) + torch. "
            + ("Neural path ready." if ok else
               "Neural path unavailable; the parametric CPU fallback "
               "below still works.")
        ),
        "parametric": {
            "available": param_ok,
            "reason": param_reason,
            "expressions": sorted(EXPRESSIONS),
        },
    }


def _face_box_pixels(face_box, width: int, height: int
                     ) -> tuple[int, int, int, int]:
    """A face box → pixel (x0, y0, x1, y1); values ≤ 1 are normalized."""
    try:
        vals = [float(v) for v in face_box]
    except (TypeError, ValueError) as exc:
        raise ModelUnavailable(
            "face_box must be four numbers (x0, y0, x1, y1), "
            "normalized 0..1 or pixels") from exc
    if len(vals) != 4:
        raise ModelUnavailable(
            "face_box must be four numbers (x0, y0, x1, y1), "
            "normalized 0..1 or pixels")
    if all(0.0 <= v <= 1.0 for v in vals):
        vals = [vals[0] * width, vals[1] * height,
                vals[2] * width, vals[3] * height]
    x0, y0, x1, y1 = (int(round(v)) for v in vals)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise ModelUnavailable(
            f"face_box {tuple(vals)} is too small to warp — it must "
            "cover a face at least 8x8 px")
    return x0, y0, x1, y1


def _detect_face_box(image: Image.Image
                     ) -> tuple[float, float, float, float] | None:
    """Find the largest face box (normalized) with whatever detector
    this box has — OpenCV Haar first, then MediaPipe FaceMesh.
    Returns None when neither detector can run or finds a face."""
    import io
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    data = buf.getvalue()
    try:
        from ...vision.native import detect_faces
        found = detect_faces(data)
        boxes = found.get("boxes") or []
        if boxes:
            best = max(boxes, key=lambda b: b["w"] * b["h"])
            return (best["x"] / 1000.0, best["y"] / 1000.0,
                    (best["x"] + best["w"]) / 1000.0,
                    (best["y"] + best["h"]) / 1000.0)
    except Exception as exc:  # noqa: BLE001 — detector absent is not fatal
        record_failure("ai_edit.expression_detect_faces", exc)
    try:
        import tempfile
        from ..facemesh.capture import capture_image
        with tempfile.NamedTemporaryFile(suffix=".png",
                                        delete=False) as tmp:
            image.convert("RGB").save(tmp, format="PNG")
            tmp_path = tmp.name
        result = capture_image(tmp_path)
        lm = result.first_landmarks
        if lm:
            xs = [p[0] for p in lm]
            ys = [p[1] for p in lm]
            return (min(xs), min(ys), max(xs), max(ys))
    except Exception as exc:  # noqa: BLE001 — detector absent is not fatal
        record_failure("ai_edit.expression_detect_facemesh", exc)
    return None


def _infer_expression(source: Image.Image) -> str:
    """Name the expression in ``source`` from FaceMesh blendshapes.

    Uses the existing landmarks→blendshape mapping (geometry, not a
    model guess about identity). Needs MediaPipe; raises
    ModelUnavailable naming the alternative (pass expression=)
    when it cannot run.
    """
    import tempfile
    try:
        from ..facemesh.capture import capture_image
        from ..facemesh.landmarks import landmarks_to_blendshapes
    except Exception as exc:  # noqa: BLE001 — mediapipe absent
        raise ModelUnavailable(
            "cannot read the expression from the source image: "
            "MediaPipe is not installed — pass expression= "
            "(smile|grin|laugh|frown|sad|surprise|anger|disgust) "
            "instead") from exc
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        source.convert("RGB").save(tmp, format="PNG")
        tmp_path = tmp.name
    try:
        result = capture_image(tmp_path)
    except Exception as exc:  # noqa: BLE001 — probe failure is a refusal
        raise ModelUnavailable(
            "cannot read the expression from the source image "
            f"({exc}) — pass expression= "
            "(smile|grin|laugh|frown|sad|surprise|anger|disgust) "
            "instead") from exc
    if not result.first_landmarks:
        raise ModelUnavailable(
            "no face found in the source expression image — pass "
            "expression= (smile|grin|laugh|frown|sad|surprise|anger|"
            "disgust) instead")
    weights = landmarks_to_blendshapes(result.first_landmarks)
    smile = max(weights.get("mouthSmileLeft", 0.0),
                weights.get("mouthSmileRight", 0.0))
    jaw = weights.get("jawOpen", 0.0)
    brow_up = weights.get("browInnerUp", 0.0)
    brow_down = max(weights.get("browDownLeft", 0.0),
                    weights.get("browDownRight", 0.0))
    frown = weights.get("mouthFrownLeft", 0.0) + weights.get(
        "mouthFrownRight", 0.0)
    sneer = weights.get("noseSneerLeft", 0.0) + weights.get(
        "noseSneerRight", 0.0)
    eye_wide = max(weights.get("eyeWideLeft", 0.0),
                   weights.get("eyeWideRight", 0.0))
    scores = {
        "laugh": smile + jaw,
        "smile": smile,
        "surprise": jaw + brow_up + eye_wide,
        "anger": brow_down + frown,
        "disgust": sneer + frown,
        "sad": frown + brow_up,
        "frown": brow_down + frown * 0.5,
    }
    best = max(scores, key=scores.get)
    if scores[best] < 0.15:
        return "neutral"
    return best


def _reshape_region(arr, box, scale_w: float, scale_h: float,
                    *, anchor: str = "center"):
    """Resize a rectangular region of ``arr`` in place (PIL BICUBIC),
    the same pattern as the lip-sync viseme warp: the region is
    resized and pasted back, anchored at its top (mouth jaw) or
    centre (eyes). Pixels outside the region are untouched."""
    x0, y0, x1, y1 = box
    h, w = arr.shape[:2]
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return arr
    region = arr[y0:y1, x0:x1]
    rh, rw = region.shape[:2]
    new_w = max(1, int(round(rw * scale_w)))
    new_h = max(1, int(round(rh * scale_h)))
    if new_w == rw and new_h == rh:
        return arr
    _require_pil()
    warped = np.array(
        Image.fromarray(region).resize((new_w, new_h), Image.BICUBIC))
    out = arr.copy()
    cx = (x0 + x1) // 2
    px0 = cx - new_w // 2
    if anchor == "top":
        py0 = y0
    else:
        py0 = (y0 + y1) // 2 - new_h // 2
    xs0, xs1 = max(0, px0), min(w, px0 + new_w)
    ys0, ys1 = max(0, py0), min(h, py0 + new_h)
    if xs1 > xs0 and ys1 > ys0:
        out[ys0:ys1, xs0:xs1] = warped[
            ys0 - py0:ys0 - py0 + (ys1 - ys0),
            xs0 - px0:xs0 - px0 + (xs1 - xs0)]
    return out


def _shift_region(arr, box, dy: int):
    """Shift a rectangular band vertically by ``dy`` px (edge-padded,
    so nothing wraps around). Pixels outside the band are untouched."""
    if dy == 0:
        return arr
    x0, y0, x1, y1 = box
    h, w = arr.shape[:2]
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return arr
    band = arr[y0:y1, x0:x1]
    bh = band.shape[0]
    if abs(dy) >= bh:
        return arr
    if dy > 0:
        shifted = np.concatenate(
            [np.repeat(band[:1], dy, axis=0), band[:-dy]], axis=0)
    else:
        shifted = np.concatenate(
            [band[-dy:], np.repeat(band[-1:], -dy, axis=0)], axis=0)
    out = arr.copy()
    out[y0:y1, x0:x1] = shifted
    return out


def expression_edit_param(target: Image.Image, expression: str,
                          *, intensity: float = 1.0,
                          face_box=None) -> tuple[Image.Image, str]:
    """Parametric CPU expression edit — the no-torch fallback.

    ``expression`` is a name from :data:`EXPRESSIONS` (aliases
    accepted); ``intensity`` 0..1 scales the warp (0 returns the
    image unchanged, labelled as such); ``face_box`` is (x0, y0,
    x1, y1) normalized or in pixels — without it the face is
    detected with OpenCV Haar, then MediaPipe, and the edit is
    refused (never guessed) when neither can run.
    """
    name = resolve_expression(expression)
    _require_numpy()
    _require_pil()
    if intensity < 0:
        raise ModelUnavailable(
            f"expression intensity must be >= 0, got {intensity}")
    img = target.convert("RGB")
    width, height = img.size
    if face_box is None:
        found = _detect_face_box(img)
        if found is None:
            raise ModelUnavailable(
                "no face detector on this machine (OpenCV Haar and "
                "MediaPipe are both absent) and no face_box was given "
                "— pass face_box=(x0, y0, x1, y1) normalized 0..1 "
                "with the face region, or install "
                "opencv-python-headless for detection")
        face_box = found
    x0, y0, x1, y1 = _face_box_pixels(face_box, width, height)
    fw, fh = x1 - x0, y1 - y0
    params = EXPRESSIONS[name]
    k = float(intensity)
    arr = np.array(img)
    # mouth: lower-middle of the face box, top-anchored like the
    # viseme warp (the jaw does the moving, the upper lip stays).
    mouth = (x0 + int(fw * 0.28), y0 + int(fh * 0.62),
             x1 - int(fw * 0.28), y0 + int(fh * 0.88))
    jaw = params["jaw"] * k
    lip_w = 1.0 + (params["width"] - 1.0) * k
    lip_r = params["round"] * k
    if jaw or lip_w != 1.0 or lip_r:
        arr = _reshape_region(
            arr, mouth, lip_w * (1.0 - 0.25 * lip_r),
            (1.0 + 1.1 * jaw) * (1.0 - 0.15 * lip_r), anchor="top")
    # brows: the band above the eyes, shifted up/down.
    dy = int(round(params["brow"] * fh * k))
    if dy:
        brows = (x0 + int(fw * 0.18), y0 + int(fh * 0.16),
                 x1 - int(fw * 0.18), y0 + int(fh * 0.30))
        arr = _shift_region(arr, brows, dy)
    # eyes: vertical scale of the eye band, centre-anchored.
    eye_scale = 1.0 + (params["eye"] - 1.0) * k
    if eye_scale != 1.0:
        eyes = (x0 + int(fw * 0.15), y0 + int(fh * 0.30),
                x1 - int(fw * 0.15), y0 + int(fh * 0.44))
        arr = _reshape_region(arr, eyes, 1.0, eye_scale, anchor="center")
    label = f"param-expression({name})"
    if k == 0:
        label += " — intensity 0, image unchanged"
    return Image.fromarray(arr.astype(np.uint8)), label


def expression_edit(target: Image.Image,
                    source_expression: Image.Image | None = None,
                    *, expression: str | None = None,
                    intensity: float = 1.0,
                    face_box=None) -> tuple[Image.Image, str]:
    """Transfer expression from source_expression onto target's identity.

    Neural (LivePortrait + torch) when the host can run it — that
    wrapper is still unwired, so a ready host still gets the honest
    refusal below rather than a fake. Otherwise the parametric CPU
    fallback (:func:`expression_edit_param`) reshapes the face
    geometrically; ``expression=`` names it directly, or it is read
    off the source image with FaceMesh blendshapes when MediaPipe
    is available. ``face_box`` pins the face region explicitly.
    Never a silent no-op, never a fake success: every path returns
    a real image with an honest backend label, or raises
    ModelUnavailable naming what is missing.
    """
    st = expression_status()
    if st["available"]:
        raise ModelUnavailable(
            "LivePortrait repo present but the inference wrapper isn't wired "
            "yet — honest gap, no fake output.")
    if expression is None:
        if source_expression is None:
            raise ModelUnavailable(
                "expression edit needs an expression: pass "
                "expression= (smile|grin|laugh|frown|sad|surprise|"
                "anger|disgust), or a source_expression image to read "
                "one from (needs MediaPipe)")
        expression = _infer_expression(source_expression)
    return expression_edit_param(target, expression,
                                 intensity=intensity, face_box=face_box)
