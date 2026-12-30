#!/usr/bin/env node
/**
 * whatsapp-voip.mjs — lazy baileys-voip media leg for Devon's Baileys bridge.
 *
 * Current upstream (checked 2026-12-29, baileys.wiki/calls/overview,
 * docs updated 2026-12-27): `baileys-voip` plugs into an existing Baileys
 * socket (>= 7.2; this bridge pins @whiskeysockets/baileys 7.3.1 — note
 * baileys-voip's peer is the UNSCOPED `baileys` package, so install must
 * alias/resolve that, verify at install time) and adds 1:1 + group voice
 * AND video in/out, call links, mute/reactions. Media is whatsapp-rust
 * WASM (signaling, SRTP/RTP/RTCP, STUN, MLow+Opus, H.264); Node needs
 * `node-datachannel` for the relay and ffmpeg (+libx264 for video) for
 * anything but raw PCM. API follows @discordjs/voice:
 *   const calls = createCallManager(sock)
 *   calls.on('incoming', offer => offer.accept())
 *   calls.place(jid) / calls.placeGroupCall(...) / calls.joinCallLink(l)
 *   call.hangup() (alias destroy), call.subscribe(player),
 *   call.receiver.subscribe(jid) -> raw PCM stream
 *   StreamType.Raw = s16le mono 16 kHz.
 *
 * This module is the bridge-side leg ONLY, lazy and honest:
 *  - Nothing is imported, installed or dialed at bridge startup. The
 *    package loads on the first call_* verb, and only when the owner
 *    set NM_BRIDGE_VOIP=baileys-voip. Without that, every verb refuses
 *    in words ("not installed / not enabled") — a faked call is a lie.
 *  - One call manager per socket; a reconnect (new socket identity)
 *    builds a fresh manager, per upstream guidance.
 *  - Exactly-once: call_place dedupes on req.dedupe_key (or call_id),
 *    answer/hangup on a known call are idempotent, PCM only flows
 *    into a connecting/active call.
 *  - PCM contract with Python (nomorals/social/chat/calldesk.py):
 *    s16le mono 16 kHz, 60 ms frames = 960 samples = 1920 bytes,
 *    base64 on the JSON-lines wire, bounded pump (drop oldest —
 *    stale live audio is worthless).
 *
 * Protocol (python -> bridge):
 *   {"id","cmd":"call_status"}
 *   {"id","cmd":"call_place","to":"<jid>","video":false,
 *    "dedupe_key":"..."}            (group: "to":"<group jid>")
 *   {"id","cmd":"call_answer","call_id":"...","video":true,
 *    "video_source":"<owner clip path>"}  (fake-video auto-answer:
 *    the clip is looped by our ffmpeg H.264 frame pump below and
 *    played into the call as Annex-B Constrained Baseline;
 *    call_place takes the same video_source. Optional
 *    video_width/video_height/video_fps/video_bitrate override the
 *    640x360@15 / 600kbit defaults. A missing clip or missing
 *    video factories refuse BEFORE dial/accept — never faked.)
 *   {"id","cmd":"call_reject","call_id":"...","from":"<jid>"}
 *   {"id","cmd":"call_hangup","call_id":"..."}
 *   {"id","cmd":"call_pcm","call_id":"...","pcm_b64":"<s16le 16k>"}
 *   {"id","cmd":"call_directive","call_id":"...",
 *    "directives":[{mouth_open,mouth_width,blink,head_dx,...}]}
 *    (talkthrough only: per-frame lip-sync warp directives from
 *    nomorals/media/director/talkthrough.py, consumed one per
 *    decoded frame; bounded queue, drop-oldest)
 * Protocol (bridge -> python, broadcast):
 *   {"type":"call_incoming","call_id","from","video","group","ts"}
 *   {"type":"call_state","call_id","state","video","group","ts"}
 *   {"type":"call_pcm_in","call_id","from","pcm_b64",
 *    "sample_rate":16000,"frame_ms":60,"ts"}
 *   {"type":"call_video_error","call_id","error","ts"}  (ffmpeg pump
 *    died mid-call; the call itself is left to the owner/desk)
 * (call_offer from stock Baileys signaling still broadcasts as before;
 *  call_incoming is the voip leg's answerable offer.)
 *
 * Fake-leg tests inject loadVoip; importing this module opens nothing.
 */

import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { PassThrough } from 'node:stream';

export const SAMPLE_RATE = 16000;
export const FRAME_MS = 60;
export const FRAME_BYTES = (SAMPLE_RATE * FRAME_MS / 1000) * 2; // 1920
export const MAX_PCM_BYTES = FRAME_BYTES * 100; // 6s per envelope cap
export const VOIP_VERBS = new Set([
  'call_status', 'call_place', 'call_answer', 'call_reject',
  'call_hangup', 'call_pcm', 'call_directive',
]);

const TERMINAL = new Set(['ended', 'rejected', 'missed', 'failed',
  'destroyed', 'disconnected']);

/** Split a PCM buffer into whole 60ms frames; tail bytes are kept
 *  by the caller (partial frame never ships half a sample pair). */
