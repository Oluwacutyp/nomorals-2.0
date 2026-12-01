"""HTML scenes for the code-video backend — the Anthropic shape.

A scene is ``{"html": ..., "seek": ..., "title": ...}``: a real page with
a ``window.__devon_seek(t)`` hook, rendered frame by frame through a
live headless-Chromium tab (:mod:`nomorals.media.videogen.codegen`).
Every pixel on the page is a pure function of ``t`` — no CSS
animations, no clocks — so a re-render produces the same frames, and
the seek hook is the only thing that moves.

The builders here are the three formats from
:mod:`nomorals.media.videogen.formats` as real pages — the same
compositions the design builders produce as explainer dicts, painted
as HTML instead. The page carries no external resources: everything
is inline, so a render never waits on a network.
"""
from __future__ import annotations

import html as _html
import math
from typing import Any

from .codegen import DEFAULT_SEEK_JS

__all__ = ["headline_html", "map_route_html", "teardown_html"]

#: The accent the seek bar paints (matches the test's pixel band).
ACCENT = "#ff2e88"


def headline_html(headline: str, lines: Any = None, *,
                  duration: float = 5.0,
                  accent: str = ACCENT,
                  highlight: int = 0) -> dict[str, Any]:
    """A newspaper headline as an HTML scene.

    ``headline`` is the boxed line; ``lines`` are the sub-lines, each
    revealed in turn as ``t`` crosses its reveal time. ``highlight``
    indexes into ``[headline, *lines]`` — the highlighted sub-line
    carries the accent border (index 0 is the headline itself, already
    the big line). The progress bar grows with ``t / duration``.
    ``duration`` is baked into the page's seek hook (the render must
    be called with the same length).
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
    try:
        hl = int(highlight)
    except (TypeError, ValueError):
        hl = 0
    if not 0 <= hl < len(extra) + 1:
        hl = 0
    dur = max(0.5, float(duration))
    subs = "".join(
        f'<p class="sub{" hl" if i + 1 == hl else ""}" id="sub{i}" '
        f'style="opacity:0">{_html.escape(t)}</p>'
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
  .sub.hl {{ color: #ffffff; border-left: 8px solid {accent};
            padding-left: 16px; }}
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


def map_route_html(stops: Any, *, duration: float = 5.0,
                   accent: str = ACCENT) -> dict[str, Any]:
    """A route drawing itself as an HTML scene.

    ``stops`` is the already-parsed list of place names (at least
    two — the parsing lives in
    :func:`nomorals.media.videogen.formats._parse_stops`). The route
    track grows with ``t``; each stop node appears as the track
    reaches it, and each leg label appears with its destination stop.
    ``duration`` is baked into the page's seek hook (the render must
    be called with the same length).
    """
    if isinstance(stops, str):
        names = [s.strip() for s in stops.split(",") if s.strip()]
    elif isinstance(stops, (list, tuple)):
        names = [str(s).strip() for s in stops if str(s).strip()]
    else:
        names = []
    if len(names) < 2:
        raise ValueError(
            "map_route_html needs at least two stops — got "
            f"{names!r}")
    n = len(names)
    dur = max(0.5, float(duration))
    # Node i sits at 8% + 84% * i / (n - 1) along the track, and
    # appears when the track reaches it; leg i (node i -> i+1)
    # appears with its destination node.
    nodes = "".join(
        f'<div class="node" id="node{i}" style="left:{8.0 + 84.0 * i / (n - 1):.2f}%;'
        f'opacity:0"><span>{_html.escape(name)}</span></div>'
        for i, name in enumerate(names))
    legs = "".join(
        f'<div class="leg" id="leg{i}" style="left:'
        f'{8.0 + 84.0 * (i + 0.5) / (n - 1):.2f}%;opacity:0">'
        f'{_html.escape(names[i])} &rarr; {_html.escape(names[i + 1])}</div>'
        for i in range(n - 1))
    reveal = "[" + ", ".join(
        f"{(i + 1) / (n + 1):.3f}" for i in range(n)) + "]"
    leg_reveal = "[" + ", ".join(
        f"{(i + 2) / (n + 1):.3f}" for i in range(n - 1)) + "]"
    title = " → ".join(names)
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #0a0a0e; color: #f5f5f5; width: 100vw; height: 100vh;
         font-family: sans-serif; padding: 7% 8%; position: relative; }}
  .mast {{ font-size: 22px; letter-spacing: 4px; color: #8a8a96;
          text-transform: uppercase; }}
  h1 {{ font-size: 64px; line-height: 1.05; letter-spacing: -1px;
       margin-top: 28px; }}
  #track {{ position: absolute; left: 8%; top: 48%; width: 84%; height: 6px;
           background: #2a2a33; }}
  #drawn {{ position: absolute; left: 8%; top: 48%; width: 0px; height: 6px;
           background: {accent}; }}
  .node {{ position: absolute; top: 48%; width: 28px; height: 28px;
          margin: -11px 0 0 -14px; border-radius: 50%;
          background: #0a0a0e; border: 4px solid {accent}; }}
  .node span {{ position: absolute; top: 34px; left: 50%; transform:
               translateX(-50%); font-size: 26px; color: #f5f5f5;
               white-space: nowrap; }}
  .leg {{ position: absolute; top: 40%; transform: translateX(-50%);
         font-size: 22px; color: #8a8a96; white-space: nowrap; }}
  #bar {{ position: absolute; left: 8%; bottom: 7%; height: 16px;
        width: 0px; background: {accent}; }}
  #clock {{ position: absolute; right: 8%; bottom: 6%; font-size: 22px;
          color: #8a8a96; }}
</style></head><body>
  <div class="mast">Devon &mdash; code video</div>
  <h1>{_html.escape(title)}</h1>
  <div id="track"></div><div id="drawn"></div>
  {nodes}
  {legs}
  <div id="bar"></div><div id="clock">0.00s</div>
  <script>
    const REVEAL = {reveal};
    const LEGS = {leg_reveal};
    window.__devon_seek = (t) => {{
      const p = Math.min(1, Math.max(0, t / {dur}));
      document.getElementById('bar').style.width = (p * 70).toFixed(1) + 'vw';
      document.getElementById('drawn').style.width = (p * 84).toFixed(1) + 'vw';
      document.getElementById('clock').textContent = t.toFixed(2) + 's';
      REVEAL.forEach((at, i) => {{
        document.getElementById('node' + i).style.opacity =
          (p >= at) ? '1' : '0';
      }});
      LEGS.forEach((at, i) => {{
        document.getElementById('leg' + i).style.opacity =
          (p >= at) ? '1' : '0';
      }});
    }};
  </script>
</body></html>"""
    return {"title": title, "html": page, "seek": DEFAULT_SEEK_JS}


