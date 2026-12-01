"""HTML scenes for the code-video backend — the Anthropic shape.

A scene is ``{"html": ..., "seek": ..., "title": ...}``: a real page with
a ``window.__devon_seek(t)`` hook, rendered frame by frame through a
live headless-Chromium tab (:mod:`nomorals.media.videogen.codegen`).
Every pixel on the page is a pure function of ``t`` — no CSS
animations, no clocks — so a re-render produces the same frames, and
the seek hook is the only thing that moves.

The builders here are the /headline format as HTML (the newspaper
push-in from :mod:`nomorals.media.videogen.formats`, whose builders
produce explainer design dicts — this is the same composition, as a
real page). The page carries no external resources: everything is
inline, so a render never waits on a network.
"""
from __future__ import annotations

import html as _html
from typing import Any

from .codegen import DEFAULT_SEEK_JS

__all__ = ["headline_html"]

#: The accent the seek bar paints (matches the test's pixel band).
ACCENT = "#ff2e88"


def headline_html(headline: str, lines: Any = None, *,
                  duration: float = 5.0,
                  accent: str = ACCENT) -> dict[str, Any]:
    """A newspaper headline as an HTML scene.

    ``headline`` is the boxed line; ``lines`` are the sub-lines, each
    revealed in turn as ``t`` crosses its reveal time. The progress bar
    grows with ``t / duration``. ``duration`` is baked into the page's
    seek hook (the render must be called with the same length).
    """
    head = (headline or "").strip()
    if not head:
        raise ValueError("headline_html needs a non-empty headline")
    if lines is None:
        extra: list[str] = []
    elif isinstance(lines, str):
        extra = [s.strip() for s in lines.split("|") if s.strip()]
    else:
        extra = [str(s).strip() for s in lines if str(s).strip()]
    dur = max(0.5, float(duration))
    subs = "".join(
        f'<p class="sub" id="sub{i}" style="opacity:0">{_html.escape(t)}</p>'
        for i, t in enumerate(extra))
    reveal = "[" + ", ".join(
        f"{(i + 1) / (len(extra) + 1):.3f}" for i in range(len(extra))) + "]"
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #0a0a0e; color: #f5f5f5; width: 100vw; height: 100vh;
         font-family: sans-serif; padding: 7% 8%; position: relative; }}
  .mast {{ font-size: 22px; letter-spacing: 4px; color: #8a8a96;
          text-transform: uppercase; }}
  h1 {{ font-size: 84px; line-height: 1.02; letter-spacing: -2px;
       margin-top: 28px; }}
  .sub {{ font-size: 30px; color: #b9b9c4; margin-top: 20px; }}
  #bar {{ position: absolute; left: 8%; bottom: 7%; height: 16px;
        width: 0px; background: {accent}; }}
  #clock {{ position: absolute; right: 8%; bottom: 6%; font-size: 22px;
          color: #8a8a96; }}
</style></head><body>
  <div class="mast">Devon &mdash; code video</div>
  <h1>{_html.escape(head)}</h1>
  {subs}
  <div id="bar"></div><div id="clock">0.00s</div>
  <script>
    const REVEAL = {reveal};
    window.__devon_seek = (t) => {{
      const p = Math.min(1, Math.max(0, t / {dur}));
      document.getElementById('bar').style.width = (p * 70).toFixed(1) + 'vw';
      document.getElementById('clock').textContent = t.toFixed(2) + 's';
      REVEAL.forEach((at, i) => {{
        document.getElementById('sub' + i).style.opacity =
          (p >= at) ? '1' : '0';
      }});
    }};
  </script>
</body></html>"""
    return {"title": head, "html": page, "seek": DEFAULT_SEEK_JS}