export function framePcm(buf) {
  const frames = [];
  let off = 0;
  while (off + FRAME_BYTES <= buf.length) {
    frames.push(buf.subarray(off, off + FRAME_BYTES));
    off += FRAME_BYTES;
  }
  return { frames, rest: buf.subarray(off) };
}

/** Bounded PCM pump: drop-oldest overflow, exact frame accounting. */
export class PcmPump {
  constructor(capacityFrames = 50) { // 3s at 60ms, mirrors calldesk.py
    this.capacity = capacityFrames;
    this.queue = [];
    this.dropped = 0;
    this.rest = Buffer.alloc(0);
  }
  push(buf) {
    const joined = this.rest.length ? Buffer.concat([this.rest, buf]) : buf;
    const { frames, rest } = framePcm(joined);
    this.rest = Buffer.from(rest);
    for (const f of frames) {
      if (this.queue.length >= this.capacity) {
        this.queue.shift();
        this.dropped += 1;
      }
      this.queue.push(Buffer.from(f));
    }
    return frames.length;
  }
  pull() { return this.queue.shift() || null; }
  get size() { return this.queue.length; }
}

export function decodePcmB64(b64) {
  if (typeof b64 !== 'string' || !b64) throw new Error('call_pcm needs pcm_b64');
  const buf = Buffer.from(b64, 'base64');
  if (!buf.length || buf.length % 2) {
    throw new Error('pcm_b64 must decode to s16le samples (even byte count)');
  }
  if (buf.length > MAX_PCM_BYTES) {
    throw new Error(`pcm_b64 too large: ${buf.length} > ${MAX_PCM_BYTES} bytes (6s cap)`);
  }
  return buf;
}

// --- ffmpeg H.264 frame pump: fakecall clip loop ---------------------
// Upstream (baileys.wiki calls/video, checked 2026-12-29): video is
// H.264 Constrained Baseline (avc1.42E01F) Annex-B; a VideoPlayer plays
// VideoResources, and VideoStreamType.H264 passes an already-baseline
// Annex-B stream through untouched. We run ffmpeg ourselves (instead
// of createVideoResource's Arbitrary leg) so the loop, pacing and
// failure surface are ours and fake-runner testable: -stream_loop -1
// loops the owner's clip forever, -re paces it in real time, libx264
// baseline/zerolatency encodes, stdout is the Annex-B pump stream.
// Clip audio is NOT carried (-an): call audio is the 16kHz PCM leg.

export const VIDEO_DEFAULTS = { width: 640, height: 360, fps: 15,
  bitrate: 600000 };

export function videoSpec(req = {}) {
  const spec = {
    width: Number(req.video_width ?? VIDEO_DEFAULTS.width),
    height: Number(req.video_height ?? VIDEO_DEFAULTS.height),
    fps: Number(req.video_fps ?? VIDEO_DEFAULTS.fps),
    bitrate: Number(req.video_bitrate ?? VIDEO_DEFAULTS.bitrate),
  };
  for (const k of ['width', 'height']) {
    if (!Number.isInteger(spec[k]) || spec[k] < 16 || spec[k] > 1920
        || spec[k] % 2) {
      throw new Error(`video_${k} must be an even integer 16..1920`);
    }
  }
  if (!Number.isInteger(spec.fps) || spec.fps < 1 || spec.fps > 30) {
    throw new Error('video_fps must be an integer 1..30');
  }
  if (!Number.isInteger(spec.bitrate) || spec.bitrate < 50000
      || spec.bitrate > 4000000) {
    throw new Error('video_bitrate must be an integer 50000..4000000');
  }
  return spec;
}

/** Fakecall playback plan off the wire, re-clamped bridge-side
 *  (never trust the envelope): speed 0.25..2, mode loop|once|
 *  talkthrough, timed end seconds. Talkthrough loops the base clip
 *  with NO clip audio (-an always: Devon's voice is the PCM leg;
 *  lip-sync warp directives arrive via call_directive and are
 *  consumed per decoded frame by createTalkthroughPump). */
export function playbackPlan(req = {}) {
  const raw = (req && typeof req === 'object' && req.playback
    && typeof req.playback === 'object') ? req.playback : {};
  let speed = Number(raw.speed ?? 1);
  if (!Number.isFinite(speed)) speed = 1;
  speed = Math.min(2, Math.max(0.25, speed));
  let mode = String(raw.mode || 'loop').toLowerCase();
  if (!['loop', 'once', 'talkthrough'].includes(mode)) mode = 'loop';
  const talkthrough = !!raw.talkthrough || mode === 'talkthrough';
  if (talkthrough) mode = 'talkthrough';
  const secs = (v) => {
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? Math.min(n, 3600) : 0;
  };
  const durationS = secs(raw.duration_s);
  const hangupAfterS = secs(raw.hangup_after_s) || durationS;
  return { speed, mode, talkthrough, duration_s: durationS,
    hangup_after_s: hangupAfterS };
}

