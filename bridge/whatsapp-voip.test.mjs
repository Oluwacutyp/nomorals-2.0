// Fake-leg tests for the lazy baileys-voip bridge leg.
// No package installed, no socket, no dial: loadVoip is injected.
// Run: node --test bridge/whatsapp-voip.test.mjs
import assert from 'node:assert';
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import test from 'node:test';

import {
  FRAME_BYTES, PcmPump, buildFfmpegDecodeArgs, buildFfmpegEncodeArgs,
  buildFfmpegLoopArgs, createClipLoopPump, createTalkthroughPump,
  createVoipLeg, decodePcmB64, framePcm, normalizeDirective,
  videoSpec, warpRgb24Frame,
} from './whatsapp-voip.mjs';

function fakeVoip() {
  const seen = { placed: [], groupPlaced: [], accepted: [], rejected: 0,
    hungUp: 0, players: [], resources: [], managers: 0,
    videoPlayers: [], videoResources: [], subscribed: [] };
  class FakeCall extends EventEmitter {
    constructor(id, peer) {
      super();
      this.id = id; this.peer = peer; this.status = 'connecting';
      this.inbound = new PassThrough();
      this.receiver = { subscribe: () => this.inbound };
    }
    async hangup() { seen.hungUp += 1; this.status = 'ended'; }
    subscribe(player) { this.player = player; seen.subscribed.push(player); }
  }
  const manager = new EventEmitter();
  manager.place = async (jid, opts) => {
    seen.placed.push([jid, opts]);
    return new FakeCall(`call-${seen.placed.length}`, jid);
  };
  manager.placeGroupCall = async (jid, opts) => {
    seen.groupPlaced.push([jid, opts]);
    return new FakeCall('group-1', jid);
  };
  const voip = {
    createCallManager: () => { seen.managers += 1; return manager; },
    createAudioPlayer: () => {
      const p = { played: null, play(r) { this.played = r; } };
      seen.players.push(p); return p;
    },
    createAudioResource: (stream, opts) => {
      const r = { stream, opts }; seen.resources.push(r); return r;
    },
    StreamType: { Raw: 'raw' },
    createVideoPlayer: () => {
      const p = { played: null, stopped: 0,
        play(r) { this.played = r; }, stop() { this.stopped += 1; } };
      seen.videoPlayers.push(p); return p;
    },
    createVideoResource: (stream, opts) => {
      const r = { stream, opts }; seen.videoResources.push(r); return r;
    },
    VideoStreamType: { H264: 'h264', Arbitrary: 'arbitrary' },
  };
  const offer = (id, from, video = false) => ({
    id, from, video,
    accept: async (opts) => {
      seen.accepted.push([id, opts]);
      return new FakeCall(id, from);
    },
    reject: async () => { seen.rejected += 1; },
  });
  return { voip, manager, seen, offer, FakeCall };
}

function fakeRunner() {
  const runs = [];
  const spawnRunner = (cmd, args, opts) => {
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.stdin = new PassThrough();
    child.stdinChunks = [];
    child.stdin.on('data', (c) => child.stdinChunks.push(c));
    child.killed = [];
    child.kill = (signal) => { child.killed.push(signal); return true; };
    runs.push({ cmd, args, opts, child });
    return child;
  };
  return { spawnRunner, runs };
}

function harness({ env = { NM_BRIDGE_VOIP: 'baileys-voip' }, loadVoip,
  spawnRunner, fileExists } = {}) {
  const replies = []; const broadcasts = [];
  const sock = { rejectCall: async (id, from) => { sock.rejected = [id, from]; } };
  const leg = createVoipLeg({
    getSocket: () => sock,
    broadcast: (o) => broadcasts.push(o),
    reply: (s, id, o) => replies.push({ id, ...o }),
    env, loadVoip, spawnRunner, fileExists,
  });
  const send = async (req) => {
    const before = replies.length;
    assert.equal(await leg.handle({}, { id: `r${before}`, ...req }), true);
    return replies[replies.length - 1];
  };
  return { leg, sock, replies, broadcasts, send };
}

