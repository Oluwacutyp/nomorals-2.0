"""Lyric video — the production-team pipeline.

HTML/canvas department — the same scene as a web page that
plays in any browser and captures to video with headless
Chromium.
"""

from __future__ import annotations

import json
from pathlib import Path

from .common import JobContext, LyricScript


class HtmlCanvasDept:
    """The same scene as an HTML/canvas page.

    The scene (gradient + performer + timed lyrics) is authored as
    HTML + JavaScript canvas animation — the web's own motion
    language — so it plays in any browser and can be captured to
    video with headless Chromium on the user's box (``chromium
    --headless --screenshot`` per frame, or a canvas-capture
    recorder).  Capture is NOT available in this Linux cell (no
    browser automation for the subagent), so this backend returns
    the scene file and says so — the scene is real, the capture
    step is the documented next step, not a silent gap.
    """

    @staticmethod
    def scene_html(job: JobContext, script: LyricScript,
                   out_path: str, *, duration_s: float) -> str:
        words = [{"text": w.text, "start": round(w.start, 3),
                  "end": round(w.end, 3)} for w in script.words]
        payload = json.dumps({"title": script.title,
                              "artist": script.artist,
                              "words": words,
                              "duration": duration_s,
                              "lighting": job.lighting})
        html = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Lyric video — __TITLE__</title>
<style>html,body{margin:0;padding:0;background:#0b0014;overflow:hidden}
canvas{display:block;width:100vw;height:100vh}</style></head>
<body><canvas id="c"></canvas>
<script>
const DATA = __PAYLOAD__;
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
function fit(){ cv.width = innerWidth; cv.height = innerHeight; }
addEventListener('resize', fit); fit();
let t0 = null;
function frame(ts){
  if (t0 === null) t0 = ts;
  const t = (ts - t0) / 1000;
  const W = cv.width, H = cv.height;
  const g = ctx.createLinearGradient(0, 0, 0, H);
  const pulse = 0.5 + 0.5 * Math.sin(t * 0.35);
  g.addColorStop(0, '#0b0014');
  g.addColorStop(1, '#ff2e88');
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  ctx.globalAlpha = 0.25 + 0.2 * pulse;
  ctx.fillStyle = '#ff2e88';
  ctx.beginPath(); ctx.arc(W*0.5, H*0.4, H*0.18*(1+0.1*Math.sin(t)), 0, 7); ctx.fill();
  ctx.globalAlpha = 1;
  // Active words, karaoke style.
  const active = DATA.words.filter(w => t >= w.start && t < w.end);
  const coming = DATA.words.filter(w => w.start > t).slice(0, 6);
  const show = active.concat(coming).slice(0, 6);
  ctx.textAlign = 'center';
  ctx.font = 'bold ' + Math.round(H*0.045) + 'px sans-serif';
  let y = H*0.62;
  show.forEach((w, i) => {
    ctx.fillStyle = i < active.length ? '#ffd60a' : '#ffffff';
    ctx.fillText(w.text, W/2, y);
    y += H*0.06;
  });
  if (t < DATA.duration) requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script></body></html>
""".replace("__TITLE__", script.title).replace("__PAYLOAD__", payload)
        Path(out_path).write_text(html, encoding="utf-8")
        return out_path