export function buildFfmpegLoopArgs(clip, spec = VIDEO_DEFAULTS,
  playback = null) {
  const path = String(clip || '').trim();
  if (!path || path.includes('\0')) {
    throw new Error('fakecall clip path is empty');
  }
  const { width, height, fps, bitrate } = videoSpec({
    video_width: spec.width, video_height: spec.height,
    video_fps: spec.fps, video_bitrate: spec.bitrate });
  const plan = playbackPlan({ playback: playback || {} });
  // once: play to the exact end (no stream_loop) — ffmpeg then
  // exits cleanly and the pump reports call_video_ended, which
  // hangs the call up. loop/talkthrough: loop forever. A timed
  // end caps output with -t either way. Speed is setpts on video;
  // clip audio never rides (-an), so no atempo leg to drift.
  const input = plan.mode === 'once'
    ? ['-re', '-i', path]
    : ['-stream_loop', '-1', '-re', '-i', path];
  const cap = plan.hangup_after_s > 0
    ? ['-t', String(plan.hangup_after_s)] : [];
  const speedFilter = plan.speed !== 1
    ? `setpts=PTS/${plan.speed},` : '';
  return [
    '-hide_banner', '-loglevel', 'error',
    ...input,
    '-an', ...cap,
    '-vf', speedFilter
      + `scale=${width}:${height}:force_original_aspect_ratio=decrease,`
      + `pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2,fps=${fps},`
      + 'format=yuv420p',
    '-c:v', 'libx264', '-profile:v', 'baseline', '-level', '3.1',
    '-preset', 'veryfast', '-tune', 'zerolatency',
    '-b:v', String(bitrate), '-maxrate', String(bitrate),
    '-bufsize', String(bitrate),
    '-g', String(fps * 2), '-keyint_min', String(fps * 2),
    '-sc_threshold', '0',
    '-f', 'h264', 'pipe:1',
  ];
}


// --- talkthrough directive pump: per-frame stdin plan -----------------
// Devon's voice (Python director leg) emits one warp directive per
// video frame. The bridge consumes them here, for real pixels:
//   ffmpeg decode clip (loop/speed/cap, scale/pad/fps) -> raw RGB24
//   -> JS warp per directive (mouth stretch/width, blink, head shift;
//      same regions/math as talkthrough.py warp_frame)
//   -> ffmpeg encode stdin rawvideo -> libx264 baseline Annex-B.
// No directive queued for a frame: the last directive is reused
// (underrun counted, never a frozen/guessed new pose); queue is
// bounded drop-oldest — stale lip-sync is worthless.

export const DIRECTIVE_QUEUE_MAX = 90; // 6s at 15fps
const VISEMES = new Set(['silence', 'closed', 'round', 'open',
  'wide', 'sibilant']);
const clamp = (v, lo, hi, dflt) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : dflt;
};

export function normalizeDirective(raw = {}) {
  const d = (raw && typeof raw === 'object') ? raw : {};
  return {
    t: clamp(d.t, 0, 86400, 0),
    viseme: VISEMES.has(String(d.viseme || '')) ? String(d.viseme)
      : 'silence',
    mouth_open: clamp(d.mouth_open, 0, 1, 0),
    mouth_width: clamp(d.mouth_width, 0.5, 1.6, 1),
    mouth_round: clamp(d.mouth_round, 0, 1, 0),
    jaw_drop: clamp(d.jaw_drop, 0, 0.1, 0),
    brow_lift: clamp(d.brow_lift, 0, 1, 0),
    head_dx: clamp(d.head_dx, -0.05, 0.05, 0),
    head_dy: clamp(d.head_dy, -0.05, 0.05, 0),
    blink: clamp(d.blink, 0, 1, 0),
    speaking: !!d.speaking,
  };
}

const MOUTH = [0.38, 0.62, 0.62, 0.78]; // x0 y0 x1 y1, mirrors .py
const EYES = [0.30, 0.34, 0.70, 0.46];

/** Warp one raw RGB24 frame by one directive (port of warp_frame). */
export function warpRgb24Frame(frame, width, height, rawDirective) {
  const d = normalizeDirective(rawDirective);
  const need = width * height * 3;
  if (!Buffer.isBuffer(frame) || frame.length < need) {
    throw new Error(`rgb24 frame too small: ${frame?.length} < ${need}`);
  }
  const src = frame.subarray(0, need);
  const out = Buffer.alloc(need);
  const dx = Math.round(d.head_dx * width);
  const dy = Math.round((d.head_dy + d.jaw_drop * 0.3) * height);
  const mx0 = Math.floor(MOUTH[0] * width);
  const my0 = Math.floor(MOUTH[1] * height);
  const mx1 = Math.floor(MOUTH[2] * width);
  const my1 = Math.floor(MOUTH[3] * height);
  const ex0 = Math.floor(EYES[0] * width);
  const ey0 = Math.floor(EYES[1] * height);
  const ex1 = Math.floor(EYES[2] * width);
  const ey1 = Math.floor(EYES[3] * height);
  const stretch = 1 + d.mouth_open * 0.9;
  const clampI = (v, hi) => Math.min(hi, Math.max(0, v));
  for (let y = 0; y < height; y += 1) {
    let sy = clampI(y - dy, height - 1);
    if (y >= my0 && y < my1 && stretch > 1) {
      sy = clampI(Math.floor(my0 + (y - my0) / stretch) - dy,
        height - 1);
    }
    if (y >= ey0 && y < ey1 && d.blink > 0.05) {
      const centre = Math.floor((ey0 + ey1) / 2);
      sy = clampI(Math.floor(centre + (y - centre)
        * (1 - d.blink * 0.85)) - dy, height - 1);
    }
    const rowOut = y * width * 3;
    const rowSrc = sy * width * 3;
    for (let x = 0; x < width; x += 1) {
      let sx = x - dx;
      if (x >= mx0 && x < mx1 && d.mouth_width !== 1) {
        const centreX = (mx0 + mx1) / 2;
        sx = Math.floor(centreX + (x - centreX) / d.mouth_width) - dx;
      }
      sx = clampI(sx, width - 1);
      const o = rowOut + x * 3;
      const sIdx = rowSrc + sx * 3;
      out[o] = src[sIdx]; out[o + 1] = src[sIdx + 1];
      out[o + 2] = src[sIdx + 2];
    }
  }
  return out;
}