test('pcm framing: 60ms frames, tail kept, pump drops oldest', () => {
  const { frames, rest } = framePcm(Buffer.alloc(FRAME_BYTES * 2 + 100));
  assert.equal(frames.length, 2);
  assert.equal(rest.length, 100);
  const pump = new PcmPump(2);
  assert.equal(pump.push(Buffer.alloc(FRAME_BYTES * 3)), 3);
  assert.equal(pump.size, 2);
  assert.equal(pump.dropped, 1);
  assert.throws(() => decodePcmB64('AQ=='), /even byte/); // 1 byte, odd
});

test('disabled leg refuses in words, never loads, reject still works', async () => {
  let loads = 0;
  const h = harness({ env: {}, loadVoip: async () => { loads += 1; } });
  const st = await h.send({ cmd: 'call_status' });
  assert.equal(st.available, false);
  assert.match(st.note, /NM_BRIDGE_VOIP=baileys-voip/);
  const placed = await h.send({ cmd: 'call_place', to: '123@s.whatsapp.net' });
  assert.equal(placed.ok, false);
  assert.match(placed.error, /not enabled/);
  assert.equal(loads, 0); // lazy: nothing imported
  const rej = await h.send({ cmd: 'call_reject', call_id: 'c1', from: '123@s.whatsapp.net' });
  assert.equal(rej.ok, true); // anticall via stock rejectCall
  assert.deepEqual(h.sock.rejected, ['c1', '123@s.whatsapp.net']);
});

test('enabled but package missing: honest load error, no dial', async () => {
  const h = harness({
    loadVoip: async () => { throw new Error("Cannot find package 'baileys-voip'"); },
  });
  const placed = await h.send({ cmd: 'call_place', to: '123@s.whatsapp.net' });
  assert.equal(placed.ok, false);
  assert.match(placed.error, /node-datachannel/);
  assert.match(placed.error, /unscoped/);
});

test('place/answer/hangup exactly-once + pcm both ways (fake leg)', async () => {
  const f = fakeVoip();
  const h = harness({ loadVoip: async () => f.voip });

  const p1 = await h.send({ cmd: 'call_place', to: '123@s.whatsapp.net',
    video: true, dedupe_key: 'k1' });
  assert.equal(p1.ok, true);
  assert.equal(p1.call_id, 'call-1');
  const dup = await h.send({ cmd: 'call_place', to: '123@s.whatsapp.net',
    dedupe_key: 'k1' });
  assert.equal(dup.duplicate, true);
  assert.equal(f.seen.placed.length, 1); // dialed once

  const g = await h.send({ cmd: 'call_place', to: '999@g.us' });
  assert.equal(g.group, true);
  assert.equal(f.seen.groupPlaced.length, 1);

  // outbound PCM: 1.5 frames in, 1 frame to sink, tail buffered
  const pcm = await h.send({ cmd: 'call_pcm', call_id: 'call-1',
    pcm_b64: Buffer.alloc(FRAME_BYTES + 960).toString('base64') });
  assert.equal(pcm.ok, true);
  assert.equal(pcm.sent, 1);
  assert.equal(pcm.buffered_bytes, 960);
  assert.equal(f.seen.resources[0].opts.inputType, 'raw');

  // inbound PCM: receiver frames broadcast base64 north
  const call = h.leg._calls.get('call-1').call;
  call.inbound.write(Buffer.alloc(FRAME_BYTES));
  await new Promise((r) => setImmediate(r));
  const north = h.broadcasts.find((b) => b.type === 'call_pcm_in');
  assert.equal(north.call_id, 'call-1');
  assert.equal(Buffer.from(north.pcm_b64, 'base64').length, FRAME_BYTES);

  // incoming offer -> answer once, duplicate answer idempotent
  f.manager.emit('incoming', f.offer('in-1', '456@s.whatsapp.net', true));
  assert.equal(h.broadcasts.at(-1).type, 'call_incoming');
  const a1 = await h.send({ cmd: 'call_answer', call_id: 'in-1' });
  assert.equal(a1.ok, true);
  const a2 = await h.send({ cmd: 'call_answer', call_id: 'in-1' });
  assert.equal(a2.duplicate, true);
  assert.equal(f.seen.accepted.length, 1);

  const hang = await h.send({ cmd: 'call_hangup', call_id: 'in-1' });
  assert.equal(hang.state, 'ended');
  const hang2 = await h.send({ cmd: 'call_hangup', call_id: 'in-1' });
  assert.equal(hang2.ok, true);
  assert.equal(f.seen.hungUp, 1); // hung up once

  const dead = await h.send({ cmd: 'call_pcm', call_id: 'in-1',
    pcm_b64: Buffer.alloc(FRAME_BYTES).toString('base64') });
  assert.equal(dead.ok, false); // no PCM into a dead call
  assert.equal(f.seen.managers, 1); // one manager per socket
});

