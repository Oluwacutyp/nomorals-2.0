#!/usr/bin/env node
// performer_frames.mjs — the Node renderer for code-driven video.
//
// One language doing what it is good at: JavaScript computes the
// procedural visuals (plasma background + parametric singer figure)
// frame by frame and streams raw RGB24 frames to stdout; ffmpeg (the
// other language in the pipeline) encodes them and burns the lyrics
// in with drawtext.  No video model, no canvas library, no GPU —
// pure arithmetic, deterministic per (t, amplitude).
//
// Usage:
//   node performer_frames.mjs <width> <height> <fps> <duration_s> <envelope.json>
//
// envelope.json: {"envelope": [0..1 per 0.1s], "beats": [seconds...]}
// The script writes raw RGB24 frames (w*h*3 bytes each) to stdout.

import fs from "node:fs";

const [w, h, fps, duration] = process.argv.slice(2, 6).map(Number);
const envPath = process.argv[6];
const env = JSON.parse(fs.readFileSync(envPath, "utf8"));
const envelope = env.envelope || [];
const beats = env.beats || [];

const out = process.stdout;
const frame = Buffer.alloc(w * h * 3);

function ampAt(t) {
  const i = Math.floor(t * 10);
  return (i >= 0 && i < envelope.length) ? envelope[i] : 0.4;
}

function beatPhase(t) {
  if (!beats.length) return (t * 1.6) % 1;
  let prev = 0, next = beats[beats.length - 1] || t + 1;
  for (const b of beats) {
    if (b <= t) prev = b;
    else { next = b; break; }
  }
  return Math.max(0, Math.min(1, (t - prev) / Math.max(0.05, next - prev)));
}

// Two-bone IK (law of cosines), same math as the Python performer.
function ik2(ax, ay, tx, ty, l1, l2, bend) {
  let dx = tx - ax, dy = ty - ay;
  let dist = Math.min(Math.hypot(dx, dy), l1 + l2 - 1e-6) || 1e-6;
  const a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist);
  const hh = Math.sqrt(Math.max(0, l1 * l1 - a * a));
  const ux = dx / dist, uy = dy / dist;
  return [ax + ux * a - uy * hh * bend, ay + uy * a + ux * hh * bend];
}

function drawLine(x0, y0, x1, y1, r, g, b, thick) {
  const steps = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0)));
  const rad = thick / 2;
  for (let s = 0; s <= steps; s++) {
    const cx = x0 + ((x1 - x0) * s) / steps;
    const cy = y0 + ((y1 - y0) * s) / steps;
    const x0i = Math.max(0, Math.floor(cx - rad)), x1i = Math.min(w - 1, Math.ceil(cx + rad));
    const y0i = Math.max(0, Math.floor(cy - rad)), y1i = Math.min(h - 1, Math.ceil(cy + rad));
    for (let y = y0i; y <= y1i; y++) {
      for (let x = x0i; x <= x1i; x++) {
        if (Math.hypot(x - cx, y - cy) <= rad) {
          const o = (y * w + x) * 3;
          frame[o] = r; frame[o + 1] = g; frame[o + 2] = b;
        }
      }
    }
  }
}

function drawDisc(cx, cy, rad, r, g, b) {
  const x0 = Math.max(0, Math.floor(cx - rad)), x1 = Math.min(w - 1, Math.ceil(cx + rad));
  const y0 = Math.max(0, Math.floor(cy - rad)), y1 = Math.min(h - 1, Math.ceil(cy + rad));
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      if (Math.hypot(x - cx, y - cy) <= rad) {
        const o = (y * w + x) * 3;
        frame[o] = r; frame[o + 1] = g; frame[o + 2] = b;
      }
    }
  }
}

const n = Math.max(1, Math.round(duration * fps));
const unit = h / 100;
for (let i = 0; i < n; i++) {
  const t = i / fps;
  const amp = ampAt(t);
  const phase = beatPhase(t);
  // Plasma background (same field as the GLSL shader, evaluated in JS).
  const tt = t * 0.35;
  for (let y = 0; y < h; y++) {
    const v = y / h;
    for (let x = 0; x < w; x++) {
      const u = x / w;
      const px = (u - 0.5) * (w / h), py = v - 0.5;
      const wv = Math.sin(px * 3 + tt) + Math.sin(py * 4 - tt * 1.3) + Math.sin((px + py) * 5 + tt * 0.7);
      let field = 0.5 + 0.5 * Math.sin(wv);
      field = Math.max(0, Math.min(1, field * (0.85 + 0.45 * amp)));
      const cr = Math.round(11 + (255 - 11) * v * 0.4 + 255 * field * 0.35 * v);
      const cg = Math.round(0 + (46 - 0) * v * 0.4 + 46 * field * 0.35 * v);
      const cb = Math.round(20 + (136 - 20) * v * 0.4 + 136 * field * 0.35 * v);
      const o = (y * w + x) * 3;
      frame[o] = Math.min(255, cr); frame[o + 1] = Math.min(255, cg); frame[o + 2] = Math.min(255, cb);
    }
  }
  // Parametric singer (white silhouette, IK arms, beat bounce).
  const cx = w / 2;
  const floorY = h * 0.86;
  const bounce = amp * 1.6 * unit * Math.max(0, Math.sin(phase * Math.PI));
  const sway = Math.sin(t * 0.6) * 2 * unit;
  const hipY = floorY - 34 * unit + bounce;
  const shX = cx + sway, shY = hipY - 26 * unit;
  const headCy = shY - 11 * unit, headR = 7.5 * unit;
  const upper = 13 * unit, fore = 12 * unit;
  const lift = 0.35 + 0.65 * amp;
  const handX = shX + 8 * unit, handY = headCy + 2 * unit - lift * 3 * unit;
  const [elX, elY] = ik2(shX, shY, handX, handY, upper, fore, 1);
  const freeTx = shX - 18 * unit - amp * 4 * unit;
  const freeTy = shY + 20 * unit + Math.sin(t * 1.3) * 3 * unit;
  const [fElX, fElY] = ik2(shX, shY, freeTx, freeTy, upper, fore, -1);
  const lw = Math.max(3, Math.round(2.2 * unit));
  drawLine(cx, hipY, cx - 8 * unit + sway * 0.5, floorY, 255, 255, 255, lw);
  drawLine(cx, hipY, cx + 8 * unit + sway * 0.5, floorY, 255, 255, 255, lw);
  drawLine(cx, hipY, shX, shY, 255, 255, 255, lw);
  drawLine(shX, shY, elX, elY, 255, 255, 255, lw);
  drawLine(elX, elY, handX, handY, 255, 255, 255, lw);
  drawLine(shX, shY, fElX, fElY, 255, 255, 255, lw);
  drawLine(fElX, fElY, freeTx, freeTy, 255, 255, 255, lw);
  drawDisc(shX, headCy, headR, 255, 255, 255);
  drawDisc(handX, handY, 1.6 * unit, 255, 255, 255);
  out.write(frame);
}