export function buildFfmpegDecodeArgs(clip, spec = VIDEO_DEFAULTS,
  playback = null) {
  const path = String(clip || '').trim();
  if (!path || path.includes('\0')) {
    throw new Error('fakecall clip path is empty');
  }
  const { width, height, fps } = videoSpec({
    video_width: spec.width, video_height: spec.height,
    video_fps: spec.fps, video_bitrate: spec.bitrate });
  const plan = playbackPlan({ playback: playback || {} });
  const cap = plan.hangup_after_s > 0
    ? ['-t', String(plan.hangup_after_s)] : [];
  const speedFilter = plan.speed !== 1 ? `setpts=PTS/${plan.speed},` : '';
  return [
    '-hide_banner', '-loglevel', 'error',
    '-stream_loop', '-1', '-re', '-i', path,
    '-an', ...cap,
    '-vf', speedFilter
      + `scale=${width}:${height}:force_original_aspect_ratio=decrease,`
      + `pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2,fps=${fps},`
      + 'format=rgb24',
    '-f', 'rawvideo', 'pipe:1',
  ];
}

export function buildFfmpegEncodeArgs(spec = VIDEO_DEFAULTS) {
  const { width, height, fps, bitrate } = videoSpec({
    video_width: spec.width, video_height: spec.height,
    video_fps: spec.fps, video_bitrate: spec.bitrate });
  return [
    '-hide_banner', '-loglevel', 'error',
    '-f', 'rawvideo', '-pix_fmt', 'rgb24',
    '-s', `${width}x${height}`, '-r', String(fps), '-i', 'pipe:0',
    '-an', '-vf', 'format=yuv420p',
    '-c:v', 'libx264', '-profile:v', 'baseline', '-level', '3.1',
    '-preset', 'veryfast', '-tune', 'zerolatency',
    '-b:v', String(bitrate), '-maxrate', String(bitrate),
    '-bufsize', String(bitrate),
    '-g', String(fps * 2), '-keyint_min', String(fps * 2),
    '-sc_threshold', '0',
    '-f', 'h264', 'pipe:1',
  ];
}

/** Two-child talkthrough pump: decode -> warp per directive ->
 *  encode stdin. Same surface as createClipLoopPump plus
 *  pushDirectives()/stats. Fake-runner testable; stop idempotent. */