test('unknown verbs fall through to the next department', async () => {
  const h = harness({ loadVoip: async () => fakeVoip().voip });
  assert.equal(await h.leg.handle({}, { id: 'x', cmd: 'send' }), false);
});

test('ffmpeg loop args: stream_loop, realtime, baseline h264 pipe', () => {
  const args = buildFfmpegLoopArgs('/clips/me.mp4');
  assert.deepEqual(args.slice(0, 8),
    ['-hide_banner', '-loglevel', 'error', '-stream_loop', '-1',
     '-re', '-i', '/clips/me.mp4']);
  assert.ok(args.includes('libx264') && args.includes('baseline'));
  assert.ok(args.includes('zerolatency') && args.includes('-an'));
  assert.deepEqual(args.slice(-2), ['h264', 'pipe:1']);
  assert.ok(args.some((a) => a.includes('scale=640:360')
    && a.includes('pad=640:360') && a.includes('fps=15')));
  assert.throws(() => buildFfmpegLoopArgs(''), /empty/);
  assert.throws(() => videoSpec({ video_width: 641 }), /even/);
  assert.throws(() => videoSpec({ video_fps: 60 }), /1\.\.30/);
});

test('clip loop pump: fake runner flows, stop kills once, exit errors', async () => {
  const r = fakeRunner();
  const errors = [];
  const pump = createClipLoopPump({ clip: '/clips/me.mp4',
    spawnRunner: r.spawnRunner, onError: (e) => errors.push(e) });
  const stream = pump.start();
  assert.equal(pump.start(), stream); // start once
  assert.equal(r.runs.length, 1);
  assert.equal(r.runs[0].cmd, 'ffmpeg');
  const got = [];
  stream.on('data', (c) => got.push(c));
  r.runs[0].child.stdout.write(Buffer.from([0, 0, 0, 1, 0x67]));
  await new Promise((res) => setImmediate(res));
  assert.equal(Buffer.concat(got).length, 5);
  assert.equal(pump.bytes, 5);
  pump.stop(); pump.stop(); // idempotent
  assert.deepEqual(r.runs[0].child.killed, ['SIGTERM']);
  r.runs[0].child.emit('exit', null, 'SIGTERM');
  assert.deepEqual(errors, []); // our own stop is not an error

  const r2 = fakeRunner();
  const pump2 = createClipLoopPump({ clip: '/clips/me.mp4',
    spawnRunner: r2.spawnRunner, onError: (e) => errors.push(e) });
  pump2.start();
  r2.runs[0].child.stderr.write('Unknown encoder libx264');
  r2.runs[0].child.emit('exit', 1, null);
  assert.match(errors[0], /exited code=1/);
  assert.match(errors[0], /libx264/);
});

test('fakecall answer: pump loops clip into video player, hangup stops', async () => {
  const f = fakeVoip();
  const r = fakeRunner();
  const h = harness({ loadVoip: async () => f.voip,
    spawnRunner: r.spawnRunner, fileExists: () => true });
  await h.send({ cmd: 'call_status' }); // warm: manager on first verb
  f.manager.emit('incoming', f.offer('in-v', '456@s.whatsapp.net', true));
  const a = await h.send({ cmd: 'call_answer', call_id: 'in-v',
    video: true, video_source: '/clips/me.mp4' });
  assert.equal(a.ok, true);
  assert.equal(r.runs.length, 1); // ffmpeg pump started
  assert.ok(r.runs[0].args.includes('-stream_loop'));
  assert.equal(f.seen.videoResources.length, 1);
  assert.equal(f.seen.videoResources[0].opts.inputType, 'h264');
  assert.equal(f.seen.videoResources[0].opts.width, 640);
  assert.equal(f.seen.videoPlayers[0].played, f.seen.videoResources[0]);
  const st = await h.send({ cmd: 'call_status' });
  assert.equal(st.video_pumps, 1);
  // pump death mid-call broadcasts, call itself untouched
  r.runs[0].child.emit('exit', 1, null);
  assert.equal(h.broadcasts.at(-1).type, 'call_video_error');
  const hang = await h.send({ cmd: 'call_hangup', call_id: 'in-v' });
  assert.equal(hang.state, 'ended');
  assert.deepEqual(r.runs[0].child.killed, ['SIGTERM']);
  assert.equal(f.seen.videoPlayers[0].stopped, 1);
});

