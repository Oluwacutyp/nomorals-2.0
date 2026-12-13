"""Deterministic, edge-aware canvas noise for Devon's browser (P1).

Replaces the old mulberry32 running-PRNG noise (``canvas_noise_js``
in ``devon_browser`` before this round). That implementation had
one proven defect (pattern test T1, 2026-12-13): repeated
``getImageData`` on the SAME untouched canvas returned different
hashes, because the PRNG advanced on every read — a real browser
never changes pixels between two reads of an untouched canvas.
It also perturbed solid fills (74 pixels changed inside a solid
green block), where Moltskin's approach preserves them.

The new noise (same public name, :func:`canvas_noise_js`):

- Each pixel's perturbation is a PURE FUNCTION of
  ``(seed, x, y)`` — an integer hash, no running state — so the
  same canvas reads back identically within a page, across
  reloads, and across restarts of the same profile, while a
  different seed reads back differently.
- Noise applies ONLY where the pixel's neighbourhood is
  non-uniform (an edge or gradient): solid fills are untouched,
  exactly as Moltskin's ``0003`` preserves them.
- ``toDataURL`` never mutates the live canvas: it draws into an
  offscreen copy, noises the copy, and returns the copy's URL.
  (The old override called ``putImageData`` with noise into the
  visible canvas, so the page itself could see its drawing
  change.)

What this is NOT: it does not forge a device. It only makes
this profile's canvas read-back stable for itself and distinct
from other profiles' — the classic canvas-fingerprint tell.
"""

from __future__ import annotations

__all__ = ["canvas_noise_js"]


def canvas_noise_js(seed: int) -> str:
    """Seeded, deterministic, edge-aware canvas-noise init script.

    ``seed`` is the profile's canvas seed (``int``). The returned
    script is deterministic for the seed: same seed = same
    script, different seed = a different script.
    """
    seed = int(seed) % (2**31)
    return (
        "(function(){"
        f"const SEED={seed};"
        # Pure function of (seed, x, y): no running state, so a
        # read can never change the next read.
        "function h32(x,y){let h=(SEED^Math.imul(x,374761393)"
        "^Math.imul(y,668265263))|0;"
        "h=Math.imul(h^(h>>>13),1274126177);h^=h>>>16;"
        "return (h>>>0)/4294967296;}"
        "function noise(img,x0,y0){const d=img.data,w=img.width,"
        "h=img.height;"
        "for(let py=0;py<h;py++){for(let px=0;px<w;px++){"
        "const i=(py*w+px)*4;"
        # Edge test against the right neighbour in the RAW image:
        # a solid fill has zero difference, so it is never touched.
        "const j=(py*w+Math.min(px+1,w-1))*4;"
        "const edge=Math.abs(d[i]-d[j])+Math.abs(d[i+1]-d[j+1])"
        "+Math.abs(d[i+2]-d[j+2]);"
        "if(edge>0){const r=h32(x0+px,y0+py);"
        "if(r<0.5){d[i]=Math.max(0,Math.min(255,"
        "d[i]+(r<0.25?-1:1)));}}}}"
        "return img;}"
        "const _get=CanvasRenderingContext2D.prototype.getImageData;"
        "CanvasRenderingContext2D.prototype.getImageData="
        "function(x,y,w,h){"
        "return noise(_get.call(this,x,y,w,h),x,y);};"
        "const _url=HTMLCanvasElement.prototype.toDataURL;"
        "HTMLCanvasElement.prototype.toDataURL=function(){"
        # Noise a COPY, never the live canvas.
        "const tmp=document.createElement('canvas');"
        "tmp.width=this.width;tmp.height=this.height;"
        "const tctx=tmp.getContext('2d');"
        "if(!tctx){return _url.apply(this,arguments);}"
        "try{tctx.drawImage(this,0,0);"
        "const img=_get.call(tctx,0,0,tmp.width,tmp.height);"
        "tctx.putImageData(noise(img,0,0),0,0);"
        "return _url.apply(tmp,arguments);}"
        "catch(e){return _url.apply(this,arguments);}"
        "};"
        "})();"
    )