export function createTalkthroughPump({
  clip, spec = VIDEO_DEFAULTS, playback = null, env = process.env,
  spawnRunner = spawn, onError = () => {}, onEnded = () => {},
  log = () => {},
} = {}) {
  const plan = playbackPlan({ playback: { ...(playback || {}),
    talkthrough: true } });
  const checked = videoSpec({ video_width: spec.width,
    video_height: spec.height, video_fps: spec.fps,
    video_bitrate: spec.bitrate });
  const decodeArgs = buildFfmpegDecodeArgs(clip, checked, plan);
  const encodeArgs = buildFfmpegEncodeArgs(checked);
  const ffmpeg = String(env.FFMPEG_PATH || 'ffmpeg').trim() || 'ffmpeg';
  const frameBytes = checked.width * checked.height * 3;
  const stream = new PassThrough();
  const queue = [];
  let last = normalizeDirective({});
  let decode = null; let encode = null;
  let stopped = false; let failed = false; let bytes = 0;
  let pending = Buffer.alloc(0);
  const stats = { frames_in: 0, frames_out: 0,
    directives_consumed: 0, directives_dropped: 0, underruns: 0 };
  let stderrTail = '';

  function pushDirectives(list) {
    const items = Array.isArray(list) ? list : [list];
    let accepted = 0; let dropped = 0;
    for (const item of items) {
      if (!item || typeof item !== 'object') { dropped += 1; continue; }
      if (queue.length >= DIRECTIVE_QUEUE_MAX) {
        queue.shift(); dropped += 1; stats.directives_dropped += 1;
      }
      queue.push(normalizeDirective(item));
      accepted += 1;
    }
    return { accepted, dropped, queued: queue.length };
  }

  function fail(msg) {
    if (stopped || failed) return;
    failed = true;
    log(msg); onError(msg);
    try { decode?.kill?.('SIGTERM'); } catch { /* gone */ }
    try { encode?.kill?.('SIGTERM'); } catch { /* gone */ }
    stream.end();
  }

  function onFrames(chunk) {
    pending = pending.length ? Buffer.concat([pending, chunk]) : chunk;
    while (pending.length >= frameBytes && !stopped && !failed) {
      const frame = pending.subarray(0, frameBytes);
      pending = pending.subarray(frameBytes);
      stats.frames_in += 1;
      if (queue.length) {
        last = queue.shift();
        stats.directives_consumed += 1;
      } else {
        stats.underruns += 1; // reuse last pose, counted honestly
      }
      const warped = warpRgb24Frame(frame, checked.width,
        checked.height, last);
      stats.frames_out += 1;
      if (!encode.stdin.write(warped)) {
        decode.stdout.pause?.();
        encode.stdin.once?.('drain', () => decode?.stdout?.resume?.());
      }
    }
  }

  function start() {
    if (decode) return stream;
    decode = spawnRunner(ffmpeg, decodeArgs,
      { stdio: ['ignore', 'pipe', 'pipe'] });
    encode = spawnRunner(ffmpeg, encodeArgs,
      { stdio: ['pipe', 'pipe', 'pipe'] });
    decode.stdout?.on('data', (c) => onFrames(
      Buffer.isBuffer(c) ? c : Buffer.from(c)));
    encode.stdout?.on('data', (chunk) => {
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      bytes += buf.length;
      if (!stream.write(buf)) {
        encode.stdout.pause?.();
        stream.once('drain', () => encode?.stdout?.resume?.());
      }
    });
    for (const [name, child] of [['decode', decode],
      ['encode', encode]]) {
      child.stderr?.on('data', (c) => {
        stderrTail = (stderrTail + String(c)).slice(-2000);
      });
      child.on?.('error', (e) => fail(
        `ffmpeg talkthrough ${name} failed to start (${ffmpeg}): `
        + `${e?.message || e} — install ffmpeg with libx264 or set `
        + 'FFMPEG_PATH'));
      child.on?.('exit', (code, signal) => {
        if (stopped || failed) return;
        if (code === 0 && !signal) {
          if (name === 'decode') {
            encode.stdin.end?.(); // cap hit: flush encoder, then end
            return;
          }
          log('ffmpeg talkthrough pump ended cleanly');
          onEnded(plan);
          try { decode?.kill?.('SIGTERM'); } catch { /* gone */ }
          stream.end();
          return;
        }
        fail(`ffmpeg talkthrough ${name} exited code=${code} `
          + `signal=${signal}`
          + (stderrTail.trim()
            ? `: ${stderrTail.trim().slice(-500)}` : ''));
      });
    }
    encode.stdin?.on?.('error', () => {}); // EPIPE handled by exit
    return stream;
  }

  function stop() {
    if (stopped) return;
    stopped = true;
    try { encode?.stdin?.end?.(); } catch { /* gone */ }
    try { decode?.kill?.('SIGTERM'); } catch { /* gone */ }
    try { encode?.kill?.('SIGTERM'); } catch { /* gone */ }
    stream.end();
  }
  return { stream, start, stop, args: decodeArgs, decodeArgs,
    encodeArgs, ffmpeg, playback: plan, talkthrough: true,
    pushDirectives,
    get stats() { return { ...stats, queued: queue.length }; },
    get bytes() { return bytes; },
    get running() { return !!decode && !stopped && !failed; } };
}

/** One ffmpeg child looping a clip into an Annex-B PassThrough.
 *  spawnRunner is injectable (fake runner in tests); nothing runs
 *  until start(). stop() is idempotent. Unexpected exit ends the
 *  stream and reports via onError — no restart storm, no fake frames. */