test('fakecall preflight: missing clip/factories refuse before accept', async () => {
  const f = fakeVoip();
  const r = fakeRunner();
  const h = harness({ loadVoip: async () => f.voip,
    spawnRunner: r.spawnRunner, fileExists: () => false });
  await h.send({ cmd: 'call_status' });
  f.manager.emit('incoming', f.offer('in-x', '456@s.whatsapp.net', true));
  const a = await h.send({ cmd: 'call_answer', call_id: 'in-x',
    video: true, video_source: '/clips/gone.mp4' });
  assert.equal(a.ok, false);
  assert.match(a.error, /not found/);
  assert.equal(f.seen.accepted.length, 0); // never answered
  assert.equal(r.runs.length, 0); // never spawned

  const bare = fakeVoip();
  delete bare.voip.createVideoPlayer;
  const h2 = harness({ loadVoip: async () => bare.voip,
    spawnRunner: r.spawnRunner, fileExists: () => true });
  const p = await h2.send({ cmd: 'call_place', to: '123@s.whatsapp.net',
    video: true, video_source: '/clips/me.mp4' });
  assert.equal(p.ok, false);
  assert.match(p.error, /factories unavailable/);
  assert.equal(bare.seen.placed.length, 0); // never dialed
});

test('playback plan consumed: speed setpts, once no loop + cap, talkthrough loops', async () => {
  const { playbackPlan } = await import('./whatsapp-voip.mjs');
  assert.deepEqual(playbackPlan({ playback: { speed: 9, mode: 'once',
    hangup_after_s: 40 } }),
    { speed: 2, mode: 'once', talkthrough: false, duration_s: 0,
      hangup_after_s: 40 });
  assert.equal(playbackPlan({ playback: { mode: 'hologram' } }).mode, 'loop');
  assert.equal(playbackPlan({}).mode, 'loop');

  const slow = buildFfmpegLoopArgs('/clips/me.mp4', undefined,
    { speed: 0.5, mode: 'loop' });
  assert.ok(slow.includes('-stream_loop'));
  assert.ok(slow.some((a) => a.startsWith('setpts=PTS/0.5,')));
  const once = buildFfmpegLoopArgs('/clips/me.mp4', undefined,
    { speed: 0.5, mode: 'once', hangup_after_s: 40 });
  assert.ok(!once.includes('-stream_loop')); // plays to exact end
  assert.deepEqual(once.slice(once.indexOf('-t'), once.indexOf('-t') + 2),
    ['-t', '40']);
  const talk = buildFfmpegLoopArgs('/clips/me.mp4', undefined,
    { mode: 'talkthrough', speed: 0.5 });
  assert.ok(talk.includes('-stream_loop') && talk.includes('-an'));
});

test('once pump clean exit reports ended, not error; answer carries plan', async () => {
  const r = fakeRunner();
  const ended = []; const errors = [];
  const pump = createClipLoopPump({ clip: '/clips/me.mp4',
    playback: { mode: 'once', speed: 0.5, hangup_after_s: 40 },
    spawnRunner: r.spawnRunner,
    onEnded: (p) => ended.push(p), onError: (e) => errors.push(e) });
  pump.start();
  assert.ok(!r.runs[0].args.includes('-stream_loop'));
  r.runs[0].child.emit('exit', 0, null); // exact end reached
  assert.deepEqual(errors, []);
  assert.equal(ended.length, 1);
  assert.equal(ended[0].mode, 'once');

  const f = fakeVoip();
  const r2 = fakeRunner();
  const h = harness({ loadVoip: async () => f.voip,
    spawnRunner: r2.spawnRunner, fileExists: () => true });
  await h.send({ cmd: 'call_status' });
  f.manager.emit('incoming', f.offer('in-t', '456@s.whatsapp.net', true));
  const a = await h.send({ cmd: 'call_answer', call_id: 'in-t',
    video: true, video_source: '/clips/me.mp4',
    playback: { mode: 'talkthrough', speed: 0.5 } });
  assert.equal(a.ok, true);
  assert.equal(a.playback.mode, 'talkthrough');
  assert.equal(a.playback.talkthrough, true);
  assert.equal(r2.runs.length, 2); // decode + encode stdin plan
  assert.ok(r2.runs[0].args.includes('-stream_loop'));
  assert.ok(r2.runs[0].args.some((x) => x.startsWith('setpts=PTS/0.5,')));
  assert.ok(r2.runs[0].args.includes('rawvideo'));
  assert.deepEqual(r2.runs[1].args.slice(
    r2.runs[1].args.indexOf('-i'), r2.runs[1].args.indexOf('-i') + 2),
    ['-i', 'pipe:0']); // warped frames ride encode stdin
  r2.runs[0].child.emit('exit', 0, null); // decode cap -> flush
  r2.runs[1].child.emit('exit', 0, null); // encode done -> ended
  assert.equal(h.broadcasts.at(-1).type, 'call_video_ended');
  assert.equal(h.broadcasts.at(-1).call_id, 'in-t');
});

