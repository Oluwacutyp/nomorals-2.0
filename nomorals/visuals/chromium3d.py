"""Headless-Chromium 3D rung — the fidelity rung.

The real three.js page (``media.motion_rungs.three_scene_page``)
screenshotted in the Playwright-cached ``chrome-headless-shell``
binary, with no visible window. It composes with the browser
organ's locator (``nomorals.browser.provision``) to find the
binary, but drives it directly over its CLI — the ``playwright``
Python package is not installed on this host, and the rung must
not pretend otherwise.

The live page needs its pinned three.js-family CDNs at view time.
This rung does not hand the browser a proxy or a credential to
reach them: it self-provisions the pinned scripts once into a
local vendor cache (``<home>/visuals/vendor/`` — the same
self-provisioning doctrine as the Blender rung: a missing tool is
Devon's job to fetch), serves the page + scripts over a loopback
HTTP server for the one render, and reuses the cache afterwards —
so repeat renders work fully offline. A host with no network and
an empty cache gets an honest refusal naming the CDN, never a
blank screenshot passed off as a render.

WebGL runs on SwiftShader (software GL) everywhere — no GPU is
assumed on any host.

Honesty rules:

- ``probe_chromium()`` is the availability check: no binary, no
  rung — with the reason named, never a fake PNG.
- This rung is NOT deterministic: the scene's spin and particles
  animate while the virtual-time budget elapses, so two renders
  of the same spec can differ pixel-for-pixel. The record says
  ``deterministic: False``. The deterministic rung is
  :mod:`.raster3d`.
"""

from __future__ import annotations

import functools
import http.server
import os
import struct
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Any

from ..core.failure_store import home_dir as _devon_home_dir
from .limits import env_int

__all__ = [
    "Chromium3DError",
    "ensure_motion_vendor",
    "find_chromium_binary",
    "probe_chromium",
    "render_scene_chromium",
    "vendor_dir",
]

#: Binary names the Playwright browser cache uses. Mirrors the set
#: in ``nomorals.browser.provision`` (``_CHROMIUM_EXE_NAMES``) —
#: that module owns the set; this rung re-lists it so a missing
#: import of a private name never breaks the probe.
_CHROMIUM_EXE_NAMES = frozenset({
    "chrome", "headless_shell", "chrome.exe", "headless_shell.exe",
    "chrome-headless-shell", "chrome-headless-shell.exe",
})

#: Virtual-time budget for the page to load its scripts + render,
#: in ms. The page settles well inside this on a normal link.
DEFAULT_BUDGET_MS = 8000

#: The pinned motion scripts, as (CDN url, local file, marker the
#: download must contain). Versions match
#: ``media.motion_rungs.MOTION_CDN`` — the pin lives there; this
#: table is the rung's fetch list, kept in lock-step by the tests.
_VENDOR_FILES: tuple[tuple[str, str, str], ...] = (
    ("https://cdn.jsdelivr.net/npm/three@0.187.0/build/three.module.js",
     "three.module.js", "REVISION"),
    # r187 splits the build: three.module.js is a re-export wrapper
    # importing ./three.core.js — the wrapper alone 404s without it.
    ("https://cdn.jsdelivr.net/npm/three@0.187.0/build/three.core.js",
     "three.core.js", "WebGLRenderer"),
    ("https://cdn.jsdelivr.net/npm/three@0.187.0/examples/jsm/controls/OrbitControls.js",
     "controls/OrbitControls.js", "OrbitControls"),
    ("https://cdn.jsdelivr.net/npm/quarks.core@0.17.1/dist/quarks.core.esm.js",
     "quarks.core.esm.js", "quarks"),
    ("https://cdn.jsdelivr.net/npm/three.quarks@0.17.1/dist/three.quarks.esm.js",
     "three.quarks.esm.js", "ParticleSystem"),
    ("https://cdn.jsdelivr.net/npm/tweakpane@4.0.5/dist/tweakpane.min.js",
     "tweakpane.min.js", "Tweakpane"),
)

#: The CDN base the page's import map uses for addons — rewritten
#: to the served vendor dir at render time.
_ADDONS_CDN = "https://cdn.jsdelivr.net/npm/three@0.187.0/examples/jsm/"

#: CSP for the locally served render page: same shape as the
#: motion pages' policy, but the scripts come from the loopback
#: server instead of the CDNs.
_LOCAL_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline' 'self'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'none'; object-src 'none'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


class Chromium3DError(ValueError):
    """The Chromium 3D rung refused — the message names the reason."""


def _browsers_root() -> Path:
    from ..browser.provision import browsers_root

    return browsers_root()