export function createClipLoopPump({
  clip, spec = VIDEO_DEFAULTS, playback = null, env = process.env,
  spawnRunner = spawn, onError = () => {}, onEnded = () => {},
  log = () => {},
} = {}) {
  const plan = playbackPlan({ playback: playback || {} });
  if (plan.talkthrough) {
    return createTalkthroughPump({ clip, spec, playback: plan, env,
      spawnRunner, onError, onEnded, log });
  }
  const args = buildFfmpegLoopArgs(clip, spec, plan);
  const ffmpeg = String(env.FFMPEG_PATH || 'ffmpeg').trim() || 'ffmpeg';
  const stream = new PassThrough();
  let child = null;
  let stopped = false;
  let bytes = 0;
  let stderrTail = '';
  function start() {
    if (child) return stream;
    child = spawnRunner(ffmpeg, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    child.stdout?.on('data', (chunk) => {
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      bytes += buf.length;
      if (!stream.write(buf)) { // backpressure: pause ffmpeg, not memory
        child.stdout.pause?.();
        stream.once('drain', () => child?.stdout?.resume?.());
      }
    });
    child.stderr?.on('data', (chunk) => {
      stderrTail = (stderrTail + String(chunk)).slice(-2000);
    });
    child.on?.('error', (e) => {
      if (stopped) return;
      const msg = `ffmpeg fakecall pump failed to start (${ffmpeg}): `
        + `${e?.message || e} — install ffmpeg with libx264 or set FFMPEG_PATH`;
      log(msg);
      onError(msg);
      stream.end();
    });
    child.on?.('exit', (code, signal) => {
      if (stopped) return;
      if (code === 0 && !signal) {
        // Clean end: mode once played to the exact end (or the
        // timed cap hit). That is the plan working, not an error:
        // report ended so Python hangs the call up exactly once.
        log(`ffmpeg fakecall pump ended cleanly (mode ${plan.mode})`);
        onEnded(plan);
        stream.end();
        return;
      }
      const msg = `ffmpeg fakecall pump exited code=${code} signal=${signal}`
        + (stderrTail.trim() ? `: ${stderrTail.trim().slice(-500)}` : '');
      log(msg);
      onError(msg);
      stream.end();
    });
    return stream;
  }
  function stop() {
    if (stopped) return;
    stopped = true;
    try { child?.kill?.('SIGTERM'); } catch { /* already gone */ }
    stream.end();
  }
  return { stream, start, stop, args, ffmpeg, playback: plan,
    talkthrough: false,
    get bytes() { return bytes; },
    get running() { return !!child && !stopped; } };
}

const normState = (s) => String(s || '').toLowerCase();

export function createVoipLeg({
  getSocket, broadcast, reply, log = () => {},
  env = process.env,
  loadVoip = () => import('baileys-voip'),
  spawnRunner = spawn,
  fileExists = existsSync,
} = {}) {
  let manager = null;
  let managerSocket = null;
  let voip = null;
  let loadError = '';
  const offers = new Map();   // call_id -> {offer, from, video, group}
  const calls = new Map();    // call_id -> {call, state, pump, sink, player}
  const placed = new Map();   // dedupe_key -> call_id (bounded below)

  const enabled = () =>
    String(env.NM_BRIDGE_VOIP || '').trim().toLowerCase() === 'baileys-voip';

  function status() {
    return {
      available: enabled() && !loadError,
      leg: enabled() ? 'baileys-voip' : '',
      loaded: !!manager,
      live_calls: [...calls.values()].filter((c) => !TERMINAL.has(c.state)).length,
      pending_offers: offers.size,
      video_pumps: [...calls.values()].filter((c) => c.videoPump?.running).length,
      directive_pumps: [...calls.values()]
        .filter((c) => c.videoPump?.talkthrough && c.videoPump?.running)
        .length,
      video_defaults: { ...VIDEO_DEFAULTS },
      sample_rate: SAMPLE_RATE, frame_ms: FRAME_MS, frame_bytes: FRAME_BYTES,
      note: !enabled()
        ? 'bridge voip leg not enabled — install baileys-voip + node-datachannel '
          + '(ffmpeg/libx264 for video) in the bridge and set '
          + 'NM_BRIDGE_VOIP=baileys-voip; until then calls cannot dial '
          + 'and nothing is faked'
        : loadError
          ? `baileys-voip failed to load: ${loadError}`
          : manager
            ? 'baileys-voip manager live on current socket'
            : 'baileys-voip enabled; loads lazily on first call verb',
    };
  }

  async function ensureManager() {
    if (!enabled()) throw new Error(status().note);
    const sock = getSocket();
    if (!sock) throw new Error('whatsapp not connected yet');
    if (manager && managerSocket === sock) return manager;
    if (!voip) {
      try {
        voip = await loadVoip();
      } catch (e) {
        loadError = String(e?.message || e);
        throw new Error(
          `baileys-voip not loadable (${loadError}) — install it plus `
          + 'node-datachannel in bridge/ (peer is unscoped `baileys` '
          + '>=7.2; this bridge pins @whiskeysockets/baileys 7.3.1, '
          + 'alias at install) and restart the bridge');
      }
      if (typeof voip?.createCallManager !== 'function') {
        loadError = 'package has no createCallManager export';
        throw new Error(`baileys-voip surface unexpected: ${loadError}`);
      }
    }
    manager = voip.createCallManager(sock);
    managerSocket = sock;
    loadError = '';
    manager.on?.('incoming', (offer) => {
      const callId = String(offer?.id || offer?.callId || '');
      if (!callId || offers.has(callId) || calls.has(callId)) return;
      const row = {
        offer,
        from: String(offer?.from || offer?.peer || offer?.chatId || ''),
        video: !!offer?.video || !!offer?.isVideo,
        group: !!offer?.group || !!offer?.isGroup,
      };
      offers.set(callId, row);
      broadcast({ type: 'call_incoming', call_id: callId, from: row.from,
        video: row.video, group: row.group, ts: Date.now() });
    });
    log('voip leg: baileys-voip manager created (lazy load)');
    return manager;
  }

  function trackCall(callId, call, meta = {}) {
    const row = calls.get(callId) || {
      call, state: 'connecting', pump: new PcmPump(),
      sink: null, player: null, ...meta,
    };
    row.call = call;
    calls.set(callId, row);
    const onState = (s) => {
      const state = normState(typeof s === 'string' ? s : s?.status || call?.status);
      if (!state || state === row.state) return;
      row.state = state;
      broadcast({ type: 'call_state', call_id: callId, state,
        video: !!row.video, group: !!row.group, ts: Date.now() });
      if (TERMINAL.has(state)) {
        offers.delete(callId); row.sink?.end?.();
        row.videoPump?.stop(); row.videoPlayer?.stop?.();
      }
    };
    call?.on?.('stateChange', onState);
    call?.on?.('status', onState);
    // Inbound PCM: receiver stream per peer -> framed base64 north.
    try {
      const peer = meta.from || call?.peer || '';
      const stream = call?.receiver?.subscribe?.(peer);
      if (stream?.on) {
        const pump = new PcmPump();
        stream.on('data', (chunk) => {
          pump.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
          let f;
          while ((f = pump.pull())) {
            broadcast({ type: 'call_pcm_in', call_id: callId, from: peer,
              pcm_b64: f.toString('base64'), sample_rate: SAMPLE_RATE,
              frame_ms: FRAME_MS, ts: Date.now() });
          }
        });
      }
    } catch (e) { log('voip receiver subscribe failed:', e?.message || e); }
    return row;
  }

  /** Preflight a fakecall clip BEFORE dial/accept: factories present,
   *  spec sane, clip on disk. Returns null when no clip was asked. */
  function videoPlan(req) {
    const clip = String(req.video_source || '').trim();
    if (!clip) return null;
    if (typeof voip?.createVideoPlayer !== 'function'
        || typeof voip?.createVideoResource !== 'function') {
      throw new Error('baileys-voip video player/resource factories '
        + 'unavailable — cannot stream the fakecall clip, refusing '
        + 'instead of answering with no video');
    }
    const spec = videoSpec(req);
    if (!fileExists(clip)) {
      throw new Error(`fakecall clip not found on bridge host: ${clip}`);
    }
    return { clip, spec, playback: playbackPlan(req) };
  }

  /** Start the ffmpeg loop pump into the call's video player. */
  function startVideo(callId, row, plan) {
    if (!plan) return;
    const pump = createClipLoopPump({
      clip: plan.clip, spec: plan.spec, playback: plan.playback,
      env, spawnRunner, log,
      onError: (error) => broadcast({ type: 'call_video_error',
        call_id: callId, error, ts: Date.now() }),
      onEnded: (played) => broadcast({ type: 'call_video_ended',
        call_id: callId, mode: played.mode, speed: played.speed,
        talkthrough: played.talkthrough, ts: Date.now() }),
    });
    row.playback = plan.playback;
    row.videoPump = pump;
    row.videoPlayer = voip.createVideoPlayer();
    row.call.subscribe?.(row.videoPlayer);
    const inputType = voip.VideoStreamType?.H264 ?? 'h264';
    row.videoPlayer.play(voip.createVideoResource(pump.start(), {
      width: plan.spec.width, height: plan.spec.height,
      fps: plan.spec.fps, bitrate: plan.spec.bitrate, inputType,
      metadata: { fakecall_clip: plan.clip },
    }));
  }

  async function place(req) {
    const to = String(req.to || req.jid || req.chat || '').trim();
    if (!to) throw new Error('call_place needs "to" (peer or group jid)');
    const dedupe = String(req.dedupe_key || req.call_id || '').trim();
    if (dedupe && placed.has(dedupe)) {
      const callId = placed.get(dedupe);
      return { ok: true, call_id: callId, duplicate: true,
        state: calls.get(callId)?.state || 'unknown' };
    }
    const mgr = await ensureManager();
    const plan = videoPlan(req); // refuse before dialing, never fake
    const video = !!req.video || !!plan;
    const group = to.endsWith('@g.us');
    const call = group && typeof mgr.placeGroupCall === 'function'
      ? await mgr.placeGroupCall(to, { video })
      : await mgr.place(to, { video });
    const callId = String(call?.id || call?.callId || dedupe || '');
    if (!callId) throw new Error('baileys-voip place returned no call id');
    const row = trackCall(callId, call, { from: to, video, group,
      videoSource: String(req.video_source || '') });
    try {
      startVideo(callId, row, plan);
    } catch (e) {
      await (call.hangup?.() ?? call.destroy?.());
      row.state = 'failed';
      throw e;
    }
    if (dedupe) {
      placed.set(dedupe, callId);
      if (placed.size > 256) placed.delete(placed.keys().next().value);
    }
    return { ok: true, call_id: callId, state: calls.get(callId).state,
      video, group, playback: plan?.playback || null };
  }

  async function answer(req) {
    const callId = String(req.call_id || '').trim();
    if (!callId) throw new Error('call_answer needs call_id');
    const existing = calls.get(callId);
    if (existing && !TERMINAL.has(existing.state)) {
      return { ok: true, call_id: callId, duplicate: true, state: existing.state };
    }
    await ensureManager();
    const plan = videoPlan(req); // refuse before answering, never fake
    const row = offers.get(callId);
    if (!row) throw new Error(`no pending offer for call ${callId} (already answered, rejected or expired)`);
    const call = await row.offer.accept({
      video: !!req.video || row.video || !!plan });
    offers.delete(callId);
    const tracked = trackCall(callId, call, { from: row.from,
      video: row.video || !!plan, group: row.group,
      videoSource: String(req.video_source || '') });
    try {
      startVideo(callId, tracked, plan);
    } catch (e) {
      await (call.hangup?.() ?? call.destroy?.());
      tracked.state = 'failed';
      throw e;
    }
    return { ok: true, call_id: callId, state: calls.get(callId).state,
      video_source: String(req.video_source || ''),
      playback: plan?.playback || null };
  }

  async function reject(req) {
    const callId = String(req.call_id || '').trim();
    if (!callId) throw new Error('call_reject needs call_id');
    const row = offers.get(callId);
    if (row?.offer?.reject) await row.offer.reject();
    else {
      // Stock Baileys reject works with no voip leg installed —
      // anticall must never depend on the media package.
      const sock = getSocket();
      const from = String(req.from || row?.from || '').trim();
      if (!sock?.rejectCall || !from) {
        throw new Error('call_reject needs the caller jid in "from" when no voip offer is held');
      }
      await sock.rejectCall(callId, from);
    }
    offers.delete(callId);
    const tracked = calls.get(callId);
    if (tracked) {
      tracked.state = 'rejected';
      tracked.videoPump?.stop(); tracked.videoPlayer?.stop?.();
    }
    broadcast({ type: 'call_state', call_id: callId, state: 'rejected', ts: Date.now() });
    return { ok: true, call_id: callId, state: 'rejected' };
  }

  async function hangup(req) {
    const callId = String(req.call_id || '').trim();
    if (!callId) throw new Error('call_hangup needs call_id');
    const row = calls.get(callId);
    if (!row) {
      if (offers.has(callId)) return reject(req);
      return { ok: true, call_id: callId, duplicate: true, state: 'ended' };
    }
    if (!TERMINAL.has(row.state)) {
      row.videoPump?.stop(); row.videoPlayer?.stop?.();
      await (row.call.hangup?.() ?? row.call.destroy?.());
      row.state = 'ended';
      row.sink?.end?.();
      broadcast({ type: 'call_state', call_id: callId, state: 'ended', ts: Date.now() });
    }
    return { ok: true, call_id: callId, state: row.state };
  }

  async function pcm(req) {
    const callId = String(req.call_id || '').trim();
    const row = calls.get(callId);
    if (!row || TERMINAL.has(row.state)) {
      throw new Error(`call_pcm: no live call ${callId || '(missing call_id)'}`);
    }
    const buf = decodePcmB64(req.pcm_b64);
    const frames = row.pump.push(buf);
    if (!row.sink) {
      // Outbound PCM sink: PassThrough -> raw resource -> player.
      if (typeof voip?.createAudioPlayer !== 'function'
          || typeof voip?.createAudioResource !== 'function') {
        throw new Error('baileys-voip audio player/resource factories unavailable');
      }
      row.sink = new PassThrough();
      row.player = voip.createAudioPlayer();
      row.call.subscribe?.(row.player);
      const raw = voip.StreamType?.Raw;
      row.player.play(voip.createAudioResource(row.sink,
        raw ? { inputType: raw } : undefined));
    }
    let f; let sent = 0;
    while ((f = row.pump.pull())) { row.sink.write(f); sent += 1; }
    return { ok: true, call_id: callId, frames, sent,
      dropped: row.pump.dropped, buffered_bytes: row.pump.rest.length };
  }

  async function directive(req) {
    const callId = String(req.call_id || '').trim();
    const row = calls.get(callId);
    if (!row || TERMINAL.has(row.state)) {
      throw new Error(`call_directive: no live call ${callId || '(missing call_id)'}`);
    }
    if (!row.videoPump?.talkthrough
        || typeof row.videoPump.pushDirectives !== 'function') {
      throw new Error('call_directive: call has no talkthrough pump '
        + '(answer/place with playback mode talkthrough first)');
    }
    const list = Array.isArray(req.directives) ? req.directives
      : req.directive ? [req.directive] : [];
    if (!list.length) {
      throw new Error('call_directive needs directives: [...]');
    }
    const out = row.videoPump.pushDirectives(list.slice(0, 300));
    return { ok: true, call_id: callId, ...out,
      stats: row.videoPump.stats };
  }

  /** Handler in the bridge department shape: true when handled. */
  async function handle(sock, req) {
    if (!VOIP_VERBS.has(req?.cmd)) return false;
    try {
      // call_status is the explicit warm-up verb: when enabled it
      // creates the manager so incoming offers are actually held
      // for call_answer (a manager created at answer time has
      // already missed the offer). Disabled stays load-free.
      if (req.cmd === 'call_status' && enabled()) {
        await ensureManager().catch(() => {});
      }
      const out = req.cmd === 'call_status' ? { ok: true, ...status() }
        : req.cmd === 'call_place' ? await place(req)
        : req.cmd === 'call_answer' ? await answer(req)
        : req.cmd === 'call_reject' ? await reject(req)
        : req.cmd === 'call_hangup' ? await hangup(req)
        : req.cmd === 'call_directive' ? await directive(req)
        : await pcm(req);
      reply(sock, req.id, out);
    } catch (e) {
      reply(sock, req.id, { ok: false, error: String(e?.message || e) });
    }
    return true;
  }

  return { handle, status, _offers: offers, _calls: calls };
}

export default function registerVoipCommands(deps) {
  return createVoipLeg(deps).handle;
}
