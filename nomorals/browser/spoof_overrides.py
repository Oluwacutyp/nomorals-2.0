"""CDP-layer spoof overrides for Devon's browser (P3/P4).

Init-script overrides for ``navigator.platform``,
``navigator.webdriver``, the WebGL debug-renderer strings, and
an audio-context noise shim. These are ADOPTED-WITH-CAVEAT:

- The alignment itself is real (a Windows UA with a Linux
  ``navigator.platform`` is the cheapest fingerprint tell there
  is, and Playwright's ``user_agent`` does not change the
  platform — pattern test T4 proved it).
- The caveat is honest and must stay attached: engine-level
  patches (Moltskin ``0010`` disabling ``EnableAutomation
  Controlled`` in Blink; Cabin doing it in C++) are NOT
  portable to Devon's Playwright layer, and JS-hook overrides
  are detectable by ``toString``/getter probes. These are
  CDP-layer approximations, NOT engine spoofing. Full
  engine-level WebGL/audio spoofing is REJECTED (it needs a
  Chromium fork, ~100 GB C++ build — the wrong fight for a
  Playwright layer; the module's own honest-scope note already
  says this).

Rules:
- Every override is OFF by default; a profile opts in per flag
  (``spoof_platform``, ``spoof_webgl``, ``spoof_audio``).
- The P2 audit reports each override's residual surface by
  name when it leaks (``fingerprint_audit``), so an override
  that stops working is visible, never silently trusted.
- Font pinning (P9) is NOT faked with a JS shim — it needs
  engine support Playwright cannot give; it is recorded as a
  known residual in the audit instead.
"""

from __future__ import annotations

__all__ = [
    "audio_shim_js",
    "platform_override_js",
    "spoof_scripts",
    "webdriver_override_js",
    "webgl_override_js",
]

#: Marker every script carries, so a page dump (or the audit)
#: can tell an approximation from a real value.
_APPROX_NOTE = "CDP-layer approximation, detectable by getter probes"


def platform_override_js(platform: str) -> str:
    """``navigator.platform`` override for the preset's platform.

    Playwright's ``user_agent`` leaves ``navigator.platform`` at
    the host value ("Linux x86_64" on this VM) — the T4 leak.
    """
    platform = (platform or "").strip() or "Win32"
    safe = platform.replace("\\", "\\\\").replace("'", "\\'")
    return (
        "(function(){try{Object.defineProperty(navigator,'platform',"
        f"{{get:()=>'{safe}'}});}}catch(e){{}}}})();"
        f"/* {_APPROX_NOTE}: platform */"
    )


def webdriver_override_js() -> str:
    """``navigator.webdriver`` -> false.

    The service's own stealth script already hides this
    (:mod:`service`); this is Devon's labelled copy for
    profiles that launch outside the service path. Same
    caveat: a getter probe can see the override.
    """
    return (
        "(function(){try{Object.defineProperty(navigator,'webdriver',"
        "{get:()=>false});}catch(e){}})();"
        f"/* {_APPROX_NOTE}: webdriver */"
    )


def webgl_override_js(vendor: str, renderer: str) -> str:
    """WebGL ``WEBGL_debug_renderer_info`` string override.

    Overrides ``getParameter`` for the unmasked vendor/renderer
    constants only, on both ``webgl`` and ``webgl2`` contexts.
    Everything else about the context (extensions, limits,
    shader precision) still reports the real GPU — that is the
    residual the audit names.
    """
    vendor = (vendor or "").strip()
    renderer = (renderer or "").strip()
    safe_v = vendor.replace("\\", "\\\\").replace("'", "\\'")
    safe_r = renderer.replace("\\", "\\\\").replace("'", "\\'")
    return (
        "(function(){"
        "const V='" + safe_v + "',R='" + safe_r + "';"
        "function wrap(proto){if(!proto)return;"
        "const orig=proto.getParameter;"
        "proto.getParameter=function(p){"
        "try{const ext=this.getExtension('WEBGL_debug_renderer_info');"
        "if(ext){if(p===ext.UNMASKED_VENDOR_WEBGL)return V;"
        "if(p===ext.UNMASKED_RENDERER_WEBGL)return R;}}catch(e){}"
        "return orig.call(this,p);};}"
        "wrap(WebGLRenderingContext&&WebGLRenderingContext.prototype);"
        "wrap(WebGL2RenderingContext&&WebGL2RenderingContext.prototype);"
        "})();"
        f"/* {_APPROX_NOTE}: webgl renderer strings */"
    )


def audio_shim_js(seed: int) -> str:
    """Deterministic noise shim for ``OfflineAudioContext``.

    Perturbs ``getChannelData`` output by a seeded +/-1 LSB on
    a sparse subset of samples, so two profiles do not return
    identical audio fingerprints. It does NOT change what the
    user hears (offline context only, LSB-level). Same caveat
    as the rest of this module: an ``AudioContext``-level
    fingerprint (dynamics compressor curve, sample-rate
    quirks) is engine behaviour and is NOT spoofed here.
    """
    seed = int(seed) % (2**31)
    return (
        "(function(){"
        f"const SEED={seed};"
        "function h32(n){let h=(SEED^Math.imul(n,374761393))|0;"
        "h=Math.imul(h^(h>>>13),1274126177);h^=h>>>16;"
        "return (h>>>0)/4294967296;}"
        "const _get=AudioBuffer.prototype.getChannelData;"
        "AudioBuffer.prototype.getChannelData=function(ch){"
        "const data=_get.call(this,ch);"
        # Return a noised COPY: the live buffer is never mutated,
        # so repeated reads are identical (the T1 lesson).
        "const out=new Float32Array(data.length);"
        "for(let i=0;i<data.length;i++){"
        "const r=h32(i);"
        "out[i]=data[i]+((r<0.02)?((r<0.01)?-1:1)/32768:0);}"
        "return out;};"
        "})();"
        f"/* {_APPROX_NOTE}: audio shim */"
    )


def spoof_scripts(
    *,
    platform: str = "",
    spoof_platform: bool = False,
    webgl_vendor: str | None = None,
    webgl_renderer: str | None = None,
    spoof_webgl: bool = False,
    audio_seed: int = 0,
    spoof_audio: bool = False,
) -> list[str]:
    """The enabled override scripts for one profile launch.

    Empty by default — every override is opt-in, because each
    one is a detectable approximation and a profile that does
    not need it should not wear it.
    """
    scripts: list[str] = []
    if spoof_platform and platform:
        scripts.append(platform_override_js(platform))
    if spoof_webgl and webgl_vendor and webgl_renderer:
        scripts.append(webgl_override_js(webgl_vendor, webgl_renderer))
    if spoof_audio:
        scripts.append(audio_shim_js(audio_seed))
    return scripts