test('directive normalize clamps; warp moves mouth pixels only', () => {
  const d = normalizeDirective({ mouth_open: 9, mouth_width: 0,
    head_dx: 1, blink: -1, viseme: 'hologram', speaking: 1 });
  assert.equal(d.mouth_open, 1);
  assert.equal(d.mouth_width, 0.5);
  assert.equal(d.head_dx, 0.05);
  assert.equal(d.blink, 0);
  assert.equal(d.viseme, 'silence');
  assert.equal(d.speaking, true);
  assert.deepEqual(normalizeDirective(null).mouth_width, 1);

  const W = 40; const H = 40;
  const frame = Buffer.alloc(W * H * 3);
  for (let y = 0; y < H; y += 1) {
    for (let x = 0; x < W; x += 1) {
      const o = (y * W + x) * 3;
      frame[o] = y * 6; frame[o + 1] = x * 6; frame[o + 2] = 7;
    }
  }
  const neutral = warpRgb24Frame(frame, W, H, {});
  assert.deepEqual(neutral, frame); // no directive, no warp
  const open = warpRgb24Frame(frame, W, H,
    { mouth_open: 1, mouth_width: 1.3, blink: 1, speaking: true });
  assert.notDeepEqual(open, frame);
  // corner far from mouth/eyes untouched
  assert.deepEqual(open.subarray(0, 3), frame.subarray(0, 3));
  assert.throws(() => warpRgb24Frame(Buffer.alloc(3), W, H, {}),
    /too small/);
});

test('talkthrough pump: directives consumed per frame via encode stdin', async () => {
  const r = fakeRunner();
  const ended = []; const errors = [];
  const spec = { width: 16, height: 16, fps: 15, bitrate: 600000 };
  const pump = createTalkthroughPump({ clip: '/clips/me.mp4', spec,
    playback: { mode: 'talkthrough', speed: 0.5 },
    spawnRunner: r.spawnRunner,
    onEnded: (p) => ended.push(p), onError: (e) => errors.push(e) });
  assert.equal(pump.talkthrough, true);
  const pushed = pump.pushDirectives([
    { mouth_open: 1, viseme: 'open', speaking: true },
    { mouth_open: 0, viseme: 'silence' },
    'junk',
  ]);
  assert.deepEqual(pushed, { accepted: 2, dropped: 1, queued: 2 });
  const stream = pump.start();
  assert.equal(r.runs.length, 2);
  assert.ok(buildFfmpegDecodeArgs('/c.mp4', spec)
    .some((a) => a.includes('format=rgb24')));
  assert.ok(buildFfmpegEncodeArgs(spec).includes('pipe:0'));
  const frameBytes = 16 * 16 * 3;
  const frame = Buffer.alloc(frameBytes, 90);
  // two frames in one chunk + a split third frame: assembly exact
  r.runs[0].child.stdout.write(Buffer.concat([frame, frame,
    frame.subarray(0, 100)]));
  await new Promise((res) => setImmediate(res));
  assert.equal(pump.stats.frames_in, 2);
  assert.equal(pump.stats.directives_consumed, 2);
  assert.equal(pump.stats.underruns, 0);
  r.runs[0].child.stdout.write(frame.subarray(100));
  await new Promise((res) => setImmediate(res));
  assert.equal(pump.stats.frames_in, 3);
  assert.equal(pump.stats.underruns, 1); // last pose reused, counted
  const stdinBytes = Buffer.concat(r.runs[1].child.stdinChunks).length;
  assert.equal(stdinBytes, frameBytes * 3); // warped frames to stdin
  // encode stdout is the annex-b stream north
  const got = [];
  stream.on('data', (c) => got.push(c));
  r.runs[1].child.stdout.write(Buffer.from([0, 0, 0, 1, 0x67]));
  await new Promise((res) => setImmediate(res));
  assert.equal(Buffer.concat(got).length, 5);
  // queue bound: drop-oldest past 90
  const flood = pump.pushDirectives(
    Array.from({ length: 100 }, () => ({ mouth_open: 0.5 })));
  assert.equal(flood.queued, 90);
  assert.equal(flood.dropped, 10);
  pump.stop(); pump.stop();
  assert.deepEqual(r.runs[0].child.killed, ['SIGTERM']);
  assert.deepEqual(r.runs[1].child.killed, ['SIGTERM']);
  r.runs[1].child.emit('exit', null, 'SIGTERM');
  assert.deepEqual(errors, []); // own stop is not an error
  assert.deepEqual(ended, []);
});