def find_chromium_binary(root: Path | None = None) -> Path | None:
    """The runnable headless-Chromium binary, or ``None``.

    Scans the Playwright browser cache (``~/.cache/ms-playwright``
    on Linux) for a ``chromium`` / ``chromium_headless_shell``
    build holding a known binary name. Prefers the headless shell
    (smaller, built for exactly this job) over the full build.
    """
    base = root if root is not None else _browsers_root()
    try:
        if not base.is_dir():
            return None
        found: list[Path] = []
        for child in sorted(base.iterdir()):
            if not child.is_dir():
                continue
            if not (child.name.startswith("chromium-")
                    or child.name.startswith("chromium_headless_shell-")):
                continue
            for dirpath, _dirnames, filenames in os.walk(child):
                hit = _CHROMIUM_EXE_NAMES.intersection(filenames)
                if hit:
                    name = sorted(hit)[0]
                    found.append(Path(dirpath) / name)
                if (Path(dirpath).relative_to(child).parts
                        and len(Path(dirpath).relative_to(child).parts) > 3):
                    _dirnames[:] = []
        if not found:
            return None
        headless = [p for p in found
                    if "headless" in p.parent.name
                    or "headless" in p.name]
        return headless[0] if headless else found[0]
    except OSError:
        return None


def probe_chromium() -> dict[str, Any]:
    """Is the Chromium rung usable on this host, right now?"""
    binary = find_chromium_binary()
    if binary is None:
        return {"available": False,
                "reason": "no Chromium build in the Playwright "
                          "browser cache — run the browser provision "
                          "step (nm browser provision) or install "
                          "Playwright browsers",
                "binary": None}
    return {"available": True, "binary": str(binary),
            "reason": ""}