def teardown_html(thing: str, parts: Any, *, duration: float = 5.0,
                  accent: str = ACCENT) -> dict[str, Any]:
    """An exploded parts diagram as an HTML scene.

    ``thing`` is the object being taken apart; ``parts`` is the
    already-parsed list of part names (assembly order). Each numbered
    part appears in turn as ``t`` crosses its reveal time, in the
    same grid the design builder lays out (columns =
    ceil(sqrt(n))). ``duration`` is baked into the page's seek hook
    (the render must be called with the same length).
    """
    name = (thing or "").strip()
    if not name:
        raise ValueError(
            "teardown_html needs a non-empty 'thing' to take apart")
    if isinstance(parts, str):
        items = [s.strip() for s in parts.split(",") if s.strip()]
    elif isinstance(parts, (list, tuple)):
        items = [str(s).strip() for s in parts if str(s).strip()]
    else:
        items = []
    if not items:
        raise ValueError(
            f"teardown_html needs 'parts' — a non-empty list of part "
            f"names for {name!r}")
    m = len(items)
    cols = max(1, math.ceil(math.sqrt(m)))
    dur = max(0.5, float(duration))
    boxes = "".join(
        f'<div class="part" id="part{i}" style="opacity:0">'
        f'<span class="num">{i + 1}</span>'
        f'<span class="label">{_html.escape(part)}</span></div>'
        for i, part in enumerate(items))
    reveal = "[" + ", ".join(
        f"{(i + 1) / (m + 1):.3f}" for i in range(m)) + "]"
    title = f"{name} — teardown"
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #0a0a0e; color: #f5f5f5; width: 100vw; height: 100vh;
         font-family: sans-serif; padding: 7% 8%; position: relative; }}
  .mast {{ font-size: 22px; letter-spacing: 4px; color: #8a8a96;
          text-transform: uppercase; }}
  h1 {{ font-size: 64px; line-height: 1.05; letter-spacing: -1px;
       margin-top: 28px; }}
  #grid {{ display: grid; grid-template-columns: repeat({cols}, 1fr);
          gap: 24px; margin-top: 40px; }}
  .part {{ border: 3px solid {accent}; border-radius: 12px;
          padding: 28px 24px; text-align: center; }}
  .part .num {{ display: block; font-size: 44px; color: {accent}; }}
  .part .label {{ display: block; font-size: 30px; margin-top: 8px; }}
  #bar {{ position: absolute; left: 8%; bottom: 7%; height: 16px;
        width: 0px; background: {accent}; }}
  #clock {{ position: absolute; right: 8%; bottom: 6%; font-size: 22px;
          color: #8a8a96; }}
</style></head><body>
  <div class="mast">Devon &mdash; code video</div>
  <h1>{_html.escape(title)}</h1>
  <div id="grid">{boxes}</div>
  <div id="bar"></div><div id="clock">0.00s</div>
  <script>
    const REVEAL = {reveal};
    window.__devon_seek = (t) => {{
      const p = Math.min(1, Math.max(0, t / {dur}));
      document.getElementById('bar').style.width = (p * 70).toFixed(1) + 'vw';
      document.getElementById('clock').textContent = t.toFixed(2) + 's';
      REVEAL.forEach((at, i) => {{
        document.getElementById('part' + i).style.opacity =
          (p >= at) ? '1' : '0';
      }});
    }};
  </script>
</body></html>"""
    return {"title": title, "html": page, "seek": DEFAULT_SEEK_JS}