test('talkthrough pump: decode error fails once, no fake frames', async () => {
  const r = fakeRunner();
  const errors = [];
  const pump = createClipLoopPump({ clip: '/clips/me.mp4',
    playback: { mode: 'talkthrough' }, spawnRunner: r.spawnRunner,
    onError: (e) => errors.push(e) });
  assert.equal(pump.talkthrough, true); // clip pump delegates
  pump.start();
  r.runs[0].child.stderr.write('Invalid data found');
  r.runs[0].child.emit('exit', 1, null);
  r.runs[1].child.emit('exit', 1, null); // second death: still once
  assert.equal(errors.length, 1);
  assert.match(errors[0], /talkthrough decode exited code=1/);
  assert.match(errors[0], /Invalid data/);
  assert.deepEqual(r.runs[1].child.killed, ['SIGTERM']);
});

test('call_directive verb: talkthrough only, live call only', async () => {
  const f = fakeVoip();
  const r = fakeRunner();
  const h = harness({ loadVoip: async () => f.voip,
    spawnRunner: r.spawnRunner, fileExists: () => true });
  await h.send({ cmd: 'call_status' });
  f.manager.emit('incoming', f.offer('in-d', '456@s.whatsapp.net', true));
  const a = await h.send({ cmd: 'call_answer', call_id: 'in-d',
    video: true, video_source: '/clips/me.mp4',
    playback: { mode: 'talkthrough' } });
  assert.equal(a.ok, true);
  const st = await h.send({ cmd: 'call_status' });
  assert.equal(st.directive_pumps, 1);
  const d = await h.send({ cmd: 'call_directive', call_id: 'in-d',
    directives: [{ mouth_open: 0.8, viseme: 'open', speaking: true },
      { mouth_open: 0.2, viseme: 'wide' }] });
  assert.equal(d.ok, true);
  assert.equal(d.accepted, 2);
  assert.equal(d.queued, 2);
  const empty = await h.send({ cmd: 'call_directive', call_id: 'in-d',
    directives: [] });
  assert.equal(empty.ok, false);
  const dead = await h.send({ cmd: 'call_directive', call_id: 'nope',
    directives: [{ mouth_open: 1 }] });
  assert.equal(dead.ok, false);
  assert.match(dead.error, /no live call/);
  await h.send({ cmd: 'call_hangup', call_id: 'in-d' });
  assert.deepEqual(r.runs[0].child.killed, ['SIGTERM']);
  assert.deepEqual(r.runs[1].child.killed, ['SIGTERM']);

  // loop-mode call refuses directives in words
  f.manager.emit('incoming', f.offer('in-l', '456@s.whatsapp.net', true));
  await h.send({ cmd: 'call_answer', call_id: 'in-l', video: true,
    video_source: '/clips/me.mp4', playback: { mode: 'loop' } });
  const refused = await h.send({ cmd: 'call_directive',
    call_id: 'in-l', directives: [{ mouth_open: 1 }] });
  assert.equal(refused.ok, false);
  assert.match(refused.error, /no talkthrough pump/);
});