def vendor_dir(home: str | Path | None = None) -> Path:
    """``<home>/visuals/vendor`` — the motion-script cache."""
    override = (os.environ.get("NM_VISUALS_3D_VENDOR_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    base = Path(home) if home else Path(_devon_home_dir())
    return base / "visuals" / "vendor"


def _fetch(url: str, timeout: float = 60.0) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "NoMorals-Devon/3d-render"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def ensure_motion_vendor(home: str | Path | None = None, *,
                         download: bool = True) -> dict[str, Any]:
    """The vendor cache, present and verified — or the reason not.

    Downloads each missing pinned script once (``urllib`` honours
    the host's proxy env, so no proxy is handed to the browser),
    verifies its marker, and writes atomically. A file already in
    the cache with its marker is trusted, never re-downloaded.
    With ``download=False`` this only reports what is cached.
    """
    base = vendor_dir(home)
    base.mkdir(parents=True, exist_ok=True)
    files: dict[str, Any] = {}
    missing: list[str] = []
    for url, name, marker in _VENDOR_FILES:
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        ok = False
        if target.is_file():
            try:
                ok = marker in target.read_text(
                    encoding="utf-8", errors="ignore")
            except OSError:
                ok = False
        if not ok and download:
            try:
                data = _fetch(url)
            except Exception as exc:  # noqa: BLE001 - recorded
                missing.append(f"{name}: download failed: {exc}")
                continue
            if marker not in data.decode("utf-8", errors="ignore"):
                missing.append(f"{name}: downloaded but the "
                               f"{marker!r} marker is missing — "
                               "refusing a wrong file")
                continue
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
            ok = True
        files[name] = {"path": str(target), "cached": ok,
                       "bytes": target.stat().st_size if ok else 0}
        if not ok:
            missing.append(f"{name}: not cached")
    return {"dir": str(base), "files": files,
            "complete": not missing, "missing": missing}


def _png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def _budget_ms() -> int:
    return max(500, env_int("NM_VISUALS_3D_CHROMIUM_BUDGET_MS",
                            DEFAULT_BUDGET_MS))


def _timeout_s() -> float:
    return max(10.0, float(env_int("NM_VISUALS_3D_CHROMIUM_TIMEOUT_S",
                                   120)))


def _local_page(spec: dict[str, Any], port: int) -> str:
    """The three.js page rewritten for the loopback render.

    The import map + UMD script tags point at the served vendor
    dir instead of the CDNs, and the CSP meta allows the loopback
    origin instead of the CDN hosts. Everything else is the page
    ``three_scene_page`` generates — the same builder, the same
    scene.
    """
    from ..media.motion_rungs import (
        MOTION_CDN,
        MOTION_CSP,
        three_scene_page,
    )

    page = three_scene_page(
        {"camera": spec["camera"], "background": spec["background"],
         "objects": spec["objects"]},
        title=spec.get("title") or "Devon 3D scene")
    base = f"http://127.0.0.1:{port}/vendor/"
    page = page.replace(MOTION_CDN["three"]["url"], base + "three.module.js")
    page = page.replace(_ADDONS_CDN, base)
    page = page.replace(MOTION_CDN["quarks-core"]["url"],
                        base + "quarks.core.esm.js")
    page = page.replace(MOTION_CDN["three-quarks"]["url"],
                        base + "three.quarks.esm.js")
    page = page.replace(MOTION_CDN["tweakpane"]["url"],
                        base + "tweakpane.min.js")
    page = page.replace(MOTION_CSP, _LOCAL_CSP)
    return page


def render_scene_chromium(spec: dict[str, Any], path: str, *,
                          size: tuple[int, int] = (1280, 720),
                          binary: str | Path | None = None,
                          budget_ms: int | None = None,
                          timeout_s: float | None = None,
                          home: str | Path | None = None
                          ) -> dict[str, Any]:
    """A 3D scene spec → a PNG via headless Chromium; the record.

    Self-provisions the pinned motion scripts into the vendor
    cache, serves the rewritten page over loopback, screenshots
    it with ``chrome-headless-shell --screenshot`` (no window,
    software WebGL), and verifies the PNG signature +
    dimensions. Raises :class:`Chromium3DError` when the binary
    is missing, the scripts cannot be fetched or found cached,
    the process fails, or no valid PNG appears — never a fake
    image. The record names the binary and ``deterministic:
    False``.
    """
    from .spec import SceneSpecError, validate_scene_spec

    # Accept both a visuals scene spec (kind='scene') and a bare
    # motion-rungs scene spec (camera/background/objects, no kind)
    # — the brain composes either; the validator normalises.
    if isinstance(spec, dict) and "kind" not in spec:
        spec = {"kind": "scene", "title": str(spec.get("title", "")),
                "camera": spec.get("camera") or {},
                "background": spec.get("background", "#101018"),
                "objects": spec.get("objects") or []}
    try:
        validated = validate_scene_spec(spec)
    except SceneSpecError as exc:
        raise Chromium3DError(f"chromium 3D: {exc}") from None
    if validated["kind"] != "scene":
        raise Chromium3DError(
            "chromium 3D: only kind='scene' renders here — "
            f"got {validated['kind']!r}")
    exe = Path(binary) if binary else find_chromium_binary()
    if exe is None or not exe.is_file():
        raise Chromium3DError(
            "chromium 3D: no Chromium binary found — "
            + probe_chromium()["reason"])
    width, height = int(size[0]), int(size[1])
    if width <= 0 or height <= 0:
        raise Chromium3DError(
            f"chromium 3D: size must be positive, got {size!r}")
    budget = (budget_ms if budget_ms is not None else _budget_ms())
    timeout = (timeout_s if timeout_s is not None else _timeout_s())
    vendor = ensure_motion_vendor(home)
    if not vendor["complete"]:
        raise Chromium3DError(
            "chromium 3D: the pinned motion scripts are not cached "
            f"and could not be downloaded ({vendor['dir']}): "
            + "; ".join(vendor["missing"]))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="visuals-chromium3d-") as tmp:
        root = Path(tmp)
        (root / "vendor").mkdir()
        cache = Path(vendor["dir"])
        for _url, name, _marker in _VENDOR_FILES:
            src = cache / name
            dst = root / "vendor" / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(root))
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            (root / "scene.html").write_text(
                _local_page(validated, port), encoding="utf-8")
            cmd = [str(exe), "--headless", "--no-sandbox",
                   "--use-angle=swiftshader",
                   "--enable-unsafe-swiftshader",
                   "--hide-scrollbars",
                   f"--screenshot={target}",
                   f"--window-size={width},{height}",
                   f"--virtual-time-budget={int(budget)}",
                   f"http://127.0.0.1:{port}/scene.html"]
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise Chromium3DError(
                    f"chromium 3D: screenshot timed out after "
                    f"{timeout}s (binary {exe})") from exc
        finally:
            server.shutdown()
            server.server_close()
    if not target.is_file():
        raise Chromium3DError(
            "chromium 3D: the browser exited without writing a "
            f"screenshot (exit {proc.returncode}; stderr "
            f"{proc.stderr.strip()[-300:]})")
    data = target.read_bytes()
    dims = _png_dimensions(data)
    if dims is None:
        raise Chromium3DError(
            "chromium 3D: the screenshot is not a valid PNG")
    if dims != (width, height):
        raise Chromium3DError(
            f"chromium 3D: screenshot is {dims}, asked for "
            f"{(width, height)}")
    return {
        "engine": "chromium",
        "path": str(target),
        "size": [width, height],
        "binary": str(exe),
        "budget_ms": int(budget),
        "vendor_dir": str(vendor["dir"]),
        "objects": [
            {"index": i, "type": obj["type"], "color": obj["color"],
             "position": list(obj["position"]), "size": obj["size"],
             "visible": None, "pixels": None,
             "mean_depth": None, "box_px": None, "box": None}
            for i, obj in enumerate(validated["objects"])
        ],
        "notes": ["the Chromium rung screenshots the live three.js "
                  "page from a loopback server with the pinned "
                  "scripts served locally — spin/particles animate, "
                  "so re-renders are not pixel-identical"],
        "deterministic": False,
    }


def chromium_budget_ms() -> int:
    """The effective virtual-time budget (env-overridable)."""
    return _budget_ms()
