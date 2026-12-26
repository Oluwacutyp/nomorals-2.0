"""World-rendering kernel: Devon's deterministic scene/physics/render organ.

PR #42's ``living_world`` is a persistent society simulation (climate,
resources, morale, journal). This kernel is the missing layer under
every world Devon renders: an entity/component scene contract, a
fixed-timestep physics integrator, material/light/camera contracts,
and three render backends (JSON frame, ASCII raster, SVG) that all
read the same simulated state. Stateless and deterministic: the same
scene + seed + steps replay to the identical frame hash, so a render
is a receipt, not a screenshot claim.

Contracts
---------
Scene      {name, seed, bounds{width,height}, gravity[x,y], drag,
            time{dt}, entities[], lights[], camera{},
            orbit_well{x,y,mu}?, pendulum_anchor{x,y}?}
            Force laws are first-class validated contract fields:
            they are range-checked, unknown keys refuse named, and
            they are inside scene_hash, so the receipt commits to
            everything that determined the frame. orbit_well pulls
            kind=planet entities; pendulum_anchor rods kind=bob.
Entity     {id, kind, transform{x,y,z,rotation,scale},
            velocity[vx,vy], body{shape:circle|box|none, radius,
            width, height, mass, restitution, friction, static},
            material{color, opacity, emissive, glyph}}
Light      {id, kind:ambient|directional|point, color, intensity,
            direction[x,y] | position[x,y], radius}
Camera     {x, y, zoom, rotation, width, height, background}

Physics is semi-implicit Euler at the scene's fixed dt with
impulse collision response (circle-circle, circle-box, box-box),
positional depenetration, restitution, tangential friction, drag,
bounds bounce and a sleep threshold. Rendering shades each entity
by ambient + directional + point diffuse terms over its material
color, depth-sorts by z, and projects through the camera.

Actions: describe | validate | simulate | render | replay | ask |
bridge | frames | animate | gallery |
gallery_verify | gallery_audit | gallery_audit_verify |
gallery_audit_watch | gallery_audit_watch_verify |
gallery_audit_watch_deliver | gallery_audit_watch_delivery_verify |
gallery_audit_watch_delivery_audit |
gallery_audit_watch_delivery_audit_verify |
gallery_audit_watch_delivery_audit_watch |
gallery_audit_watch_delivery_audit_watch_verify |
gallery_audit_watch_delivery_audit_watch_deliver |
gallery_audit_watch_delivery_audit_watch_delivery_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit |
gallery_audit_watch_delivery_audit_watch_delivery_audit_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_deliver |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_delivery_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_delivery_audit |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_delivery_audit_verify |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_delivery_audit_watch |
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_
delivery_audit_watch_delivery_audit_watch_verify.
Bridge converts a living_world
snapshot/status payload (or a world id when that organ is in tree)
into a kernel scene; frames renders successive snapshots as
hash-chained frames; animate exports a bounded deterministic
animation (animated SVG, ASCII filmstrip, or JSON manifest) from a
scene/preset, one living snapshot/world simulated forward, or
successive snapshots, with preset laws applied and hashed,
incremental simulation, per-frame/chain hashes, and entity-step +
pair-check + broadphase candidate-generation + export-byte
budgets refused by name. Binary video
export is real where stdlib can encode it: ``gif`` is a GIF89a
file (rasterized indexed frames, LZW, NETSCAPE loop, fps frame
delays) returned base64, and ``png_sequence`` is a video manifest
of base64 PNG frames (zlib IDAT) with per-frame hashes.
``webm``/``mp4`` have no stdlib encoder, so they are
provisioned: ffmpeg/ffprobe and the VP9/Opus or H.264/AAC
encoders are probed (version + capability receipt), the same
raster frames + PCM soundtrack encode through a bounded
subprocess, and the container is ffprobe- and decode-verified
before any byte returns; unprovisioned, they refuse as
``provision_required`` naming the exact missing binary/codec —
never a renamed container passed off as webm/mp4. Audio is
synthesized
deterministically from the same states (ambient pad, motion
tone, contact thumps, entity plucks): ``wav`` returns the real
WAV soundtrack, ``avi`` muxes uncompressed DIB frames + PCM
audio into a real RIFF AVI with an idx1 index, and
``audio=True`` on gif/png_sequence attaches the WAV plus a
sync manifest binding the audio hash to the frame chain.
Plain words: "export bouncing balls as avi", "... with sound",
"export bouncing balls as webm", "... as mp4",
"export bouncing balls gallery", "publish packet for
bouncing balls". Gallery exports one frame chain as every
honest container (gif/webm/mp4/avi/png_sequence) into a
hash-bound manifest with poster frame and thumbnail; an
unprovisioned format is a named unavailable entry, never a
renamed container and never a whole-gallery failure. The
publish packet binds manifest/poster/thumbnail/entry hashes
for a host to act on -- deployed/published are always False
from this organ; exporting a packet is not deploying it, and
gallery_verify re-checks the packet hash without ever
certifying a host deployment. gallery_audit is the read-only
publish audit over packet+manifest: payload/container/dimension/
duration/chain recomputation, provision honesty, poster/
thumbnail binding, unavailable naming, forged deployed/
published as critical findings in a closed vocabulary, secret/
path echo refusal, escaped digest, hash-bound audit receipt;
gallery_audit_verify recomputes that receipt (and re-audits
when packet+manifest ride along). gallery_audit_watch diffs a
fresh audit against the caller's previous audit receipt
(hash-verified before it is trusted; caller-owned receipt-only,
no server state) into closed events -- baseline, no_change,
new_finding, finding_resolved, provision_drift,
forged_publish_attempt, recovered -- and issues a hash-bound
watch receipt gallery_audit_watch_verify re-derives.
gallery_audit_watch_deliver is the delivery seam over a
hash-verified watch receipt: allowlisted channels, sealed
spec, strict-bool authorize, caller-owned dedupe/cooldown,
hash-chained ack/nack receipts, bounded retry, partial and
dead-letter named, attempted only through a caller-injected
sender (no built-in send; the tool/endpoint surface plans
only, named rung_down/planned); ack is not fixed, fixture is
never live, deployed/published always false.
gallery_audit_watch_delivery_verify re-derives the delivery
receipt pure-read. gallery_audit_watch_delivery_audit is the
read-only delivery audit over a caller-owned sequence of
delivery receipts (optional prior anchor + watch cross-binding):
hash-chain recomputation, expected envelopes re-derived,
ack/nack/partial/dead-letter completeness, dedupe/cooldown
violations with forged claims exempt, fixture-as-live and
ack-as-fixed critical, forged deployed/published critical,
secret/path refusal with no echo, closed findings, hash-bound
audit receipt gallery_audit_watch_delivery_audit_verify
re-derives; no sender called, nothing sent or fixed.
gallery_audit_watch_delivery_audit_watch diffs a current
delivery audit (hash-verified receipt, or fresh receipts
re-audited) against the caller's previous delivery-audit /
audit-watch receipt (hash-verified before diffing, tampered
previous refused named; caller-owned receipt-only, no server
state) under sealed thresholds (label, ack-rate floor/drop,
dead-letter growth, gated finding severities; spec change
named) into closed events baseline/no_change/new_finding/
finding_resolved/dead_letter_growth/ack_rate_drop/
fixture_as_live/recovered/rung_down, hash-bound watch
receipt gallery_audit_watch_delivery_audit_watch_verify
re-derives (re-watch with previous+current inputs); an
underivable current audit is rung_down with the last
comparable snapshot carried, never clean.
gallery_audit_watch_delivery_audit_watch_deliver is the
delivery seam over a hash-verified delivery-audit-watch
receipt: allowlisted channels with masked hashed targets,
sealed spec, strict-bool authorize, caller-owned
dedupe/cooldown with the standing fixture_as_live forged
claim exempt, hash-chained ack/nack/partial/dead-letter
receipts, attempted only through a caller-injected sender
(no built-in send; the tool/endpoint surface plans only,
named planned/rung_down); a tampered watch receipt is
rung_down, ack is not fixed, fixture is never live,
deployed/published always false.
gallery_audit_watch_delivery_audit_watch_delivery_verify
re-derives the delivery receipt pure-read.
gallery_audit_watch_delivery_audit_watch_delivery_audit is
the read-only delivery audit over a caller-owned sequence of
audit-watch delivery receipts (optional prior anchor + watch
cross-binding): delivery/spec/attempt hash-chain
recomputation, expected envelopes re-derived from the sealed
spec and the hash-verified watch classification,
ack/nack/partial/dead-letter completeness, dedupe/cooldown
violations with the standing fixture_as_live forged claim
exempt (suppressing one is critical), fixture-as-live and
ack-as-fixed critical, forged deployed/published critical,
secret/path refusal with no echo, closed findings, hash-bound
audit receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_verify
re-derives (re-audit with receipts); unkeyed sha256 is
consistency, never authenticity; no sender called, nothing
sent, fixed, deployed or published.
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch
diffs a current audit-watch delivery audit (hash-verified
receipt, or fresh audit-watch delivery receipts re-audited)
against the caller's previous audit/audit-watch receipt
(hash-verified before diffing, tampered previous refused
named; caller-owned receipt-only, no server state) under
sealed thresholds (label, ack-rate floor/drop, dead-letter
growth, gated finding severities; spec change named) into
closed events baseline/no_change/new_finding/
finding_resolved/dead_letter_growth/ack_rate_drop/
fixture_as_live/recovered/rung_down, hash-bound watch
receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify
re-derives (re-watch with previous+current inputs); an
underivable current audit is rung_down with the last
comparable snapshot carried, never clean; ack is not fixed,
fixture is never live, deployed/published always false.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_deliver is the delivery seam over a hash-verified
audit-watch delivery-audit-watch receipt: allowlisted
channels with masked hashed targets, sealed spec,
strict-bool authorize, caller-owned dedupe/cooldown with
the standing fixture_as_live forged claim exempt,
hash-chained ack/nack/partial/dead-letter receipts,
attempted only through a caller-injected sender (no
built-in send; the tool/endpoint surface plans only,
named planned/rung_down); a tampered watch receipt is
rung_down, ack is not fixed, fixture is never live,
deployed/published always false.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_verify re-derives the delivery receipt
pure-read; unkeyed sha256 is consistency, never
authenticity.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit is the read-only delivery audit over
a caller-owned sequence of audit-watch delivery-audit-
watch delivery receipts (optional prior anchor + watch
cross-binding): delivery/spec/attempt hash-chain
recomputation, expected envelopes re-derived from the
sealed spec and the hash-verified watch classification,
ack/nack/partial/dead-letter completeness, dedupe/
cooldown violations with the standing fixture_as_live
forged claim exempt (suppressing one is critical),
fixture-as-live and ack-as-fixed critical, forged
deployed/published critical, secret/path refusal with no
echo, closed findings, hash-bound audit receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_verify re-derives (re-audit with
receipts); unkeyed sha256 is consistency, never
authenticity; no sender called, nothing sent, fixed,
deployed or published.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch diffs a current audit-watch
delivery-audit-watch delivery audit (hash-verified
receipt, or fresh delivery receipts re-audited) against
the caller's previous audit/audit-watch receipt
(hash-verified before diffing, tampered previous refused
named; caller-owned receipt-only, no server state) under
sealed thresholds (label, ack-rate floor/drop,
dead-letter growth, gated finding severities; spec
change named) into closed events baseline/no_change/
new_finding/finding_resolved/dead_letter_growth/
ack_rate_drop/fixture_as_live/recovered/rung_down,
hash-bound watch receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_verify re-derives (re-watch
with previous+current inputs); an underivable current
audit is rung_down with the last comparable snapshot
carried, never clean; ack is not fixed, fixture is
never live, deployed/published always false.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_deliver is the delivery seam
over a hash-verified audit-watch delivery-audit-watch
delivery-audit-watch receipt (tampered watch rung_down
named, sender not called, prior carried): allowlisted
channels webhook/email/chat/log/pager with masked hashed
targets, sealed spec, strict-bool authorize, caller-owned
dedupe/cooldown with the standing fixture_as_live forged
claim exempt, hash-chained ack/nack/partial/dead-letter
attempt receipts; injected sender only, no built-in send,
tool/endpoint plans only named planned/rung_down;
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_delivery_verify re-derives the
delivery receipt pure-read (watch cross-bound when it
rides along); ack is not fixed, fixture is never live,
secret/path refusal no echo, deployed/published always
false, unkeyed sha256 is consistency not authenticity.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_delivery_audit is the read-only
delivery audit over a caller-owned sequence of audit-watch
delivery-audit-watch delivery-audit-watch delivery
receipts (optional prior anchor + watch cross-binding):
delivery/spec/attempt hash-chain recomputation, expected
envelopes re-derived from the sealed spec and the
hash-verified watch classification, ack/nack/partial/
dead-letter completeness, dedupe/cooldown violations with
the standing fixture_as_live forged claim exempt
(suppressing one is critical), fixture-as-live and
ack-as-fixed critical, forged deployed/published critical,
secret/path refusal with no echo, closed findings,
hash-bound audit receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_delivery_audit_verify
re-derives (re-audit with receipts); unkeyed sha256 is
consistency, never authenticity; no sender called,
nothing sent, fixed, deployed or published.
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_delivery_audit_watch diffs a
current audit-watch delivery-audit-watch delivery-audit-
watch delivery audit (hash-verified receipt, or fresh
delivery receipts re-audited) against the caller's
previous audit/audit-watch receipt (hash-verified before
diffing, tampered previous refused named; caller-owned
receipt-only, no server state) under sealed thresholds
(label, ack-rate floor/drop, dead-letter growth, gated
finding severities; spec change named) into closed events
baseline/no_change/new_finding/finding_resolved/
dead_letter_growth/ack_rate_drop/fixture_as_live/
recovered/rung_down, hash-bound watch receipt
gallery_audit_watch_delivery_audit_watch_delivery_audit_
watch_delivery_audit_watch_delivery_audit_watch_verify
re-derives (re-watch with previous+current inputs); an
underivable current audit is rung_down with the last
comparable snapshot carried, never clean; ack is not
fixed, fixture is never live, deployed/published always
false, unkeyed sha256 is consistency not authenticity.
Plain words: "audit publish packet" / "watch publish
packet audit" / "deliver gallery audit watch" /
"audit gallery delivery receipts" / "watch gallery
delivery audit" / "deliver gallery delivery audit watch" /
"audit gallery delivery audit watch delivery receipts" /
"watch gallery delivery audit watch delivery audit" /
"deliver gallery delivery audit watch delivery audit watch" /
"audit gallery delivery audit watch delivery audit watch
delivery receipts" / "watch gallery delivery audit watch
delivery audit watch delivery audit" / "deliver gallery
delivery audit watch delivery audit watch delivery audit
watch" / "audit gallery delivery audit watch delivery
audit watch delivery audit watch delivery receipts" /
"watch gallery delivery audit watch delivery audit watch
delivery audit watch delivery audit" with the packet.
Plain words build procedural scenes from a seed: "render a bouncing
ball scene", "make a solar system seed 7", "render a city skyline
at night", "simulate rain over a skyline for 120 steps as ascii",
"render my living world as ascii", "animate bouncing balls 24
frames", "animate my living world 24 frames", "export bouncing
balls as gif", "export bouncing balls as avi".
Caps refuse named, never clamp: entities/lights/steps, serialized
scene size, unknown or mistyped fields at every object level, and a
work budget (dynamic collision pair-steps) so no in-cap scene can
turn one synchronous call into an unbounded loop. Collision
candidates come from a spatial-hash broadphase, sorted before
resolution so the trajectory stays deterministic. Proof level is
named on every
receipt: local-deterministic-simulation, never observation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
import time
import wave
import zlib
from typing import Any

__all__ = ["world_render", "register", "ACTIONS", "ENGINE_VERSION",
           "build_preset", "simulate_scene", "render_frame",
           "normalize_living_snapshot", "living_snapshot_to_scene"]

ENGINE_VERSION = "world-kernel/1"
ACTIONS = ("describe", "validate", "simulate", "render",
           "replay", "ask", "bridge", "frames", "animate",
           "gallery", "gallery_verify", "gallery_audit",
           "gallery_audit_verify", "gallery_audit_watch",
           "gallery_audit_watch_verify",
           "gallery_audit_watch_deliver",
           "gallery_audit_watch_delivery_verify",
           "gallery_audit_watch_delivery_audit",
           "gallery_audit_watch_delivery_audit_verify",
           "gallery_audit_watch_delivery_audit_watch",
           "gallery_audit_watch_delivery_audit_watch_verify",
           "gallery_audit_watch_delivery_audit_watch_deliver",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_deliver",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_deliver",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_delivery_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_delivery_audit",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_delivery_audit_verify",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_delivery_audit_watch",
           "gallery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_"
           "watch_delivery_audit_watch_verify")
ANIMATION_FORMATS = ("animated_svg", "ascii_filmstrip",
                     "json_manifest", "gif", "png_sequence",
                     "avi", "wav", "webm", "mp4")
BINARY_ANIMATION_FORMATS = ("gif", "png_sequence", "avi",
                            "wav", "webm", "mp4")
AUDIO_ANIMATION_FORMATS = ("gif", "png_sequence", "avi",
                           "wav", "webm", "mp4")
MAX_ANIMATION_FRAMES = 64
MAX_ANIMATION_WORK = 2_000_000
MAX_ANIMATION_PAIR_CHECKS = 2_000_000
MAX_ANIMATION_CANDIDATE_WORK = 8_000_000
MAX_ANIMATION_BYTES = 2_000_000
MIN_EXPORT_PIXELS_DIM = 16
MAX_EXPORT_WIDTH = 640
MAX_EXPORT_HEIGHT = 480
MAX_EXPORT_TOTAL_PIXELS = 8_000_000
MAX_RASTER_WORK = 32_000_000
MAX_ENTITIES = 256
MAX_LIGHTS = 32
MAX_STEPS = 1000
MAX_SCENE_CHARS = 200_000
MAX_WORK_PAIRS = 8_000_000
MAX_ASK_CHARS = 2_000
SHAPES = ("circle", "box", "none")
LIGHT_KINDS = ("ambient", "directional", "point")
FORMATS = ("json", "ascii", "svg")
PRESETS = ("bouncing", "orbit", "skyline", "rain", "pendulum", "garden")
_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _unknown(label: str, raw: dict, allowed: set) -> dict | None:
    extra = sorted((k for k in raw if k not in allowed), key=repr)
    if extra:
        return _bad(f"{label} has unknown field(s): "
                    f"{', '.join(repr(k) for k in extra)}")
    return None


def _part(label: str, raw: dict, key: str) -> dict:
    """A nested contract object: absent means defaults, present
    must be an object — never coerced from [], "" or null."""
    if key not in raw:
        return {}
    part = raw[key]
    if not isinstance(part, dict):
        return _bad(f"{label} must be an object")
    return part


def _num(name: str, value: Any, lo: float, hi: float,
         default: float | None = None) -> float | dict:
    if value is None:
        if default is None:
            return _bad(f"{name} is required")
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _bad(f"{name} must be a number, got {value!r}")
    out = float(value)
    if not math.isfinite(out) or not lo <= out <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return out


def _vec(name: str, value: Any, default: tuple[float, float],
         lo: float = -1e5, hi: float = 1e5) -> list[float] | dict:
    if value is None:
        return [default[0], default[1]]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return _bad(f"{name} must be [x, y]")
    x = _num(f"{name}[0]", value[0], lo, hi)
    if isinstance(x, dict):
        return x
    y = _num(f"{name}[1]", value[1], lo, hi)
    if isinstance(y, dict):
        return y
    return [x, y]


def _color(name: str, value: Any, default: str) -> str | dict:
    if value is None:
        return default
    if not isinstance(value, str) or not _COLOR_RE.match(value):
        return _bad(f"{name} must be a #rrggbb color, got {value!r}")
    return value.lower()


def _entity(raw: Any, idx: int) -> dict[str, Any] | dict:
    if not isinstance(raw, dict):
        return _bad(f"entities[{idx}] must be an object")
    bad = _unknown(f"entities[{idx}]", raw,
                   {"id", "kind", "transform", "velocity", "body",
                    "material"})
    if bad:
        return bad
    eid = raw["id"] if "id" in raw else f"e{idx}"
    if not isinstance(eid, str) or not _ID_RE.match(eid):
        return _bad(f"entities[{idx}].id is not a plain id")
    kind = raw["kind"] if "kind" in raw else "body"
    if not isinstance(kind, str) or not _ID_RE.match(kind):
        return _bad(f"entities[{idx}].kind is not a plain name")
    parts = {}
    for label, allowed in (
            ("transform", {"x", "y", "z", "rotation", "scale"}),
            ("body", {"shape", "radius", "width", "height", "mass",
                      "restitution", "friction", "static"}),
            ("material", {"color", "opacity", "emissive", "glyph"})):
        part = _part(f"entities[{idx}].{label}", raw, label)
        if part.get("ok") is False:
            return part
        bad = _unknown(f"entities[{idx}].{label}", part, allowed)
        if bad:
            return bad
        parts[label] = part
    tr, body, mat = parts["transform"], parts["body"], parts["material"]
    shape = body["shape"] if "shape" in body else "circle"
    if shape not in SHAPES:
        return _bad(f"entities[{idx}].body.shape must be one of {SHAPES}")
    fields: dict[str, Any] = {"id": eid, "kind": kind}
    specs = [
        ("x", tr.get("x"), -1e5, 1e5, 0.0), ("y", tr.get("y"), -1e5, 1e5, 0.0),
        ("z", tr.get("z"), -1000.0, 1000.0, 0.0),
        ("rotation", tr.get("rotation"), -3600.0, 3600.0, 0.0),
        ("scale", tr.get("scale"), 0.01, 100.0, 1.0),
        ("radius", body.get("radius"), 0.1, 5000.0, 10.0),
        ("width", body.get("width"), 0.1, 10000.0, 20.0),
        ("height", body.get("height"), 0.1, 10000.0, 20.0),
        ("mass", body.get("mass"), 0.001, 1e6, 1.0),
        ("restitution", body.get("restitution"), 0.0, 1.0, 0.6),
        ("friction", body.get("friction"), 0.0, 1.0, 0.1),
        ("opacity", mat.get("opacity"), 0.0, 1.0, 1.0),
        ("emissive", mat.get("emissive"), 0.0, 1.0, 0.0),
    ]
    for name, value, lo, hi, default in specs:
        got = _num(f"entities[{idx}].{name}", value, lo, hi, default)
        if isinstance(got, dict):
            return got
        fields[name] = got
    vel = _vec(f"entities[{idx}].velocity", raw.get("velocity"),
               (0.0, 0.0), -1e4, 1e4)
    if isinstance(vel, dict):
        return vel
    color = _color(f"entities[{idx}].material.color",
                   mat.get("color"), "#7fd4ff")
    if isinstance(color, dict):
        return color
    glyph = mat["glyph"] if "glyph" in mat else \
        ("o" if shape == "circle" else "#")
    if not isinstance(glyph, str) or len(glyph) != 1 or glyph.isspace():
        return _bad(f"entities[{idx}].material.glyph must be one character")
    static = body.get("static", False)
    if not isinstance(static, bool):
        return _bad(f"entities[{idx}].body.static must be a boolean")
    fields.update({"vx": vel[0], "vy": vel[1], "shape": shape,
                   "static": static, "color": color, "glyph": glyph})
    return fields


def _light(raw: Any, idx: int) -> dict[str, Any] | dict:
    if not isinstance(raw, dict):
        return _bad(f"lights[{idx}] must be an object")
    bad = _unknown(f"lights[{idx}]", raw,
                   {"id", "kind", "intensity", "color", "direction",
                    "position", "radius"})
    if bad:
        return bad
    kind = raw["kind"] if "kind" in raw else "ambient"
    if kind not in LIGHT_KINDS:
        return _bad(f"lights[{idx}].kind must be one of {LIGHT_KINDS}")
    intensity = _num(f"lights[{idx}].intensity", raw.get("intensity"),
                     0.0, 4.0, 0.5)
    if isinstance(intensity, dict):
        return intensity
    color = _color(f"lights[{idx}].color", raw.get("color"), "#ffffff")
    if isinstance(color, dict):
        return color
    direction = _vec(f"lights[{idx}].direction", raw.get("direction"),
                     (0.0, -1.0), -100.0, 100.0)
    if isinstance(direction, dict):
        return direction
    position = _vec(f"lights[{idx}].position", raw.get("position"),
                    (0.0, 0.0))
    if isinstance(position, dict):
        return position
    radius = _num(f"lights[{idx}].radius", raw.get("radius"),
                  1.0, 1e5, 400.0)
    if isinstance(radius, dict):
        return radius
    lid = raw["id"] if "id" in raw else f"light{idx}"
    if not isinstance(lid, str) or not _ID_RE.match(lid):
        return _bad(f"lights[{idx}].id is not a plain id")
    return {"id": lid, "kind": kind, "intensity": intensity,
            "color": color, "direction": direction,
            "position": position, "radius": radius}


def validate_scene(raw: Any) -> dict[str, Any]:
    """Normalize a scene spec or refuse named. Never clamps."""
    if isinstance(raw, str):
        if len(raw) > MAX_SCENE_CHARS:
            return _bad(f"scene JSON exceeds {MAX_SCENE_CHARS} chars")
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            return _bad(f"scene is not valid JSON: {exc}")
    if not isinstance(raw, dict):
        return _bad("scene must be a JSON object")
    try:
        serialized = json.dumps(raw)
    except (TypeError, ValueError, RecursionError):
        return _bad("scene must be JSON-serializable")
    if len(serialized) > MAX_SCENE_CHARS:
        return _bad(f"scene JSON exceeds {MAX_SCENE_CHARS} chars")
    bad = _unknown("scene", raw,
                   {"name", "seed", "bounds", "gravity", "drag",
                    "time", "entities", "lights", "camera",
                    "orbit_well", "pendulum_anchor"})
    if bad:
        return bad
    name = raw["name"] if "name" in raw else "scene"
    if not isinstance(name, str) or not _ID_RE.match(name):
        return _bad("scene.name is not a plain id")
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int) \
            or not -2**31 <= seed < 2**31:
        return _bad("scene.seed must be a 32-bit integer")
    parts = {}
    for label, allowed in (
            ("bounds", {"width", "height"}), ("time", {"dt"}),
            ("camera", {"x", "y", "zoom", "rotation", "width",
                        "height", "background"})):
        part = _part(f"scene.{label}", raw, label)
        if part.get("ok") is False:
            return part
        bad = _unknown(f"scene.{label}", part, allowed)
        if bad:
            return bad
        parts[label] = part
    bounds, camera, time_cfg = (parts["bounds"], parts["camera"],
                                parts["time"])
    width = _num("bounds.width", bounds.get("width"), 10.0, 100000.0, 800.0)
    height = _num("bounds.height", bounds.get("height"),
                  10.0, 100000.0, 600.0)
    gravity = _vec("gravity", raw.get("gravity"), (0.0, 900.0),
                   -1e4, 1e4)
    drag = _num("drag", raw.get("drag"), 0.0, 10.0, 0.0)
    dt = _num("time.dt", time_cfg.get("dt"), 1 / 480, 0.25, 1 / 60)
    for got in (width, height, gravity, drag, dt):
        if isinstance(got, dict):
            return got
    cam: dict[str, Any] = {}
    for field, lo, hi, default in (
            ("x", -1e5, 1e5, width / 2), ("y", -1e5, 1e5, height / 2),
            ("zoom", 0.01, 100.0, 1.0),
            ("rotation", -360.0, 360.0, 0.0),
            ("width", 16.0, 4096.0, width),
            ("height", 16.0, 4096.0, height)):
        got = _num(f"camera.{field}", camera.get(field), lo, hi, default)
        if isinstance(got, dict):
            return got
        cam[field] = got
    bg = _color("camera.background", camera.get("background"), "#0b1020")
    if isinstance(bg, dict):
        return bg
    cam["background"] = bg
    raw_entities = raw["entities"] if "entities" in raw else []
    raw_lights = raw["lights"] if "lights" in raw else None
    if not isinstance(raw_entities, list):
        return _bad("scene.entities must be a list")
    if len(raw_entities) > MAX_ENTITIES:
        return _bad(f"scene.entities accepts at most {MAX_ENTITIES}")
    if raw_lights is None:
        raw_lights = [{"kind": "ambient", "intensity": 0.45},
                      {"kind": "directional", "intensity": 0.8,
                       "direction": [0.4, -1.0]}]
    if not isinstance(raw_lights, list):
        return _bad("scene.lights must be a list")
    if len(raw_lights) > MAX_LIGHTS:
        return _bad(f"scene.lights accepts at most {MAX_LIGHTS}")
    entities, seen = [], set()
    for idx, item in enumerate(raw_entities):
        ent = _entity(item, idx)
        if isinstance(ent, dict) and ent.get("ok") is False:
            return ent
        if ent["id"] in seen:
            return _bad(f"duplicate entity id {ent['id']!r}")
        seen.add(ent["id"])
        entities.append(ent)
    lights, seen_lights = [], set()
    for idx, item in enumerate(raw_lights):
        light = _light(item, idx)
        if isinstance(light, dict) and light.get("ok") is False:
            return light
        if light["id"] in seen_lights:
            return _bad(f"duplicate light id {light['id']!r}")
        seen_lights.add(light["id"])
        lights.append(light)
    laws: dict[str, Any] = {}
    for key, fields in (("orbit_well", (("x", -1e5, 1e5),
                                         ("y", -1e5, 1e5),
                                         ("mu", 0.0, 1e10))),
                        ("pendulum_anchor", (("x", -1e5, 1e5),
                                              ("y", -1e5, 1e5)))):
        if key not in raw:
            continue
        law = _part(f"scene.{key}", raw, key)
        if law.get("ok") is False:
            return law
        bad = _unknown(f"scene.{key}", law,
                       {field for field, _lo, _hi in fields})
        if bad:
            return bad
        checked_law: dict[str, Any] = {}
        for field, lo, hi in fields:
            got = _num(f"{key}.{field}", law.get(field), lo, hi)
            if isinstance(got, dict):
                return got
            checked_law[field] = got
        laws[key] = checked_law
    scene = {"name": name, "seed": seed,
             "bounds": {"width": width, "height": height},
             "gravity": gravity, "drag": drag, "time": {"dt": dt},
             "camera": cam, "entities": entities, "lights": lights,
             **laws}
    scene["scene_hash"] = _hash({k: v for k, v in scene.items()})
    return {"ok": True, "scene": scene}


def _hash(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True,
                      separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def _half(ent: dict[str, Any]) -> tuple[float, float]:
    if ent["shape"] == "circle":
        r = ent["radius"] * ent["scale"]
        return r, r
    return (ent["width"] * ent["scale"] / 2,
            ent["height"] * ent["scale"] / 2)


def _collide(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Impulse response for one pair; True when contact happened."""
    if a["shape"] == "none" or b["shape"] == "none":
        return False
    if a["static"] and b["static"]:
        return False
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    if a["shape"] == "circle" and b["shape"] == "circle":
        ra, rb = _half(a)[0], _half(b)[0]
        dist = math.hypot(dx, dy)
        if dist >= ra + rb:
            return False
        nx, ny = (dx / dist, dy / dist) if dist > 1e-9 else (1.0, 0.0)
        depth = ra + rb - dist
    elif a["shape"] == "box" and b["shape"] == "box":
        hax, hay = _half(a)
        hbx, hby = _half(b)
        ox, oy = hax + hbx - abs(dx), hay + hby - abs(dy)
        if ox <= 0 or oy <= 0:
            return False
        if ox < oy:
            nx, ny, depth = (1.0 if dx >= 0 else -1.0), 0.0, ox
        else:
            nx, ny, depth = 0.0, (1.0 if dy >= 0 else -1.0), oy
    else:
        circle, box = (a, b) if a["shape"] == "circle" else (b, a)
        sign = 1.0 if circle is b else -1.0
        hbx, hby = _half(box)
        cx = max(box["x"] - hbx, min(circle["x"], box["x"] + hbx))
        cy = max(box["y"] - hby, min(circle["y"], box["y"] + hby))
        ddx, ddy = circle["x"] - cx, circle["y"] - cy
        dist = math.hypot(ddx, ddy)
        radius = _half(circle)[0]
        if dist >= radius:
            return False
        if dist > 1e-9:
            nx, ny = sign * ddx / dist, sign * ddy / dist
            depth = radius - dist
        else:  # center inside the box: push out the shallow axis
            ox = hbx - abs(circle["x"] - box["x"])
            oy = hby - abs(circle["y"] - box["y"])
            if ox < oy:
                nx = sign * (1.0 if circle["x"] >= box["x"] else -1.0)
                ny, depth = 0.0, ox + radius
            else:
                nx = 0.0
                ny = sign * (1.0 if circle["y"] >= box["y"] else -1.0)
                depth = oy + radius
    ima = 0.0 if a["static"] else 1.0 / a["mass"]
    imb = 0.0 if b["static"] else 1.0 / b["mass"]
    total = ima + imb
    if total <= 0:
        return False
    a["x"] -= nx * depth * ima / total
    a["y"] -= ny * depth * ima / total
    b["x"] += nx * depth * imb / total
    b["y"] += ny * depth * imb / total
    rvx, rvy = b["vx"] - a["vx"], b["vy"] - a["vy"]
    vn = rvx * nx + rvy * ny
    if vn < 0:
        rest = min(a["restitution"], b["restitution"])
        jimp = -(1.0 + rest) * vn / total
        a["vx"] -= jimp * ima * nx
        a["vy"] -= jimp * ima * ny
        b["vx"] += jimp * imb * nx
        b["vy"] += jimp * imb * ny
        tx, ty = -ny, nx
        vt = rvx * tx + rvy * ty
        mu = math.sqrt(a["friction"] * b["friction"])
        jt = max(-mu * jimp, min(mu * jimp, -vt / total))
        a["vx"] -= jt * ima * tx
        a["vy"] -= jt * ima * ty
        b["vx"] += jt * imb * tx
        b["vy"] += jt * imb * ty
    return True


def _candidate_pairs(ents: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Spatial-hash broadphase: only AABB-overlapping solid pairs
    reach the impulse solver. Oversized entities ride a big list
    checked against every solid. Pairs are sorted, so resolution
    order — and therefore the trajectory — is deterministic and
    matches the old all-pairs i<j order for candidate pairs."""
    solid = [i for i, e in enumerate(ents) if e["shape"] != "none"]
    if not any(not ents[i]["static"] for i in solid):
        # No dynamic solid: no pair can resolve, so skip the
        # grid rebuild entirely instead of charging it per step.
        return []
    cell = 64.0
    grid: dict[tuple[int, int], list[int]] = {}
    big: list[int] = []
    for i in solid:
        ent = ents[i]
        hx, hy = _half(ent)
        x0 = int((ent["x"] - hx) // cell)
        x1 = int((ent["x"] + hx) // cell)
        y0 = int((ent["y"] - hy) // cell)
        y1 = int((ent["y"] + hy) // cell)
        if x1 - x0 > 8 or y1 - y0 > 8:
            big.append(i)
            continue
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                grid.setdefault((cx, cy), []).append(i)
    # Generate only dynamic-involved pairs: static-static pairs
    # can never collide, and generating them into the set first
    # (filtering afterwards) made stacked statics an O(E^2)-per-
    # step DoS no budget counted. Partitioning each cell keeps
    # generation proportional to pairs that can actually resolve;
    # the returned sorted list is identical to the old filtered
    # one, so trajectories are unchanged.
    pairs: set[tuple[int, int]] = set()
    for members in grid.values():
        dynamic = [i for i in members if not ents[i]["static"]]
        if not dynamic:
            continue
        static = [i for i in members if ents[i]["static"]]
        for a in range(len(dynamic)):
            for b in range(a + 1, len(dynamic)):
                i, j = dynamic[a], dynamic[b]
                pairs.add((i, j) if i < j else (j, i))
            for j in static:
                i = dynamic[a]
                pairs.add((i, j) if i < j else (j, i))
    for i in big:
        for j in solid:
            if i != j and not (ents[i]["static"]
                               and ents[j]["static"]):
                pairs.add((i, j) if i < j else (j, i))
    return sorted(pairs)


def _work_pairs(scene: dict[str, Any], steps: int) -> int:
    """Worst-case dynamic collision pair-steps for the budget cap:
    every solid pair with at least one dynamic body, per step.
    The broadphase usually checks far fewer; the budget bounds
    the stacked worst case the broadphase cannot shrink."""
    solid = [e for e in scene["entities"] if e["shape"] != "none"]
    dynamic = sum(1 for e in solid if not e["static"])
    static = len(solid) - dynamic
    pairs = dynamic * (dynamic - 1) // 2 + dynamic * static
    return pairs * steps


def _active_pairs(ents: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Every solid pair with at least one dynamic body, i<j order.

    This is the animate pair-check budget unit (same count as
    _work_pairs): the worst case the broadphase cannot shrink
    when every solid is stacked in one cell. Actual stepping
    uses _candidate_pairs post-move, exactly as simulate does,
    so animate frames equal simulate states at the same steps.
    """
    return [(i, j) for i in range(len(ents))
            for j in range(i + 1, len(ents))
            if ents[i]["shape"] != "none"
            and ents[j]["shape"] != "none"
            and not (ents[i]["static"] and ents[j]["static"])]


def _candidate_work_estimate(scene: dict[str, Any],
                             steps: int) -> tuple[int, int]:
    """Upper bounds (candidate work, pair-generation work).

    Per step the broadphase inserts each solid entity into the
    grid cells its AABB spans (oversized entities ride the big
    list, paired against every solid) and generates candidate
    pairs per shared cell. Both terms are counted: insertions
    alone understated stacked scenes by the whole pair-
    generation term (256 stacked statics generated 32,640 pairs
    per step while the receipt claimed zero pair-checks).
    Generation now only emits dynamic-involved pairs, so its
    bound is, per active pair, the most cells the pair can share
    (the smaller entity's maximum cell span), or one big-list
    attempt when either entity is oversized at every position.
    An entity that is oversized only at some alignments is
    charged the worse of its grid span and the big-list scan.
    Static-static generation is zero by construction.
    """
    solid = [e for e in scene["entities"] if e["shape"] != "none"]
    if not any(not e["static"] for e in solid):
        # Broadphase short-circuits: zero candidate work, the
        # entity-step budget alone bounds the movement loop.
        return 0, 0
    spans: list[int] = []
    certain_big: list[bool] = []
    per_step = 0
    for ent in solid:
        hx, hy = _half(ent)
        cells_x = int(2 * hx // 64) + 2
        cells_y = int(2 * hy // 64) + 2
        span = cells_x * cells_y
        spans.append(span)
        # Minimum span count per axis is int(2h // 64) + 1; past
        # 9 the entity rides the big list at every position.
        big_always = cells_x > 10 or cells_y > 10
        certain_big.append(big_always)
        if big_always:
            per_step += len(solid)
        elif cells_x > 9 or cells_y > 9:
            per_step += max(span, len(solid))
        else:
            per_step += span
    generation = 0
    for i in range(len(solid)):
        for j in range(i + 1, len(solid)):
            if solid[i]["static"] and solid[j]["static"]:
                continue
            if certain_big[i] or certain_big[j]:
                generation += 1
            else:
                generation += min(spans[i], spans[j])
    return (per_step + generation) * steps, generation * steps

def _step_entities(scene: dict[str, Any],
                   ents: list[dict[str, Any]],
                   pairs: list[tuple[int, int]] | None = None) -> int:
    """One fixed-dt step in place; returns contacts this step.

    Collision pairs are the broadphase candidates computed after
    movement, exactly as simulate_scene has always done; passing
    a fixed pair list is only for callers that budget it.
    """
    dt = scene["time"]["dt"]
    gx, gy = scene["gravity"]
    drag = scene["drag"]
    width, height = scene["bounds"]["width"], scene["bounds"]["height"]
    contacts = 0
    damp = max(0.0, 1.0 - drag * dt)
    for ent in ents:
        if ent["static"]:
            continue
        ent["vx"] = (ent["vx"] + gx * dt) * damp
        ent["vy"] = (ent["vy"] + gy * dt) * damp
        ent["x"] += ent["vx"] * dt
        ent["y"] += ent["vy"] * dt
        ent["rotation"] = (ent["rotation"]
                           + ent["vx"] * dt * 0.5) % 360.0
        if ent["shape"] == "none":
            # Field entities (rain, sparks) wrap, never bounce.
            ent["x"] %= width
            ent["y"] %= height
            continue
        hx, hy = _half(ent)
        if ent["x"] < hx:
            ent["x"] = hx
            ent["vx"] = abs(ent["vx"]) * ent["restitution"]
        elif ent["x"] > width - hx:
            ent["x"] = width - hx
            ent["vx"] = -abs(ent["vx"]) * ent["restitution"]
        if ent["y"] < hy:
            ent["y"] = hy
            ent["vy"] = abs(ent["vy"]) * ent["restitution"]
        elif ent["y"] > height - hy:
            ent["y"] = height - hy
            ent["vy"] = -abs(ent["vy"]) * ent["restitution"]
            ent["vx"] *= (1.0 - ent["friction"])
        if abs(ent["vx"]) < 0.5 and abs(ent["vy"]) < 0.5 \
                and ent["y"] >= height - hy - 0.5:
            ent["vx"] = ent["vy"] = 0.0
    if pairs is None:
        pairs = _candidate_pairs(ents)
    for i, j in pairs:
        if _collide(ents[i], ents[j]):
            contacts += 1
    return contacts


def _frame_entities(ents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    frame = []
    for ent in ents:
        frame.append({
            "id": ent["id"], "kind": ent["kind"],
            "x": round(ent["x"], 4), "y": round(ent["y"], 4),
            "z": ent["z"], "rotation": round(ent["rotation"], 4),
            "vx": round(ent["vx"], 4), "vy": round(ent["vy"], 4),
            "shape": ent["shape"], "radius": ent["radius"],
            "width": ent["width"], "height": ent["height"],
            "scale": ent["scale"], "static": ent["static"],
            "color": ent["color"], "opacity": ent["opacity"],
            "emissive": ent["emissive"], "glyph": ent["glyph"],
        })
    return frame


def simulate_scene(scene: dict[str, Any], steps: int) -> dict[str, Any]:
    """Fixed-timestep deterministic simulation; returns final state."""
    dt = scene["time"]["dt"]
    ents = [dict(e) for e in scene["entities"]]
    contacts = 0
    for _ in range(steps):
        contacts += _step_entities(scene, ents)
    return {"entities": _frame_entities(ents), "steps": steps,
            "dt": dt, "sim_time": round(steps * dt, 6),
            "contacts": contacts}


def _shade(color: str, factors: tuple[float, float, float]) -> str:
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    out = [max(0, min(255, round(c * f))) for c, f in zip(rgb, factors)]
    return "#" + "".join(f"{c:02x}" for c in out)


def _light_rgb(ent: dict[str, Any],
               lights: list[dict[str, Any]]) -> tuple[float, float, float]:
    """Per-channel diffuse: light color tints, emissive is white.
    Directional weight is the dot of the entity's surface normal
    (rotation - 90 degrees; up at rest) with the direction toward
    the light, so both direction components matter once rotated."""
    channels = [ent["emissive"]] * 3
    theta = math.radians(ent["rotation"] - 90.0)
    nx, ny = math.cos(theta), math.sin(theta)
    for light in lights:
        if light["kind"] == "ambient":
            weight = 1.0
        elif light["kind"] == "directional":
            dx, dy = light["direction"]
            norm = math.hypot(dx, dy)
            weight = max(0.0, (nx * dx + ny * dy) / norm) if norm else 0.0
        else:
            px, py = light["position"]
            dist = math.hypot(ent["x"] - px, ent["y"] - py)
            weight = max(0.0, 1.0 - dist / light["radius"])
        gain = light["intensity"] * weight
        for idx in range(3):
            channels[idx] += gain * int(
                light["color"][1 + idx * 2:3 + idx * 2], 16) / 255.0
    clamped = [max(0.05, min(1.6, c)) for c in channels]
    return clamped[0], clamped[1], clamped[2]


def _project(ent: dict[str, Any],
             cam: dict[str, Any]) -> tuple[float, float]:
    dx, dy = ent["x"] - cam["x"], ent["y"] - cam["y"]
    theta = math.radians(cam["rotation"])
    rx = dx * math.cos(theta) - dy * math.sin(theta)
    ry = dx * math.sin(theta) + dy * math.cos(theta)
    return (cam["width"] / 2 + rx * cam["zoom"],
            cam["height"] / 2 + ry * cam["zoom"])


def render_frame(scene: dict[str, Any], state: dict[str, Any],
                 fmt: str, cols: int = 72, rows: int = 24) -> Any:
    cam = scene["camera"]
    ordered = sorted(state["entities"], key=lambda e: e["z"])
    if fmt == "json":
        return {"camera": cam, "entities": [
            {**e, "screen": [round(v, 3) for v in _project(e, cam)],
             "shaded": _shade(e["color"],
                              _light_rgb(e, scene["lights"]))}
            for e in ordered]}
    if fmt == "ascii":
        grid = [[" "] * cols for _ in range(rows)]
        for ent in ordered:
            sx, sy = _project(ent, cam)
            cx = int(sx / cam["width"] * cols)
            cy = int(sy / cam["height"] * rows)
            if ent["shape"] == "none":
                span_x = span_y = 1
            else:
                hx, hy = _half(ent)
                span_x = max(1, round(hx * 2 * cam["zoom"]
                                      / cam["width"] * cols))
                span_y = max(1, round(hy * 2 * cam["zoom"]
                                      / cam["height"] * rows))
            # Clip to the grid before looping: span is contract-
            # legal at astronomical sizes, the grid is not.
            x_lo = max(0, cx - span_x // 2)
            x_hi = min(cols, cx + span_x // 2 + 1)
            y_lo = max(0, cy - span_y // 2)
            y_hi = min(rows, cy + span_y // 2 + 1)
            for yy in range(y_lo, y_hi):
                for xx in range(x_lo, x_hi):
                    grid[yy][xx] = ent["glyph"]
        return "\n".join("".join(row).rstrip() for row in grid)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{cam["width"]:.0f}" height="{cam["height"]:.0f}" '
        f'viewBox="0 0 {cam["width"]:.0f} {cam["height"]:.0f}">',
        f'<rect width="100%" height="100%" fill="{cam["background"]}"/>',
    ]
    for ent in ordered:
        sx, sy = _project(ent, cam)
        fill = _shade(ent["color"], _light_rgb(ent, scene["lights"]))
        hx, hy = _half(ent)
        hx, hy = hx * cam["zoom"], hy * cam["zoom"]
        common = (f'fill="{fill}" fill-opacity="{ent["opacity"]}" '
                  f'data-id="{ent["id"]}" data-kind="{ent["kind"]}"')
        if ent["shape"] == "none":
            # Field entity (rain, sparks): a velocity streak point,
            # never a filled body with a drop shadow.
            tx = sx - ent["vx"] * cam["zoom"] * 0.02
            ty = sy - ent["vy"] * cam["zoom"] * 0.02
            parts.append(
                f'<line x1="{tx:.2f}" y1="{ty:.2f}" x2="{sx:.2f}" '
                f'y2="{sy:.2f}" stroke="{fill}" '
                f'stroke-opacity="{ent["opacity"]}" stroke-width="2" '
                f'data-id="{ent["id"]}" data-kind="{ent["kind"]}"/>')
        elif ent["shape"] == "box":
            parts.append(
                f'<rect x="{sx - hx:.2f}" y="{sy - hy:.2f}" '
                f'width="{hx * 2:.2f}" height="{hy * 2:.2f}" {common} '
                f'transform="rotate({ent["rotation"]:.2f} '
                f'{sx:.2f} {sy:.2f})"/>')
        else:
            parts.append(
                f'<ellipse cx="{sx:.2f}" cy="{sy + hy:.2f}" '
                f'rx="{hx:.2f}" ry="{max(1.0, hy * 0.25):.2f}" '
                f'fill="#000000" fill-opacity="0.25"/>')
            parts.append(
                f'<circle cx="{sx:.2f}" cy="{sy:.2f}" r="{hx:.2f}" '
                f'{common}/>')
    parts.append("</svg>")
    return "\n".join(parts)


def build_preset(preset: str, seed: int) -> dict[str, Any]:
    """Procedural scenes: same preset + seed, same world, every time."""
    rng = random.Random(f"{preset}:{seed}")
    palette = ["#7fd4ff", "#ffd47f", "#ff8fb2", "#9dff8f", "#c49dff",
               "#ffb27f", "#8fffe3"]
    base: dict[str, Any] = {
        "name": f"{preset}-{seed}", "seed": seed,
        "bounds": {"width": 800, "height": 600},
        "gravity": [0, 900], "drag": 0.02, "time": {"dt": 1 / 60},
        "camera": {"background": "#0b1020"},
        "entities": [], "lights": [
            {"kind": "ambient", "intensity": 0.4},
            {"kind": "directional", "intensity": 0.8,
             "direction": [0.4, -1]}],
    }
    ents = base["entities"]
    if preset == "bouncing":
        ents.append({"id": "floor", "kind": "ground",
                     "transform": {"x": 400, "y": 580},
                     "body": {"shape": "box", "width": 800, "height": 40,
                              "static": True, "restitution": 0.8},
                     "material": {"color": "#33415e", "glyph": "="}})
        for i in range(14):
            ents.append({
                "id": f"ball{i}", "kind": "ball",
                "transform": {"x": rng.uniform(60, 740),
                              "y": rng.uniform(40, 320), "z": i},
                "velocity": [rng.uniform(-220, 220),
                             rng.uniform(-60, 60)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(10, 30),
                         "mass": rng.uniform(0.5, 3),
                         "restitution": rng.uniform(0.55, 0.92),
                         "friction": 0.08},
                "material": {"color": rng.choice(palette),
                             "glyph": "o"}})
    elif preset == "orbit":
        base["gravity"] = [0, 0]
        base["drag"] = 0
        base["camera"]["background"] = "#05070f"
        ents.append({"id": "star", "kind": "star",
                     "transform": {"x": 400, "y": 300},
                     "body": {"shape": "circle", "radius": 34,
                              "static": True},
                     "material": {"color": "#ffd47f", "emissive": 1,
                                  "glyph": "*"}})
        base["lights"] = [{"kind": "ambient", "intensity": 0.25},
                          {"kind": "point", "intensity": 1.1,
                           "position": [400, 300], "radius": 700}]
        for i in range(6):
            dist = 80 + i * 34
            angle = rng.uniform(0, math.tau)
            speed = 2600 / math.sqrt(dist)
            ents.append({
                "id": f"planet{i}", "kind": "planet",
                "transform": {"x": 400 + dist * math.cos(angle),
                              "y": 300 + dist * math.sin(angle)},
                "velocity": [-speed * math.sin(angle),
                             speed * math.cos(angle)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(6, 15),
                         "restitution": 0.4},
                "material": {"color": rng.choice(palette),
                             "glyph": "o"}})
        # Central gravity is applied by the orbit preset's own law:
        # encoded as negative drag-free drift is wrong, so planets
        # carry a gravity well via scene gravity toward center is
        # not expressible; the kernel's orbit law lives in simulate
        # through kind=planet + star. See _orbit_step note in docs.
        base["orbit_well"] = {"x": 400, "y": 300, "mu": 2600 ** 2}
    elif preset == "skyline":
        base["gravity"] = [0, 0]
        base["camera"]["background"] = "#0a0e24"
        ents.append({"id": "moon", "kind": "moon",
                     "transform": {"x": 680, "y": 90, "z": -10},
                     "body": {"shape": "circle", "radius": 30,
                              "static": True},
                     "material": {"color": "#f4f1de", "emissive": 0.9,
                                  "glyph": "C"}})
        x = 10.0
        i = 0
        while x < 780:
            w = rng.uniform(36, 84)
            h = rng.uniform(90, 380)
            ents.append({
                "id": f"tower{i}", "kind": "building",
                "transform": {"x": x + w / 2, "y": 600 - h / 2},
                "body": {"shape": "box", "width": w, "height": h,
                         "static": True},
                "material": {"color": rng.choice(
                    ["#1c2547", "#232f5c", "#182040"]),
                    "glyph": "#"}})
            for wy in range(int(600 - h + 14), 586, 26):
                for wx in range(int(x + 8), int(x + w - 6), 16):
                    if rng.random() < 0.38 and len(ents) < 190:
                        ents.append({
                            "id": f"win{i}-{wx}-{wy}", "kind": "window",
                            "transform": {"x": wx, "y": wy, "z": 5},
                            "body": {"shape": "box", "width": 6,
                                     "height": 8, "static": True},
                            "material": {"color": "#ffd47f",
                                         "emissive": 0.85,
                                         "glyph": "."}})
            x += w + rng.uniform(2, 10)
            i += 1
    elif preset == "rain":
        sky = build_preset("skyline", seed)
        base["entities"] = sky["entities"]
        ents = base["entities"]
        base["camera"] = sky["camera"]
        for i in range(40):
            ents.append({
                "id": f"drop{i}", "kind": "rain",
                "transform": {"x": rng.uniform(0, 800),
                              "y": rng.uniform(0, 600), "z": 9},
                "velocity": [rng.uniform(-40, -10),
                             rng.uniform(420, 640)],
                "body": {"shape": "none"},
                "material": {"color": "#9fd8ff", "opacity": 0.7,
                             "glyph": "|"}})
    elif preset == "pendulum":
        ents.append({"id": "anchor", "kind": "anchor",
                     "transform": {"x": 400, "y": 60},
                     "body": {"shape": "box", "width": 120, "height": 14,
                              "static": True},
                     "material": {"color": "#33415e", "glyph": "="}})
        for i in range(7):
            length = 180 + i * 42
            angle = rng.uniform(0.5, 0.9)
            ents.append({
                "id": f"bob{i}", "kind": "bob",
                "transform": {"x": 400 + length * math.sin(angle),
                              "y": 60 + length * math.cos(angle)},
                "body": {"shape": "circle", "radius": 16,
                         "restitution": 0.9},
                "material": {"color": palette[i % len(palette)],
                             "glyph": "o"}})
        base["pendulum_anchor"] = {"x": 400, "y": 60}
    elif preset == "garden":
        base["gravity"] = [0, 0]
        base["camera"]["background"] = "#0d2016"
        for i in range(60):
            ents.append({
                "id": f"bloom{i}", "kind": "flower",
                "transform": {"x": rng.uniform(20, 780),
                              "y": rng.uniform(180, 580),
                              "z": rng.uniform(0, 5)},
                "velocity": [rng.uniform(-8, 8), rng.uniform(-4, 4)],
                "body": {"shape": "circle",
                         "radius": rng.uniform(4, 14),
                         "restitution": 0.3},
                "material": {"color": rng.choice(palette),
                             "emissive": 0.25, "glyph": "*"}})
        base["lights"].append({"kind": "point", "intensity": 0.9,
                               "position": [400, 120], "radius": 650})
    return base


def _simulate_with_laws(scene: dict[str, Any],
                        steps: int) -> dict[str, Any]:
    laws = {key: scene[key] for key in ("orbit_well", "pendulum_anchor")
            if key in scene}
    if not laws:
        return simulate_scene(scene, steps)
    # Step one frame at a time, injecting preset forces as velocity
    # deltas between kernel steps. Deterministic: same inputs, same
    # trajectory, because every delta is a pure function of state.
    current = {k: v for k, v in scene.items()
               if k not in ("orbit_well", "pendulum_anchor")}
    state = simulate_scene(current, 0)
    dt = scene["time"]["dt"]
    total_contacts = 0
    by_id = {e["id"]: e for e in current["entities"]}
    for _ in range(steps):
        for ent in current["entities"]:
            if ent["static"]:
                continue
            if "orbit_well" in laws and ent["kind"] == "planet":
                well = laws["orbit_well"]
                dx, dy = well["x"] - ent["x"], well["y"] - ent["y"]
                dist = max(20.0, math.hypot(dx, dy))
                accel = well["mu"] / (dist * dist)
                ent["vx"] += accel * dx / dist * dt
                ent["vy"] += accel * dy / dist * dt
            if "pendulum_anchor" in laws and ent["kind"] == "bob":
                anchor = laws["pendulum_anchor"]
                dx, dy = ent["x"] - anchor["x"], ent["y"] - anchor["y"]
                length = math.hypot(dx, dy) or 1.0
                # Constraint projection happens after the step via
                # position correction below; here gravity already
                # acts through the scene contract.
                ent["_rod"] = length
        state = simulate_scene(current, 1)
        total_contacts += state["contacts"]
        for frame_ent in state["entities"]:
            src = by_id[frame_ent["id"]]
            src["x"], src["y"] = frame_ent["x"], frame_ent["y"]
            src["vx"], src["vy"] = frame_ent["vx"], frame_ent["vy"]
            src["rotation"] = frame_ent["rotation"]
            if "pendulum_anchor" in laws and src["kind"] == "bob":
                anchor = laws["pendulum_anchor"]
                dx, dy = src["x"] - anchor["x"], src["y"] - anchor["y"]
                dist = math.hypot(dx, dy) or 1.0
                rod = src.get("_rod", dist)
                src["x"] = anchor["x"] + dx / dist * rod
                src["y"] = anchor["y"] + dy / dist * rod
                radial = (src["vx"] * dx + src["vy"] * dy) / dist
                src["vx"] -= radial * dx / dist
                src["vy"] -= radial * dy / dist
    state["steps"] = steps
    state["sim_time"] = round(steps * dt, 6)
    state["contacts"] = total_contacts
    # Re-read final positions after constraint projection.
    final = simulate_scene(current, 0)
    state["entities"] = final["entities"]
    return state

# --- Living-world bridge -------------------------------------------------
# PR #42's living_world organ owns persistent society state; this bridge
# is the integration seam that renders that state through the kernel.
# It accepts the exact payload shapes living_world returns (status:
# {world, entities}, snapshot: {world, map, text}, tick: {world,
# events}, feed: {events}, or a bare world snapshot dict, optionally
# with embedded entities/events), duck-typed and validated against the
# living_world contract ranges. When the living_world module is present
# in the tree, a world id alone fetches status+feed read-only from the
# organ; when it is absent (this stack predates that merge) the absence
# is named and the payload bridge still works. Conversion is a pure
# function of the snapshot: entities become bodies/materials/glyphs,
# resources become pillars, climate/season become lights/background/
# rain field, journal events become annotations + markers. Caps refuse
# named, never clamp; representation sampling under the entity budget
# is named in the mapping receipt, source counts are never altered.

BRIDGE_ACTIONS = ("bridge", "frames")
MAX_SNAPSHOT_CHARS = 400_000
MAX_FRAMES = 64
# Aggregate bridge/frames work budget, in entity-pair steps:
# sum over frames of max(1, steps) * scene_entities**2 (collision
# is pairwise per step; steps=0 still projects/renders once).
# Per-axis caps alone allowed 64 frames x 1000 steps x 256
# entities (~6 minutes measured extrapolation); this refuses the
# aggregate named, never clamps frames/steps/entities to fit.
MAX_BRIDGE_WORK = 2_000_000
# Generated scene ids live under this reserved prefix; living
# entity ids using it are refused in normalize, so a valid living
# id like "resource-food"/"event-1"/"rain-0" can never collide
# with a bridge-minted pillar/marker/drop/dot id.
GENERATED_ID_PREFIX = "bridge-"
MAX_LIVING_ENTITIES = 256
MAX_LIVING_EVENTS = 500
SEASONS = ("spring", "summer", "autumn", "winter")
LIVING_KINDS = ("person", "animal", "plant", "machine", "spirit",
                "place")
_KIND_STYLE = {
    # kind: (glyph, color, shape, radius, width, height, z)
    "person": ("P", "#ffd47f", "circle", 14.0, 28.0, 28.0, 4),
    "animal": ("A", "#9dff8f", "circle", 12.0, 24.0, 24.0, 3),
    "plant": ("T", "#3fae5a", "box", 10.0, 18.0, 30.0, 1),
    "machine": ("M", "#8fb7ff", "box", 12.0, 26.0, 22.0, 2),
    "spirit": ("S", "#c49dff", "none", 11.0, 22.0, 22.0, 5),
    "place": ("#", "#b08968", "box", 22.0, 46.0, 34.0, 0),
}
_SEASON_BG = {"spring": "#0d2016", "summer": "#10233b",
              "autumn": "#241610", "winter": "#101826"}
_SEASON_SUN = {"spring": 0.75, "summer": 1.0, "autumn": 0.6,
               "winter": 0.4}
_RESOURCE_STYLE = {
    "food": ("f", "#3fae5a"), "water": ("w", "#4da3ff"),
    "energy": ("e", "#ffd47f"), "materials": ("m", "#b08968"),
}
_EVENT_COLORS = {
    "festival": "#ff8fb2", "drought": "#e0a458", "storm": "#8fb7ff",
    "discovery": "#8fffe3", "harvest": "#9dff8f",
    "migration": "#ffd47f", "plague": "#c49dff", "boom": "#ffb27f",
    "note": "#cccccc", "tick": "#5a6a8a",
}


def _frac(*parts: Any) -> float:
    """Deterministic [0,1) fraction from named parts (layout hash)."""
    blob = ":".join(str(p) for p in parts).encode()
    return int(hashlib.sha256(blob).hexdigest()[:12], 16) / 16 ** 12


def _living_world_module() -> tuple[Any, str]:
    """Optional sibling organ; absence is named, never faked."""
    # import_module (not `from . import`) so a genuinely absent
    # sibling raises ModuleNotFoundError naming living_world,
    # distinct from a present-but-broken module.
    import importlib

    try:
        module = importlib.import_module(
            f"{__package__}.living_world")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.endswith("living_world"):
            return None, "absent-in-tree"
        return None, f"unavailable:{type(exc).__name__}"
    except Exception as exc:  # broken sibling must not break renders
        return None, f"unavailable:{type(exc).__name__}"
    return module, "present"


def _fetch_living_payload(world_id: str) -> dict[str, Any]:
    module, status = _living_world_module()
    if module is None:
        return _bad(
            f"living_world module is {status} in this tree; pass a "
            "snapshot payload (status/snapshot shape) to "
            "bridge/animate, or merge the living-world organ "
            "first")
    if not world_id:
        return _bad("living world by id requires world=<slug>; or "
                    "pass a snapshot payload")
    if not _ID_RE.match(world_id):
        return _bad("bridge world id is not a plain id")
    organ = getattr(module, "living_world", None)
    if not callable(organ):
        return _bad("living_world module is present but exposes no "
                    "callable living_world(); pass a snapshot "
                    "payload to bridge")
    fetched: dict[str, Any] = {}
    for label, action in (("status", "status"), ("feed", "feed")):
        try:
            out = organ(action=action, world=world_id, limit=100)
        except Exception as exc:  # organ fault = named refusal
            return _bad(f"living_world {label} fetch failed: "
                        f"{type(exc).__name__}: {exc}"[:240])
        if not isinstance(out, dict):
            return _bad(f"living_world {label} fetch returned "
                        f"{type(out).__name__}, not an object; "
                        "refusing to bridge a malformed payload")
        if out.get("ok") is not True:
            return _bad(f"living_world {label} refused: "
                        f"{str(out.get('error', 'unknown'))[:200]}")
        fetched[label] = out
    status_out, feed_out = fetched["status"], fetched["feed"]
    world = status_out.get("world")
    if not isinstance(world, dict):
        return _bad("living_world status returned no world object; "
                    "refusing to bridge a malformed payload")
    entities = status_out.get("entities", [])
    if not isinstance(entities, list):
        return _bad("living_world status entities is not a list; "
                    "refusing to bridge a malformed payload")
    feed_events = feed_out.get("events", [])
    if not isinstance(feed_events, list):
        return _bad("living_world feed events is not a list; "
                    "refusing to bridge a malformed payload")
    # Feed is newest-first in the living_world contract; a short
    # feed against world.event_count is named as journal
    # truncation in normalize/mapping, never silently complete.
    events = list(reversed(feed_events))
    return {"ok": True, "source": "living_world-module",
            "payload": {"world": world, "entities": entities,
                        "events": events}}


def _req_int(name: str, value: Any, lo: int, hi: int) -> int | dict:
    if isinstance(value, bool) or not isinstance(value, int) \
            or not lo <= value <= hi:
        return _bad(f"{name} must be an integer {lo}..{hi}, "
                    f"got {value!r}")
    return value


def normalize_living_snapshot(payload: Any) -> dict[str, Any]:
    """Validate a living_world payload against its contract ranges.

    Accepts status/snapshot/tick/feed-merged shapes and bare world
    dicts. Refuses named outside the living_world ranges; never
    clamps a value into range.
    """
    if isinstance(payload, str):
        if len(payload) > MAX_SNAPSHOT_CHARS:
            return _bad(f"snapshot JSON exceeds "
                        f"{MAX_SNAPSHOT_CHARS} chars")
        try:
            payload = json.loads(payload)
        except ValueError as exc:
            return _bad(f"snapshot is not valid JSON: {exc}")
    if not isinstance(payload, dict):
        return _bad("snapshot payload must be a JSON object (living_"
                    "world status/snapshot shape or bare world dict)")
    # The char cap binds the dict form too, not only JSON strings:
    # a POST body dict with a multi-MB junk field refuses named.
    try:
        serialized = json.dumps(payload, sort_keys=True)
    except (TypeError, ValueError) as exc:
        return _bad(f"snapshot payload is not JSON-serializable: "
                    f"{type(exc).__name__}")
    if len(serialized) > MAX_SNAPSHOT_CHARS:
        return _bad(f"snapshot payload exceeds "
                    f"{MAX_SNAPSHOT_CHARS} chars serialized, got "
                    f"{len(serialized)}")
    if payload.get("ok") is False:
        return _bad("living_world payload is a refusal, not a "
                    "snapshot: "
                    f"{str(payload.get('error', 'unknown'))[:200]}")
    world = payload.get("world") or payload.get("snapshot") \
        or payload.get("status") or payload
    if isinstance(world, dict) and isinstance(world.get("world"),
                                              dict):
        world = world["world"]
    if not isinstance(world, dict) or "tick" not in world \
            or "climate" not in world or "resources" not in world:
        return _bad("snapshot payload has no living world: expected "
                    "{world:{id,seed,tick,climate,resources,...}} "
                    "or a bare world snapshot dict")
    entities = payload.get("entities", world.get("entities", []))
    events = payload.get("events", world.get("events", []))
    if not isinstance(entities, list):
        return _bad("snapshot.entities must be a list")
    if len(entities) > MAX_LIVING_ENTITIES:
        return _bad(f"snapshot.entities accepts at most "
                    f"{MAX_LIVING_ENTITIES}, got {len(entities)}")
    if not isinstance(events, list):
        return _bad("snapshot.events must be a list")
    if len(events) > MAX_LIVING_EVENTS:
        return _bad(f"snapshot.events accepts at most "
                    f"{MAX_LIVING_EVENTS}, got {len(events)}")
    wid = world.get("id") or "world"
    if not isinstance(wid, str) or not _ID_RE.match(wid):
        return _bad("world.id is not a plain id")
    name = world.get("name") or wid
    if not isinstance(name, str) or len(name) > 80:
        return _bad("world.name must be a string of at most 80 chars")
    seed = world.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int) \
            or not -2 ** 31 <= seed < 2 ** 31:
        return _bad("world.seed must be a 32-bit integer, got "
                    f"{seed!r}"[:160])
    tick = _req_int("world.tick", world.get("tick"), 0, 10 ** 9)
    if isinstance(tick, dict):
        return tick
    season = world.get("season") or SEASONS[(tick // 30) % 4]
    if season not in SEASONS:
        return _bad(f"world.season must be one of {SEASONS}, "
                    f"got {season!r}")
    climate_raw = world.get("climate") or {}
    resources_raw = world.get("resources") or {}
    if not isinstance(climate_raw, dict) \
            or not isinstance(resources_raw, dict):
        return _bad("world.climate and world.resources must be "
                    "objects")
    climate: dict[str, float] = {}
    for field, lo, hi in (("temp_c", -15.0, 45.0),
                          ("rain_mm", 0.0, 60.0),
                          ("wind_kph", 0.0, 90.0)):
        got = _num(f"climate.{field}", climate_raw.get(field),
                   lo, hi)
        if isinstance(got, dict):
            return got
        climate[field] = got
    resources: dict[str, float] = {}
    for field in ("food", "water", "energy", "materials"):
        got = _num(f"resources.{field}", resources_raw.get(field),
                   0.0, 100000.0)
        if isinstance(got, dict):
            return got
        resources[field] = got
    population = _req_int("world.population",
                          world.get("population", 0), 0, 10 ** 9)
    if isinstance(population, dict):
        return population
    morale = _num("world.morale", world.get("morale"), 0.0, 100.0,
                  0.0)
    if isinstance(morale, dict):
        return morale
    norm_entities, seen, unknown_kinds, layout_fallback = [], set(), \
        set(), 0
    for idx, raw in enumerate(entities):
        if not isinstance(raw, dict):
            return _bad(f"entities[{idx}] must be an object")
        eid = raw.get("id") or f"{GENERATED_ID_PREFIX}e{idx}"
        if not isinstance(eid, str) or not _ID_RE.match(eid):
            return _bad(f"entities[{idx}].id is not a plain id")
        if raw.get("id") and eid.startswith(GENERATED_ID_PREFIX):
            return _bad(f"entities[{idx}].id {eid!r} uses the "
                        f"reserved {GENERATED_ID_PREFIX!r} prefix "
                        "for bridge-generated scene ids")
        if eid in seen:
            return _bad(f"duplicate entity id {eid!r}")
        seen.add(eid)
        kind = raw.get("kind") or "person"
        if not isinstance(kind, str) or not _ID_RE.match(kind):
            return _bad(f"entities[{idx}].kind is not a plain name")
        if kind not in LIVING_KINDS:
            unknown_kinds.add(kind)
        gx, gy = raw.get("x"), raw.get("y")
        if gx is None or gy is None:
            layout_fallback += 1
            gx = gy = None
        else:
            gx = _req_int(f"entities[{idx}].x", gx, 0, 99)
            if isinstance(gx, dict):
                return gx
            gy = _req_int(f"entities[{idx}].y", gy, 0, 99)
            if isinstance(gy, dict):
                return gy
        vitals: dict[str, float] = {}
        for field, default in (("health", 100.0), ("energy", 80.0),
                               ("mood", morale)):
            got = _num(f"entities[{idx}].{field}", raw.get(field),
                       0.0, 100.0, default)
            if isinstance(got, dict):
                return got
            vitals[field] = got
        ent_name = raw.get("name") or eid
        if not isinstance(ent_name, str) or len(ent_name) > 80:
            return _bad(f"entities[{idx}].name must be a string of "
                        "at most 80 chars")
        norm_entities.append({"id": eid, "kind": kind,
                              "name": ent_name, "x": gx, "y": gy,
                              **vitals})
    norm_events, seen_seq = [], set()
    for idx, raw in enumerate(events):
        if not isinstance(raw, dict):
            return _bad(f"events[{idx}] must be an object")
        seq = _req_int(f"events[{idx}].seq", raw.get("seq", idx + 1),
                       0, 10 ** 9)
        if isinstance(seq, dict):
            return seq
        if seq in seen_seq:
            return _bad(f"duplicate journal seq {seq}: events "
                        "must carry unique seq values")
        seen_seq.add(seq)
        etick = _req_int(f"events[{idx}].tick",
                         raw.get("tick", tick), 0, 10 ** 9)
        if isinstance(etick, dict):
            return etick
        ekind = raw.get("kind") or "note"
        if not isinstance(ekind, str) or not _ID_RE.match(ekind):
            return _bad(f"events[{idx}].kind is not a plain name")
        text = raw.get("text") or ekind
        if not isinstance(text, str) or len(text) > 500:
            return _bad(f"events[{idx}].text must be a string of at "
                        "most 500 chars")
        norm_events.append({"seq": seq, "tick": etick,
                            "kind": ekind, "text": text})
    norm_events.sort(key=lambda e: (e["seq"], e["tick"]))
    day = _req_int("world.day", world.get("day", tick % 30 + 1),
                   0, 10 ** 9)
    if isinstance(day, dict):
        return day
    entity_count = _req_int("world.entity_count",
                            world.get("entity_count",
                                      len(norm_entities)),
                            0, 10 ** 9)
    if isinstance(entity_count, dict):
        return entity_count
    if entity_count < len(norm_entities):
        return _bad(f"world.entity_count {entity_count} is below "
                    f"the {len(norm_entities)} entities supplied; "
                    "inconsistent snapshot, refusing")
    event_count = _req_int("world.event_count",
                           world.get("event_count",
                                     len(norm_events)),
                           0, 10 ** 9)
    if isinstance(event_count, dict):
        return event_count
    if event_count < len(norm_events):
        return _bad(f"world.event_count {event_count} is below "
                    f"the {len(norm_events)} events supplied; "
                    "inconsistent snapshot, refusing")
    normalized = {
        "id": wid, "name": name, "seed": seed, "tick": tick,
        "day": day, "season": season,
        "climate": climate, "resources": resources,
        "population": population, "morale": morale,
        "entity_count": entity_count,
        "event_count": event_count,
        "entities": norm_entities, "events": norm_events,
        "entities_truncated": entity_count - len(norm_entities),
        "events_truncated": event_count - len(norm_events),
        "unknown_kinds": sorted(unknown_kinds),
        "layout_fallback": layout_fallback,
    }
    normalized["snapshot_hash"] = _hash(
        {k: v for k, v in normalized.items()
         if k != "snapshot_hash"})
    return {"ok": True, "snapshot": normalized}


def living_snapshot_to_scene(snap: dict[str, Any]) -> dict[str, Any]:
    """Pure conversion: normalized living snapshot -> kernel scene.

    Returns {scene (raw spec), annotations, mapping}. Representation
    sampling under the kernel entity budget (rain drops, event
    markers, population dots, pillars) is counted in mapping; the
    snapshot's own counts ride untouched in annotations/receipt.
    """
    seed, tick = snap["seed"], snap["tick"]
    climate, resources = snap["climate"], snap["resources"]
    entities: list[dict[str, Any]] = []
    for ent in snap["entities"]:
        glyph, color, shape, radius, width, height, z = \
            _KIND_STYLE.get(ent["kind"],
                            ("?", "#cccccc", "circle", 12.0, 24.0,
                             24.0, 3))
        if ent["x"] is None:
            px = 40 + _frac(seed, ent["id"], "x") * 720
            py = 40 + _frac(seed, ent["id"], "y") * 520
        else:
            # Grid 0..99 -> bounds, plus deterministic de-overlap
            # jitter keyed by seed+id (stable across ticks).
            px = 40 + ent["x"] / 99 * 720 \
                + (_frac(seed, ent["id"], "jx") - 0.5) * 10
            py = 40 + ent["y"] / 99 * 520 \
                + (_frac(seed, ent["id"], "jy") - 0.5) * 10
        emissive = ent["mood"] * 0.005 \
            + (0.3 if ent["kind"] == "spirit" else 0.0)
        entities.append({
            "id": ent["id"], "kind": ent["kind"],
            "transform": {"x": round(px, 3), "y": round(py, 3),
                          "z": z,
                          "scale": round(0.7 + ent["energy"]
                                         * 0.006, 4)},
            "velocity": [round(climate["wind_kph"] * 0.5, 3), 0.0]
            if ent["kind"] == "spirit" else [0.0, 0.0],
            "body": {"shape": shape, "radius": radius,
                     "width": width, "height": height,
                     "static": ent["kind"] != "spirit",
                     "restitution": 0.4, "friction": 0.2},
            "material": {"color": color, "glyph": glyph,
                         "opacity": round(0.35 + ent["health"]
                                          * 0.0065, 4),
                         "emissive": round(emissive, 4)},
        })
    budget = MAX_ENTITIES - len(entities)
    mapping: dict[str, Any] = {
        "living_entities": len(snap["entities"]),
        "entity_budget": MAX_ENTITIES,
        "layout": "grid 0..99 -> 800x600, seed+id hash jitter; "
                  "missing x/y placed by seed+id hash",
        "layout_fallback": snap["layout_fallback"],
        "unknown_kinds": snap["unknown_kinds"],
        "entities_truncated": snap["entities_truncated"],
    }
    # Resource pillars along the floor, log-scaled heights.
    pillars = 0
    for i, field in enumerate(("food", "water", "energy",
                               "materials")):
        if budget <= 0:
            break
        glyph, color = _RESOURCE_STYLE[field]
        frac = math.log1p(resources[field]) / math.log1p(100000.0)
        height = 16 + 140 * frac
        entities.append({
            "id": f"{GENERATED_ID_PREFIX}resource-{field}",
            "kind": f"resource-{field}",
            "transform": {"x": 90 + i * 60, "y": 600 - height / 2,
                          "z": 1},
            "body": {"shape": "box", "width": 36, "height": height,
                     "static": True},
            "material": {"color": color, "glyph": glyph,
                         "opacity": 0.85,
                         "emissive": 0.5 if field == "energy"
                         else 0.1},
        })
        pillars += 1
        budget -= 1
    mapping["resource_pillars"] = pillars
    # Journal markers for the latest events, top band.
    latest = snap["events"][-8:]
    markers = 0
    for event in latest:
        if budget <= 0:
            break
        entities.append({
            "id": f"{GENERATED_ID_PREFIX}event-{event['seq']}",
            "kind": f"event-{event['kind']}",
            "transform": {
                "x": round(40 + _frac(seed, event["seq"],
                                      event["kind"]) * 720, 3),
                "y": 26.0, "z": 8},
            "body": {"shape": "circle", "radius": 7,
                     "static": True},
            "material": {"color": _EVENT_COLORS.get(
                             event["kind"], "#cccccc"),
                         "glyph": "!", "emissive": 0.7},
        })
        markers += 1
        budget -= 1
    mapping["event_markers"] = markers
    mapping["events_total"] = snap["event_count"]
    mapping["events_supplied"] = len(snap["events"])
    mapping["events_truncated"] = snap["events_truncated"]
    # Rain field from climate; drops keyed by tick so frames move.
    drops_wanted = round(climate["rain_mm"])
    drops = 0
    for i in range(drops_wanted):
        if budget <= 0:
            break
        entities.append({
            "id": f"{GENERATED_ID_PREFIX}rain-{i}", "kind": "rain",
            "transform": {"x": round(_frac(seed, tick, i, "rx")
                                     * 800, 3),
                          "y": round(_frac(seed, tick, i, "ry")
                                     * 600, 3), "z": 9},
            "velocity": [round(climate["wind_kph"] * 2.0, 3), 520.0],
            "body": {"shape": "none"},
            "material": {"color": "#9fd8ff", "glyph": "|",
                         "opacity": 0.7},
        })
        drops += 1
        budget -= 1
    mapping["rain_drops"] = drops
    mapping["rain_drops_wanted"] = drops_wanted
    # Population dots only when no entities were supplied: a named
    # sampled representation, never invented named entities.
    dots = 0
    if not snap["entities"] and snap["population"] > 0:
        for i in range(min(snap["population"], 64)):
            if budget <= 0:
                break
            entities.append({
                "id": f"{GENERATED_ID_PREFIX}pop-{i}", "kind": "population",
                "transform": {
                    "x": round(40 + _frac(seed, i, "px") * 720, 3),
                    "y": round(80 + _frac(seed, i, "py") * 440, 3),
                    "z": 3},
                "body": {"shape": "none"},
                "material": {"color": "#ffd47f", "glyph": ".",
                             "opacity": 0.8, "emissive": 0.2},
            })
            dots += 1
            budget -= 1
    mapping["population_dots_sampled"] = dots
    mapping["population"] = snap["population"]
    mapping["scene_entities"] = len(entities)
    sun_angle = (tick % 30) / 30 * math.tau
    energy_frac = math.log1p(resources["energy"]) \
        / math.log1p(100000.0)
    lights = [
        {"id": "ambient", "kind": "ambient",
         "intensity": round(0.25 + (climate["temp_c"] + 15) / 60
                            * 0.5, 4),
         "color": "#ffffff"},
        {"id": "sun", "kind": "directional",
         "intensity": _SEASON_SUN[snap["season"]],
         "direction": [round(math.sin(sun_angle), 4),
                       round(-abs(math.cos(sun_angle)) - 0.2, 4)],
         "color": "#fff2d9"},
        {"id": "morale", "kind": "point",
         "intensity": round(snap["morale"] / 100 * 0.9, 4),
         "position": [400, 300], "radius": 650,
         "color": "#ffd9a0"},
        {"id": "energy", "kind": "point",
         "intensity": round(0.15 + energy_frac * 0.85, 4),
         "position": [210, 520], "radius": 500,
         "color": "#ffe9a8"},
    ]
    annotations = [{
        "seq": 0, "tick": tick, "kind": "state",
        "text": f"{snap['name']} tick {tick} ({snap['season']} "
                f"day {snap['day']}): {climate['temp_c']}C, rain "
                f"{climate['rain_mm']}mm, wind "
                f"{climate['wind_kph']}kph, pop "
                f"{snap['population']}, morale {snap['morale']}, "
                f"food {resources['food']}, water "
                f"{resources['water']}, energy "
                f"{resources['energy']}, materials "
                f"{resources['materials']}",
    }] + snap["events"][-12:]
    scene = {
        "name": f"living-{snap['id'][:40]}-"
                f"{_hash([snap['id'], seed])[:8]}",
        "seed": seed,  # bounded 32-bit in normalize
        "bounds": {"width": 800, "height": 600},
        "gravity": [0, 0], "drag": 0.01, "time": {"dt": 1 / 60},
        "camera": {"background": _SEASON_BG[snap["season"]]},
        "entities": entities, "lights": lights,
    }
    return {"scene": scene, "annotations": annotations,
            "mapping": mapping}


def _bridge_work(scene_entity_counts: list[int],
                 steps: int) -> int:
    """Aggregate pair-step work across every frame in a request."""
    return sum(max(1, steps) * count * count
               for count in scene_entity_counts)


def _work_refusal(work: int, frames: int, steps: int) -> dict:
    return _bad(f"bridge work budget exceeded: {frames} frame(s) "
                f"x {steps} steps over the converted scene "
                f"entities is {work} entity-pair steps, over the "
                f"{MAX_BRIDGE_WORK} aggregate budget; reduce "
                "frames, steps, or entities (refused, not "
                "clamped)")


def _bridge_one(payload: Any, fmt: str, steps: int, cols: int,
                rows: int, source: str,
                snap: dict[str, Any] | None = None,
                converted: dict[str, Any] | None = None,
                work_checked: bool = False) -> dict[str, Any]:
    if snap is None:
        checked = normalize_living_snapshot(payload)
        if checked.get("ok") is False:
            return checked
        snap = checked["snapshot"]
    if converted is None:
        converted = living_snapshot_to_scene(snap)
    if not work_checked:
        work = _bridge_work(
            [len(converted["scene"]["entities"])], steps)
        if work > MAX_BRIDGE_WORK:
            return _work_refusal(work, 1, steps)
    valid = validate_scene(converted["scene"])
    if valid.get("ok") is False:
        return _bad(f"converted scene refused by kernel: "
                    f"{valid['error']}")
    norm = valid["scene"]
    state = _simulate_with_laws(norm, steps)
    receipt = _receipt(norm, state, fmt)
    _, module_status = _living_world_module()
    bridge_receipt = {
        "world_id": snap["id"], "world_name": snap["name"],
        "world_seed": snap["seed"], "tick": snap["tick"],
        "season": snap["season"],
        "snapshot_hash": snap["snapshot_hash"],
        "scene_hash": receipt["scene_hash"],
        "frame_hash": receipt["frame_hash"],
        "source": source, "living_world_module": module_status,
        "mapping": converted["mapping"],
        "annotations": len(converted["annotations"]),
        "proof": "local-deterministic-simulation",
        "provenance": {
            "organ": "world_render",
            "bridge": "living_world snapshot -> world_render scene",
            "deterministic": True,
            "replay": "same snapshot+steps -> same frame_hash; "
                      "simulation of a simulation, never "
                      "observation",
        },
    }
    return {"ok": True, "action": "bridge", "format": fmt,
            "render": render_frame(norm, state, fmt, cols, rows),
            "annotations": converted["annotations"],
            "receipt": receipt, "bridge_receipt": bridge_receipt,
            "scene": converted["scene"],
            "proof": "local-deterministic-simulation"}


def _bridge_frames(snapshots: Any, fmt: str, steps: int, cols: int,
                   rows: int) -> dict[str, Any]:
    if isinstance(snapshots, str):
        if len(snapshots) > MAX_SNAPSHOT_CHARS * 4:
            return _bad(f"snapshots JSON exceeds "
                        f"{MAX_SNAPSHOT_CHARS * 4} chars")
        try:
            snapshots = json.loads(snapshots)
        except ValueError as exc:
            return _bad(f"snapshots is not valid JSON: {exc}")
    if not isinstance(snapshots, list) or not snapshots:
        return _bad("frames requires a non-empty snapshots list of "
                    "living_world payloads in tick order")
    if len(snapshots) > MAX_FRAMES:
        return _bad(f"frames accepts at most {MAX_FRAMES} snapshots, "
                    f"got {len(snapshots)}")
    try:
        serialized = json.dumps(snapshots, sort_keys=True)
    except (TypeError, ValueError) as exc:
        return _bad("snapshots payload is not JSON-serializable: "
                    f"{type(exc).__name__}")
    if len(serialized) > MAX_SNAPSHOT_CHARS * 4:
        return _bad(f"snapshots payload exceeds "
                    f"{MAX_SNAPSHOT_CHARS * 4} chars serialized, "
                    f"got {len(serialized)}")
    # Normalize + convert every frame first so the aggregate work
    # budget refuses before any frame is simulated.
    snaps, converted_frames = [], []
    world_id = seed = prev_tick = None
    for idx, payload in enumerate(snapshots):
        checked = normalize_living_snapshot(payload)
        if checked.get("ok") is False:
            return _bad(f"snapshots[{idx}]: {checked['error']}")
        snap = checked["snapshot"]
        if idx == 0:
            world_id, seed = snap["id"], snap["seed"]
        elif snap["id"] != world_id or snap["seed"] != seed:
            return _bad(f"snapshots[{idx}] is world "
                        f"{snap['id']!r}/seed {snap['seed']}, frames "
                        f"must be one world ({world_id!r}/seed "
                        f"{seed})")
        if prev_tick is not None and snap["tick"] <= prev_tick:
            return _bad(f"snapshots[{idx}] tick {snap['tick']} does "
                        f"not advance past previous tick "
                        f"{prev_tick}; frames are successive ticks")
        prev_tick = snap["tick"]
        snaps.append(snap)
        converted_frames.append(living_snapshot_to_scene(snap))
    work = _bridge_work(
        [len(c["scene"]["entities"]) for c in converted_frames],
        steps)
    if work > MAX_BRIDGE_WORK:
        return _work_refusal(work, len(snaps), steps)
    frames: list[dict[str, Any]] = []
    prev_chain = _hash({"genesis": "living-bridge",
                        "world_id": world_id, "seed": seed})
    for idx, (payload, snap, converted) in enumerate(
            zip(snapshots, snaps, converted_frames)):
        out = _bridge_one(payload, fmt, steps, cols, rows,
                          "payload", snap=snap,
                          converted=converted, work_checked=True)
        if out.get("ok") is False:
            return out
        chain = _hash({"prev_chain_hash": prev_chain,
                       "snapshot_hash":
                           out["bridge_receipt"]["snapshot_hash"],
                       "frame_hash":
                           out["bridge_receipt"]["frame_hash"],
                       "tick": snap["tick"]})
        frames.append({
            "index": idx, "tick": snap["tick"],
            "season": snap["season"], "render": out["render"],
            "annotations": out["annotations"],
            "receipt": out["receipt"],
            "bridge_receipt": out["bridge_receipt"],
            "prev_chain_hash": prev_chain, "chain_hash": chain,
        })
        prev_chain = chain
    return {"ok": True, "action": "frames", "format": fmt,
            "world_id": world_id, "world_seed": seed,
            "frames": frames, "frame_count": len(frames),
            "chain_hash": prev_chain,
            "proof": "local-deterministic-simulation",
            "provenance": {
                "organ": "world_render",
                "bridge": "successive living_world snapshots -> "
                          "hash-chained frames",
                "replay": "same snapshots in order -> same "
                          "chain_hash; any altered snapshot breaks "
                          "the chain from that frame on",
            }}


# --- Animation export ----------------------------------------------------
# Successor to frames: one bounded, replayable animation artifact.
# This layer clips ASCII ranges before looping, validates preset
# laws (validated top-level contract fields, inside scene_hash)
# and applies them through the same path simulate uses
# (hashed into the receipt, so the export commits to what actually
# determined its frames), simulates incrementally frame to frame
# (never re-simulating from scratch), and caps entity-step work,
# collision pair-checks, and export bytes by refusal, never clamp.
# Animated SVG timing is one discrete opacity animation per frame
# group over the total duration, so exactly one group is visible
# in each frame slot (looping, or holding the last frame).

def _animation_laws(norm: dict[str, Any], *,
                    from_preset: bool) -> dict:
    """Preset laws from the validated scene, or named refusal.

    The kernel contract validates orbit_well/pendulum_anchor and
    hashes them into scene_hash. Animate keeps the stricter export
    contract: laws are generated by a preset, never injected in a
    user/living scene, so the receipt cannot claim a law the
    caller smuggled in.
    """
    laws = {key: norm[key] for key in
            ("orbit_well", "pendulum_anchor") if key in norm}
    if laws and not from_preset:
        key = sorted(laws)[0]
        return _bad(
            f"{key} is a preset law and is refused in a "
            "user scene for animate; use the preset so the "
            "law is generated and hashed, not injected")
    return laws


def _render_ascii_clipped(scene: dict[str, Any],
                          state: dict[str, Any],
                          cols: int, rows: int) -> str:
    cam = scene["camera"]
    grid = [[" "] * cols for _ in range(rows)]
    for ent in sorted(state["entities"], key=lambda e: e["z"]):
        sx, sy = _project(ent, cam)
        cx = int(sx / cam["width"] * cols)
        cy = int(sy / cam["height"] * rows)
        if ent["shape"] == "none":
            span_x = span_y = 1
        else:
            hx, hy = _half(ent)
            span_x = max(1, round(hx * 2 * cam["zoom"]
                                  / cam["width"] * cols))
            span_y = max(1, round(hy * 2 * cam["zoom"]
                                  / cam["height"] * rows))
        # Intersect with the grid BEFORE looping: in-contract
        # entity/zoom/camera values can otherwise name spans far
        # larger than the raster.
        x0 = max(0, cx - span_x // 2)
        x1 = min(cols, cx + span_x // 2 + 1)
        y0 = max(0, cy - span_y // 2)
        y1 = min(rows, cy + span_y // 2 + 1)
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                grid[yy][xx] = ent["glyph"]
    return "\n".join("".join(row).rstrip() for row in grid)


def _smil_opacity(idx: int, frame_count: int, fps: int,
                  loop: bool) -> str:
    """Discrete opacity timing: exactly one frame visible per slot.

    One <animate> over the total duration with values/keyTimes
    naming this frame's slot [idx/F, (idx+1)/F). Looping repeats
    the whole cycle; non-looping freezes on the final value, which
    is 1 only for the last frame and 0 for every earlier frame.
    (A per-frame <set begin=idx/fps fill=freeze> instead turns
    frames on cumulatively and never off.)
    """
    duration = frame_count / fps
    if frame_count == 1:
        values, key_times = "1", "0"
    elif idx == 0:
        values = "1;0"
        key_times = f"0;{1 / frame_count:.6f}"
    elif idx == frame_count - 1:
        values = "0;1"
        key_times = f"0;{idx / frame_count:.6f}"
    else:
        values = "0;1;0"
        key_times = (f"0;{idx / frame_count:.6f};"
                     f"{(idx + 1) / frame_count:.6f}")
    repeat = "indefinite" if loop else "1"
    fill = "" if loop else ' fill="freeze"'
    return (f'<animate attributeName="opacity" calcMode="discrete" '
            f'values="{values}" keyTimes="{key_times}" begin="0s" '
            f'dur="{duration:.6f}s" repeatCount="{repeat}"{fill}/>')


def _animated_svg(scene: dict[str, Any],
                  frame_states: list[dict[str, Any]],
                  fps: int, loop: bool) -> str:
    cam = scene["camera"]
    duration = len(frame_states) / fps
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{cam["width"]:.0f}" height="{cam["height"]:.0f}" '
        f'viewBox="0 0 {cam["width"]:.0f} {cam["height"]:.0f}" '
        f'data-animation="world-render" data-frames="'
        f'{len(frame_states)}" data-fps="{fps}">',
        f'<rect width="100%" height="100%" '
        f'fill="{cam["background"]}"/>',
    ]
    for idx, state in enumerate(frame_states):
        parts.append(
            f'<g opacity="0">'
            + _smil_opacity(idx, len(frame_states), fps, loop))
        for ent in sorted(state["entities"],
                          key=lambda e: e["z"]):
            sx, sy = _project(ent, cam)
            fill = _shade(ent["color"],
                          _light_rgb(ent, scene["lights"]))
            hx, hy = _half(ent)
            hx, hy = hx * cam["zoom"], hy * cam["zoom"]
            common = (f'fill="{fill}" '
                      f'fill-opacity="{ent["opacity"]}" '
                      f'data-id="{ent["id"]}" '
                      f'data-kind="{ent["kind"]}"')
            if ent["shape"] == "none":
                tx = sx - ent["vx"] * cam["zoom"] * 0.02
                ty = sy - ent["vy"] * cam["zoom"] * 0.02
                parts.append(
                    f'<line x1="{tx:.2f}" y1="{ty:.2f}" '
                    f'x2="{sx:.2f}" y2="{sy:.2f}" '
                    f'stroke="{fill}" '
                    f'stroke-opacity="{ent["opacity"]}" '
                    f'stroke-width="2" data-id="{ent["id"]}" '
                    f'data-kind="{ent["kind"]}"/>')
            elif ent["shape"] == "box":
                parts.append(
                    f'<rect x="{sx - hx:.2f}" y="{sy - hy:.2f}" '
                    f'width="{hx * 2:.2f}" height="{hy * 2:.2f}" '
                    f'{common} transform="rotate('
                    f'{ent["rotation"]:.2f} {sx:.2f} {sy:.2f})"/>')
            else:
                parts.append(
                    f'<ellipse cx="{sx:.2f}" cy="{sy + hy:.2f}" '
                    f'rx="{hx:.2f}" ry="{max(1.0, hy * 0.25):.2f}" '
                    f'fill="#000000" fill-opacity="0.25"/>')
                parts.append(
                    f'<circle cx="{sx:.2f}" cy="{sy:.2f}" '
                    f'r="{hx:.2f}" {common}/>')
        parts.append("</g>")
    parts.append(
        f'<!-- duration_s={duration:.4f} loop={str(loop).lower()} '
        f'proof=local-deterministic-simulation -->')
    parts.append("</svg>")
    return "\n".join(parts)


def _animate_states(norm: dict[str, Any], laws: dict[str, Any],
                    frame_count: int,
                    stride: int) -> list[dict[str, Any]]:
    """Frame states by incremental simulation, exact vs simulate.

    Total simulated steps are stride*(frame_count-1), never the
    quadratic re-simulation from scratch per frame. Without laws
    the entity list carries across frames unrounded, so frame k
    equals simulate_scene(norm, k*stride) exactly. With preset
    laws the per-step sequence replicates _simulate_with_laws
    (law delta, one kernel step, rounded merge, pendulum rod
    projection) carrying `current` across frames, so frame k
    equals _simulate_with_laws(norm, k*stride) exactly --
    the laws in the receipt are the laws that moved the frames.
    """
    dt = norm["time"]["dt"]
    states: list[dict[str, Any]] = []
    contacts = 0
    if not laws:
        ents = [dict(e) for e in norm["entities"]]
        for idx in range(frame_count):
            if idx:
                for _ in range(stride):
                    contacts += _step_entities(norm, ents)
            steps = idx * stride
            states.append({
                "entities": _frame_entities(ents), "steps": steps,
                "dt": dt, "sim_time": round(steps * dt, 6),
                "contacts": contacts})
        return states
    current = {k: v for k, v in norm.items()
               if k not in ("orbit_well", "pendulum_anchor")}
    current["entities"] = [dict(e) for e in norm["entities"]]
    by_id = {e["id"]: e for e in current["entities"]}
    for idx in range(frame_count):
        if idx:
            for _ in range(stride):
                for ent in current["entities"]:
                    if ent["static"]:
                        continue
                    if "orbit_well" in laws \
                            and ent["kind"] == "planet":
                        well = laws["orbit_well"]
                        dx = well["x"] - ent["x"]
                        dy = well["y"] - ent["y"]
                        dist = max(20.0, math.hypot(dx, dy))
                        accel = well["mu"] / (dist * dist)
                        ent["vx"] += accel * dx / dist * dt
                        ent["vy"] += accel * dy / dist * dt
                    if "pendulum_anchor" in laws \
                            and ent["kind"] == "bob":
                        anchor = laws["pendulum_anchor"]
                        dx = ent["x"] - anchor["x"]
                        dy = ent["y"] - anchor["y"]
                        ent["_rod"] = math.hypot(dx, dy) or 1.0
                stepped = simulate_scene(current, 1)
                contacts += stepped["contacts"]
                for frame_ent in stepped["entities"]:
                    src = by_id[frame_ent["id"]]
                    src["x"], src["y"] = (frame_ent["x"],
                                          frame_ent["y"])
                    src["vx"], src["vy"] = (frame_ent["vx"],
                                            frame_ent["vy"])
                    src["rotation"] = frame_ent["rotation"]
                    if "pendulum_anchor" in laws \
                            and src["kind"] == "bob":
                        anchor = laws["pendulum_anchor"]
                        dx = src["x"] - anchor["x"]
                        dy = src["y"] - anchor["y"]
                        dist = math.hypot(dx, dy) or 1.0
                        rod = src.get("_rod", dist)
                        src["x"] = anchor["x"] + dx / dist * rod
                        src["y"] = anchor["y"] + dy / dist * rod
                        radial = (src["vx"] * dx
                                  + src["vy"] * dy) / dist
                        src["vx"] -= radial * dx / dist
                        src["vy"] -= radial * dy / dist
        steps = idx * stride
        state = simulate_scene(current, 0)
        state["steps"] = steps
        state["sim_time"] = round(steps * dt, 6)
        state["contacts"] = contacts
        states.append(state)
    return states


# --- Binary video export: GIF89a + PNG frame sequence --------------------
# Pure stdlib. Frames rasterize through the same camera projection,
# z-sort and diffuse shading as SVG, clipped to the pixel canvas
# before any per-pixel loop. GIF is indexed color (exact palette
# when the sequence uses <=256 colors, else deterministic RGB332
# quantization, named in the receipt) with a real GIF LZW stream.
# PNG frames are 8-bit truecolor, filter-0 scanlines, zlib IDAT.
# WebM/MP4 are not faked: no stdlib VP9/H.264 encoder
# exists, so they encode only through a probed
# ffmpeg provision (below) or refuse as
# provision_required.

# --- WebM/MP4 encoder provision (ffmpeg subprocess) ------------
# Stdlib has no VP9/Opus or H.264/AAC encoder, so webm/mp4 are
# provisioned, never faked: probe ffmpeg/ffprobe binaries and
# encoder support first (version + capability receipt), encode
# the same raster frames + procedural PCM soundtrack through a
# bounded subprocess (argv allowlist, no shell, timeouts, input
# and output byte caps, temp dir always cleaned), then verify
# the produced container with ffprobe (streams, dimensions,
# duration) and a full decode pass before any byte is returned.
# When the provision is missing the export refuses as
# provision_required naming the exact missing binary/codec and
# the avi/gif/wav alternatives. Encoder settings are bitexact
# single-threaded, so the same ffmpeg build reproduces the same
# container bytes; the frame/chain/audio hashes are the
# cross-build receipt either way.

PROVISION_FORMATS = {
    "webm": {"video_encoder": "libvpx-vp9",
             "video_codec": "vp9",
             "audio_encoder": "libopus",
             "audio_codec": "opus",
             "media_type": "video/webm",
             "container_tokens": ("webm", "matroska"),
             "magic": b"\x1aE\xdf\xa3"},
    "mp4": {"video_encoder": "libx264",
            "video_codec": "h264",
            "audio_encoder": "aac",
            "audio_codec": "aac",
            "media_type": "video/mp4",
            "container_tokens": ("mp4", "mov"),
            "magic": b"ftyp"},
}
MAX_ENCODE_INPUT_BYTES = 24_000_000
MAX_ENCODE_TIMEOUT_S = 30
PROBE_TIMEOUT_S = 5
VERIFY_TIMEOUT_S = 15
_INSTALL_HINT = (
    "install ffmpeg with the named encoders (e.g. apt install "
    "ffmpeg, brew install ffmpeg, or an equivalent static "
    "build with libvpx/libopus/libx264) and put ffmpeg/ffprobe "
    "on PATH")
# Test seam only: a callable(argv, timeout_s, input_bytes) ->
# {returncode, stdout, stderr, timed_out}. Never reachable from
# tool/HTTP parameters; when injected, every receipt labels the
# run as a fixture, never as a live encode.
_ENCODER_RUNNER: Any = None
_ARGV_TOKEN_RE = re.compile(r"^[A-Za-z0-9_@%+=:,./+\-]+$")


def _run_bounded(argv: list[str], timeout_s: int,
                 input_bytes: bytes | None = None) -> dict:
    """One bounded subprocess: argv allowlist, no shell."""
    program = os.path.basename(argv[0]) if argv else ""
    if program not in ("ffmpeg", "ffprobe") or any(
            not _ARGV_TOKEN_RE.match(token) for token in argv):
        return {"returncode": None, "stdout": b"",
                "stderr": "argv refused by allowlist",
                "timed_out": False, "refused": True}
    if _ENCODER_RUNNER is not None:
        return _ENCODER_RUNNER(argv, timeout_s, input_bytes)
    try:
        proc = subprocess.run(
            argv, input=input_bytes, capture_output=True,
            timeout=timeout_s, shell=False, check=False)
    except subprocess.TimeoutExpired:
        return {"returncode": None, "stdout": b"",
                "stderr": f"timed out after {timeout_s}s",
                "timed_out": True}
    except OSError as exc:
        return {"returncode": None, "stdout": b"",
                "stderr": f"spawn failed: {exc}",
                "timed_out": False}
    return {"returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr.decode(
                "utf-8", "replace")[-2000:],
            "timed_out": False}


def _probe_encoder() -> dict[str, Any]:
    """Version + capability receipt for the ffmpeg provision."""
    fixture = _ENCODER_RUNNER is not None
    receipt: dict[str, Any] = {
        "runner": "injected-fixture" if fixture else "subprocess",
        "proof": "fixture-runner (labelled); not a live probe"
                 if fixture else "live-binary-probe"}
    paths = {}
    for name in ("ffmpeg", "ffprobe"):
        path = shutil.which(name)
        paths[name] = path
        version = None
        if path:
            out = _run_bounded([path, "-version"],
                               PROBE_TIMEOUT_S)
            if out["returncode"] == 0 and out["stdout"]:
                version = out["stdout"].decode(
                    "utf-8", "replace").splitlines()[0][:160]
        receipt[name] = {"path": path, "version": version,
                         "present": bool(path and version)}
    encoders: dict[str, bool] = {}
    wanted = sorted({spec[key] for spec
                     in PROVISION_FORMATS.values()
                     for key in ("video_encoder",
                                 "audio_encoder")})
    if receipt["ffmpeg"]["present"]:
        out = _run_bounded(
            [paths["ffmpeg"], "-hide_banner", "-encoders"],
            PROBE_TIMEOUT_S)
        listed = set()
        if out["returncode"] == 0:
            for line in out["stdout"].decode(
                    "utf-8", "replace").splitlines():
                parts = line.split()
                if len(parts) >= 2 and len(parts[0]) == 6:
                    listed.add(parts[1])
        encoders = {name: name in listed for name in wanted}
    else:
        encoders = {name: False for name in wanted}
    receipt["encoders"] = encoders
    formats = {}
    for fmt, spec in PROVISION_FORMATS.items():
        missing = []
        for name in ("ffmpeg", "ffprobe"):
            if not receipt[name]["present"]:
                missing.append(f"binary:{name}")
        for key in ("video_encoder", "audio_encoder"):
            if not encoders.get(spec[key]):
                missing.append(f"encoder:{spec[key]}")
        formats[fmt] = {"provisioned": not missing,
                        "missing": missing,
                        "requires": [
                            "ffmpeg", "ffprobe",
                            spec["video_encoder"],
                            spec["audio_encoder"]]}
    receipt["formats"] = formats
    return receipt


def _provision_required(fmt: str,
                        probe: dict[str, Any]) -> dict:
    spec = PROVISION_FORMATS[fmt]
    missing = probe["formats"][fmt]["missing"]
    return {"ok": False, "error_kind": "provision_required",
            "error": (
                f"provision_required: {fmt} export needs an "
                f"ffmpeg provision ({spec['video_encoder']} + "
                f"{spec['audio_encoder']} video/audio encoders, "
                "ffprobe verification); missing: "
                + ", ".join(missing)
                + f"; {_INSTALL_HINT}; or use "
                "animation_format=avi for a real muxed RIFF AVI "
                "(DIB frames + PCM audio), gif for GIF89a, wav "
                "for the soundtrack, or png_sequence for PNG "
                f"frames instead — no renamed container is "
                f"passed off as {fmt}"),
            "provision_required": {
                "format": fmt, "missing": missing,
                "requires": probe["formats"][fmt]["requires"],
                "install_hint": _INSTALL_HINT,
                "alternatives": ["avi", "gif", "wav",
                                 "png_sequence"]},
            "encoder_probe": probe}


def _provision_contract(fmt: str) -> dict[str, Any]:
    spec = PROVISION_FORMATS[fmt]
    return {"status": "probed_at_export",
            "requires": ["ffmpeg", "ffprobe",
                         spec["video_encoder"],
                         spec["audio_encoder"]],
            "video_codec": spec["video_codec"],
            "audio_codec": spec["audio_codec"],
            "install_hint": _INSTALL_HINT,
            "alternatives": ["avi", "gif", "wav",
                             "png_sequence"],
            "note": "exported only when the probe passes and "
                    "the encoded container is ffprobe- and "
                    "decode-verified; otherwise "
                    "provision_required naming the missing "
                    "binary/codec — never faked"}


def _encode_provisioned(fmt: str, rasters: list[bytes],
                        width: int, height: int, *, fps: int,
                        audio: dict) -> dict[str, Any]:
    """Real WebM/MP4 from raster frames + PCM soundtrack.

    Returns {blob, encoder_receipt, probe} or a named refusal
    (provision_required / encode budget / verification) with no
    container bytes attached.
    """
    spec = PROVISION_FORMATS[fmt]
    frame_count = len(rasters)
    raw = b"".join(rasters)
    if len(raw) > MAX_ENCODE_INPUT_BYTES:
        return _bad(
            f"{fmt} encode input {len(raw)} rawvideo bytes "
            f"({frame_count} frames x {width}x{height} rgb24) "
            f"exceeds encode input budget "
            f"{MAX_ENCODE_INPUT_BYTES}; reduce frames or pixel "
            "dimensions (refused, never clamped)")
    probe = _probe_encoder()
    if not probe["formats"][fmt]["provisioned"]:
        return _provision_required(fmt, probe)
    duration_s = frame_count / fps
    settings = (
        ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p",
         "-b:v", "0", "-crf", "32", "-deadline", "good",
         "-cpu-used", "4", "-c:a", "libopus", "-b:a", "64k"]
        if fmt == "webm" else
        ["-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-crf", "23", "-preset", "veryfast",
         "-c:a", "aac", "-b:a", "96k",
         "-movflags", "+faststart"])
    fixture = _ENCODER_RUNNER is not None
    with tempfile.TemporaryDirectory(
            prefix="world-render-encode-") as tmp:
        wav_path = os.path.join(tmp, "soundtrack.wav")
        out_path = os.path.join(tmp, f"export.{fmt}")
        with open(wav_path, "wb") as handle:
            handle.write(audio["wav"])
        argv = [probe["ffmpeg"]["path"], "-hide_banner",
                "-nostdin", "-y", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
                "-r", str(fps), "-i", "pipe:0",
                "-i", wav_path, "-threads", "1",
                "-fflags", "+bitexact", "-flags:v", "+bitexact",
                "-flags:a", "+bitexact",
                "-t", f"{duration_s:.6f}"] + settings + [out_path]
        started = time.monotonic()
        enc = _run_bounded(argv, MAX_ENCODE_TIMEOUT_S, raw)
        encode_s = round(time.monotonic() - started, 3)
        if enc.get("timed_out"):
            return {"ok": False,
                    "error_kind": "encode_timeout",
                    "error": f"{fmt} encode exceeded encode-time "
                             f"budget {MAX_ENCODE_TIMEOUT_S}s "
                             f"({frame_count} frames "
                             f"{width}x{height} at {fps} fps); "
                             "reduce frames or pixel dimensions "
                             "(refused, never clamped); no "
                             "partial container returned",
                    "encoder_probe": probe}
        if enc["returncode"] != 0 or not os.path.exists(
                out_path):
            return {"ok": False,
                    "error_kind": "encode_failed",
                    "error": f"{fmt} encode failed (ffmpeg "
                             f"returncode {enc['returncode']}): "
                             + enc["stderr"][-400:],
                    "encoder_probe": probe}
        with open(out_path, "rb") as handle:
            blob = handle.read(MAX_ANIMATION_BYTES + 1)
        if len(blob) > MAX_ANIMATION_BYTES:
            return _bad(
                f"{fmt} export exceeds byte cap "
                f"{MAX_ANIMATION_BYTES} (encoded container "
                f"larger than cap; {frame_count} frames "
                f"{width}x{height}); reduce frames or pixel "
                "dimensions (refused, never clamped)")
        magic_ok = (blob.startswith(spec["magic"])
                    if fmt == "webm"
                    else blob[4:8] == spec["magic"])
        verify = _run_bounded(
            [probe["ffprobe"]["path"], "-v", "error",
             "-show_streams", "-show_format", "-of", "json",
             out_path], VERIFY_TIMEOUT_S)
        problems = []
        probed: dict[str, Any] = {}
        if not magic_ok:
            problems.append("container magic mismatch")
        if verify["returncode"] != 0:
            problems.append(
                f"ffprobe returncode {verify['returncode']}")
        else:
            try:
                probed = json.loads(verify["stdout"].decode(
                    "utf-8", "replace"))
            except (ValueError, UnicodeDecodeError):
                problems.append("ffprobe output not JSON")
        streams = probed.get("streams") or []
        video = [s for s in streams
                 if s.get("codec_type") == "video"]
        sound = [s for s in streams
                 if s.get("codec_type") == "audio"]
        if len(video) != 1 or video[0].get(
                "codec_name") != spec["video_codec"]:
            problems.append(
                f"video stream is not {spec['video_codec']}")
        elif (video[0].get("width"), video[0].get("height")) \
                != (width, height):
            problems.append(
                f"video dimensions {video[0].get('width')}x"
                f"{video[0].get('height')} != {width}x{height}")
        if len(sound) != 1 or sound[0].get(
                "codec_name") != spec["audio_codec"]:
            problems.append(
                f"audio stream is not {spec['audio_codec']}")
        container = str((probed.get("format") or {}).get(
            "format_name") or "")
        if not any(token in container.split(",")
                   for token in spec["container_tokens"]):
            problems.append(
                f"container {container!r} is not {fmt}")
        try:
            probed_duration = float(
                (probed.get("format") or {})["duration"])
        except (KeyError, TypeError, ValueError):
            probed_duration = None
            problems.append("ffprobe duration missing")
        tolerance = max(0.35, 1.0 / fps + 0.1)
        if probed_duration is not None and abs(
                probed_duration - duration_s) > tolerance:
            problems.append(
                f"duration {probed_duration}s differs from "
                f"expected {duration_s:.3f}s by more than "
                f"{tolerance:.3f}s")
        decode = _run_bounded(
            [probe["ffmpeg"]["path"], "-v", "error",
             "-i", out_path, "-f", "null", "-"],
            VERIFY_TIMEOUT_S)
        if decode["returncode"] != 0:
            problems.append(
                f"decode check returncode "
                f"{decode['returncode']}")
        if problems:
            return {"ok": False,
                    "error_kind": "encode_verification_failed",
                    "error": f"{fmt} encode produced a container "
                             "that failed verification ("
                             + "; ".join(problems)
                             + "); bytes withheld, never "
                             "claimed as exported",
                    "encoder_probe": probe}
    receipt = {
        "format": fmt, "media_type": spec["media_type"],
        "video_encoder": spec["video_encoder"],
        "video_codec": spec["video_codec"],
        "audio_encoder": spec["audio_encoder"],
        "audio_codec": spec["audio_codec"],
        "width": width, "height": height, "fps": fps,
        "frame_count": frame_count,
        "duration_s": round(duration_s, 6),
        "probed_duration_s": probed_duration,
        "duration_tolerance_s": round(tolerance, 6),
        "container": container,
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "input_rawvideo_bytes": len(raw),
        "input_wav_sha256": audio["receipt"]["sha256"],
        "settings": " ".join(settings)
                    + " -threads 1 bitexact",
        "encode_wall_s": encode_s,
        "encode_timeout_s": MAX_ENCODE_TIMEOUT_S,
        "ffmpeg_version": probe["ffmpeg"]["version"],
        "ffprobe_version": probe["ffprobe"]["version"],
        "verification": "ffprobe streams/dimensions/duration "
                        "+ ffmpeg full decode to null",
        "proof": "fixture-runner (labelled); not a live encode"
                 if fixture else
                 "ffmpeg-encode+ffprobe-verified"}
    return {"blob": blob, "encoder_receipt": receipt,
            "probe": probe}


def _hex_rgb(color: str) -> tuple[int, int, int]:
    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    return rgb[0], rgb[1], rgb[2]


def _raster_boxes(scene: dict[str, Any], state: dict[str, Any],
                  width: int, height: int) -> list[tuple]:
    """Clipped pixel bounding boxes in z order, before looping."""
    cam = scene["camera"]
    scale_x = width / cam["width"]
    scale_y = height / cam["height"]
    boxes = []
    for ent in sorted(state["entities"], key=lambda e: e["z"]):
        sx, sy = _project(ent, cam)
        cx, cy = sx * scale_x, sy * scale_y
        if ent["shape"] == "none":
            # Field entity (rain, sparks): a point, never a
            # filled body, matching SVG/ascii rendering.
            hx = hy = 1.0
        else:
            hx, hy = _half(ent)
            hx = max(0.5, hx * cam["zoom"] * scale_x)
            hy = max(0.5, hy * cam["zoom"] * scale_y)
        # Rotation can swing a box corner out to the diagonal.
        reach_x = math.hypot(hx, hy) if ent["shape"] == "box" \
            and ent["rotation"] % 360 else hx
        reach_y = math.hypot(hx, hy) if ent["shape"] == "box" \
            and ent["rotation"] % 360 else hy
        x0 = max(0, int(math.floor(cx - reach_x)))
        x1 = min(width, int(math.ceil(cx + reach_x)) + 1)
        y0 = max(0, int(math.floor(cy - reach_y)))
        y1 = min(height, int(math.ceil(cy + reach_y)) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        fill = _hex_rgb(_shade(
            ent["color"], _light_rgb(ent, scene["lights"])))
        boxes.append((ent, cx, cy, hx, hy, x0, x1, y0, y1, fill))
    return boxes


def _raster_work(scenes_states: list[tuple], width: int,
                 height: int) -> int:
    work = 0
    for scene, state in scenes_states:
        for box in _raster_boxes(scene, state, width, height):
            work += (box[6] - box[5]) * (box[8] - box[7])
    return work


def _rasterize(scene: dict[str, Any], state: dict[str, Any],
               width: int, height: int) -> bytes:
    """RGB bytes, row-major, width*height*3. Deterministic."""
    bg = _hex_rgb(scene["camera"]["background"])
    canvas = bytearray(bytes(bg) * (width * height))
    for ent, cx, cy, hx, hy, x0, x1, y0, y1, fill in \
            _raster_boxes(scene, state, width, height):
        opacity = ent["opacity"]
        if opacity <= 0:
            continue
        theta = math.radians(ent["rotation"])
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        if opacity >= 1.0 and not (
                ent["shape"] == "box"
                and ent["rotation"] % 360):
            fill_bytes = bytes(fill)
            for yy in range(y0, y1):
                dy = yy + 0.5 - cy
                if ent["shape"] == "box":
                    if abs(dy) > hy:
                        continue
                    reach = hx
                else:
                    frac = 1.0 - (dy / hy) ** 2
                    if frac < 0:
                        continue
                    reach = hx * math.sqrt(frac)
                sx0 = max(x0, math.ceil(cx - reach - 0.5))
                sx1 = min(x1, math.floor(cx + reach - 0.5) + 1)
                if sx1 <= sx0:
                    continue
                at = (yy * width + sx0) * 3
                canvas[at:at + (sx1 - sx0) * 3] = \
                    fill_bytes * (sx1 - sx0)
            continue
        for yy in range(y0, y1):
            dy = yy + 0.5 - cy
            row = yy * width * 3
            for xx in range(x0, x1):
                dx = xx + 0.5 - cx
                if ent["shape"] == "box":
                    lx = dx * cos_t + dy * sin_t
                    ly = -dx * sin_t + dy * cos_t
                    if abs(lx) > hx or abs(ly) > hy:
                        continue
                elif (dx / hx) ** 2 + (dy / hy) ** 2 > 1.0:
                    continue
                at = row + xx * 3
                if opacity >= 1.0:
                    canvas[at:at + 3] = bytes(fill)
                else:
                    for ch in range(3):
                        canvas[at + ch] = round(
                            fill[ch] * opacity
                            + canvas[at + ch] * (1.0 - opacity))
    return bytes(canvas)


def _gif_lzw(indices: bytes) -> bytes:
    """GIF LZW: min code size 8, clear=256, EOI=257, <=12 bits."""
    clear, eoi = 256, 257
    out = bytearray()
    bit_buffer = 0
    bit_count = 0

    def emit(code: int, size: int) -> None:
        nonlocal bit_buffer, bit_count
        bit_buffer |= code << bit_count
        bit_count += size
        while bit_count >= 8:
            out.append(bit_buffer & 0xFF)
            bit_buffer >>= 8
            bit_count -= 8

    table: dict[int, int] = {}
    next_code = eoi + 1
    code_size = 9
    emit(clear, code_size)
    prefix = indices[0]
    for symbol in indices[1:]:
        key = (prefix << 8) | symbol
        known = table.get(key)
        if known is not None:
            prefix = known
            continue
        emit(prefix, code_size)
        if next_code < 4096:
            table[key] = next_code
            next_code += 1
            # Decoder lags one entry: it must widen when the
            # code just assigned no longer fits, because that
            # code can be the next one emitted.
            if next_code - 1 >= (1 << code_size) \
                    and code_size < 12:
                code_size += 1
        else:
            emit(clear, code_size)
            table = {}
            next_code = eoi + 1
            code_size = 9
        prefix = symbol
    emit(prefix, code_size)
    emit(eoi, code_size)
    if bit_count:
        out.append(bit_buffer & 0xFF)
    return bytes(out)


def _sub_blocks(data: bytes) -> bytes:
    parts = bytearray()
    for at in range(0, len(data), 255):
        chunk = data[at:at + 255]
        parts.append(len(chunk))
        parts += chunk
    parts.append(0)
    return bytes(parts)


def _encode_gif(rasters: list[bytes], width: int, height: int,
                fps: int, loop: bool) -> tuple[bytes, dict]:
    colors: set[tuple[int, int, int]] = set()
    for raster in rasters:
        colors.update(zip(raster[0::3], raster[1::3],
                          raster[2::3]))
        if len(colors) > 256:
            break
    if len(colors) <= 256:
        quantization = "exact"
        palette = sorted(colors)
        index_of = {color: i for i, color in enumerate(palette)}
    else:
        quantization = "rgb332"
        palette = [(((i >> 5) & 7) * 255 // 7,
                    ((i >> 2) & 7) * 255 // 7,
                    (i & 3) * 255 // 3) for i in range(256)]
        index_of = {}
    padded = palette + [(0, 0, 0)] * (256 - len(palette))
    delay_cs = max(2, round(100 / fps))
    parts = [b"GIF89a",
             struct.pack("<HHBBB", width, height, 0xF7, 0, 0),
             b"".join(bytes(color) for color in padded)]
    if loop:
        parts.append(b"\x21\xff\x0bNETSCAPE2.0\x03\x01"
                     b"\x00\x00\x00")
    for raster in rasters:
        if quantization == "exact":
            indices = bytes(map(
                index_of.__getitem__,
                zip(raster[0::3], raster[1::3], raster[2::3])))
        else:
            indices = bytes(
                ((raster[at] >> 5) << 5)
                | ((raster[at + 1] >> 5) << 2)
                | (raster[at + 2] >> 6)
                for at in range(0, len(raster), 3))
        parts.append(b"\x21\xf9\x04\x00"
                     + struct.pack("<H", delay_cs) + b"\x00\x00")
        parts.append(b"\x2c" + struct.pack(
            "<HHHHB", 0, 0, width, height, 0))
        parts.append(bytes([8]) + _sub_blocks(_gif_lzw(indices)))
    parts.append(b"\x3b")
    meta = {"palette_size": len(palette),
            "palette": ["#%02x%02x%02x" % color
                        for color in palette],
            "quantization": quantization,
            "frame_delay_cs": delay_cs,
            "loop_count": 0 if loop else 1,
            "loop_forever": bool(loop)}
    return b"".join(parts), meta


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I",
                          binascii.crc32(kind + data) & 0xFFFFFFFF))


def _encode_png(raster: bytes, width: int, height: int) -> bytes:
    stride = width * 3
    raw = b"".join(b"\x00" + raster[row * stride:(row + 1) * stride]
                   for row in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(raw, 6))
            + _png_chunk(b"IEND", b""))


# --- Procedural audio + mux (stdlib wave/RIFF only) -----------
# The soundtrack is synthesized deterministically from the same
# simulated states that produced the frames: an ambient pad from
# the scene seed, a phase-continuous motion tone from aggregate
# kinetic energy, contact thumps from the per-frame contact
# delta, and pentatonic plucks for the fastest entities (pitch
# from entity id + height, stereo pan from x). ``wav`` returns
# that track as a real WAV; ``avi`` muxes it with uncompressed
# DIB frames into a real RIFF AVI (interleaved 00db/01wb chunks
# in movi, idx1 index); ``audio=True`` on gif/png_sequence
# attaches the WAV plus a sync manifest binding the audio hash
# to the frame chain. WebM/MP4 mux this same soundtrack
# through the probed ffmpeg provision above.

AUDIO_SAMPLE_RATES = (8000, 11025, 16000, 22050, 44100, 48000)
MAX_AUDIO_SAMPLES = 1_500_000
MAX_AUDIO_EVENTS = 512
MAX_AUDIO_WORK = 8_000_000
_PENTATONIC = (1.0, 9 / 8, 5 / 4, 3 / 2, 5 / 3, 2.0, 9 / 4,
               5 / 2, 3.0)
_ROOTS_HZ = (110.0, 130.81, 146.83, 164.81, 196.0, 220.0)


def _audio_events(scenes_states: list[tuple],
                  frame_rows: list, fps: int) -> tuple:
    scene0 = scenes_states[0][0]
    root = _ROOTS_HZ[int(hashlib.sha256(
        f"{scene0['name']}:{scene0['seed']}".encode()
    ).hexdigest()[:8], 16) % len(_ROOTS_HZ)]
    events: list[dict[str, Any]] = []
    motion: list[tuple[float, float]] = []
    prev_contacts = 0
    for idx, (scene, state) in enumerate(scenes_states):
        row = frame_rows[idx] if idx < len(frame_rows) else {}
        contacts = row.get("contacts", state.get("contacts", 0))
        delta = max(0, int(contacts) - prev_contacts) \
            if idx else 0
        prev_contacts = int(contacts)
        ents = [e for e in state["entities"]
                if not e["static"]]
        speeds = [(math.hypot(e["vx"], e["vy"]), e)
                  for e in ents]
        energy = sum(s * s for s, _ in speeds)
        motion.append((energy, max(
            (s for s, _ in speeds), default=0.0)))
        bounds_w = max(1.0, scene["bounds"]["width"])
        bounds_h = max(1.0, scene["bounds"]["height"])
        if delta:
            moving_x = [e["x"] for s, e in speeds if s > 1.0]
            pan = (2.0 * (sum(moving_x) / len(moving_x))
                   / bounds_w - 1.0) if moving_x else 0.0
            events.append({
                "frame": idx, "time_s": round(idx / fps, 6),
                "kind": "contact",
                "freq_hz": round(55.0 + 11.0 * min(delta, 8), 3),
                "gain": round(min(0.9, 0.35 + 0.08 * delta), 4),
                "pan": round(max(-1.0, min(1.0, pan)), 4),
                "contacts": delta, "duration_s": 0.25})
        fastest = sorted(speeds,
                         key=lambda p: (-p[0], p[1]["id"]))[:3]
        top = fastest[0][0] if fastest else 0.0
        for speed, ent in fastest:
            if speed < 30.0 or speed < 0.25 * top:
                continue
            step = int(hashlib.sha256(
                ent["id"].encode()).hexdigest()[:8], 16)
            octave = 2.0 if ent["y"] < bounds_h / 3 else 1.0
            events.append({
                "frame": idx, "time_s": round(idx / fps, 6),
                "kind": "pluck", "entity": ent["id"],
                "freq_hz": round(
                    root * 2.0 * octave
                    * _PENTATONIC[step % len(_PENTATONIC)], 3),
                "gain": round(min(
                    0.5, 0.12 + 0.38 * speed
                    / max(1.0, top)), 4),
                "pan": round(max(-1.0, min(
                    1.0, 2.0 * ent["x"] / bounds_w - 1.0)), 4),
                "speed": round(speed, 3),
                "duration_s": 0.6})
    return root, events, motion


def _synthesize_audio(scenes_states: list[tuple],
                      frame_rows: list, *, fps: int,
                      sample_rate: int) -> dict[str, Any]:
    """Stereo int16 PCM + WAV bytes, or a named budget refusal.

    Sample count is round(frames * sample_rate / fps) so the
    audio duration tracks the video duration to <1 sample;
    per-frame offsets are round(i * sample_rate / fps).
    """
    frame_count = len(scenes_states)
    total = round(frame_count * sample_rate / fps)
    if total > MAX_AUDIO_SAMPLES:
        return _bad(
            f"audio samples {total} ({frame_count} frames at "
            f"{fps} fps, {sample_rate} Hz) exceeds sample "
            f"budget {MAX_AUDIO_SAMPLES}; reduce frames or "
            "sample_rate or raise fps (refused, never clamped)")
    wav_bytes_est = 44 + total * 4
    if wav_bytes_est > MAX_ANIMATION_BYTES:
        return _bad(
            f"audio wav export ~{wav_bytes_est} bytes exceeds "
            f"byte cap {MAX_ANIMATION_BYTES}; reduce frames, "
            "sample_rate, or raise fps "
            "(refused, never clamped)")
    root, events, motion = _audio_events(
        scenes_states, frame_rows, fps)
    if len(events) > MAX_AUDIO_EVENTS:
        return _bad(
            f"audio events {len(events)} exceeds event budget "
            f"{MAX_AUDIO_EVENTS}; reduce frames/entities "
            "(refused, never clamped)")
    work = 3 * total + sum(
        int(e["duration_s"] * sample_rate) for e in events)
    if work > MAX_AUDIO_WORK:
        return _bad(
            f"audio synthesis work {work} voice-samples "
            f"exceeds budget {MAX_AUDIO_WORK}; reduce frames "
            "or sample_rate (refused, never clamped)")
    offsets = [round(i * sample_rate / fps)
               for i in range(frame_count + 1)]
    left = [0.0] * total
    right = [0.0] * total
    max_energy = max((e for e, _ in motion), default=0.0)
    phase_pad = phase_fifth = phase_motion = 0.0
    two_pi = 2.0 * math.pi
    for idx in range(frame_count):
        energy, _top = motion[idx]
        frac = math.sqrt(energy / max_energy) \
            if max_energy > 0 else 0.0
        motion_freq = root * (1.0 + frac)
        motion_gain = 0.03 + 0.10 * frac
        for at in range(offsets[idx], offsets[idx + 1]):
            t = at / sample_rate
            tremolo = 0.75 + 0.25 * math.sin(
                two_pi * 0.1 * t)
            pad = tremolo * (
                0.055 * math.sin(phase_pad)
                + 0.035 * math.sin(phase_fifth))
            tone = motion_gain * math.sin(phase_motion)
            left[at] = pad + tone
            right[at] = pad + tone
            phase_pad += two_pi * (root / 2.0) / sample_rate
            phase_fifth += two_pi * (root * 0.75) / sample_rate
            phase_motion += two_pi * motion_freq / sample_rate
    for event in events:
        start = offsets[event["frame"]]
        span = min(total - start,
                   int(event["duration_s"] * sample_rate))
        if span <= 0:
            continue
        pan = event["pan"]
        gain_l = event["gain"] * math.sqrt((1.0 - pan) / 2.0)
        gain_r = event["gain"] * math.sqrt((1.0 + pan) / 2.0)
        tau = 0.05 if event["kind"] == "contact" else 0.18
        for n in range(span):
            t = n / sample_rate
            env = math.exp(-t / tau)
            if event["kind"] == "contact":
                phase = two_pi * event["freq_hz"] * (
                    t - 0.15 * t * t / event["duration_s"])
                sample = env * math.sin(phase)
            else:
                phase = two_pi * event["freq_hz"] * t
                sample = env * (
                    math.sin(phase)
                    + 0.3 * math.sin(2.0 * phase))
            left[start + n] += gain_l * sample
            right[start + n] += gain_r * sample
    peak = max((max(abs(v) for v in left),
                max(abs(v) for v in right)), default=0.0)
    scale = 0.95 / peak if peak > 0.95 else 1.0
    pcm = bytearray()
    square_sum = 0.0
    for lv, rv in zip(left, right):
        for value in (lv, rv):
            scaled = value * scale
            square_sum += scaled * scaled
            pcm += struct.pack(
                "<h", max(-32768, min(
                    32767, round(scaled * 32767))))
    pcm = bytes(pcm)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    wav_blob = buffer.getvalue()
    kinds: dict[str, int] = {}
    for event in events:
        kinds[event["kind"]] = kinds.get(event["kind"], 0) + 1
    receipt = {
        "format": "wav", "media_type": "audio/wav",
        "encoding": "pcm_s16le", "channels": 2,
        "sample_width_bytes": 2, "sample_rate": sample_rate,
        "samples": total, "duration_s": round(
            total / sample_rate, 6),
        "bytes": len(wav_blob),
        "sha256": hashlib.sha256(wav_blob).hexdigest(),
        "pcm_sha256": hashlib.sha256(pcm).hexdigest(),
        "pcm_bytes": len(pcm),
        "peak": round(peak * scale, 6),
        "rms": round(math.sqrt(
            square_sum / max(1, total * 2)), 6),
        "root_hz": root, "events": events,
        "event_counts": kinds,
        "synthesis": "ambient pad (scene seed root) + motion "
                     "tone (kinetic energy) + contact thumps "
                     "(contact delta) + pentatonic plucks "
                     "(fastest entities, pan by x)",
        "proof": "local-deterministic-synthesis"}
    return {"receipt": receipt, "wav": wav_blob, "pcm": pcm,
            "offsets": offsets, "work": work}


def _mux_manifest(frame_rows: list, *, fps: int,
                  sample_rate: int, audio: dict,
                  video: dict,
                  encoder: dict | None = None) -> dict[str, Any]:
    receipt = audio["receipt"]
    offsets = audio["offsets"]
    frames = []
    for idx, row in enumerate(frame_rows):
        row["audio_sample_offset"] = offsets[idx]
        row["audio_time_s"] = round(idx / fps, 6)
        frames.append({
            "index": idx, "time_s": round(idx / fps, 6),
            "frame_hash": row.get("frame_hash"),
            "chain_hash": row.get("chain_hash"),
            "raster_sha256": row.get("raster_sha256"),
            "audio_sample_offset": offsets[idx],
            "audio_samples": offsets[idx + 1] - offsets[idx]})
    manifest = {
        "format": "world-render-mux-manifest/1",
        "kind": "audio_video_sync",
        "honest_name": "procedural WAV soundtrack + frame "
                       "chain sync manifest; avi carries both "
                       "streams in one RIFF container, webm/mp4 "
                       "carry both through a probed ffmpeg "
                       "provision (ffprobe-verified) or refuse "
                       "provision_required",
        "fps": fps, "frame_count": len(frame_rows),
        "frame_delay_s": round(1 / fps, 6),
        "video_duration_s": round(len(frame_rows) / fps, 6),
        "chain_hash": frame_rows[-1].get("chain_hash")
        if frame_rows else None,
        "video": video,
        "audio": {k: v for k, v in receipt.items()
                  if k != "events"},
        "audio_events": receipt["events"],
        "sync": {
            "sample_rate": sample_rate,
            "samples_per_frame_nominal": round(
                sample_rate / fps, 6),
            "frame_sample_offsets": offsets,
            "audio_samples": receipt["samples"],
            "audio_duration_s": receipt["duration_s"],
            "duration_delta_samples": receipt["samples"]
            - round(len(frame_rows) * sample_rate / fps),
            "max_av_drift_samples": 0,
            "rule": "frame i starts at sample "
                    "round(i*sample_rate/fps); audio slices "
                    "interleave with frames in avi movi"},
        "mp4": ({"status": "exported_probe_verified",
                 "sha256": encoder["sha256"],
                 "video_codec": encoder["video_codec"],
                 "audio_codec": encoder["audio_codec"]}
                if encoder and encoder["format"] == "mp4"
                else _provision_contract("mp4")),
        "webm": ({"status": "exported_probe_verified",
                  "sha256": encoder["sha256"],
                  "video_codec": encoder["video_codec"],
                  "audio_codec": encoder["audio_codec"]}
                 if encoder and encoder["format"] == "webm"
                 else _provision_contract("webm")),
        "frames": frames}
    if encoder is not None:
        manifest["encoder_receipt"] = encoder
        manifest["export_sha256"] = encoder["sha256"]
    manifest["manifest_sha256"] = _hash(manifest)
    return manifest


def _riff_chunk(kind: bytes, data: bytes) -> bytes:
    pad = b"\x00" if len(data) % 2 else b""
    return kind + struct.pack("<I", len(data)) + data + pad


def _riff_list(kind: bytes, data: bytes) -> bytes:
    return _riff_chunk(b"LIST", kind + data)


def _dib_frame(raster: bytes, width: int,
               height: int) -> bytes:
    """Top-down RGB raster -> bottom-up BGR DIB, rows padded
    to a 4-byte stride (BI_RGB 24bpp)."""
    stride = ((width * 3 + 3) // 4) * 4
    pad = b"\x00" * (stride - width * 3)
    rows = []
    for yy in range(height - 1, -1, -1):
        row = raster[yy * width * 3:(yy + 1) * width * 3]
        bgr = bytearray(len(row))
        bgr[0::3] = row[2::3]
        bgr[1::3] = row[1::3]
        bgr[2::3] = row[0::3]
        rows.append(bytes(bgr) + pad)
    return b"".join(rows)


def _encode_avi(rasters: list[bytes], width: int, height: int,
                *, fps: int, audio: dict) -> bytes:
    """Real RIFF AVI: uncompressed DIB video + PCM audio,
    interleaved per frame in movi, with an idx1 index whose
    offsets are relative to the 'movi' fourcc."""
    receipt = audio["receipt"]
    sample_rate = receipt["sample_rate"]
    pcm = audio["pcm"]
    offsets = audio["offsets"]
    frames = [_dib_frame(r, width, height) for r in rasters]
    frame_bytes = len(frames[0]) if frames else 0
    avih = struct.pack(
        "<14I", round(1_000_000 / fps),
        frame_bytes * fps + sample_rate * 4, 0,
        0x10 | 0x100, len(frames), 0, 2,
        max(frame_bytes, sample_rate * 4 // max(1, fps)),
        width, height, 0, 0, 0, 0)
    v_strh = struct.pack(
        "<4s4sIHH8I4h", b"vids", b"DIB ", 0, 0, 0, 0, 1, fps,
        0, len(frames), frame_bytes, 0xFFFFFFFF, 0,
        0, 0, width, height)
    v_strf = struct.pack(
        "<IiiHHIIiiII", 40, width, height, 1, 24, 0,
        frame_bytes, 2835, 2835, 0, 0)
    a_strh = struct.pack(
        "<4s4sIHH8I4h", b"auds", b"\x00\x00\x00\x00", 0, 0, 0,
        0, 4, sample_rate * 4, 0, receipt["samples"],
        sample_rate * 4 // max(1, fps), 0xFFFFFFFF, 4,
        0, 0, 0, 0)
    a_strf = struct.pack(
        "<HHIIHHH", 1, 2, sample_rate, sample_rate * 4, 4, 16,
        0)
    hdrl = _riff_list(
        b"hdrl",
        _riff_chunk(b"avih", avih)
        + _riff_list(b"strl", _riff_chunk(b"strh", v_strh)
                     + _riff_chunk(b"strf", v_strf))
        + _riff_list(b"strl", _riff_chunk(b"strh", a_strh)
                     + _riff_chunk(b"strf", a_strf)))
    movi_data = bytearray()
    index = []
    for idx, frame in enumerate(frames):
        for kind, chunk, flags in (
                (b"00db", frame, 0x10),
                (b"01wb", pcm[offsets[idx] * 4:
                              offsets[idx + 1] * 4], 0)):
            # idx1 offset: relative to the 'movi' fourcc, so
            # the first chunk (right after it) sits at 4.
            index.append((kind, flags, 4 + len(movi_data),
                          len(chunk)))
            movi_data += _riff_chunk(kind, chunk)
    movi = _riff_list(b"movi", bytes(movi_data))
    idx1 = _riff_chunk(b"idx1", b"".join(
        struct.pack("<4sIII", kind, flags, offset, size)
        for kind, flags, offset, size in index))
    body = b"AVI " + hdrl + movi + idx1
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _binary_export(scenes_states: list[tuple], frame_rows: list,
                   animation_format: str, *, fps: int, loop: bool,
                   width: int, height: int, audio: bool = False,
                   audio_sample_rate: int = 22050
                   ) -> dict[str, Any]:
    """GIF/PNG-sequence/AVI/WAV artifact, or a named refusal.

    Mutates frame_rows with raster hashes (chain already fixed)
    and, when audio is on, per-frame audio sample offsets.
    Returns export/media_type/export_bytes/export_sha256 plus
    dimension/audio/mux fields, or an _bad refusal dict.
    """
    frame_count = len(scenes_states)
    want_audio = audio or animation_format in (
        "avi", "wav", "webm", "mp4")
    audio_out: dict[str, Any] = {}
    if animation_format == "wav":
        synth = _synthesize_audio(
            scenes_states, frame_rows, fps=fps,
            sample_rate=audio_sample_rate)
        if synth.get("ok") is False:
            return synth
        receipt = synth["receipt"]
        manifest = _mux_manifest(
            frame_rows, fps=fps,
            sample_rate=audio_sample_rate, audio=synth,
            video={"format": "none",
                   "note": "soundtrack only; frame chain "
                           "bound in this manifest"})
        encoded = base64.b64encode(synth["wav"]).decode()
        export = {"format": "wav", "encoding": "base64",
                  "media_type": "audio/wav",
                  "data_base64": encoded, **receipt,
                  "mux_manifest": manifest}
        return {"export": export, "media_type": "audio/wav",
                "export_bytes": len(synth["wav"]),
                "export_sha256": receipt["sha256"],
                "export_base64": encoded,
                "audio": {**receipt, "data_base64": encoded},
                "audio_base64": encoded,
                "audio_sha256": receipt["sha256"],
                "mux_manifest": manifest,
                "mux_sha256": manifest["manifest_sha256"],
                "duration_s": receipt["duration_s"],
                "audio_work": synth["work"]}
    if animation_format in PROVISION_FORMATS and (
            width % 2 or height % 2):
        return _bad(
            f"{animation_format} export needs even pixel "
            f"dimensions for yuv420p, got {width}x{height}; "
            "use e.g. pixel_width=160 pixel_height=120 "
            "(refused, never clamped or padded silently)")
    total_pixels = frame_count * width * height
    if total_pixels > MAX_EXPORT_TOTAL_PIXELS:
        return _bad(
            f"export pixels {total_pixels} "
            f"({frame_count} frames x {width}x{height}) exceeds "
            f"pixel budget {MAX_EXPORT_TOTAL_PIXELS}; reduce "
            "frames or pixel_width/pixel_height "
            "(refused, never clamped)")
    if animation_format == "avi":
        dib_stride = ((width * 3 + 3) // 4) * 4
        est = (frame_count * (dib_stride * height + 8)
               + round(frame_count * audio_sample_rate / fps)
               * 4 + 8192)
        if est > MAX_ANIMATION_BYTES:
            return _bad(
                f"avi export ~{est} bytes (uncompressed DIB "
                f"{width}x{height} x {frame_count} frames + "
                f"PCM audio) exceeds byte cap "
                f"{MAX_ANIMATION_BYTES}; reduce frames or "
                "pixel dimensions (refused, never clamped)")
    work = _raster_work(scenes_states, width, height)
    if work > MAX_RASTER_WORK:
        return _bad(
            f"raster work {work} pixel-tests exceeds budget "
            f"{MAX_RASTER_WORK}; reduce entities, frames, or "
            "pixel dimensions (refused, never clamped)")
    rasters = [_rasterize(scene, state, width, height)
               for scene, state in scenes_states]
    for row, raster in zip(frame_rows, rasters):
        row["raster_sha256"] = hashlib.sha256(raster).hexdigest()
        row["width"] = width
        row["height"] = height
    duration_s = round(frame_count / fps, 6)
    synth = None
    if want_audio:
        synth = _synthesize_audio(
            scenes_states, frame_rows, fps=fps,
            sample_rate=audio_sample_rate)
        if synth.get("ok") is False:
            return synth
    if animation_format == "avi":
        blob = _encode_avi(rasters, width, height, fps=fps,
                           audio=synth)
        if len(blob) > MAX_ANIMATION_BYTES:
            return _bad(
                f"avi export {len(blob)} bytes exceeds byte "
                f"cap {MAX_ANIMATION_BYTES}; reduce frames "
                "or pixel dimensions (refused, never clamped)")
        receipt = synth["receipt"]
        video = {"format": "avi", "codec": "dib_rgb24",
                 "width": width, "height": height,
                 "sha256": hashlib.sha256(blob).hexdigest(),
                 "bytes": len(blob)}
        manifest = _mux_manifest(
            frame_rows, fps=fps,
            sample_rate=audio_sample_rate, audio=synth,
            video=video)
        encoded = base64.b64encode(blob).decode()
        export = {"format": "avi", "encoding": "base64",
                  "media_type": "video/x-msvideo",
                  "data_base64": encoded, "width": width,
                  "height": height,
                  "frame_count": frame_count, "fps": fps,
                  "video_codec": "uncompressed DIB (BI_RGB "
                                 "24bpp, bottom-up BGR)",
                  "audio_codec": "pcm_s16le stereo",
                  "audio": receipt,
                  "mux_manifest": manifest}
        return {"export": export,
                "media_type": "video/x-msvideo",
                "export_bytes": len(blob),
                "export_sha256": video["sha256"],
                "export_base64": encoded,
                "audio": receipt,
                "audio_sha256": receipt["sha256"],
                "mux_manifest": manifest,
                "mux_sha256": manifest["manifest_sha256"],
                "width": width, "height": height,
                "dimensions": [width, height],
                "duration_s": duration_s,
                "raster_work": work,
                "audio_work": synth["work"]}
    if animation_format in PROVISION_FORMATS:
        encoded_out = _encode_provisioned(
            animation_format, rasters, width, height,
            fps=fps, audio=synth)
        if encoded_out.get("ok") is False:
            return encoded_out
        blob = encoded_out["blob"]
        encoder = encoded_out["encoder_receipt"]
        receipt = synth["receipt"]
        video = {"format": animation_format,
                 "codec": encoder["video_codec"],
                 "audio_codec": encoder["audio_codec"],
                 "width": width, "height": height,
                 "sha256": encoder["sha256"],
                 "bytes": len(blob)}
        manifest = _mux_manifest(
            frame_rows, fps=fps,
            sample_rate=audio_sample_rate, audio=synth,
            video=video, encoder=encoder)
        encoded = base64.b64encode(blob).decode()
        export = {"format": animation_format,
                  "encoding": "base64",
                  "media_type": encoder["media_type"],
                  "data_base64": encoded, "width": width,
                  "height": height,
                  "frame_count": frame_count, "fps": fps,
                  "video_codec": encoder["video_codec"],
                  "audio_codec": encoder["audio_codec"],
                  "encoder_receipt": encoder,
                  "encoder_probe": encoded_out["probe"],
                  "audio": receipt,
                  "mux_manifest": manifest}
        return {"export": export,
                "media_type": encoder["media_type"],
                "export_bytes": len(blob),
                "export_sha256": encoder["sha256"],
                "export_base64": encoded,
                "audio": receipt,
                "audio_sha256": receipt["sha256"],
                "mux_manifest": manifest,
                "mux_sha256": manifest["manifest_sha256"],
                "encoder_receipt": encoder,
                "encoder_probe": encoded_out["probe"],
                "width": width, "height": height,
                "dimensions": [width, height],
                "duration_s": duration_s,
                "raster_work": work,
                "audio_work": synth["work"]}
    if synth is not None:
        receipt = synth["receipt"]
        audio_out = {
            "audio": {**receipt,
                      "data_base64": base64.b64encode(
                          synth["wav"]).decode()},
            "audio_base64": base64.b64encode(
                synth["wav"]).decode(),
            "audio_sha256": receipt["sha256"],
            "audio_work": synth["work"]}
    if animation_format == "gif":
        blob, meta = _encode_gif(rasters, width, height, fps, loop)
        total_out = len(blob) + (
            len(synth["wav"]) if synth else 0)
        if total_out > MAX_ANIMATION_BYTES:
            return _bad(
                f"gif export {total_out} bytes"
                + (" (gif + wav soundtrack)" if synth else "")
                + f" exceeds byte cap {MAX_ANIMATION_BYTES}; "
                "reduce frames or pixel dimensions "
                "(refused, never clamped)")
        encoded = base64.b64encode(blob).decode()
        export = {"format": "gif89a", "encoding": "base64",
                  "media_type": "image/gif", "data_base64": encoded,
                  "width": width, "height": height,
                  "frame_count": frame_count, "fps": fps,
                  **meta}
        if synth is not None:
            manifest = _mux_manifest(
                frame_rows, fps=fps,
                sample_rate=audio_sample_rate, audio=synth,
                video={"format": "gif89a", "width": width,
                       "height": height,
                       "sha256": hashlib.sha256(
                           blob).hexdigest(),
                       "bytes": len(blob),
                       "note": "GIF carries no audio; the "
                               "WAV rides alongside, bound "
                               "by this manifest"})
            export["audio"] = audio_out["audio"]
            export["mux_manifest"] = manifest
            audio_out["mux_manifest"] = manifest
            audio_out["mux_sha256"] = \
                manifest["manifest_sha256"]
        return {"export": export, "media_type": "image/gif",
                "export_bytes": total_out, **audio_out,
                "export_sha256": hashlib.sha256(blob).hexdigest(),
                "export_base64": encoded,
                "width": width, "height": height,
                "dimensions": [width, height],
                "duration_s": duration_s,
                "raster_work": work, **meta}
    pngs = [_encode_png(raster, width, height)
            for raster in rasters]
    total_bytes = sum(len(png) for png in pngs) + (
        len(synth["wav"]) if synth else 0)
    if total_bytes > MAX_ANIMATION_BYTES:
        return _bad(
            f"png_sequence export {total_bytes} bytes"
            + (" (png frames + wav soundtrack)" if synth
               else "")
            + f" exceeds byte cap {MAX_ANIMATION_BYTES}; "
            "reduce frames or pixel dimensions "
            "(refused, never clamped)")
    frames = []
    for idx, (row, png) in enumerate(zip(frame_rows, pngs)):
        row["png_sha256"] = hashlib.sha256(png).hexdigest()
        row["png_bytes"] = len(png)
        frames.append({
            "index": idx,
            "filename": f"frame_{idx:03d}.png",
            "media_type": "image/png", "encoding": "base64",
            "data_base64": base64.b64encode(png).decode(),
            "bytes": len(png), "sha256": row["png_sha256"],
            "width": width, "height": height,
            "frame_hash": row.get("frame_hash"),
            "chain_hash": row.get("chain_hash"),
            "raster_sha256": row["raster_sha256"]})
    export = {
        "format": "world-render-video-manifest/1",
        "kind": "png_frame_sequence",
        "honest_name": "PNG frame sequence + video manifest; "
                       "not an mp4 container",
        "mp4": _provision_contract("mp4"),
        "webm": _provision_contract("webm"),
        "fps": fps, "loop": loop, "frame_count": frame_count,
        "width": width, "height": height,
        "duration_s": duration_s,
        "frame_delay_s": round(1 / fps, 6),
        "frames": frames}
    if synth is not None:
        manifest = _mux_manifest(
            frame_rows, fps=fps,
            sample_rate=audio_sample_rate, audio=synth,
            video={"format": "png_frame_sequence",
                   "width": width, "height": height,
                   "frames": len(pngs)})
        export["audio"] = audio_out["audio"]
        export["mux_manifest"] = manifest
        audio_out["mux_manifest"] = manifest
        audio_out["mux_sha256"] = manifest["manifest_sha256"]
    return {"export": export, "media_type": "application/json",
            "export_bytes": total_bytes,
            "export_sha256": hashlib.sha256(
                b"".join(pngs)).hexdigest(),
            "manifest_sha256": _hash([
                {k: v for k, v in frame.items()
                 if k != "data_base64"} for frame in frames]),
            "width": width, "height": height,
            "dimensions": [width, height],
            "duration_s": duration_s, "raster_work": work,
            **audio_out}



def _animate_scene(norm: dict[str, Any], *,
                   from_preset: bool, animation_format: str,
                   frame_count: int, stride: int, fps: int,
                   loop: bool, cols: int, rows: int,
                   chain_context: dict[str, Any] | None = None,
                   pixel_width: int = 320,
                   pixel_height: int = 240, audio: bool = False,
                   audio_sample_rate: int = 22050) -> dict:
    laws = _animation_laws(norm, from_preset=from_preset)
    if laws.get("ok") is False:
        return laws
    total_steps = stride * (frame_count - 1)
    entities = len(norm["entities"])
    active_pairs = len(_active_pairs(norm["entities"]))
    work = entities * max(1, total_steps)
    pair_checks = total_steps * active_pairs
    if work > MAX_ANIMATION_WORK:
        return _bad(
            f"animation work {work} entity-steps exceeds budget "
            f"{MAX_ANIMATION_WORK}; reduce entities, frames, or "
            "stride (refused, never clamped)")
    if pair_checks > MAX_ANIMATION_PAIR_CHECKS:
        return _bad(
            f"animation work {pair_checks} collision pair-checks "
            f"({total_steps} steps x {active_pairs} active pairs) "
            f"exceeds budget {MAX_ANIMATION_PAIR_CHECKS}; reduce "
            "entities, frames, or stride (refused, never clamped)")
    candidate_work, generation_work = \
        _candidate_work_estimate(norm, total_steps)
    if candidate_work > MAX_ANIMATION_CANDIDATE_WORK:
        return _bad(
            f"animation work {candidate_work} candidate-grid "
            f"checks including {generation_work} broadphase "
            f"pair-generation checks ({total_steps} steps over "
            f"{entities} entities) exceeds budget "
            f"{MAX_ANIMATION_CANDIDATE_WORK}; reduce entities, "
            "frames, or stride (refused, never clamped)")
    states = _animate_states(norm, laws, frame_count, stride)
    frame_rows = []
    genesis: dict[str, Any] = {"genesis": "world-animation",
                               "scene_hash": norm["scene_hash"],
                               "laws": laws}
    if chain_context:
        genesis["context"] = chain_context
    prev_chain = _hash(genesis)
    for idx, state in enumerate(states):
        steps = idx * stride
        frame_hash = _hash({"scene": norm["scene_hash"],
                            "laws": laws, "steps": steps,
                            "entities": state["entities"]})
        chain = _hash({"prev_chain_hash": prev_chain,
                       "frame_hash": frame_hash, "index": idx,
                       "steps": steps})
        frame_rows.append({
            "index": idx, "steps": steps,
            "sim_time": state["sim_time"],
            "frame_hash": frame_hash,
            "prev_chain_hash": prev_chain, "chain_hash": chain,
            "contacts": state["contacts"]})
        prev_chain = chain
    binary: dict[str, Any] = {}
    if animation_format in BINARY_ANIMATION_FORMATS:
        binary = _binary_export(
            [(norm, state) for state in states], frame_rows,
            animation_format, fps=fps, loop=loop,
            width=pixel_width, height=pixel_height,
            audio=audio, audio_sample_rate=audio_sample_rate)
        if binary.get("ok") is False:
            return binary
        export = binary["export"]
        media_type = binary["media_type"]
    elif animation_format == "animated_svg":
        export: Any = _animated_svg(norm, states, fps, loop)
        media_type = "image/svg+xml"
    elif animation_format == "ascii_filmstrip":
        export = "\n\n".join(
            f"--- frame {row['index']} steps={row['steps']} "
            f"hash={row['frame_hash'][:12]} ---\n"
            + _render_ascii_clipped(norm, state, cols, rows)
            for row, state in zip(frame_rows, states))
        media_type = "text/plain"
    else:
        export = {
            "format": "world-render-animation-manifest/1",
            "scene_hash": norm["scene_hash"], "laws": laws,
            "fps": fps, "loop": loop, "stride": stride,
            "frames": frame_rows}
        media_type = "application/json"
    if binary:
        export_bytes = binary["export_bytes"]
        export_sha256 = binary["export_sha256"]
    else:
        export_bytes = len(json.dumps(
            export, sort_keys=True, default=str).encode()) \
            if not isinstance(export, str) \
            else len(export.encode())
        export_sha256 = hashlib.sha256(
            (export if isinstance(export, str) else json.dumps(
                export, sort_keys=True)).encode()).hexdigest()
    if export_bytes > MAX_ANIMATION_BYTES:
        return _bad(
            f"animation export {export_bytes} bytes exceeds cap "
            f"{MAX_ANIMATION_BYTES}; reduce frames/entities")
    return {
        "ok": True, "action": "animate",
        "animation_format": animation_format,
        "media_type": media_type, "export": export,
        "export_bytes": export_bytes,
        "export_sha256": export_sha256,
        **{k: v for k, v in binary.items()
           if k not in ("export", "media_type", "export_bytes",
                        "export_sha256")},
        "fps": fps, "loop": loop, "stride": stride,
        "frame_count": frame_count, "frames": frame_rows,
        "chain_hash": prev_chain,
        "receipt": {
            "engine": ENGINE_VERSION,
            "scene": norm["name"], "seed": norm["seed"],
            "scene_hash": norm["scene_hash"], "laws": laws,
            "laws_hash": _hash(laws),
            "frame_count": frame_count, "stride": stride,
            "total_steps": total_steps,
            "fps": fps, "loop": loop, "work_entity_steps": work,
            "pixel_width": pixel_width,
            "pixel_height": pixel_height,
            "export_sha256": export_sha256,
            "work_pair_checks": pair_checks,
            "work_candidate_checks": candidate_work,
            "work_pair_generation_checks": generation_work,
            "active_pairs": active_pairs,
            "chain_hash": prev_chain,
            "proof": "local-deterministic-simulation",
            "provenance": {
                "organ": "world_render",
                "replay": "same scene/preset+seed+frames+stride"
                          " -> same chain_hash and export_sha256",
            },
        },
        "proof": "local-deterministic-simulation",
    }


def _animate_snapshots(snapshots: Any, *, animation_format: str,
                       fps: int, loop: bool, cols: int,
                       rows: int, pixel_width: int = 320,
                       pixel_height: int = 240,
                       audio: bool = False,
                       audio_sample_rate: int = 22050) -> dict:
    # Reuse frames validation/chain, then export that exact
    # sequence. JSON format is the frame manifest; SVG/ascii are
    # rendered per snapshot scene through the bridge conversion.
    fmt = "svg" if animation_format == "animated_svg" else "ascii"
    framed = _bridge_frames(snapshots, fmt, 0, cols, rows)
    if framed.get("ok") is False:
        return framed
    if animation_format in BINARY_ANIMATION_FORMATS:
        payloads = snapshots
        if isinstance(payloads, str):
            try:
                payloads = json.loads(payloads)
            except ValueError:
                return _bad("snapshots must be a JSON list of "
                            "living_world payloads")
        if not isinstance(payloads, list):
            return _bad("snapshots must be a list of "
                        "living_world payloads")
        scenes_states = []
        for payload in payloads:
            checked = normalize_living_snapshot(payload)
            if checked.get("ok") is False:
                return checked
            converted = living_snapshot_to_scene(
                checked["snapshot"])
            valid = validate_scene(converted["scene"])
            if valid.get("ok") is False:
                return _bad("converted scene refused by kernel: "
                            f"{valid['error']}")
            norm = valid["scene"]
            scenes_states.append(
                (norm, _simulate_with_laws(norm, 0)))
        frame_rows = [{
            "index": f["index"], "tick": f["tick"],
            "frame_hash": f["bridge_receipt"]["frame_hash"],
            "prev_chain_hash": f["prev_chain_hash"],
            "chain_hash": f["chain_hash"]}
            for f in framed["frames"]]
        binary = _binary_export(
            scenes_states, frame_rows, animation_format,
            fps=fps, loop=loop, width=pixel_width,
            height=pixel_height, audio=audio,
            audio_sample_rate=audio_sample_rate)
        if binary.get("ok") is False:
            return binary
        return {
            "ok": True, "action": "animate",
            "animation_format": animation_format,
            "media_type": binary["media_type"],
            "export": binary["export"],
            "export_bytes": binary["export_bytes"],
            "export_sha256": binary["export_sha256"],
            **{k: v for k, v in binary.items()
               if k not in ("export", "media_type",
                            "export_bytes", "export_sha256")},
            "fps": fps, "loop": loop,
            "frame_count": framed["frame_count"],
            "frames": frame_rows,
            "chain_hash": framed["chain_hash"],
            "world_id": framed["world_id"],
            "proof": "local-deterministic-simulation",
            "provenance": framed["provenance"],
        }
    if animation_format == "json_manifest":
        export: Any = {
            "format": "world-render-animation-manifest/1",
            "source": "living_world snapshots",
            "world_id": framed["world_id"], "fps": fps,
            "loop": loop,
            "frames": [{"index": f["index"], "tick": f["tick"],
                        "chain_hash": f["chain_hash"],
                        "frame_hash": f["bridge_receipt"]
                        ["frame_hash"]}
                       for f in framed["frames"]]}
        media_type = "application/json"
    elif animation_format == "ascii_filmstrip":
        export = "\n\n".join(
            f"--- frame {f['index']} tick={f['tick']} "
            f"hash={f['chain_hash'][:12]} ---\n{f['render']}"
            for f in framed["frames"])
        media_type = "text/plain"
    else:
        # Each bridge frame is a full SVG; nest them as timed
        # groups by stripping the outer svg tags. Bridge SVG is
        # kernel-generated from validated colors/ids.
        groups = []
        for idx, frame in enumerate(framed["frames"]):
            inner = frame["render"].split(">", 1)[1]
            inner = inner.rsplit("</svg>", 1)[0]
            groups.append(
                '<g opacity="0">'
                + _smil_opacity(idx, framed["frame_count"],
                                fps, loop)
                + inner + "</g>")
        export = ('<svg xmlns="http://www.w3.org/2000/svg" '
                  'width="800" height="600" '
                  'viewBox="0 0 800 600" '
                  f'data-animation="world-render-living" '
                  f'data-frames="{framed["frame_count"]}" '
                  f'data-fps="{fps}">' + "".join(groups)
                  + "</svg>")
        media_type = "image/svg+xml"
    export_bytes = len(export.encode()) if isinstance(
        export, str) else len(json.dumps(
            export, sort_keys=True).encode())
    if export_bytes > MAX_ANIMATION_BYTES:
        return _bad(
            f"animation export {export_bytes} bytes exceeds cap "
            f"{MAX_ANIMATION_BYTES}")
    return {
        "ok": True, "action": "animate",
        "animation_format": animation_format,
        "media_type": media_type, "export": export,
        "export_bytes": export_bytes,
        "export_sha256": hashlib.sha256(
            (export if isinstance(export, str) else json.dumps(
                export, sort_keys=True)).encode()).hexdigest(),
        "fps": fps, "loop": loop,
        "frame_count": framed["frame_count"],
        "frames": framed["frames"],
        "chain_hash": framed["chain_hash"],
        "world_id": framed["world_id"],
        "proof": "local-deterministic-simulation",
        "provenance": framed["provenance"],
    }


# --- Export gallery + publish packet ---------------------------
# One deterministic animation, every container it can honestly
# be: gif/webm/mp4/avi/png_sequence (wav optional) exported
# from the same frame chain into a hash-bound gallery manifest
# with a poster frame and a downscaled thumbnail PNG. A format
# that cannot export (webm/mp4 without the ffmpeg provision, a
# byte-budget refusal) is a named unavailable entry -- it never
# fails the whole gallery and never borrows another container's
# bytes. The publish packet binds manifest/poster/thumbnail/
# entry hashes for a host to act on; deployed and published
# are always False from this organ, because exporting a packet
# is not deploying it and a caller claim is not host proof.

GALLERY_FORMATS = ("gif", "webm", "mp4", "avi", "png_sequence",
                   "wav")
GALLERY_DEFAULT_FORMATS = ("gif", "webm", "mp4", "avi",
                           "png_sequence")
MAX_GALLERY_BYTES = 4_000_000
_GALLERY_ALIASES = {"png": "png_sequence",
                    "png-sequence": "png_sequence",
                    "frames": "png_sequence"}


def _gallery_formats(value: Any) -> tuple[list[str], str | None]:
    if value is None or value == "":
        return list(GALLERY_DEFAULT_FORMATS), None
    if isinstance(value, str):
        raw = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        raw = value
    else:
        return [], "gallery_formats must be a list or comma " \
                   "string of gif|webm|mp4|avi|png_sequence|wav"
    formats: list[str] = []
    for item in raw:
        name = _GALLERY_ALIASES.get(
            str(item).strip().lower(),
            str(item).strip().lower())
        if name not in GALLERY_FORMATS:
            return [], (f"gallery format {item!r} must be one "
                        f"of {GALLERY_FORMATS}")
        if name in formats:
            return [], (f"duplicate gallery format {name!r}; "
                        "refusing double export")
        formats.append(name)
    if not formats:
        return [], "gallery_formats must name at least one format"
    return formats, None


def _decode_own_png(blob: bytes) -> tuple[bytes, int, int] | None:
    """Decode a PNG this organ encoded (filter-0 rows, RGB24).

    Anything else returns None: the thumbnail path never
    guesses at a foreign PNG's filtering.
    """
    if not blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos, width, height, idat = 8, None, None, b""
    while pos + 8 <= len(blob):
        size = struct.unpack(">I", blob[pos:pos + 4])[0]
        kind = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + size]
        if kind == b"IHDR":
            width, height = struct.unpack(">II", data[:8])
            if data[8] != 8 or data[9] != 2:
                return None
        elif kind == b"IDAT":
            idat += data
        pos += 12 + size
    if not width or not height or not idat:
        return None
    try:
        raw = zlib.decompress(idat)
    except zlib.error:
        return None
    stride = width * 3
    if len(raw) != height * (stride + 1):
        return None
    rows = []
    for row in range(height):
        start = row * (stride + 1)
        if raw[start] != 0:
            return None
        rows.append(raw[start + 1:start + 1 + stride])
    return b"".join(rows), width, height


def _thumbnail_png(poster_blob: bytes, thumb_w: int,
                   thumb_h: int) -> dict[str, Any] | None:
    decoded = _decode_own_png(poster_blob)
    if decoded is None:
        return None
    raster, width, height = decoded
    out = bytearray()
    for y in range(thumb_h):
        src_y = min(height - 1, y * height // thumb_h)
        for x in range(thumb_w):
            src_x = min(width - 1, x * width // thumb_w)
            at = (src_y * width + src_x) * 3
            out += raster[at:at + 3]
    blob = _encode_png(bytes(out), thumb_w, thumb_h)
    return {"media_type": "image/png", "encoding": "base64",
            "data_base64": base64.b64encode(blob).decode(),
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "width": thumb_w, "height": thumb_h,
            "source_width": width, "source_height": height,
            "method": "nearest-neighbour downscale of the "
                      "poster frame raster"}


def _gallery_entry(fmt: str, out: dict[str, Any]) -> dict:
    if out.get("ok") is False:
        entry = {"format": fmt,
                 "status": ("provision_required"
                            if out.get("error_kind")
                            == "provision_required"
                            else "refused"),
                 "error_kind": out.get("error_kind"),
                 "error": out.get("error"),
                 "exported": False}
        if out.get("provision_required"):
            entry["provision_required"] = \
                out["provision_required"]
        return entry
    entry = {"format": fmt, "status": "exported",
             "exported": True,
             "media_type": out.get("media_type"),
             "bytes": out.get("export_bytes"),
             "sha256": out.get("export_sha256"),
             "width": out.get("width"),
             "height": out.get("height"),
             "frame_count": out.get("frame_count"),
             "fps": out.get("fps"),
             "duration_s": out.get("duration_s"),
             "chain_hash": out.get("chain_hash")}
    if fmt == "png_sequence":
        entry["export"] = out.get("export")
        entry["manifest_sha256"] = out.get("manifest_sha256")
    else:
        entry["data_base64"] = out.get("export_base64")
        entry["encoding"] = "base64"
    if out.get("encoder_receipt"):
        entry["encoder_receipt"] = out["encoder_receipt"]
        entry["proof"] = out["encoder_receipt"].get("proof")
    elif fmt in ("gif", "avi", "wav", "png_sequence"):
        entry["proof"] = "stdlib-encode; local-deterministic"
    if out.get("mux_sha256"):
        entry["mux_sha256"] = out["mux_sha256"]
    if out.get("audio_sha256"):
        entry["audio_sha256"] = out["audio_sha256"]
    return entry


def _manifest_core(manifest: dict[str, Any]) -> dict[str, Any]:
    """Hashable manifest core: entry/poster/thumbnail hashes
    and metadata, never the base64 payloads themselves."""
    core = {k: v for k, v in manifest.items()
            if k not in ("manifest_hash", "entries", "poster",
                         "thumbnail")}
    core["entries"] = [
        {k: e.get(k) for k in (
            "format", "status", "media_type", "bytes", "sha256",
            "width", "height", "frame_count", "fps",
            "duration_s", "chain_hash", "manifest_sha256",
            "mux_sha256", "audio_sha256", "proof",
            "error_kind")}
        for e in manifest.get("entries") or []]
    core["poster"] = {
        k: (manifest.get("poster") or {}).get(k) for k in (
            "index", "sha256", "bytes", "width", "height",
            "frame_hash", "chain_hash", "raster_sha256")}
    core["thumbnail"] = {
        k: (manifest.get("thumbnail") or {}).get(k)
        for k in ("sha256", "bytes", "width", "height")}
    return core


def _publish_packet(manifest: dict[str, Any], title: str
                    ) -> dict[str, Any]:
    core = {
        "kind": "world-publish-packet/1",
        "title": title,
        "gallery_manifest_hash": manifest["manifest_hash"],
        "scene_hash": manifest.get("scene_hash"),
        "world_id": manifest.get("world_id"),
        "chain_hash": manifest.get("chain_hash"),
        "frame_count": manifest.get("frame_count"),
        "fps": manifest.get("fps"),
        "dimensions": manifest.get("dimensions"),
        "entries": [{k: entry.get(k) for k in (
            "format", "status", "media_type", "bytes",
            "sha256")} for entry in manifest["entries"]],
        "exported_formats": manifest["exported_formats"],
        "unavailable_formats": manifest["unavailable_formats"],
        "poster_sha256": manifest["poster"]["sha256"],
        "thumbnail_sha256": manifest["thumbnail"]["sha256"],
        # Exporting a packet is not deploying it. Only a host
        # action outside this organ can change these, and the
        # organ never accepts a caller claim as that proof.
        "deployed": False,
        "published": False,
        "publish_status": "not_published",
        "host_action_required": [
            "host uploads/serves the exported containers",
            "host records the served URL/deployment receipt",
            "host re-verifies entry sha256 against served "
            "bytes before claiming published"],
        "proof": "local-deterministic-simulation; packet "
                 "hash-bound, deployment not performed",
    }
    return {**core, "packet_hash": _hash(core)}


def _gallery_verify(packet: Any, manifest: Any = None
                    ) -> dict[str, Any]:
    if isinstance(packet, str):
        try:
            packet = json.loads(packet)
        except ValueError:
            return _bad("publish_packet must be a packet object "
                        "or its JSON")
    if isinstance(packet, dict) and isinstance(
            packet.get("publish_packet"), dict):
        manifest = manifest or packet.get("gallery_manifest") \
            or packet.get("manifest")
        packet = packet["publish_packet"]
    if not isinstance(packet, dict) \
            or packet.get("kind") != "world-publish-packet/1":
        return _bad("publish_packet must be a "
                    "world-publish-packet/1 from action=gallery")
    findings: list[str] = []
    core = {k: v for k, v in packet.items()
            if k != "packet_hash"}
    if _hash(core) != packet.get("packet_hash"):
        findings.append("packet_hash_mismatch")
    if packet.get("deployed") is not False:
        findings.append(
            "deployed_claim_unverified: this organ never "
            "deploys; a host receipt is required")
    if packet.get("published") is not False:
        findings.append(
            "published_claim_unverified: this organ never "
            "publishes; a host receipt is required")
    if isinstance(manifest, str):
        try:
            manifest = json.loads(manifest)
        except ValueError:
            manifest = None
    if isinstance(manifest, dict):
        if _hash(_manifest_core(manifest)) \
                != manifest.get("manifest_hash"):
            findings.append("gallery_manifest_hash_mismatch")
        if manifest.get("manifest_hash") \
                != packet.get("gallery_manifest_hash"):
            findings.append("packet_manifest_mismatch")
        packet_entries = {(e.get("format"), e.get("sha256"))
                          for e in packet.get("entries") or []}
        manifest_entries = {(e.get("format"), e.get("sha256"))
                            for e in manifest.get("entries")
                            or []}
        if packet_entries != manifest_entries:
            findings.append("packet_entry_hash_mismatch")
    valid = not findings
    return {"ok": True, "action": "gallery_verify",
            "valid": valid, "findings": findings,
            "packet_hash": packet.get("packet_hash"),
            "gallery_manifest_hash":
                packet.get("gallery_manifest_hash"),
            "exported_formats": packet.get("exported_formats"),
            "unavailable_formats":
                packet.get("unavailable_formats"),
            # Even a valid packet proves no deployment.
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "packet hash re-verified; deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}


# --- Gallery publish audit ---------------------------------------
# Read-only audit of a gallery manifest + publish packet pair.
# gallery_verify only re-checks two hashes; the audit recomputes
# everything a host would rely on before serving the packet:
# payload hashes/bytes from the base64 itself, container magic,
# media types, dimensions/duration/frame-count/fps/chain
# consistency, provision honesty (a provision_required entry is
# never claimed encoded, an exported webm/mp4 must carry its
# encoder receipt), poster/thumbnail binding to the frame chain
# (thumbnail re-derived from the poster raster), unavailable
# formats named with reasons, and deployed/published enforced
# False -- a forged True is a critical finding, never echoed as
# fact. Findings use a closed vocabulary with fixed severities;
# caller strings are never echoed raw (title rides only escaped
# in the digest), and a packet/manifest carrying a secret or a
# filesystem path in a free-text field is refused named without
# echoing the value. The audit issues a hash-bound receipt;
# gallery_audit_verify recomputes that receipt (and, when the
# packet+manifest ride along, re-runs the whole audit).

AUDIT_SEVERITIES = ("critical", "high", "medium", "low", "info")
AUDIT_FINDING_SEVERITY = {
    "deployed_claim_forged": "critical",
    "published_claim_forged": "critical",
    "publish_status_claim_forged": "critical",
    "provision_claimed_encoded": "critical",
    "unavailable_payload_present": "critical",
    "packet_hash_mismatch": "high",
    "manifest_hash_mismatch": "high",
    "packet_manifest_binding_mismatch": "high",
    "packet_entry_mismatch": "high",
    "entry_payload_hash_mismatch": "high",
    "entry_payload_missing": "high",
    "poster_hash_mismatch": "high",
    "thumbnail_hash_mismatch": "high",
    "thumbnail_derivation_mismatch": "high",
    "poster_binding_mismatch": "high",
    "thumbnail_binding_mismatch": "high",
    "provision_proof_missing": "high",
    "container_signature_mismatch": "high",
    "chain_hash_mismatch": "high",
    "duplicate_format": "high",
    "unknown_format": "high",
    "entry_bytes_mismatch": "medium",
    "poster_bytes_mismatch": "medium",
    "thumbnail_bytes_mismatch": "medium",
    "dimension_mismatch": "medium",
    "duration_mismatch": "medium",
    "frame_count_mismatch": "medium",
    "fps_mismatch": "medium",
    "media_type_mismatch": "medium",
    "exported_formats_mismatch": "medium",
    "unavailable_formats_mismatch": "medium",
    "unavailable_reason_missing": "medium",
    "total_bytes_mismatch": "medium",
    "gallery_byte_budget_exceeded": "medium",
    "manifest_kind_mismatch": "medium",
    "poster_index_out_of_range": "medium",
    "thumbnail_upscale_claim": "medium",
    "png_frame_hash_mismatch": "high",
    "png_manifest_hash_mismatch": "high",
    "host_action_required_missing": "low",
    "unavailable_format_named": "info",
    "provision_required_honest": "info",
}
MAX_AUDIT_CHARS = 12_000_000
_AUDIT_MEDIA_TYPES = {
    "gif": "image/gif", "webm": "video/webm",
    "mp4": "video/mp4", "avi": "video/x-msvideo",
    "png_sequence": "application/json", "wav": "audio/wav"}
_AUDIT_SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|github_pat)_[A-Za-z0-9_]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAKIA[A-Z0-9]{12,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|password|passwd|"
               r"secret|access[_-]?token)\s*[:=]\s*\S+"),
    re.compile(r"(?:^|[\s\"'(=])/(?:home|Users|root|etc|var|"
               r"tmp|private)/\S*"),
    re.compile(r"\b[A-Za-z]:\\\\\S+"),
    re.compile(r"file://\S+"),
)
_AUDIT_SECRET_KEYS = {"password", "passwd", "secret",
                      "api_key", "apikey", "access_token",
                      "private_key", "credential",
                      "credentials"}
# Subtrees whose strings are organ-issued receipts/payloads, not
# caller free text: base64 payloads, the encoder receipt (it
# legitimately names the probed ffmpeg path), and the
# provision_required contract (install hint).
_AUDIT_SCAN_SKIP = {"data_base64", "encoder_receipt",
                    "provision_required"}


def _audit_escape(text: Any) -> str:
    """Escape caller text for the plain-word digest: HTML and
    markdown metacharacters neutralized, newlines flattened.
    The raw value never rides in audit output."""
    out = " ".join(str(text).split())
    out = out.replace("\\", "\\\\")
    for raw, esc in (("&", "&amp;"), ("<", "&lt;"),
                     (">", "&gt;"), ('"', "&quot;"),
                     ("'", "&#x27;"), ("`", "\\`"),
                     ("|", "\\|"), ("[", "\\["),
                     ("]", "\\]")):
        out = out.replace(raw, esc)
    return out[:200]


def _audit_secret_field(obj: Any, path: str = "") -> str | None:
    """Field path carrying a secret/filesystem path in caller
    free text, or None. Returns the path only, never the
    value, so the refusal cannot echo what it refuses."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            label = f"{path}.{key}" if path else str(key)
            if str(key).lower() in _AUDIT_SECRET_KEYS \
                    and value not in (None, "", False):
                return label
            if key in _AUDIT_SCAN_SKIP:
                continue
            found = _audit_secret_field(value, label)
            if found:
                return found
    elif isinstance(obj, list):
        for idx, value in enumerate(obj[:64]):
            found = _audit_secret_field(value, f"{path}[{idx}]")
            if found:
                return found
    elif isinstance(obj, str):
        for pattern in _AUDIT_SECRET_RES:
            if pattern.search(obj):
                return path or "value"
    return None


def _audit_b64(value: Any) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        return None


def _audit_signature_ok(fmt: str, blob: bytes) -> bool:
    if fmt == "gif":
        return blob[:6] in (b"GIF89a", b"GIF87a")
    if fmt == "avi":
        return blob[:4] == b"RIFF" and blob[8:12] == b"AVI "
    if fmt == "wav":
        return blob[:4] == b"RIFF" and blob[8:12] == b"WAVE"
    if fmt == "webm":
        return blob[:4] == b"\x1a\x45\xdf\xa3"
    if fmt == "mp4":
        return len(blob) >= 8 and blob[4:8] == b"ftyp"
    return True


def _audit_unwrap(value: Any, label: str) -> tuple[Any, str | None]:
    if isinstance(value, str):
        if len(value) > MAX_AUDIT_CHARS:
            return None, (f"{label} exceeds {MAX_AUDIT_CHARS} "
                          "chars; audit input refused named, "
                          "never truncated")
        try:
            return json.loads(value), None
        except ValueError:
            return None, f"{label} must be an object or its JSON"
    return value, None


def _gallery_audit(packet: Any, manifest: Any = None
                   ) -> dict[str, Any]:
    if isinstance(packet, dict) and isinstance(
            packet.get("publish_packet"), dict):
        manifest = manifest or packet.get("gallery_manifest") \
            or packet.get("manifest")
        packet = packet["publish_packet"]
    packet, problem = _audit_unwrap(packet, "publish_packet")
    if problem:
        return _bad(problem)
    manifest, problem = _audit_unwrap(
        manifest, "gallery_manifest")
    if problem:
        return _bad(problem)
    if not isinstance(packet, dict) \
            or packet.get("kind") != "world-publish-packet/1":
        return _bad(
            "publish_packet must be a world-publish-packet/1 "
            "from action=gallery; audit needs the packet "
            "(POST-only, never a query string)")
    if not isinstance(manifest, dict):
        return _bad(
            "gallery_manifest is required for audit: the "
            "packet alone binds hashes, the manifest carries "
            "the entries/poster/thumbnail to recompute "
            "(POST-only, never a query string)")
    for label, obj in (("publish_packet", packet),
                       ("gallery_manifest", manifest)):
        size = len(json.dumps(obj, default=str))
        if size > MAX_AUDIT_CHARS:
            return _bad(
                f"{label} exceeds {MAX_AUDIT_CHARS} chars; "
                "audit input refused named, never truncated")
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit refuses and never echoes it -- "
                "remove it and re-export the gallery")
    findings: list[dict[str, Any]] = []

    def add(code: str, detail: str,
            fmt: str | None = None) -> None:
        row: dict[str, Any] = {
            "code": code,
            "severity": AUDIT_FINDING_SEVERITY[code],
            "detail": detail}
        if fmt in GALLERY_FORMATS:
            row["format"] = fmt
        findings.append(row)

    # Deployed/published enforcement: forged claims critical.
    if packet.get("deployed") is not False:
        add("deployed_claim_forged",
            "packet claims deployed; this organ never deploys "
            "and a caller claim is not a host receipt")
    if packet.get("published") is not False:
        add("published_claim_forged",
            "packet claims published; this organ never "
            "publishes and a caller claim is not a host "
            "receipt")
    if packet.get("publish_status") != "not_published":
        add("publish_status_claim_forged",
            "publish_status is not not_published; only a host "
            "receipt outside this organ can change it")
    if not packet.get("host_action_required"):
        add("host_action_required_missing",
            "packet names no host action still required")
    # Hash/manifest recomputation.
    packet_core = {k: v for k, v in packet.items()
                   if k != "packet_hash"}
    recomputed_packet = _hash(packet_core)
    if recomputed_packet != packet.get("packet_hash"):
        add("packet_hash_mismatch",
            "packet_hash does not recompute from packet core")
    if manifest.get("kind") != "world-export-gallery/1":
        add("manifest_kind_mismatch",
            "manifest kind is not world-export-gallery/1")
    recomputed_manifest = _hash(_manifest_core(manifest))
    if recomputed_manifest != manifest.get("manifest_hash"):
        add("manifest_hash_mismatch",
            "manifest_hash does not recompute from manifest "
            "core (entry/poster/thumbnail hashes + metadata)")
    if packet.get("gallery_manifest_hash") \
            != manifest.get("manifest_hash"):
        add("packet_manifest_binding_mismatch",
            "packet gallery_manifest_hash does not bind this "
            "manifest")
    for field in ("scene_hash", "world_id", "chain_hash",
                  "frame_count", "fps", "dimensions"):
        if packet.get(field) != manifest.get(field):
            add("packet_manifest_binding_mismatch",
                f"packet {field} disagrees with manifest")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        return _bad("gallery_manifest.entries must be a "
                    "non-empty list to audit")
    if len(entries) > len(GALLERY_FORMATS):
        add("duplicate_format",
            f"{len(entries)} entries for "
            f"{len(GALLERY_FORMATS)} gallery formats")
    dims = manifest.get("dimensions")
    frame_count = manifest.get("frame_count")
    fps = manifest.get("fps")
    expected_duration = None
    if isinstance(frame_count, int) \
            and isinstance(fps, int) and fps:
        expected_duration = round(frame_count / fps, 6)
    seen: set[str] = set()
    exported: list[str] = []
    unavailable: list[str] = []
    payloads_rehashed = 0
    total_bytes = 0
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            add("unknown_format",
                f"entry {idx} is not an object")
            continue
        fmt = entry.get("format")
        if fmt not in GALLERY_FORMATS:
            add("unknown_format",
                f"entry {idx} format is not one of "
                "gif|webm|mp4|avi|png_sequence|wav")
            continue
        if fmt in seen:
            add("duplicate_format",
                "format exported twice in one gallery", fmt)
        seen.add(fmt)
        status = entry.get("status")
        is_exported = entry.get("exported") is True
        if status == "exported" and not is_exported:
            add("provision_claimed_encoded",
                "status exported but exported flag is not "
                "true", fmt)
        if status != "exported" and is_exported:
            add("provision_claimed_encoded",
                f"status {status} but exported flag claims "
                "encoded bytes", fmt)
        if status == "provision_required" and (
                entry.get("data_base64") or entry.get("export")
                or entry.get("sha256")):
            add("provision_claimed_encoded",
                "provision_required entry carries payload/"
                "sha256 as if encoded; unprovisioned is "
                "never encoded", fmt)
        if not is_exported:
            unavailable.append(fmt)
            if entry.get("data_base64") or entry.get("export"):
                add("unavailable_payload_present",
                    "unavailable entry carries a payload", fmt)
            if status == "provision_required":
                contract = entry.get("provision_required")
                missing = contract.get("missing") \
                    if isinstance(contract, dict) else None
                if missing:
                    add("provision_required_honest",
                        "unavailable named provision_required "
                        "with missing binary/codec named", fmt)
                else:
                    add("unavailable_reason_missing",
                        "provision_required without the exact "
                        "missing binary/codec named", fmt)
            elif entry.get("error") or entry.get("error_kind"):
                add("unavailable_format_named",
                    "unavailable format named with its "
                    "refusal reason", fmt)
            else:
                add("unavailable_reason_missing",
                    "unavailable entry names no reason", fmt)
            continue
        exported.append(fmt)
        if entry.get("media_type") != _AUDIT_MEDIA_TYPES[fmt]:
            add("media_type_mismatch",
                f"media_type is not "
                f"{_AUDIT_MEDIA_TYPES[fmt]} for this "
                "container", fmt)
        if fmt != "wav" and isinstance(dims, list) \
                and len(dims) == 2 and (
                    entry.get("width"), entry.get("height")) \
                != tuple(dims):
            add("dimension_mismatch",
                "entry dimensions disagree with manifest "
                "dimensions", fmt)
        if entry.get("frame_count") != frame_count:
            add("frame_count_mismatch",
                "entry frame_count disagrees with manifest",
                fmt)
        if entry.get("fps") != fps:
            add("fps_mismatch",
                "entry fps disagrees with manifest", fmt)
        if expected_duration is not None \
                and entry.get("duration_s") is not None \
                and abs(float(entry["duration_s"])
                        - expected_duration) > max(
                            0.35, 1.0 / fps + 0.1):
            add("duration_mismatch",
                "entry duration_s disagrees with "
                "frame_count/fps", fmt)
        if entry.get("chain_hash") != manifest.get(
                "chain_hash"):
            add("chain_hash_mismatch",
                "entry chain_hash disagrees with manifest "
                "frame chain", fmt)
        if fmt in ("webm", "mp4"):
            receipt = entry.get("encoder_receipt")
            if not isinstance(receipt, dict) \
                    or not entry.get("proof"):
                add("provision_proof_missing",
                    "exported provisioned container without "
                    "encoder receipt/proof; never claimed "
                    "encoded on trust", fmt)
            elif receipt.get("sha256") not in (
                    None, entry.get("sha256")):
                add("entry_payload_hash_mismatch",
                    "encoder receipt sha256 disagrees with "
                    "entry sha256", fmt)
        if fmt == "png_sequence":
            export = entry.get("export")
            frames = export.get("frames") \
                if isinstance(export, dict) else None
            if not isinstance(frames, list) or not frames:
                add("entry_payload_missing",
                    "png_sequence exported without frames", fmt)
                continue
            if len(frames) != frame_count:
                add("frame_count_mismatch",
                    "png frame list length disagrees with "
                    "frame_count", fmt)
            blobs = []
            for fidx, frame in enumerate(frames):
                blob = _audit_b64(
                    frame.get("data_base64")
                    if isinstance(frame, dict) else None)
                if blob is None:
                    add("entry_payload_missing",
                        f"png frame {fidx} payload missing "
                        "or not base64", fmt)
                    continue
                blobs.append(blob)
                payloads_rehashed += 1
                if hashlib.sha256(blob).hexdigest() \
                        != frame.get("sha256"):
                    add("png_frame_hash_mismatch",
                        f"png frame {fidx} sha256 does not "
                        "recompute from its payload", fmt)
                if len(blob) != frame.get("bytes"):
                    add("entry_bytes_mismatch",
                        f"png frame {fidx} bytes disagree "
                        "with payload", fmt)
                if not blob.startswith(b"\x89PNG\r\n\x1a\n"):
                    add("container_signature_mismatch",
                        f"png frame {fidx} is not a PNG", fmt)
                if isinstance(dims, list) and (
                        frame.get("width"),
                        frame.get("height")) != tuple(dims):
                    add("dimension_mismatch",
                        f"png frame {fidx} dimensions "
                        "disagree with manifest", fmt)
                if frame.get("chain_hash") is not None \
                        and manifest.get("chain_hash") \
                        is not None and fidx == len(
                            frames) - 1 and frame.get(
                            "chain_hash") != manifest.get(
                            "chain_hash"):
                    add("chain_hash_mismatch",
                        "last png frame chain_hash disagrees "
                        "with manifest chain", fmt)
            joined = b"".join(blobs)
            if hashlib.sha256(joined).hexdigest() \
                    != entry.get("sha256"):
                add("entry_payload_hash_mismatch",
                    "png_sequence sha256 does not recompute "
                    "from concatenated frame payloads", fmt)
            audio_blob = _audit_b64(
                ((export.get("audio") or {}).get("data_base64")
                 if isinstance(export, dict) else None))
            expected_bytes = len(joined) + (
                len(audio_blob) if audio_blob else 0)
            if entry.get("bytes") != expected_bytes:
                add("entry_bytes_mismatch",
                    "png_sequence bytes disagree with frame "
                    "payloads (+attached audio)", fmt)
            total_bytes += int(entry.get("bytes") or 0)
            manifest_sha = _hash([
                {k: v for k, v in frame.items()
                 if k != "data_base64"}
                for frame in frames
                if isinstance(frame, dict)])
            if entry.get("manifest_sha256") not in (
                    None, manifest_sha):
                add("png_manifest_hash_mismatch",
                    "png manifest_sha256 does not recompute "
                    "from frame metadata", fmt)
            continue
        blob = _audit_b64(entry.get("data_base64"))
        if blob is None:
            add("entry_payload_missing",
                "exported entry payload missing or not "
                "base64; hash cannot be recomputed", fmt)
            continue
        payloads_rehashed += 1
        if hashlib.sha256(blob).hexdigest() \
                != entry.get("sha256"):
            add("entry_payload_hash_mismatch",
                "entry sha256 does not recompute from its "
                "payload", fmt)
        # gif bytes may include an attached WAV soundtrack.
        if entry.get("bytes") not in (len(blob),) and not (
                fmt == "gif"
                and isinstance(entry.get("bytes"), int)
                and entry["bytes"] > len(blob)
                and entry.get("audio_sha256")):
            add("entry_bytes_mismatch",
                "entry bytes disagree with payload length",
                fmt)
        if not _audit_signature_ok(fmt, blob):
            add("container_signature_mismatch",
                "payload magic bytes are not this container "
                "(renamed container refused)", fmt)
        total_bytes += int(entry.get("bytes") or 0)
    if manifest.get("exported_formats") != exported:
        add("exported_formats_mismatch",
            "manifest exported_formats disagrees with "
            "exported entries")
    if manifest.get("unavailable_formats") != unavailable:
        add("unavailable_formats_mismatch",
            "manifest unavailable_formats does not name "
            "exactly the unavailable entries")
    if packet.get("exported_formats") != exported:
        add("exported_formats_mismatch",
            "packet exported_formats disagrees with "
            "exported entries")
    if packet.get("unavailable_formats") != unavailable:
        add("unavailable_formats_mismatch",
            "packet unavailable_formats does not name "
            "exactly the unavailable entries")
    packet_entries = [
        (e.get("format"), e.get("status"),
         e.get("media_type"), e.get("bytes"), e.get("sha256"))
        for e in packet.get("entries") or []
        if isinstance(e, dict)]
    manifest_entries = [
        (e.get("format"), e.get("status"),
         e.get("media_type"), e.get("bytes"), e.get("sha256"))
        for e in entries if isinstance(e, dict)]
    if packet_entries != manifest_entries:
        add("packet_entry_mismatch",
            "packet entries disagree with manifest entries "
            "(format/status/media_type/bytes/sha256)")
    if manifest.get("total_export_bytes") != total_bytes:
        add("total_bytes_mismatch",
            "total_export_bytes disagrees with exported "
            "entry bytes")
    if total_bytes > MAX_GALLERY_BYTES:
        add("gallery_byte_budget_exceeded",
            f"exported bytes exceed gallery budget "
            f"{MAX_GALLERY_BYTES}")
    # Poster/thumbnail binding to frame hashes.
    poster = manifest.get("poster") or {}
    thumb = manifest.get("thumbnail") or {}
    poster_blob = _audit_b64(poster.get("data_base64")) \
        if isinstance(poster, dict) else None
    if poster_blob is None:
        add("poster_hash_mismatch",
            "poster payload missing or not base64")
    else:
        payloads_rehashed += 1
        if hashlib.sha256(poster_blob).hexdigest() \
                != poster.get("sha256"):
            add("poster_hash_mismatch",
                "poster sha256 does not recompute from its "
                "payload")
        if len(poster_blob) != poster.get("bytes"):
            add("poster_bytes_mismatch",
                "poster bytes disagree with payload")
        if not poster_blob.startswith(b"\x89PNG\r\n\x1a\n"):
            add("container_signature_mismatch",
                "poster payload is not a PNG")
        decoded = _decode_own_png(poster_blob)
        if decoded is not None:
            raster, pw, ph = decoded
            if (pw, ph) != (poster.get("width"),
                            poster.get("height")):
                add("dimension_mismatch",
                    "poster PNG dimensions disagree with "
                    "poster metadata")
            if poster.get("raster_sha256") not in (
                    None, hashlib.sha256(raster).hexdigest()):
                add("poster_binding_mismatch",
                    "poster raster_sha256 does not recompute "
                    "from poster PNG raster")
    if isinstance(dims, list) and len(dims) == 2 and (
            poster.get("width"), poster.get("height")) \
            != tuple(dims):
        add("dimension_mismatch",
            "poster dimensions disagree with manifest "
            "dimensions")
    if not isinstance(poster.get("index"), int) \
            or isinstance(poster.get("index"), bool) \
            or not isinstance(frame_count, int) \
            or not 0 <= poster["index"] < frame_count:
        add("poster_index_out_of_range",
            "poster index outside frame_count")
    if not poster.get("frame_hash") \
            or len(str(poster.get("frame_hash"))) != 64:
        add("poster_binding_mismatch",
            "poster carries no frame_hash binding it to "
            "the frame chain")
    # Poster chain_hash is the cumulative chain at the poster
    # frame, not the final manifest chain: bind it to the png
    # frame at the poster index when that entry rode along.
    png_frames = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get(
                "format") == "png_sequence" and isinstance(
                entry.get("export"), dict):
            png_frames = entry["export"].get("frames") or []
    pidx = poster.get("index")
    if png_frames and isinstance(pidx, int) \
            and 0 <= pidx < len(png_frames):
        frame = png_frames[pidx]
        if poster.get("frame_hash") != frame.get(
                "frame_hash") or poster.get(
                "chain_hash") != frame.get("chain_hash") \
                or poster.get("sha256") != frame.get(
                    "sha256"):
            add("poster_binding_mismatch",
                "poster frame/chain/png hashes disagree "
                "with the png frame at poster index")
    if packet.get("poster_sha256") != poster.get("sha256"):
        add("poster_binding_mismatch",
            "packet poster_sha256 does not bind manifest "
            "poster")
    thumb_blob = _audit_b64(thumb.get("data_base64")) \
        if isinstance(thumb, dict) else None
    if thumb_blob is None:
        add("thumbnail_hash_mismatch",
            "thumbnail payload missing or not base64")
    else:
        payloads_rehashed += 1
        if hashlib.sha256(thumb_blob).hexdigest() \
                != thumb.get("sha256"):
            add("thumbnail_hash_mismatch",
                "thumbnail sha256 does not recompute from "
                "its payload")
        if len(thumb_blob) != thumb.get("bytes"):
            add("thumbnail_bytes_mismatch",
                "thumbnail bytes disagree with payload")
        if not thumb_blob.startswith(b"\x89PNG\r\n\x1a\n"):
            add("container_signature_mismatch",
                "thumbnail payload is not a PNG")
    if isinstance(thumb.get("width"), int) \
            and isinstance(poster.get("width"), int) and (
                thumb["width"] > poster["width"]
                or thumb.get("height", 0)
                > poster.get("height", 0)):
        add("thumbnail_upscale_claim",
            "thumbnail larger than poster; thumbnails only "
            "downscale")
    if thumb.get("source_width") not in (
            None, poster.get("width")) \
            or thumb.get("source_height") not in (
                None, poster.get("height")):
        add("thumbnail_binding_mismatch",
            "thumbnail source dimensions disagree with "
            "poster")
    if packet.get("thumbnail_sha256") != thumb.get("sha256"):
        add("thumbnail_binding_mismatch",
            "packet thumbnail_sha256 does not bind manifest "
            "thumbnail")
    if poster_blob is not None \
            and isinstance(thumb.get("width"), int) \
            and isinstance(thumb.get("height"), int):
        derived = _thumbnail_png(
            poster_blob, thumb["width"], thumb["height"])
        if derived is None \
                or derived["sha256"] != thumb.get("sha256") \
                or (thumb_blob is not None and derived[
                    "sha256"] != hashlib.sha256(
                        thumb_blob).hexdigest()):
            add("thumbnail_derivation_mismatch",
                "thumbnail does not re-derive from the "
                "poster raster (nearest-neighbour downscale)")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in findings:
        counts[row["severity"]] += 1
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    valid = verdict in ("clean", "warnings")
    title_escaped = _audit_escape(packet.get("title") or "")
    digest = _audit_digest(
        title_escaped, verdict, exported, unavailable,
        counts)
    receipt_core = {
        "kind": "world-gallery-audit/1",
        "packet_hash": packet.get("packet_hash"),
        "recomputed_packet_hash": recomputed_packet,
        "gallery_manifest_hash":
            manifest.get("manifest_hash"),
        "recomputed_manifest_hash": recomputed_manifest,
        "chain_hash": manifest.get("chain_hash"),
        "frame_count": frame_count, "fps": fps,
        "dimensions": dims,
        "exported_formats": exported,
        "unavailable_formats": unavailable,
        "entries_checked": len(entries),
        "payloads_rehashed": payloads_rehashed,
        "total_export_bytes": total_bytes,
        "poster_sha256": poster.get("sha256"),
        "thumbnail_sha256": thumb.get("sha256"),
        "findings": findings,
        "severity_counts": counts,
        "verdict": verdict, "valid": valid,
        "title_escaped": title_escaped,
        "digest": digest,
        # Auditing a packet is not deploying it either.
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "read-only recomputation over packet + "
                 "manifest payloads; deployment requires a "
                 "host receipt this organ cannot issue",
    }
    receipt = {**receipt_core,
               "audit_hash": _hash(receipt_core)}
    return {"ok": True, "action": "gallery_audit",
            "valid": valid, "verdict": verdict,
            "findings": findings,
            "severity_counts": counts,
            "exported_formats": exported,
            "unavailable_formats": unavailable,
            "entries_checked": len(entries),
            "payloads_rehashed": payloads_rehashed,
            "packet_hash": packet.get("packet_hash"),
            "gallery_manifest_hash":
                manifest.get("manifest_hash"),
            "audit_receipt": receipt,
            "audit_hash": receipt["audit_hash"],
            "digest": digest,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": receipt_core["proof"]}


def _audit_digest(title_escaped: str, verdict: str,
                  exported: list, unavailable: list,
                  counts: dict) -> str:
    return (
        f"gallery audit [{verdict}] title={title_escaped} "
        f"exported={','.join(exported) or 'none'} "
        f"unavailable={','.join(unavailable) or 'none'} "
        f"findings critical={counts.get('critical', 0)} "
        f"high={counts.get('high', 0)} "
        f"medium={counts.get('medium', 0)} "
        f"low={counts.get('low', 0)} "
        f"info={counts.get('info', 0)}; "
        "deployed=false published=false "
        "(host receipt still required)")


def _gallery_audit_verify(receipt: Any, packet: Any = None,
                          manifest: Any = None
                          ) -> dict[str, Any]:
    """Recompute an audit receipt: hash, closed finding
    vocabulary/severities, verdict consistency, escaped
    digest, deployed/published False. When packet+manifest
    ride along, re-run the audit and compare hashes."""
    if isinstance(receipt, dict) and isinstance(
            receipt.get("audit_receipt"), dict):
        packet = packet or receipt.get("publish_packet")
        manifest = manifest or receipt.get("gallery_manifest")
        receipt = receipt["audit_receipt"]
    receipt, problem = _audit_unwrap(receipt, "audit_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) \
            or receipt.get("kind") != "world-gallery-audit/1":
        return _bad(
            "audit_receipt must be a world-gallery-audit/1 "
            "from action=gallery_audit (POST-only)")
    field = _audit_secret_field(receipt, "audit_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem path; "
            "verify refuses and never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "audit_hash"}
    if _hash(core) != receipt.get("audit_hash"):
        findings.append("audit_hash_mismatch")
    rows = receipt.get("findings")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    if not isinstance(rows, list):
        findings.append("findings_not_a_list")
        rows = []
    for row in rows:
        if not isinstance(row, dict) \
                or row.get("code") \
                not in AUDIT_FINDING_SEVERITY:
            findings.append("finding_code_outside_vocabulary")
            continue
        if row.get("severity") != AUDIT_FINDING_SEVERITY[
                row["code"]]:
            findings.append("finding_severity_mismatch")
        counts[AUDIT_FINDING_SEVERITY[row["code"]]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    verdict = ("critical" if counts["critical"] else
               "failed" if counts["high"] else
               "warnings" if counts["medium"]
               or counts["low"] else "clean")
    if receipt.get("verdict") != verdict:
        findings.append("verdict_mismatch")
    if receipt.get("valid") is not (verdict in (
            "clean", "warnings")):
        findings.append("valid_flag_mismatch")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _audit_digest(
        str(receipt.get("title_escaped") or ""), verdict,
        receipt.get("exported_formats") or [],
        receipt.get("unavailable_formats") or [], counts)
    if receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    if _audit_escape(receipt.get("title_escaped") or "") \
            != receipt.get("title_escaped"):
        # Escaped once is stable under re-escape only for
        # text without entities; a raw < or | proves the
        # title rode unescaped.
        raw_title = str(receipt.get("title_escaped"))
        if "<" in raw_title or ">" in raw_title or \
                re.search(r"(?<!\\)[|`]", raw_title):
            findings.append("title_not_escaped")
    reaudit_hash = None
    if packet not in (None, ""):
        again = _gallery_audit(packet, manifest)
        if again.get("ok") is False:
            return again
        reaudit_hash = again["audit_hash"]
        if reaudit_hash != receipt.get("audit_hash"):
            findings.append("reaudit_hash_mismatch")
    valid = not findings
    return {"ok": True, "action": "gallery_audit_verify",
            "valid": valid, "findings": findings,
            "audit_hash": receipt.get("audit_hash"),
            "reaudit_hash": reaudit_hash,
            "verdict": receipt.get("verdict"),
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit receipt recomputed; deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}


# gallery_audit_watch: caller-owned receipt-only change watch
# over successive publish audits. The caller holds the previous
# audit receipt (or a previous watch receipt, whose embedded
# current audit receipt becomes the baseline) and presents it
# with the current packet+manifest; the organ stores nothing.
# The previous receipt is hash-verified before any diff trusts
# it -- a tampered previous receipt refuses named, never diffs.
# Events are a closed vocabulary; several can co-occur, with a
# fixed primary precedence. Watching is not deploying either:
# deployed/published stay False, and a newly forged
# deployed/published claim is its own event, never a fact.

AUDIT_WATCH_EVENTS = ("baseline", "no_change", "new_finding",
                      "finding_resolved", "provision_drift",
                      "forged_publish_attempt", "recovered")
_AUDIT_WATCH_PRECEDENCE = ("forged_publish_attempt",
                           "new_finding", "provision_drift",
                           "recovered", "finding_resolved",
                           "baseline", "no_change")
_AUDIT_FORGED_CODES = ("deployed_claim_forged",
                       "published_claim_forged",
                       "publish_status_claim_forged")


def _finding_keys(receipt: dict[str, Any]) -> dict:
    """Finding identity for diffing: (code, format) counts.
    Detail text never diffs -- it is organ prose, and caller
    text never rides in a finding row."""
    keys: dict[tuple[str, str], int] = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) \
                and row.get("code") in AUDIT_FINDING_SEVERITY:
            key = (row["code"], str(row.get("format") or ""))
            keys[key] = keys.get(key, 0) + 1
    return keys


def _finding_delta(before: dict, after: dict) -> list:
    rows = []
    for (code, fmt), count in sorted(after.items()):
        gained = count - before.get((code, fmt), 0)
        if gained > 0:
            row = {"code": code,
                   "severity": AUDIT_FINDING_SEVERITY[code],
                   "count": gained}
            if fmt:
                row["format"] = fmt
            rows.append(row)
    return rows


def _watch_digest(primary: str, events: list,
                  previous_verdict: Any,
                  current_verdict: Any,
                  title_escaped: str) -> str:
    return (f"gallery audit watch [{primary}] "
            f"events={','.join(events)} "
            f"verdict {previous_verdict or 'none'}->"
            f"{current_verdict} title={title_escaped}; "
            "deployed=false published=false "
            "(host receipt still required)")


def _watch_previous(previous: Any) -> tuple[Any, Any]:
    """Resolve + hash-verify the caller's previous receipt.
    Accepts a world-gallery-audit/1 receipt or a previous
    world-gallery-audit-watch/1 receipt (chaining: its
    embedded current audit receipt is the baseline).
    Returns (receipt_or_None, error_or_None)."""
    if previous in (None, ""):
        return None, None
    if isinstance(previous, dict) and isinstance(
            previous.get("watch_receipt"), dict):
        previous = previous["watch_receipt"]
    elif isinstance(previous, dict) and isinstance(
            previous.get("audit_receipt"), dict):
        previous = previous["audit_receipt"]
    previous, problem = _audit_unwrap(
        previous, "previous_audit_receipt")
    if problem:
        return None, _bad(problem)
    if isinstance(previous, dict) and previous.get(
            "kind") == "world-gallery-audit-watch/1":
        checked = _gallery_audit_watch_verify(previous)
        if not checked.get("valid"):
            return None, _bad(
                "previous watch receipt failed hash "
                "verification ("
                + ",".join(checked.get("findings") or [])
                + "); watch refuses to diff against an "
                "unverified receipt")
        previous = previous.get("current_audit_receipt")
    if not isinstance(previous, dict) or previous.get(
            "kind") != "world-gallery-audit/1":
        return None, _bad(
            "previous_audit_receipt must be a "
            "world-gallery-audit/1 receipt from "
            "action=gallery_audit (or a previous watch "
            "receipt to chain), POST-only")
    checked = _gallery_audit_verify(previous)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "previous_audit_receipt failed hash "
            "verification ("
            + ",".join(checked.get("findings") or [])
            + "); watch refuses to diff against an "
            "unverified receipt -- re-audit to re-baseline")
    return previous, None


def _gallery_audit_watch(previous: Any, packet: Any = None,
                         manifest: Any = None
                         ) -> dict[str, Any]:
    previous, problem = _watch_previous(previous)
    if problem:
        return problem
    current = _gallery_audit(packet, manifest)
    if current.get("ok") is False:
        return current
    receipt = current["audit_receipt"]
    current_keys = _finding_keys(receipt)
    forged_now = [code for code in _AUDIT_FORGED_CODES
                  if any(key[0] == code
                         for key in current_keys)]
    if previous is None:
        events = ["baseline"]
        new_findings: list = []
        resolved_findings: list = []
        if forged_now:
            events.append("forged_publish_attempt")
    else:
        previous_keys = _finding_keys(previous)
        new_findings = _finding_delta(
            previous_keys, current_keys)
        resolved_findings = _finding_delta(
            current_keys, previous_keys)
        forged_before = {key[0] for key in previous_keys}
        events = []
        if any(code not in forged_before
               for code in forged_now):
            events.append("forged_publish_attempt")
        if new_findings:
            events.append("new_finding")
        if (previous.get("exported_formats")
                != receipt.get("exported_formats")
                or previous.get("unavailable_formats")
                != receipt.get("unavailable_formats")):
            events.append("provision_drift")
        if previous.get("verdict") in (
                "critical", "failed", "warnings") \
                and receipt.get("verdict") == "clean":
            events.append("recovered")
        if resolved_findings:
            events.append("finding_resolved")
        if not events:
            events = ["no_change"]
    events = [event for event in _AUDIT_WATCH_PRECEDENCE
              if event in events]
    primary = events[0]
    alert = primary == "forged_publish_attempt" or any(
        row["severity"] != "info" for row in new_findings)
    digest = _watch_digest(
        primary, events,
        previous.get("verdict") if previous else None,
        receipt.get("verdict"),
        str(receipt.get("title_escaped") or ""))
    core = {
        "kind": "world-gallery-audit-watch/1",
        "previous_audit_hash": (previous.get("audit_hash")
                                if previous else None),
        "previous_verdict": (previous.get("verdict")
                             if previous else None),
        "previous_exported_formats": (
            previous.get("exported_formats")
            if previous else None),
        "previous_unavailable_formats": (
            previous.get("unavailable_formats")
            if previous else None),
        "current_audit_receipt": receipt,
        "current_audit_hash": receipt.get("audit_hash"),
        "current_verdict": receipt.get("verdict"),
        "events": events, "primary_event": primary,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "alert": alert, "digest": digest,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "caller-owned receipt-only watch: previous "
                 "receipt hash-verified, current packet + "
                 "manifest re-audited read-only, no server "
                 "state; deployment requires a host receipt "
                 "this organ cannot issue",
    }
    watch_receipt = {**core, "watch_hash": _hash(core)}
    return {"ok": True, "action": "gallery_audit_watch",
            "events": events, "primary_event": primary,
            "alert": alert,
            "new_findings": new_findings,
            "resolved_findings": resolved_findings,
            "previous_audit_hash": core["previous_audit_hash"],
            "previous_verdict": core["previous_verdict"],
            "current_audit_hash": receipt.get("audit_hash"),
            "current_verdict": receipt.get("verdict"),
            "valid": receipt.get("valid"),
            "audit_receipt": receipt,
            "watch_receipt": watch_receipt,
            "watch_hash": watch_receipt["watch_hash"],
            "digest": digest,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _gallery_audit_watch_verify(
        watch_receipt: Any, previous: Any = None,
        packet: Any = None, manifest: Any = None
        ) -> dict[str, Any]:
    """Re-derive a watch receipt: hash, closed event
    vocabulary + primary precedence, embedded current audit
    receipt verification, alert/digest consistency,
    deployed/published False. When packet+manifest ride
    along (with the previous receipt), re-run the whole
    watch and compare hashes."""
    if isinstance(watch_receipt, dict) and isinstance(
            watch_receipt.get("watch_receipt"), dict):
        previous = previous or watch_receipt.get(
            "previous_audit_receipt")
        packet = packet or watch_receipt.get(
            "publish_packet")
        manifest = manifest or watch_receipt.get(
            "gallery_manifest")
        watch_receipt = watch_receipt["watch_receipt"]
    watch_receipt, problem = _audit_unwrap(
        watch_receipt, "watch_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(watch_receipt, dict) \
            or watch_receipt.get("kind") \
            != "world-gallery-audit-watch/1":
        return _bad(
            "watch_receipt must be a "
            "world-gallery-audit-watch/1 from "
            "action=gallery_audit_watch (POST-only)")
    field = _audit_secret_field(watch_receipt, "watch_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem path; "
            "verify refuses and never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in watch_receipt.items()
            if k != "watch_hash"}
    if _hash(core) != watch_receipt.get("watch_hash"):
        findings.append("watch_hash_mismatch")
    events = watch_receipt.get("events")
    if not isinstance(events, list) or not events or any(
            event not in AUDIT_WATCH_EVENTS
            for event in events):
        findings.append("event_outside_vocabulary")
        events = [event for event in (events or [])
                  if event in AUDIT_WATCH_EVENTS]
    ordered = [event for event in _AUDIT_WATCH_PRECEDENCE
               if event in events]
    if events != ordered:
        findings.append("event_order_mismatch")
    primary = ordered[0] if ordered else None
    if watch_receipt.get("primary_event") != primary:
        findings.append("primary_event_mismatch")
    for label in ("new_findings", "resolved_findings"):
        rows = watch_receipt.get(label)
        if not isinstance(rows, list) or any(
                not isinstance(row, dict)
                or row.get("code")
                not in AUDIT_FINDING_SEVERITY
                or row.get("severity")
                != AUDIT_FINDING_SEVERITY[row["code"]]
                for row in rows or []):
            findings.append(f"{label}_outside_vocabulary")
    receipt = watch_receipt.get("current_audit_receipt")
    if not isinstance(receipt, dict):
        findings.append("current_audit_receipt_missing")
        receipt = {}
    else:
        checked = _gallery_audit_verify(receipt)
        if checked.get("ok") is False \
                or not checked.get("valid"):
            findings.append(
                "current_audit_receipt_unverified")
    if watch_receipt.get("current_audit_hash") \
            != receipt.get("audit_hash"):
        findings.append("current_audit_hash_mismatch")
    if watch_receipt.get("current_verdict") \
            != receipt.get("verdict"):
        findings.append("current_verdict_mismatch")
    if ("baseline" in events) != (
            watch_receipt.get("previous_audit_hash")
            is None):
        findings.append("baseline_previous_mismatch")
    alert = primary == "forged_publish_attempt" or any(
        isinstance(row, dict)
        and row.get("severity") != "info"
        for row in watch_receipt.get("new_findings") or [])
    if watch_receipt.get("alert") is not alert:
        findings.append("alert_mismatch")
    if watch_receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if watch_receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if watch_receipt.get("publish_status") \
            != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _watch_digest(
        str(primary), events,
        watch_receipt.get("previous_verdict"),
        receipt.get("verdict"),
        str(receipt.get("title_escaped") or ""))
    if watch_receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    rewatch_hash = None
    if packet not in (None, ""):
        again = _gallery_audit_watch(
            previous, packet, manifest)
        if again.get("ok") is False:
            return again
        rewatch_hash = again["watch_hash"]
        if rewatch_hash != watch_receipt.get("watch_hash"):
            findings.append("rewatch_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_verify",
            "valid": not findings, "findings": findings,
            "watch_hash": watch_receipt.get("watch_hash"),
            "rewatch_hash": rewatch_hash,
            "primary_event": watch_receipt.get(
                "primary_event"),
            "events": events,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "watch receipt re-derived; deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}



# ------------------------------------------------------------------
# gallery_audit_watch delivery seam: a hash-verified watch
# receipt encoded for allowlisted channels and attempted only
# through a caller-injected sender. There is no built-in send:
# the tool/endpoint surface injects no sender, so it can only
# plan (named rung_down/planned, never a send claim). Strict
# authorize is exactly True (bool); truthy refuses. Dedupe and
# cooldown ride the caller-owned prior delivery receipt; every
# attempt is a hash-chained receipt (planned/suppressed/
# attempted/acked/nacked/partial/failed/dead_letter/rung_down)
# with proof levels kept distinct -- planned is not attempted
# is not acked, ack is not fixed, a fixture sender is never
# live, deployed/published stay False, and no scheduler,
# persistence, publish or external-send claim is made by the
# organ itself.
#
# Folded from the duplicate PR #159 watch (reconciliation
# packet on #159/#162; #162 canonical, #159 semantics carried
# forward named): rung_down for unverifiable input with prior
# state carried and no delivery claimed; provision_regression
# directionality (exported -> unavailable is a regression,
# the reverse is provision appearing); forged_claim alarms
# every poll, so forged events are exempt from dedupe/
# cooldown suppression and the forged code set includes
# provision_claimed_encoded/unavailable_payload_present;
# sealed+hashed spec thresholds (label <= 80, severity gate)
# with spec change named, never silent.
# ------------------------------------------------------------------

GALLERY_WATCH_DELIVERY_FORMAT = (
    "world-gallery-audit-watch-delivery/1")
GALLERY_WATCH_DELIVERY_CHANNELS = (
    "webhook", "email", "chat", "log", "pager")
GALLERY_WATCH_DELIVERY_STATUSES = (
    "planned", "suppressed", "attempted", "acked", "nacked",
    "partial", "failed", "dead_letter", "rung_down")
MAX_DELIVERY_TARGETS = 8
MAX_DELIVERY_ATTEMPTS = 5
MAX_DELIVERY_COOLDOWN_S = 86_400
MAX_DELIVERY_LABEL = 80
_DELIVERY_RETRY_DELAYS_S = (0, 30, 120, 600, 1800)
_DELIVERY_EVENT_SEVERITY = {
    "forged_publish_attempt": "critical",
    "provision_regression": "high",
    "new_finding": "high",
    "provision_drift": "medium",
    "baseline": "low", "finding_resolved": "low",
    "recovered": "low", "no_change": "info"}
# PR #159 forged_claim code set (broader than the watch's
# newly-forged publish codes): a standing claim in any of
# these codes alarms every poll and is never deduped away.
_DELIVERY_FORGED_CODES = (
    "deployed_claim_forged", "published_claim_forged",
    "publish_status_claim_forged",
    "provision_claimed_encoded",
    "unavailable_payload_present")


def _delivery_spec(raw: Any) -> tuple[Any, Any, Any]:
    """Validate + seal the delivery spec. Returns
    (sealed_spec, raw_targets, error). The sealed spec binds
    channel + target hash only; raw target refs ride solely
    in the envelope handed to the injected sender and are
    never echoed in receipts or refusals."""
    raw, problem = _audit_unwrap(raw, "delivery_spec")
    if problem:
        return None, None, _bad(problem)
    if raw in (None, ""):
        raw = {}
    if not isinstance(raw, dict):
        return None, None, _bad(
            "delivery_spec must be an object (POST-only)")
    allowed = {"channel", "target_ref", "targets", "label",
               "min_severity", "max_attempts",
               "cooldown_seconds", "fixture"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        return None, None, _bad(
            "delivery_spec unknown field(s): "
            + ", ".join(unknown)
            + " (refused, never silently ignored)")
    field = _audit_secret_field(raw, "delivery_spec")
    if field:
        return None, None, _bad(
            f"{field} carries a secret or filesystem path; "
            "refused and never echoed")
    label = raw.get("label") or ""
    if not isinstance(label, str) \
            or len(label.strip()) > MAX_DELIVERY_LABEL:
        return None, None, _bad(
            "delivery_spec.label must be a string "
            f"<= {MAX_DELIVERY_LABEL} chars")
    if re.search(r"(?i)\b(?:token|password|passwd|secret|"
                 r"api[_-]?key|credential)\b", label):
        return None, None, _bad(
            "delivery_spec.label carries a secret or path; "
            "refused and never echoed")
    min_severity = raw.get("min_severity") or "low"
    if min_severity not in AUDIT_SEVERITIES:
        return None, None, _bad(
            "delivery_spec.min_severity must be one of "
            f"{AUDIT_SEVERITIES}")
    max_attempts = raw.get("max_attempts", 3)
    if isinstance(max_attempts, bool) \
            or not isinstance(max_attempts, int) \
            or not 1 <= max_attempts <= MAX_DELIVERY_ATTEMPTS:
        return None, None, _bad(
            "delivery_spec.max_attempts must be an integer "
            f"1..{MAX_DELIVERY_ATTEMPTS} (bounded retry; "
            "refused, never clamped)")
    cooldown = raw.get("cooldown_seconds", 3600)
    if isinstance(cooldown, bool) \
            or not isinstance(cooldown, int) \
            or not 0 <= cooldown <= MAX_DELIVERY_COOLDOWN_S:
        return None, None, _bad(
            "delivery_spec.cooldown_seconds must be an "
            f"integer 0..{MAX_DELIVERY_COOLDOWN_S}")
    fixture = raw.get("fixture", False)
    if not isinstance(fixture, bool):
        return None, None, _bad(
            "delivery_spec.fixture must be a boolean")
    targets_raw = raw.get("targets")
    if targets_raw in (None, ""):
        targets_raw = [{
            "channel": raw.get("channel") or "log",
            "target_ref": raw.get("target_ref") or ""}]
    elif raw.get("channel") or raw.get("target_ref"):
        return None, None, _bad(
            "delivery_spec takes targets or "
            "channel/target_ref, not both (nothing is "
            "silently ignored)")
    if not isinstance(targets_raw, list) or not targets_raw \
            or len(targets_raw) > MAX_DELIVERY_TARGETS:
        return None, None, _bad(
            "delivery_spec.targets must be a list of "
            f"1..{MAX_DELIVERY_TARGETS} targets")
    sealed_targets = []
    raw_targets = []
    for idx, row in enumerate(targets_raw):
        if not isinstance(row, dict) \
                or set(row) - {"channel", "target_ref"}:
            return None, None, _bad(
                f"delivery_spec.targets[{idx}] must be an "
                "object with channel/target_ref only")
        channel = row.get("channel") or ""
        if channel not in GALLERY_WATCH_DELIVERY_CHANNELS:
            return None, None, _bad(
                f"delivery_spec.targets[{idx}].channel must "
                "be one of the allowlist "
                f"{GALLERY_WATCH_DELIVERY_CHANNELS} "
                "(refused named)")
        target_ref = row.get("target_ref") or ""
        if not isinstance(target_ref, str) \
                or not target_ref.strip() \
                or len(target_ref) > 200 \
                or any(ch.isspace() for ch in target_ref):
            return None, None, _bad(
                f"delivery_spec.targets[{idx}].target_ref "
                "must be a non-empty string <= 200 chars "
                "without whitespace (value never echoed)")
        if re.search(
                r"(?i)\b(?:token|password|passwd|secret|"
                r"api[_-]?key|credential)\s*[:=]",
                target_ref):
            return None, None, _bad(
                f"delivery_spec.targets[{idx}].target_ref "
                "carries a secret or filesystem path; "
                "refused and never echoed")
        sealed_targets.append({
            "channel": channel,
            "target_hash": _hash({"target_ref": target_ref})})
        raw_targets.append({"channel": channel,
                            "target_ref": target_ref})
    sealed = {
        "label": label.strip(),
        "min_severity": min_severity,
        "max_attempts": max_attempts,
        "cooldown_seconds": cooldown,
        "fixture": fixture,
        "targets": sealed_targets,
        "retry_delays_s": list(
            _DELIVERY_RETRY_DELAYS_S[:max_attempts]),
    }
    sealed["spec_hash"] = _hash(sealed)
    return sealed, raw_targets, None


def _delivery_classify(watch: dict[str, Any]) -> dict[str, Any]:
    """Delivery classification over a verified watch receipt.
    Folds PR #159 semantics: provision_regression direction
    (exported set shrank) vs provision appearing, and the
    broader standing forged_claim code set."""
    events = list(watch.get("events") or [])
    receipt = watch.get("current_audit_receipt") or {}
    prev_exported = set(
        watch.get("previous_exported_formats") or [])
    cur_exported = set(receipt.get("exported_formats") or [])
    regressed = sorted(prev_exported - cur_exported)
    appeared = sorted(cur_exported - prev_exported)
    provision = None
    if "provision_drift" in events:
        provision = ("provision_regression" if regressed
                     else "provision_appeared")
    forged_codes = sorted({
        row.get("code")
        for row in receipt.get("findings") or []
        if isinstance(row, dict)
        and row.get("code") in _DELIVERY_FORGED_CODES})
    severities = [_DELIVERY_EVENT_SEVERITY.get(
        watch.get("primary_event"), "info")]
    if provision == "provision_regression":
        severities.append("high")
    if forged_codes:
        severities.append("critical")
    severities += [row["severity"]
                   for row in watch.get("new_findings") or []
                   if isinstance(row, dict)
                   and row.get("severity")
                   in AUDIT_SEVERITIES]
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(name) for name in severities)]
    return {
        "events": events,
        "primary_event": watch.get("primary_event"),
        "alert": watch.get("alert") is True,
        "provision": provision,
        "regressed_formats": regressed,
        "appeared_formats": appeared,
        "forged_codes": forged_codes,
        "forged_claim": bool(forged_codes),
        "severity": severity,
    }


def _delivery_prior(raw: Any) -> tuple[Any, Any]:
    """Resolve + hash-verify the caller-owned prior delivery
    receipt. Returns (receipt_or_None, error_or_None)."""
    if raw in (None, ""):
        return None, None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_receipt"), dict):
        raw = raw["delivery_receipt"]
    raw, problem = _audit_unwrap(raw, "prior_delivery")
    if problem:
        return None, _bad(problem)
    if not isinstance(raw, dict) or raw.get("kind") \
            != GALLERY_WATCH_DELIVERY_FORMAT:
        return None, _bad(
            "prior_delivery must be a "
            f"{GALLERY_WATCH_DELIVERY_FORMAT} receipt from "
            "action=gallery_audit_watch_deliver (POST-only)")
    checked = _gallery_audit_watch_delivery_verify(raw)
    if not checked.get("valid"):
        return None, _bad(
            "prior_delivery failed hash verification ("
            + ",".join(checked.get("findings") or [])
            + "); delivery refuses to dedupe against an "
            "unverified receipt")
    return raw, None


def _delivery_receipt(core: dict[str, Any]) -> dict[str, Any]:
    return {**core, "delivery_hash": _hash(core)}


def _gallery_audit_watch_deliver(
        watch_receipt: Any, delivery_spec: Any = None,
        authorize: Any = False, prior_delivery: Any = None,
        delivery_now: Any = None,
        sender: Any = None) -> dict[str, Any]:
    """Plan or attempt delivery of one verified watch
    receipt through the injected sender only. No sender (the
    tool/endpoint surface) or authorize is not exactly True
    means planned/rung_down named, never a send claim."""
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean; truthy "
            "values refuse named, never coerced")
    if delivery_now is not None and (
            isinstance(delivery_now, bool)
            or not isinstance(delivery_now, int)
            or delivery_now < 0):
        return _bad(
            "delivery_now must be a non-negative integer "
            "epoch (caller-owned clock)")
    if sender is not None and not callable(sender):
        return _bad(
            "delivery sender must be a callable injected by "
            "the caller; there is no built-in send")
    spec, raw_targets, problem = _delivery_spec(delivery_spec)
    if problem:
        return problem
    prior, problem = _delivery_prior(prior_delivery)
    if problem:
        return problem
    # Hash-verify the watch receipt before trusting it; an
    # unverifiable watch is rung_down (PR #159 semantics):
    # delivery not claimed, prior state carried forward.
    watch = watch_receipt
    if isinstance(watch, dict) and isinstance(
            watch.get("watch_receipt"), dict):
        watch = watch["watch_receipt"]
    checked = _gallery_audit_watch_verify(watch)
    spec_changed = bool(
        prior is not None
        and (prior.get("spec") or {}).get("spec_hash")
        != spec["spec_hash"])
    base = {
        "kind": GALLERY_WATCH_DELIVERY_FORMAT,
        "spec": spec,
        "spec_changed": spec_changed,
        "prior_delivery_hash": (
            prior.get("delivery_hash") if prior else None),
        "authorized": authorize,
        "fixture": spec["fixture"],
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "delivery_now": delivery_now,
    }
    if checked.get("ok") is False \
            or not checked.get("valid"):
        findings = checked.get("findings") or [
            str(checked.get("error") or "unverifiable")]
        core = {**base,
                "status": "rung_down",
                "reason": "watch_receipt_unverifiable",
                "watch_hash": (
                    watch.get("watch_hash")
                    if isinstance(watch, dict) else None),
                "classification": None,
                "dedupe_key": None,
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: watch receipt failed "
                         "hash verification ("
                         + ",".join(findings)
                         + "); delivery not claimed, prior "
                         "delivery state carried forward; "
                         "receipt-only, no publish"}
        receipt = _delivery_receipt(core)
        return {"ok": True,
                "action": "gallery_audit_watch_deliver",
                "status": "rung_down",
                "reason": core["reason"],
                "delivery_receipt": receipt,
                "delivery_hash": receipt["delivery_hash"],
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": core["proof"]}
    watch, _ = _audit_unwrap(watch, "watch_receipt")
    classification = _delivery_classify(watch)
    dedupe_key = _hash({
        "watch_hash": watch.get("watch_hash"),
        "spec_hash": spec["spec_hash"]})
    base.update({
        "watch_hash": watch.get("watch_hash"),
        "classification": classification,
        "dedupe_key": dedupe_key,
        "carried_prior_delivery_hash": None,
    })
    # Severity gate (sealed spec threshold, PR #159 fold).
    if AUDIT_SEVERITIES.index(classification["severity"]) \
            > AUDIT_SEVERITIES.index(spec["min_severity"]):
        core = {**base, "status": "suppressed",
                "reason": "below_min_severity",
                "attempts": [],
                "proof": "suppressed below the sealed "
                         "min_severity gate; sender not "
                         "called; receipt-only, ack != fixed"}
        receipt = _delivery_receipt(core)
        return _delivery_out(receipt)
    # Dedupe/cooldown via caller-owned prior delivery.
    # Forged claims alarm every poll (PR #159 fold): they
    # are exempt from suppression, named in the receipt.
    forged_exempt = classification["forged_claim"]
    if prior is not None and not forged_exempt \
            and prior.get("dedupe_key") == dedupe_key \
            and prior.get("status") in (
                "acked", "partial", "planned", "attempted"):
        prior_now = prior.get("delivery_now")
        within = (
            delivery_now is None or prior_now is None
            or delivery_now - prior_now
            < spec["cooldown_seconds"])
        if within:
            core = {**base, "status": "suppressed",
                    "reason": "dedupe_cooldown",
                    "attempts": [],
                    "proof": "suppressed by caller-owned "
                             "prior delivery dedupe/cooldown; "
                             "sender not called; receipt-only, "
                             "ack != fixed"}
            receipt = _delivery_receipt(core)
            return _delivery_out(receipt)
    if not authorize:
        core = {**base, "status": "planned",
                "reason": "not_authorized",
                "attempts": [],
                "proof": "planned only: authorize is not "
                         "exactly True, sender not called; "
                         "planned is not attempted is not "
                         "acked; receipt-only, no publish"}
        receipt = _delivery_receipt(core)
        return _delivery_out(receipt)
    if sender is None:
        core = {**base, "status": "rung_down",
                "reason": "no_sender_injected",
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: authorized but no "
                         "sender injected and there is no "
                         "built-in send; delivery not "
                         "claimed, prior state carried; "
                         "receipt-only, no publish"}
        receipt = _delivery_receipt(core)
        return _delivery_out(receipt)
    # Attempt per target with bounded retry; hash-chained
    # attempt receipts. No sleeping: retry delays are the
    # sealed plan the caller schedules between calls, but
    # attempts inside this call are immediate and bounded.
    attempts: list = []
    chain = _hash({"dedupe_key": dedupe_key,
                   "prior": base["prior_delivery_hash"]})
    target_status: dict[int, str] = {}
    for idx, target in enumerate(raw_targets):
        status = "failed"
        for attempt_no in range(1, spec["max_attempts"] + 1):
            envelope = {
                "kind": "world-gallery-audit-watch-"
                        "delivery-envelope/1",
                "channel": target["channel"],
                "target_ref": target["target_ref"],
                "label": spec["label"],
                "fixture": spec["fixture"],
                "watch_hash": watch.get("watch_hash"),
                "primary_event":
                    classification["primary_event"],
                "events": classification["events"],
                "provision": classification["provision"],
                "forged_codes":
                    classification["forged_codes"],
                "severity": classification["severity"],
                "alert": classification["alert"],
                "digest": watch.get("digest"),
                "attempt": attempt_no,
                "dedupe_key": dedupe_key,
                "deployed": False, "published": False,
                "ack_is_not_fixed": True,
            }
            outcome = "failed"
            retryable = True
            ack_ref_hash = None
            try:
                reply = sender(envelope)
            except Exception:
                reply = None
                outcome = "failed"
            if isinstance(reply, dict):
                claimed = reply.get("status")
                if claimed in ("ack", "acked"):
                    outcome = "acked"
                    retryable = False
                elif claimed in ("partial",):
                    outcome = "partial"
                    retryable = False
                elif claimed in ("nack", "nacked"):
                    outcome = "nacked"
                    retryable = reply.get("retryable") is True
                elif claimed in ("fail", "failed"):
                    outcome = "failed"
                    retryable = reply.get("retryable") is not False
                else:
                    outcome = "failed"
                    retryable = False
                if isinstance(reply.get("ack_ref"), str) \
                        and reply["ack_ref"]:
                    ack_ref_hash = _hash(
                        {"ack_ref": reply["ack_ref"]})
            row_core = {
                "target_index": idx,
                "channel": target["channel"],
                "target_hash":
                    spec["targets"][idx]["target_hash"],
                "attempt": attempt_no,
                "outcome": outcome,
                "retryable": retryable,
                "ack_ref_hash": ack_ref_hash,
                "fixture": spec["fixture"],
                "prev_attempt_hash": chain,
            }
            row = {**row_core,
                   "attempt_hash": _hash(row_core)}
            attempts.append(row)
            chain = row["attempt_hash"]
            status = outcome
            if outcome in ("acked", "partial"):
                break
            if not retryable:
                break
        if status in ("failed", "nacked"):
            # Bounded retry exhausted or permanent nack:
            # dead-letter named, never rounded up.
            last = attempts[-1]
            if last["retryable"] and len([
                    r for r in attempts
                    if r["target_index"] == idx]) \
                    >= spec["max_attempts"]:
                status = "dead_letter"
            elif not last["retryable"]:
                status = "dead_letter"
        target_status[idx] = status
    statuses = list(target_status.values())
    if all(s == "acked" for s in statuses):
        status = "acked"
    elif any(s in ("acked", "partial") for s in statuses):
        status = "partial"
    elif all(s == "dead_letter" for s in statuses):
        status = "dead_letter"
    else:
        status = "failed"
    core = {**base, "status": status,
            "reason": ("fixture_sender_ack_not_live"
                       if spec["fixture"]
                       and status in ("acked", "partial")
                       else "attempted_via_injected_sender"),
            "forged_dedupe_exempt": forged_exempt,
            "attempts": attempts,
            "attempt_chain_hash": chain,
            "target_statuses": [
                {"target_index": idx,
                 "channel": raw_targets[idx]["channel"],
                 "status": target_status[idx]}
                for idx in range(len(raw_targets))],
            "proof": "attempted only through the caller-"
                     "injected sender; ack is the sender's "
                     "claim, ack != fixed, fixture != live, "
                     "live delivery is not verified by this "
                     "organ; deployed/published always "
                     "false, receipt-only, no publish"}
    receipt = _delivery_receipt(core)
    return _delivery_out(receipt)


def _delivery_out(receipt: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True,
            "action": "gallery_audit_watch_deliver",
            "status": receipt["status"],
            "reason": receipt.get("reason"),
            "classification": receipt.get("classification"),
            "dedupe_key": receipt.get("dedupe_key"),
            "spec_changed": receipt.get("spec_changed"),
            "attempts": receipt.get("attempts"),
            "delivery_receipt": receipt,
            "delivery_hash": receipt["delivery_hash"],
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": receipt["proof"]}


def _gallery_audit_watch_delivery_verify(
        delivery_receipt: Any) -> dict[str, Any]:
    """Re-derive a delivery receipt: hash, spec seal,
    attempt hash chain, status consistency, forged/
    provision classification shape, deployed/published
    False, live False. Pure read; a missing receipt is a
    named rung_down, never a claim."""
    if delivery_receipt in (None, ""):
        return {"ok": True,
                "action":
                    "gallery_audit_watch_delivery_verify",
                "valid": False, "status": "rung_down",
                "findings": ["delivery_receipt_missing"],
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no receipt: "
                         "rung_down named, nothing claimed, "
                         "nothing published"}
    receipt = delivery_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_receipt"), dict):
        receipt = receipt["delivery_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get("kind") \
            != GALLERY_WATCH_DELIVERY_FORMAT:
        return _bad(
            "delivery_receipt must be a "
            f"{GALLERY_WATCH_DELIVERY_FORMAT} from "
            "action=gallery_audit_watch_deliver (POST-only)")
    field = _audit_secret_field(receipt, "delivery_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem path; "
            "verify refuses and never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "delivery_hash"}
    if _hash(core) != receipt.get("delivery_hash"):
        findings.append("delivery_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        findings.append("spec_seal_mismatch")
    for row in spec.get("targets") or []:
        if not isinstance(row, dict) or row.get("channel") \
                not in GALLERY_WATCH_DELIVERY_CHANNELS:
            findings.append("channel_outside_allowlist")
            break
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        findings.append("status_outside_vocabulary")
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        findings.append("attempts_missing")
        attempts = []
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        findings.append("attempts_on_unattempted_status")
    if status in ("acked", "partial", "dead_letter",
                  "failed") and not attempts:
        findings.append("attempted_status_without_attempts")
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    for row in attempts:
        if not isinstance(row, dict):
            findings.append("attempt_row_invalid")
            break
        if row.get("prev_attempt_hash") != chain:
            findings.append("attempt_chain_mismatch")
            break
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            findings.append("attempt_hash_mismatch")
            break
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            findings.append("attempt_outcome_outside_"
                            "vocabulary")
            break
        chain = row["attempt_hash"]
    if attempts and receipt.get("attempt_chain_hash") != chain:
        findings.append("attempt_chain_hash_mismatch")
    if status == "acked" and any(
            row.get("outcome") != "acked"
            for row in attempts
            if isinstance(row, dict)
            and row.get("attempt") == max(
                (r.get("attempt") or 0) for r in attempts
                if r.get("target_index")
                == row.get("target_index"))):
        findings.append("acked_status_inconsistent")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    classification = receipt.get("classification")
    if status != "rung_down" and isinstance(
            classification, dict):
        if classification.get("provision") not in (
                None, "provision_regression",
                "provision_appeared"):
            findings.append("provision_outside_vocabulary")
        if any(code not in _DELIVERY_FORGED_CODES
               for code in classification.get(
                   "forged_codes") or []):
            findings.append("forged_code_outside_vocabulary")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_verify",
            "valid": not findings, "findings": findings,
            "status": status,
            "delivery_hash": receipt.get("delivery_hash"),
            "watch_hash": receipt.get("watch_hash"),
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "delivery receipt re-derived; ack != "
                     "fixed, fixture != live, deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}


# ------------------------------------------------------------------
# Gallery audit watch delivery audit (successor slice): read-only
# audit over caller-owned delivery receipts. The delivery seam
# (above) attempts through an injected sender and issues
# hash-chained ack/nack receipts; this audit is the independent
# re-derivation over a caller-held sequence of those receipts
# (plus an optional prior_delivery anchor and an optional watch
# receipt): delivery/spec/attempt hash chains recomputed,
# expected envelopes re-derived from the sealed spec +
# classification (target hashes only, raw refs never needed or
# echoed), ack/nack/partial/dead-letter completeness checked
# against the exact status algebra the seam can produce,
# dedupe/cooldown violations across the sequence with forged
# claims exempt (they alarm every poll, so suppressing one is
# itself a finding), fixture-as-live and ack-as-fixed as
# critical findings, forged deployed/published critical,
# secret/path input refused with no echo, closed finding
# vocabulary, hash-bound audit receipt + verify. No sender is
# called, no socket is opened, nothing is sent, fixed, deployed
# or published by auditing a delivery.
# ------------------------------------------------------------------

GALLERY_WATCH_DELIVERY_AUDIT_FORMAT = (
    "world-gallery-audit-watch-delivery-audit/1")
MAX_DELIVERY_AUDIT_RECEIPTS = 50
DELIVERY_AUDIT_FINDING_SEVERITY = {
    # Critical: claims this organ can never make true.
    "deployed_claim_forged": "critical",
    "published_claim_forged": "critical",
    "publish_status_claim_forged": "critical",
    "live_claim_forged": "critical",
    "fixture_as_live": "critical",
    "ack_as_fixed_claim": "critical",
    "forged_claim_suppressed": "critical",
    # High: hash-chain / completeness / dedupe breaks.
    "receipt_kind_mismatch": "high",
    "receipt_shape_invalid": "high",
    "delivery_hash_mismatch": "high",
    "spec_seal_mismatch": "high",
    "spec_shape_invalid": "high",
    "channel_outside_allowlist": "high",
    "status_outside_vocabulary": "high",
    "reason_outside_vocabulary": "high",
    "attempts_missing": "high",
    "attempt_row_invalid": "high",
    "attempt_hash_mismatch": "high",
    "attempt_chain_mismatch": "high",
    "attempt_chain_hash_mismatch": "high",
    "attempt_outcome_outside_vocabulary": "high",
    "attempt_sequence_gap": "high",
    "attempt_after_terminal": "high",
    "retry_missing": "high",
    "retry_bound_exceeded": "high",
    "attempts_on_unattempted_status": "high",
    "attempted_status_without_attempts": "high",
    "status_inconsistent": "high",
    "target_status_inconsistent": "high",
    "target_missing_attempts": "high",
    "dead_letter_without_exhaustion": "high",
    "envelope_mismatch": "high",
    "dedupe_key_mismatch": "high",
    "classification_mismatch": "high",
    "watch_binding_mismatch": "high",
    "watch_receipt_unverifiable": "high",
    "severity_gate_violation": "high",
    "suppressed_without_cause": "high",
    "dedupe_cooldown_violation": "high",
    "prior_chain_break": "high",
    "duplicate_delivery_receipt": "high",
    "fixture_flag_mismatch": "high",
    "authorized_flag_inconsistent": "high",
    # Medium/low: drift that does not forge a claim.
    "unknown_field_present": "medium",
    "spec_changed_unmarked": "medium",
    "delivery_now_regression": "medium",
    "retry_delays_mismatch": "medium",
    "carried_prior_mismatch": "medium",
    "ack_ref_hash_shape_invalid": "low",
}
_DELIVERY_AUDIT_REASONS = (
    "watch_receipt_unverifiable", "below_min_severity",
    "dedupe_cooldown", "not_authorized",
    "no_sender_injected", "fixture_sender_ack_not_live",
    "attempted_via_injected_sender")
_DELIVERY_RECEIPT_FIELDS = {
    "kind", "spec", "spec_changed", "prior_delivery_hash",
    "authorized", "fixture", "live", "deployed", "published",
    "publish_status", "delivery_now", "status", "reason",
    "watch_hash", "classification", "dedupe_key", "attempts",
    "carried_prior_delivery_hash", "forged_dedupe_exempt",
    "attempt_chain_hash", "target_statuses", "proof",
    "delivery_hash"}
_DELIVERY_ATTEMPT_FIELDS = {
    "target_index", "channel", "target_hash", "attempt",
    "outcome", "retryable", "ack_ref_hash", "fixture",
    "prev_attempt_hash", "attempt_hash"}
_DELIVERY_FIXED_KEYS = {
    "fixed", "ack_fixed", "finding_fixed", "resolved_by_ack",
    "remediated", "ack_is_fixed"}


def _delivery_audit_secret_field(obj: Any, path: str) -> str | None:
    """Secret/path scan for delivery audit input: the shared
    audit patterns plus bare secret words in caller free text
    (a sealed label naming a token is refused, matching the
    delivery seam). Returns the field path only, never the
    value."""
    field = _audit_secret_field(obj, path)
    if field:
        return field
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in _AUDIT_SCAN_SKIP:
                continue
            found = _delivery_audit_secret_field(
                value, f"{path}.{key}")
            if found:
                return found
    elif isinstance(obj, list):
        for idx, value in enumerate(obj[:64]):
            found = _delivery_audit_secret_field(
                value, f"{path}[{idx}]")
            if found:
                return found
    elif isinstance(obj, str) and re.search(
            r"(?i)\b(?:token|password|passwd|secret|"
            r"api[_-]?key|credential)\s*[:=]", obj):
        return path
    return None

def _delivery_audit_unwrap_list(raw: Any) -> tuple[Any, Any]:
    """Resolve delivery_receipts input to a list of receipt
    dicts. Accepts a list, a single receipt, a deliver result
    wrapper, or JSON text of any of those. Returns
    (receipts, error)."""
    raw, problem = _audit_unwrap(raw, "delivery_receipts")
    if problem:
        return None, _bad(problem)
    if raw in (None, ""):
        return [], None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_receipt"), dict):
        raw = [raw["delivery_receipt"]]
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return None, _bad(
            "delivery_receipts must be a delivery receipt, "
            "a list of delivery receipts, or their JSON "
            "(POST-only)")
    if len(raw) > MAX_DELIVERY_AUDIT_RECEIPTS:
        return None, _bad(
            "delivery_receipts exceeds "
            f"{MAX_DELIVERY_AUDIT_RECEIPTS} receipts; audit "
            "refused named, never truncated")
    receipts = []
    for row in raw:
        if isinstance(row, dict) and isinstance(
                row.get("delivery_receipt"), dict):
            row = row["delivery_receipt"]
        row, problem = _audit_unwrap(row, "delivery_receipts")
        if problem:
            return None, _bad(problem)
        receipts.append(row)
    return receipts, None


def _delivery_expected_envelopes(receipt: dict) -> list:
    """Re-derive the expected envelope for every attempt row
    from the sealed spec + classification. Raw target_ref is
    never in a receipt, so the expected envelope binds the
    sealed target_hash instead; the envelope hash therefore
    commits to everything the audit can recompute and nothing
    it must not echo."""
    spec = receipt.get("spec") or {}
    targets = spec.get("targets") or []
    classification = receipt.get("classification") or {}
    envelopes = []
    for row in receipt.get("attempts") or []:
        if not isinstance(row, dict):
            continue
        idx = row.get("target_index")
        sealed = (targets[idx] if isinstance(idx, int)
                  and not isinstance(idx, bool)
                  and 0 <= idx < len(targets)
                  and isinstance(targets[idx], dict)
                  else {})
        core = {
            "kind": "world-gallery-audit-watch-delivery-"
                    "envelope/1",
            "channel": sealed.get("channel"),
            "target_hash": sealed.get("target_hash"),
            "label": spec.get("label"),
            "fixture": spec.get("fixture"),
            "watch_hash": receipt.get("watch_hash"),
            "primary_event": classification.get(
                "primary_event"),
            "events": classification.get("events"),
            "provision": classification.get("provision"),
            "forged_codes": classification.get(
                "forged_codes"),
            "severity": classification.get("severity"),
            "alert": classification.get("alert"),
            "attempt": row.get("attempt"),
            "target_index": idx,
            "dedupe_key": receipt.get("dedupe_key"),
            "deployed": False, "published": False,
            "ack_is_not_fixed": True,
        }
        envelopes.append({**core,
                          "envelope_hash": _hash(core)})
    return envelopes


def _delivery_audit_one(receipt: Any, index: int, add) -> dict:
    """Audit one delivery receipt; returns a summary row.
    ``add(code, detail, index)`` records closed findings."""
    summary = {"index": index, "status": None,
               "delivery_hash": None, "attempts": 0,
               "expected_envelopes": []}
    if not isinstance(receipt, dict):
        add("receipt_shape_invalid",
            "delivery receipt is not an object", index)
        return summary
    summary["status"] = receipt.get("status")
    summary["delivery_hash"] = receipt.get("delivery_hash")
    unknown = sorted(set(receipt) - _DELIVERY_RECEIPT_FIELDS)
    if unknown:
        add("unknown_field_present",
            "delivery receipt carries unknown field(s): "
            + ", ".join(unknown), index)
    if receipt.get("kind") != GALLERY_WATCH_DELIVERY_FORMAT:
        add("receipt_kind_mismatch",
            "kind is not "
            f"{GALLERY_WATCH_DELIVERY_FORMAT}", index)
    # Forged-claim criticals first: no hash recomputation
    # can launder a deployed/published/live/fixed claim.
    if receipt.get("deployed") is not False:
        add("deployed_claim_forged",
            "receipt claims deployed; this organ never "
            "deploys and an ack is not a host receipt", index)
    if receipt.get("published") is not False:
        add("published_claim_forged",
            "receipt claims published; this organ never "
            "publishes and an ack is not a host receipt",
            index)
    if receipt.get("publish_status") != "not_published":
        add("publish_status_claim_forged",
            "publish_status is not not_published", index)
    spec = receipt.get("spec")
    if not isinstance(spec, dict):
        add("spec_shape_invalid",
            "sealed delivery spec missing or not an object",
            index)
        spec = {}
    fixture = spec.get("fixture")
    if receipt.get("fixture") is not fixture:
        add("fixture_flag_mismatch",
            "receipt fixture flag does not match the sealed "
            "spec fixture flag", index)
    if receipt.get("live") is not False:
        if fixture is True or receipt.get("fixture") is True:
            add("fixture_as_live",
                "fixture delivery claimed live; a fixture "
                "sender ack is never live delivery", index)
        add("live_claim_forged",
            "receipt claims live; this organ cannot verify "
            "live delivery and never claims it", index)
    if fixture is True and receipt.get("reason") not in (
            None, "fixture_sender_ack_not_live",
            "attempted_via_injected_sender",
            "not_authorized", "no_sender_injected",
            "below_min_severity", "dedupe_cooldown",
            "watch_receipt_unverifiable"):
        add("fixture_as_live",
            "fixture receipt reason claims a non-fixture "
            "delivery outcome", index)
    # Ack-as-fixed: any fixed/resolved claim riding the
    # receipt (or an envelope asserting ack_is_not_fixed
    # False) is critical; an ack is the sender's claim that
    # a message landed, never that a finding is fixed.
    def _fixed_scan(obj: Any) -> bool:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in _DELIVERY_FIXED_KEYS \
                        and value is True:
                    return True
                if key == "ack_is_not_fixed" \
                        and value is False:
                    return True
                if _fixed_scan(value):
                    return True
        elif isinstance(obj, list):
            return any(_fixed_scan(row) for row in obj)
        return False
    if _fixed_scan(receipt):
        add("ack_as_fixed_claim",
            "receipt claims the finding is fixed/resolved "
            "by delivery; ack != fixed", index)
    # Hash-chain recomputation: delivery hash, spec seal.
    core = {k: v for k, v in receipt.items()
            if k != "delivery_hash"}
    if _hash(core) != receipt.get("delivery_hash"):
        add("delivery_hash_mismatch",
            "delivery_hash does not recompute from the "
            "receipt core", index)
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        add("spec_seal_mismatch",
            "spec_hash does not recompute from the sealed "
            "spec", index)
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        add("spec_shape_invalid",
            "sealed spec targets must be a list of "
            f"1..{MAX_DELIVERY_TARGETS}", index)
        targets = targets if isinstance(targets, list) else []
    for row in targets:
        if not isinstance(row, dict) \
                or row.get("channel") not in \
                GALLERY_WATCH_DELIVERY_CHANNELS:
            add("channel_outside_allowlist",
                "sealed target channel is outside the "
                "allowlist "
                f"{GALLERY_WATCH_DELIVERY_CHANNELS}", index)
            break
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) \
            or not isinstance(max_attempts, int) \
            or not 1 <= max_attempts <= MAX_DELIVERY_ATTEMPTS:
        add("spec_shape_invalid",
            "sealed max_attempts outside "
            f"1..{MAX_DELIVERY_ATTEMPTS}", index)
        max_attempts = MAX_DELIVERY_ATTEMPTS
    if spec.get("retry_delays_s") != list(
            _DELIVERY_RETRY_DELAYS_S[:max_attempts]):
        add("retry_delays_mismatch",
            "sealed retry_delays_s does not re-derive from "
            "max_attempts", index)
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) \
            or not isinstance(cooldown, int) \
            or not 0 <= cooldown <= MAX_DELIVERY_COOLDOWN_S:
        add("spec_shape_invalid",
            "sealed cooldown_seconds outside "
            f"0..{MAX_DELIVERY_COOLDOWN_S}", index)
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        add("spec_shape_invalid",
            "sealed min_severity outside the severity "
            "vocabulary", index)
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        add("status_outside_vocabulary",
            "status outside the closed delivery status "
            "vocabulary", index)
    if receipt.get("reason") not in _DELIVERY_AUDIT_REASONS:
        add("reason_outside_vocabulary",
            "reason outside the closed delivery reason "
            "vocabulary", index)
    classification = receipt.get("classification")
    if status == "rung_down" and receipt.get("reason") == \
            "watch_receipt_unverifiable":
        if classification is not None:
            add("classification_mismatch",
                "unverifiable-watch rung_down carries a "
                "classification it could not have derived",
                index)
    elif not isinstance(classification, dict):
        add("classification_mismatch",
            "classification missing on a receipt whose "
            "watch verified", index)
        classification = {}
    else:
        if classification.get("provision") not in (
                None, "provision_regression",
                "provision_appeared"):
            add("classification_mismatch",
                "provision outside the closed vocabulary",
                index)
        if any(code not in _DELIVERY_FORGED_CODES
               for code in classification.get(
                   "forged_codes") or []):
            add("classification_mismatch",
                "forged_codes outside the closed forged "
                "code set", index)
        if classification.get("forged_claim") is not bool(
                classification.get("forged_codes")):
            add("classification_mismatch",
                "forged_claim does not match forged_codes",
                index)
        if classification.get("severity") not in \
                AUDIT_SEVERITIES:
            add("classification_mismatch",
                "classification severity outside the "
                "vocabulary", index)
    # Dedupe key re-derivation (watch + sealed spec).
    if receipt.get("dedupe_key") is not None:
        expected_dedupe = _hash({
            "watch_hash": receipt.get("watch_hash"),
            "spec_hash": spec.get("spec_hash")})
        if receipt.get("dedupe_key") != expected_dedupe:
            add("dedupe_key_mismatch",
                "dedupe_key does not re-derive from "
                "watch_hash + spec_hash", index)
    # Attempts: hash chain, sequence, terminal algebra.
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        add("attempts_missing",
            "attempts is not a list", index)
        attempts = []
    summary["attempts"] = len(attempts)
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        add("attempts_on_unattempted_status",
            f"status {status} carries attempt rows; the "
            "sender was never called on that path", index)
    if status in ("acked", "partial", "dead_letter",
                  "failed", "nacked", "attempted") \
            and not attempts:
        add("attempted_status_without_attempts",
            f"status {status} carries no attempt rows; "
            "ack/nack completeness cannot be shown", index)
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    by_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            add("attempt_row_invalid",
                "attempt row is not an object", index)
            continue
        extra = sorted(set(row) - _DELIVERY_ATTEMPT_FIELDS)
        if extra:
            add("unknown_field_present",
                "attempt row carries unknown field(s): "
                + ", ".join(extra), index)
        if row.get("prev_attempt_hash") != chain:
            add("attempt_chain_mismatch",
                "attempt prev_attempt_hash breaks the "
                "hash chain", index)
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            add("attempt_hash_mismatch",
                "attempt_hash does not recompute from the "
                "attempt row core", index)
        chain = row.get("attempt_hash")
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            add("attempt_outcome_outside_vocabulary",
                "attempt outcome outside "
                "acked/partial/nacked/failed", index)
        if not isinstance(row.get("retryable"), bool):
            add("attempt_row_invalid",
                "attempt retryable is not a strict boolean",
                index)
        ack_ref_hash = row.get("ack_ref_hash")
        if ack_ref_hash is not None and not (
                isinstance(ack_ref_hash, str)
                and re.fullmatch(r"[0-9a-f]{64}",
                                 ack_ref_hash)):
            add("ack_ref_hash_shape_invalid",
                "ack_ref_hash is not a sha256 hex digest; "
                "raw ack refs must never ride a receipt",
                index)
        idx = row.get("target_index")
        if isinstance(idx, bool) or not isinstance(idx, int) \
                or not 0 <= idx < max(len(targets), 1):
            add("attempt_row_invalid",
                "attempt target_index outside the sealed "
                "targets", index)
            continue
        sealed_target = targets[idx] \
            if idx < len(targets) \
            and isinstance(targets[idx], dict) else {}
        if row.get("channel") != sealed_target.get(
                "channel") or row.get("target_hash") != \
                sealed_target.get("target_hash") \
                or row.get("fixture") is not fixture:
            add("envelope_mismatch",
                "attempt row does not match the expected "
                "envelope re-derived from the sealed spec "
                "(channel/target_hash/fixture)", index)
        by_target.setdefault(idx, []).append(row)
    if attempts and receipt.get("attempt_chain_hash") != chain:
        add("attempt_chain_hash_mismatch",
            "attempt_chain_hash does not recompute to the "
            "final attempt hash", index)
    summary["expected_envelopes"] = \
        _delivery_expected_envelopes(receipt)
    # Per-target completeness: sequence, retry, terminal.
    derived_target_status: dict[int, str] = {}
    for idx in range(len(targets)):
        rows = by_target.get(idx) or []
        if status in ("acked", "partial", "dead_letter",
                      "failed") and not rows:
            add("target_missing_attempts",
                f"sealed target {idx} has no attempt rows "
                "on an attempted receipt", index)
            continue
        if not rows:
            continue
        numbers = [row.get("attempt") for row in rows]
        if numbers != list(range(1, len(rows) + 1)):
            add("attempt_sequence_gap",
                f"target {idx} attempt numbers are not "
                "1..n in order", index)
        if len(rows) > max_attempts:
            add("retry_bound_exceeded",
                f"target {idx} attempts exceed the sealed "
                "max_attempts bound", index)
        for pos, row in enumerate(rows):
            last = pos == len(rows) - 1
            outcome = row.get("outcome")
            if outcome in ("acked", "partial") and not last:
                add("attempt_after_terminal",
                    f"target {idx} attempted again after a "
                    "terminal ack/partial", index)
            if outcome in ("nacked", "failed"):
                if row.get("retryable") is True \
                        and len(rows) < max_attempts \
                        and last:
                    add("retry_missing",
                        f"target {idx} ended on a retryable "
                        f"{outcome} before the sealed "
                        "attempt bound with no retry row",
                        index)
                if row.get("retryable") is False \
                        and not last:
                    add("attempt_after_terminal",
                        f"target {idx} attempted again "
                        "after a non-retryable nack/fail",
                        index)
        final = rows[-1]
        target_status = final.get("outcome")
        if target_status in ("failed", "nacked"):
            exhausted = len(rows) >= max_attempts
            if final.get("retryable") is False \
                    or exhausted:
                target_status = "dead_letter"
            else:
                add("dead_letter_without_exhaustion",
                    f"target {idx} ends {final.get('outcome')}"
                    " retryable and unexhausted; neither "
                    "dead-letter nor complete", index)
        derived_target_status[idx] = target_status
    # Overall status algebra, exactly as the seam derives it.
    if attempts and derived_target_status:
        statuses = [derived_target_status[idx]
                    for idx in sorted(derived_target_status)]
        if all(s == "acked" for s in statuses):
            derived = "acked"
        elif any(s in ("acked", "partial")
                 for s in statuses):
            derived = "partial"
        elif all(s == "dead_letter" for s in statuses):
            derived = "dead_letter"
        else:
            derived = "failed"
        if status != derived:
            add("status_inconsistent",
                f"status {status!r} does not re-derive "
                f"from per-target outcomes ({derived!r}); "
                "ack/nack/partial/dead-letter completeness "
                "fails", index)
        recorded = receipt.get("target_statuses")
        expected_rows = [
            {"target_index": idx,
             "channel": (targets[idx].get("channel")
                         if idx < len(targets)
                         and isinstance(targets[idx], dict)
                         else None),
             "status": derived_target_status[idx]}
            for idx in sorted(derived_target_status)]
        if recorded != expected_rows:
            add("target_status_inconsistent",
                "target_statuses do not re-derive from "
                "attempt rows", index)
        if status == "dead_letter" and any(
                s != "dead_letter" for s in statuses):
            add("dead_letter_without_exhaustion",
                "dead_letter claimed while a target is not "
                "dead-lettered", index)
    # Reason / authorize / gate consistency.
    authorized = receipt.get("authorized")
    if not isinstance(authorized, bool):
        add("authorized_flag_inconsistent",
            "authorized is not a strict boolean", index)
    if status == "planned" and (
            authorized is not False
            or receipt.get("reason") != "not_authorized"):
        add("authorized_flag_inconsistent",
            "planned receipt was authorized or carries a "
            "non-planned reason", index)
    if attempts and authorized is not True:
        add("authorized_flag_inconsistent",
            "attempt rows exist without strict "
            "authorization", index)
    if status == "rung_down" and receipt.get("reason") == \
            "no_sender_injected" and authorized is not True:
        add("authorized_flag_inconsistent",
            "no_sender_injected rung_down without "
            "authorization", index)
    if isinstance(classification, dict) and classification:
        severity = classification.get("severity")
        min_severity = spec.get("min_severity")
        if severity in AUDIT_SEVERITIES \
                and min_severity in AUDIT_SEVERITIES:
            below = AUDIT_SEVERITIES.index(severity) > \
                AUDIT_SEVERITIES.index(min_severity)
            if below and status not in (
                    "suppressed", "rung_down"):
                add("severity_gate_violation",
                    "delivery proceeded below the sealed "
                    "min_severity gate", index)
            if status == "suppressed" and receipt.get(
                    "reason") == "below_min_severity" \
                    and not below:
                add("suppressed_without_cause",
                    "suppressed below_min_severity while "
                    "classification severity passes the "
                    "sealed gate", index)
        if classification.get("forged_claim") is True \
                and status == "suppressed" \
                and receipt.get("reason") == \
                "dedupe_cooldown":
            add("forged_claim_suppressed",
                "forged claim suppressed by dedupe/cooldown; "
                "forged claims are exempt and alarm every "
                "poll", index)
    if status == "suppressed" and receipt.get("reason") \
            not in ("below_min_severity", "dedupe_cooldown"):
        add("suppressed_without_cause",
            "suppressed receipt names no suppression cause",
            index)
    if receipt.get("forged_dedupe_exempt") is True and not (
            isinstance(classification, dict)
            and classification.get("forged_claim") is True):
        add("classification_mismatch",
            "forged_dedupe_exempt claimed without a forged "
            "claim classification", index)
    return summary


def _gallery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Read-only audit over a caller-owned sequence of
    delivery receipts. Pure read: no sender called, nothing
    sent/fixed/deployed/published. An empty sequence is a
    named rung_down, never a clean claim."""
    receipts, problem = _delivery_audit_unwrap_list(
        delivery_receipts)
    if problem:
        return problem
    if not receipts:
        return {"ok": True,
                "action":
                    "gallery_audit_watch_delivery_audit",
                "valid": False, "status": "rung_down",
                "verdict": "rung_down",
                "findings": [{
                    "code": "delivery_receipts_missing",
                    "severity": "info",
                    "detail": "no delivery receipts "
                              "supplied; nothing audited, "
                              "nothing claimed"}],
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "live": False,
                "proof": "pure-read delivery audit with "
                         "no receipts: rung_down named, "
                         "nothing sent, fixed, deployed "
                         "or published"}
    # Secret/path refusal, no echo, before any finding can
    # quote caller text back.
    for label, obj in (("delivery_receipts", receipts),
                       ("prior_delivery", prior_delivery),
                       ("watch_receipt", watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery audit refuses and never "
                "echoes it")
    anchor = None
    if prior_delivery not in (None, ""):
        anchor, problem = _delivery_prior(prior_delivery)
        if problem:
            return problem
    watch = None
    watch_checked = None
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("watch_receipt"), dict):
            watch = watch["watch_receipt"]
        watch, problem = _audit_unwrap(watch, "watch_receipt")
        if problem:
            return _bad(problem)
        watch_checked = _gallery_audit_watch_verify(watch)
    findings: list[dict[str, Any]] = []

    def add(code: str, detail: str, index: int) -> None:
        findings.append({
            "code": code,
            "severity":
                DELIVERY_AUDIT_FINDING_SEVERITY[code],
            "receipt_index": index, "detail": detail})

    summaries = []
    seen_hashes: dict[Any, int] = {}
    previous = anchor
    for index, receipt in enumerate(receipts):
        summaries.append(
            _delivery_audit_one(receipt, index, add))
        if not isinstance(receipt, dict):
            previous = None
            continue
        delivery_hash = receipt.get("delivery_hash")
        if delivery_hash in seen_hashes:
            add("duplicate_delivery_receipt",
                "same delivery_hash appears twice in the "
                "audited sequence", index)
        seen_hashes[delivery_hash] = index
        # Prior chain: each receipt binds its predecessor.
        if previous is not None and receipt.get(
                "prior_delivery_hash") != previous.get(
                "delivery_hash"):
            add("prior_chain_break",
                "prior_delivery_hash does not bind the "
                "preceding receipt in the sequence", index)
        if previous is not None:
            prev_spec = (previous.get("spec") or {}).get(
                "spec_hash")
            cur_spec = (receipt.get("spec") or {}).get(
                "spec_hash")
            if receipt.get("prior_delivery_hash") == \
                    previous.get("delivery_hash") and \
                    receipt.get("spec_changed") is not bool(
                        prev_spec != cur_spec):
                add("spec_changed_unmarked",
                    "spec_changed does not match the sealed "
                    "spec hash movement from the prior "
                    "receipt", index)
            prev_now = previous.get("delivery_now")
            cur_now = receipt.get("delivery_now")
            if isinstance(prev_now, int) \
                    and isinstance(cur_now, int) \
                    and cur_now < prev_now:
                add("delivery_now_regression",
                    "delivery_now moves backwards across "
                    "the sequence", index)
            # Dedupe/cooldown across the sequence: a repeat
            # of the same dedupe_key inside cooldown must
            # have been suppressed, unless the claim is
            # forged (exempt: alarms every poll).
            classification = receipt.get(
                "classification") or {}
            forged = classification.get(
                "forged_claim") is True
            same_dedupe = receipt.get("dedupe_key") \
                is not None and receipt.get(
                    "dedupe_key") == previous.get(
                    "dedupe_key")
            cooldown = (receipt.get("spec") or {}).get(
                "cooldown_seconds")
            within = (
                cur_now is None or prev_now is None
                or not isinstance(cooldown, int)
                or cur_now - prev_now < cooldown)
            if same_dedupe and within and not forged \
                    and previous.get("status") in (
                        "acked", "partial", "planned",
                        "attempted") \
                    and receipt.get("status") not in (
                        "suppressed", "rung_down"):
                add("dedupe_cooldown_violation",
                    "same dedupe_key delivered again inside "
                    "the sealed cooldown without "
                    "suppression (forged claims are exempt; "
                    "this one is not forged)", index)
            if receipt.get("status") == "suppressed" \
                    and receipt.get("reason") == \
                    "dedupe_cooldown" and not (
                        same_dedupe and within):
                add("suppressed_without_cause",
                    "suppressed dedupe_cooldown but the "
                    "prior receipt does not establish the "
                    "same dedupe_key inside cooldown", index)
        if receipt.get("status") == "rung_down":
            carried = receipt.get(
                "carried_prior_delivery_hash")
            if carried is not None and carried != receipt.get(
                    "prior_delivery_hash"):
                add("carried_prior_mismatch",
                    "rung_down carried prior hash does not "
                    "match prior_delivery_hash", index)
        # Watch cross-binding + expected classification.
        if watch is not None:
            if not watch_checked.get("valid"):
                if receipt.get("status") != "rung_down":
                    add("watch_receipt_unverifiable",
                        "supplied watch receipt fails hash "
                        "verification yet delivery was not "
                        "rung_down", index)
            else:
                if receipt.get("watch_hash") != watch.get(
                        "watch_hash"):
                    add("watch_binding_mismatch",
                        "receipt watch_hash does not bind "
                        "the supplied watch receipt", index)
                expected_classification = \
                    _delivery_classify(watch)
                if receipt.get("classification") != \
                        expected_classification:
                    add("classification_mismatch",
                        "classification does not re-derive "
                        "from the supplied watch receipt",
                        index)
        previous = receipt
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in findings:
        counts[row["severity"]] += 1
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    valid = verdict in ("clean", "warnings")
    status_counts: dict[str, int] = {}
    for row in summaries:
        key = str(row.get("status"))
        status_counts[key] = status_counts.get(key, 0) + 1
    digest = (
        f"gallery delivery audit [{verdict}] "
        f"receipts={len(receipts)} "
        f"statuses={','.join(sorted(status_counts))} "
        f"findings critical={counts['critical']} "
        f"high={counts['high']} medium={counts['medium']} "
        f"low={counts['low']} info={counts['info']}; "
        "ack!=fixed fixture!=live deployed=false "
        "published=false")
    core = {
        "kind": GALLERY_WATCH_DELIVERY_AUDIT_FORMAT,
        "receipts_checked": len(receipts),
        "delivery_hashes": [
            row.get("delivery_hash") for row in summaries],
        "status_counts": status_counts,
        "attempts_checked": sum(
            row.get("attempts") or 0 for row in summaries),
        "expected_envelopes": [
            {"receipt_index": row["index"],
             "envelope_hashes": [
                 env["envelope_hash"]
                 for env in row["expected_envelopes"]]}
            for row in summaries],
        "anchor_delivery_hash": (
            anchor.get("delivery_hash") if anchor else None),
        "watch_hash": (watch.get("watch_hash")
                       if isinstance(watch, dict) else None),
        "findings": findings,
        "severity_counts": counts,
        "verdict": verdict, "valid": valid,
        "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "read-only recomputation over "
                 "caller-owned delivery receipts: hash "
                 "chains, expected envelopes, ack/nack/"
                 "partial/dead-letter completeness, "
                 "dedupe/cooldown with forged exempt; no "
                 "sender called, ack != fixed, fixture "
                 "!= live, nothing deployed/published",
    }
    receipt = {**core, "delivery_audit_hash": _hash(core)}
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_audit",
            "valid": valid, "verdict": verdict,
            "findings": findings,
            "severity_counts": counts,
            "receipts_checked": len(receipts),
            "status_counts": status_counts,
            "attempts_checked": core["attempts_checked"],
            "expected_envelopes":
                core["expected_envelopes"],
            "delivery_audit_receipt": receipt,
            "delivery_audit_hash":
                receipt["delivery_audit_hash"],
            "digest": digest,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _gallery_audit_watch_delivery_audit_verify(
        delivery_audit_receipt: Any,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive a delivery-audit receipt: hash, closed
    finding vocabulary/severities, verdict/count consistency,
    forged-claim fields False. When the audited receipts ride
    along, re-run the audit and compare hashes. Pure read; a
    missing receipt is a named rung_down."""
    if delivery_audit_receipt in (None, ""):
        return {"ok": True,
                "action":
                    "gallery_audit_watch_delivery_audit_"
                    "verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no audit "
                         "receipt: rung_down named, "
                         "nothing claimed, sent, fixed, "
                         "deployed or published"}
    receipt = delivery_audit_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_receipt"), dict):
        delivery_receipts = delivery_receipts or receipt.get(
            "delivery_receipts")
        receipt = receipt["delivery_audit_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get("kind") \
            != GALLERY_WATCH_DELIVERY_AUDIT_FORMAT:
        return _bad(
            "delivery_audit_receipt must be a "
            f"{GALLERY_WATCH_DELIVERY_AUDIT_FORMAT} from "
            "action=gallery_audit_watch_delivery_audit "
            "(POST-only)")
    field = _delivery_audit_secret_field(
        receipt, "delivery_audit_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem path; "
            "verify refuses and never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_hash"}
    if _hash(core) != receipt.get("delivery_audit_hash"):
        findings.append("delivery_audit_hash_mismatch")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in receipt.get("findings") or []:
        if not isinstance(row, dict) or row.get("code") \
                not in DELIVERY_AUDIT_FINDING_SEVERITY:
            findings.append("finding_outside_vocabulary")
            break
        if row.get("severity") != \
                DELIVERY_AUDIT_FINDING_SEVERITY[row["code"]]:
            findings.append("finding_severity_mismatch")
            break
        counts[row["severity"]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if receipt.get("verdict") != verdict:
        findings.append("verdict_mismatch")
    if receipt.get("valid") is not (
            verdict in ("clean", "warnings")):
        findings.append("valid_flag_mismatch")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if delivery_receipts not in (None, ""):
        rerun = _gallery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery, watch_receipt)
        if rerun.get("ok") is False:
            return rerun
        if rerun.get("delivery_audit_hash") != receipt.get(
                "delivery_audit_hash"):
            findings.append("reaudit_hash_mismatch")
    return {"ok": True,
            "action":
                "gallery_audit_watch_delivery_audit_verify",
            "valid": not findings, "findings": findings,
            "verdict": receipt.get("verdict"),
            "delivery_audit_hash": receipt.get(
                "delivery_audit_hash"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "delivery audit receipt re-derived; "
                     "ack != fixed, fixture != live, "
                     "deployment requires a host receipt "
                     "this organ cannot issue"}


# ------------------------------------------------------------------
# Gallery delivery audit watch (successor slice): caller-owned
# receipt-only change watch over successive delivery audits.
# The caller holds the previous delivery-audit receipt (or a
# previous audit-watch receipt, whose carried snapshot becomes
# the baseline) and presents it with a current audit -- either
# a hash-verified delivery-audit receipt or fresh delivery
# receipts re-audited read-only. The previous receipt is
# hash-verified before any diff trusts it; a tampered previous
# refuses named, never diffs. Thresholds are sealed into a
# hashed spec (label, ack-rate floor/drop, dead-letter growth,
# gated finding severities) and a spec change is named, never
# silent. Events are a closed vocabulary; several can co-occur
# under a fixed primary precedence. An underivable or
# hash-inconsistent current audit is a named rung_down event
# (comparison not claimed, last comparable snapshot carried),
# never a silent pass and never clean. Receipt-only: no
# scheduler, no persistence, no sender, nothing sent, fixed,
# deployed or published; ack is never a fix and a fixture
# claimed live is its own critical event, never a fact.
# ------------------------------------------------------------------

GALLERY_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-watch/1")
DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down")
_DELIVERY_AUDIT_WATCH_PRECEDENCE = (
    "fixture_as_live", "dead_letter_growth", "new_finding",
    "ack_rate_drop", "rung_down", "recovered",
    "finding_resolved", "baseline", "no_change")
_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY = {
    "fixture_as_live": "critical",
    "dead_letter_growth": "high", "rung_down": "high",
    "ack_rate_drop": "medium", "baseline": "low",
    "finding_resolved": "low", "recovered": "low",
    "no_change": "info"}
MAX_DELIVERY_AUDIT_WATCH_LABEL = 80
MAX_DELIVERY_AUDIT_WATCH_DEAD_GROWTH = (
    MAX_DELIVERY_AUDIT_RECEIPTS)
_DELIVERY_AUDIT_WATCH_TERMINAL = (
    "acked", "partial", "dead_letter", "failed", "nacked")
_DELIVERY_AUDIT_WATCH_SNAPSHOT_FIELDS = {
    "delivery_audit_hash", "verdict", "valid",
    "receipts_checked", "attempts_checked", "status_counts",
    "findings_by_code", "severity_counts", "findings_total",
    "dead_letter_count", "acked_count", "ack_rate",
    "fixture_as_live"}
_DELIVERY_AUDIT_WATCH_FIELDS = {
    "kind", "spec", "spec_changed", "previous_hash",
    "previous_spec_hash", "previous_snapshot",
    "previous_rung_down", "snapshot",
    "current_delivery_audit_receipt", "rung_down",
    "rung_reason", "events", "event_names", "primary_event",
    "alert", "severity", "valid", "digest", "live",
    "deployed", "published", "publish_status", "proof",
    "delivery_audit_watch_hash"}


def _delivery_audit_watch_rate(name: str, value: Any,
                               default: float):
    """Sealed ack-rate threshold: a real number 0..1.
    Booleans are not numbers; refused, never clamped."""
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) \
            or not math.isfinite(float(value)) \
            or not 0 <= float(value) <= 1:
        return None, _bad(
            f"{name} must be a number 0..1; booleans are "
            "not numbers, refused never clamped")
    return float(value), None


def _delivery_audit_watch_spec(label: Any, ack_floor: Any,
                               ack_drop: Any,
                               dead_growth: Any,
                               severities: Any):
    """Validate + seal the watch thresholds. Returns
    (sealed_spec, error). The seal binds every threshold, so
    changing one after the fact breaks the spec hash."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(label.strip()) > \
            MAX_DELIVERY_AUDIT_WATCH_LABEL:
        return None, _bad(
            "delivery_audit_watch_label must be a string "
            f"<= {MAX_DELIVERY_AUDIT_WATCH_LABEL} chars")
    if _delivery_audit_secret_field(
            label, "delivery_audit_watch_label") or re.search(
            r"(?i)\b(?:token|password|passwd|secret|"
            r"api[_-]?key|credential)\b", label):
        return None, _bad(
            "delivery_audit_watch_label carries a secret "
            "or filesystem path; refused and never echoed")
    floor, problem = _delivery_audit_watch_rate(
        "delivery_audit_watch_ack_rate_floor", ack_floor, 0.0)
    if problem:
        return None, problem
    drop, problem = _delivery_audit_watch_rate(
        "delivery_audit_watch_ack_rate_drop", ack_drop, 0.2)
    if problem:
        return None, problem
    if dead_growth is None:
        dead_growth = 1
    if isinstance(dead_growth, bool) or not isinstance(
            dead_growth, int) or not 1 <= dead_growth <= \
            MAX_DELIVERY_AUDIT_WATCH_DEAD_GROWTH:
        return None, _bad(
            "delivery_audit_watch_dead_letter_growth must "
            "be an integer 1.."
            f"{MAX_DELIVERY_AUDIT_WATCH_DEAD_GROWTH} "
            "(refused, never clamped)")
    if severities in (None, ""):
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [part.strip() for part in
                  severities.split(",") if part.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            sev not in AUDIT_SEVERITIES for sev in chosen):
        return None, _bad(
            "delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(AUDIT_SEVERITIES)}")
    spec = {
        "label": label.strip(),
        "ack_rate_floor": floor,
        "ack_rate_drop": drop,
        "dead_letter_growth": dead_growth,
        "finding_severities": [
            sev for sev in AUDIT_SEVERITIES if sev in chosen],
    }
    spec["spec_hash"] = _hash(spec)
    return spec, None


def _delivery_audit_watch_snapshot(receipt: dict) -> dict:
    """Comparable snapshot of one delivery-audit receipt:
    counts and rates only, no caller free text. ack_rate is
    acked over terminal attempted receipts (acked, partial,
    dead_letter, failed, nacked); planned/suppressed/
    rung_down receipts never inflate or deflate it, and an
    empty denominator is None (unknown), never 0 or 1."""
    by_code: dict[str, int] = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code") in \
                DELIVERY_AUDIT_FINDING_SEVERITY:
            by_code[row["code"]] = \
                by_code.get(row["code"], 0) + 1
    status_counts = dict(receipt.get("status_counts") or {})
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _DELIVERY_AUDIT_WATCH_TERMINAL)
    return {
        "delivery_audit_hash":
            receipt.get("delivery_audit_hash"),
        "verdict": receipt.get("verdict"),
        "valid": receipt.get("valid"),
        "receipts_checked": receipt.get("receipts_checked"),
        "attempts_checked": receipt.get("attempts_checked"),
        "status_counts": status_counts,
        "findings_by_code": by_code,
        "severity_counts":
            dict(receipt.get("severity_counts") or {}),
        "findings_total": sum(by_code.values()),
        "dead_letter_count":
            status_counts.get("dead_letter", 0),
        "acked_count": acked,
        "ack_rate": (round(acked / terminal, 6)
                     if terminal else None),
        "fixture_as_live": by_code.get(
            "fixture_as_live", 0) > 0,
    }


def _delivery_audit_watch_snapshot_valid(snap: Any) -> bool:
    """Snapshot consistency against the closed finding
    vocabulary: counts, verdict, rates all re-derive."""
    if not isinstance(snap, dict) or set(snap) != \
            _DELIVERY_AUDIT_WATCH_SNAPSHOT_FIELDS:
        return False
    by_code = snap.get("findings_by_code")
    status_counts = snap.get("status_counts")
    if not isinstance(by_code, dict) or not isinstance(
            status_counts, dict):
        return False
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for code, num in by_code.items():
        if code not in DELIVERY_AUDIT_FINDING_SEVERITY \
                or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= MAX_DELIVERY_AUDIT_RECEIPTS:
            return False
        counts[DELIVERY_AUDIT_FINDING_SEVERITY[code]] += num
    if snap.get("severity_counts") != counts or snap.get(
            "findings_total") != sum(counts.values()):
        return False
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if snap.get("verdict") != verdict or snap.get(
            "valid") is not (verdict in ("clean", "warnings")):
        return False
    for status, num in status_counts.items():
        if status not in GALLERY_WATCH_DELIVERY_STATUSES \
                + ("None",) or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= MAX_DELIVERY_AUDIT_RECEIPTS:
            return False
    if snap.get("receipts_checked") != sum(
            status_counts.values()) or not 0 < snap.get(
            "receipts_checked", 0) \
            <= MAX_DELIVERY_AUDIT_RECEIPTS:
        return False
    attempts = snap.get("attempts_checked")
    if isinstance(attempts, bool) or not isinstance(
            attempts, int) or not 0 <= attempts <= \
            MAX_DELIVERY_AUDIT_RECEIPTS * \
            MAX_DELIVERY_TARGETS * MAX_DELIVERY_ATTEMPTS:
        return False
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _DELIVERY_AUDIT_WATCH_TERMINAL)
    if snap.get("dead_letter_count") != status_counts.get(
            "dead_letter", 0) or snap.get(
            "acked_count") != acked:
        return False
    rate = round(acked / terminal, 6) if terminal else None
    if snap.get("ack_rate") != rate:
        return False
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return False
    digest = snap.get("delivery_audit_hash")
    return isinstance(digest, str) and re.fullmatch(
        r"[0-9a-f]{64}", digest) is not None


def _delivery_audit_watch_previous(previous: Any):
    """Resolve + hash-verify the caller's previous receipt.
    Accepts a delivery-audit receipt or a previous
    audit-watch receipt (chaining: its carried snapshot is
    the baseline). Returns (previous_or_None, error). A
    tampered previous refuses named, never diffs."""
    if previous in (None, ""):
        return None, None
    if isinstance(previous, dict):
        for key in ("delivery_audit_watch_receipt",
                    "delivery_audit_receipt"):
            if isinstance(previous.get(key), dict):
                previous = previous[key]
                break
    previous, problem = _audit_unwrap(
        previous, "previous_delivery_audit_receipt")
    if problem:
        return None, _bad(problem)
    if isinstance(previous, dict) and previous.get(
            "kind") == \
            GALLERY_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        checked = _gallery_audit_watch_delivery_audit_watch_verify(
            previous)
        if checked.get("ok") is False:
            return None, checked
        if not checked.get("valid"):
            return None, _bad(
                "previous audit-watch receipt failed hash "
                "verification ("
                + ",".join(checked.get("findings") or [])
                + "); watch refuses to diff against an "
                "unverified receipt -- re-watch to "
                "re-baseline")
        return {"snapshot": previous.get("snapshot"),
                "previous_hash": previous.get(
                    "delivery_audit_watch_hash"),
                "spec_hash": (previous.get("spec") or {}).get(
                    "spec_hash"),
                "rung_down": previous.get(
                    "rung_down") is True}, None
    if not isinstance(previous, dict) or previous.get(
            "kind") != GALLERY_WATCH_DELIVERY_AUDIT_FORMAT:
        return None, _bad(
            "previous_delivery_audit_receipt must be a "
            f"{GALLERY_WATCH_DELIVERY_AUDIT_FORMAT} receipt "
            "from action=gallery_audit_watch_delivery_audit "
            "(or a previous audit-watch receipt to chain), "
            "POST-only")
    checked = _gallery_audit_watch_delivery_audit_verify(
        previous)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "previous_delivery_audit_receipt failed hash "
            "verification ("
            + ",".join(checked.get("findings") or [])
            + "); watch refuses to diff against an "
            "unverified receipt -- re-audit to re-baseline")
    snap = _delivery_audit_watch_snapshot(previous)
    if not _delivery_audit_watch_snapshot_valid(snap):
        return None, _bad(
            "previous_delivery_audit_receipt snapshot is "
            "inconsistent with the closed finding "
            "vocabulary; watch refuses to diff against it")
    return {"snapshot": snap,
            "previous_hash": previous.get(
                "delivery_audit_hash"),
            "spec_hash": None, "rung_down": False}, None


def _delivery_audit_watch_events(spec: dict, prev: Any,
                                 snap: Any,
                                 rung_reason: Any) -> list:
    """Closed event list for one poll, in fixed primary
    precedence. Pure re-derivation from spec + snapshots,
    so verify recomputes it exactly."""
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        row = {"event": name,
               "severity":
                   _DELIVERY_AUDIT_WATCH_EVENT_SEVERITY.get(
                       name, "info")}
        row.update(detail)
        events.append(row)

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=bool(
                 prev and prev.get("snapshot") is not None),
             note="current delivery audit underivable or "
                  "unverifiable; comparison not claimed, "
                  "last comparable snapshot carried, "
                  "nothing claimed clean")
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"][
                 "fixture_as_live"],
             note="fixture delivery claimed live; fixture "
                  "is never live delivery")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["verdict"] == "clean" \
                and not snap["fixture_as_live"]:
            emit("recovered",
                 note="previous poll rung-down, delivery "
                      "audit clean again; no baseline was "
                      "carried")
        else:
            emit("baseline", verdict=snap["verdict"],
                 findings_total=snap["findings_total"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return sorted(
            events,
            key=lambda row:
            _DELIVERY_AUDIT_WATCH_PRECEDENCE.index(
                row["event"]))
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now = snap["findings_by_code"].get(code, 0)
        if now > was:
            row = {"code": code,
                   "severity":
                       DELIVERY_AUDIT_FINDING_SEVERITY[code],
                   "was": was, "now": now}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now < was:
            resolved_codes.append(
                {"code": code,
                 "severity":
                     DELIVERY_AUDIT_FINDING_SEVERITY[code],
                 "was": was, "now": now})
    if new_codes:
        severity = AUDIT_SEVERITIES[min(
            AUDIT_SEVERITIES.index(row["severity"])
            for row in new_codes)]
        events.append({
            "event": "new_finding", "severity": severity,
            "findings": new_codes,
            "below_severity": below})
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes,
             note="finding count fell; ack alone never "
                  "resolves a finding")
    dead_was = before["dead_letter_count"]
    dead_now = snap["dead_letter_count"]
    if dead_now - dead_was >= spec["dead_letter_growth"]:
        emit("dead_letter_growth", was=dead_was,
             now=dead_now, growth=dead_now - dead_was,
             threshold=spec["dead_letter_growth"])
    rate_was, rate_now = before["ack_rate"], snap["ack_rate"]
    triggers = []
    if rate_was is not None and rate_now is not None \
            and rate_was > rate_now \
            and rate_was - rate_now >= spec["ack_rate_drop"]:
        triggers.append("drop")
    if rate_now is not None and spec["ack_rate_floor"] > 0 \
            and rate_now < spec["ack_rate_floor"]:
        triggers.append("floor")
    if triggers:
        emit("ack_rate_drop", was=rate_was, now=rate_now,
             triggers=triggers,
             floor=spec["ack_rate_floor"],
             drop_threshold=spec["ack_rate_drop"],
             note="ack rate fell; ack is acknowledgement, "
                  "never a fix")
    if snap["verdict"] == "clean" \
            and not snap["fixture_as_live"] and (
                prev.get("rung_down")
                or before["verdict"] in (
                    "critical", "failed", "warnings")):
        emit("recovered",
             note="delivery audit verdict clean again and "
                  "fixture claim cleared")
    if not events:
        emit("no_change", verdict=snap["verdict"],
             findings_total=snap["findings_total"],
             below_severity_new=below,
             ack_rate_unknown=rate_now is None
             or rate_was is None,
             note="no gated change at or above the sealed "
                  "thresholds; below-threshold deltas "
                  "named")
    return sorted(
        events,
        key=lambda row:
        _DELIVERY_AUDIT_WATCH_PRECEDENCE.index(row["event"]))


def _delivery_audit_watch_digest(primary: str, names: list,
                                 prev: Any, snap: Any,
                                 label: str) -> str:
    before = (prev or {}).get("snapshot") or {}
    return (f"gallery delivery audit watch [{primary}] "
            f"events={','.join(names)} "
            f"verdict {before.get('verdict') or 'none'}->"
            f"{(snap or {}).get('verdict') or 'rung_down'} "
            f"label={_audit_escape(label)}; "
            "ack!=fixed fixture!=live deployed=false "
            "published=false")


def _gallery_audit_watch_delivery_audit_watch(
        previous: Any = None,
        delivery_audit_receipt: Any = None,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """One delivery-audit poll vs caller-owned previous
    state. Receipt-only: no scheduler, persistence or
    sender; nothing sent, fixed, deployed or published."""
    for name, obj in (
            ("previous_delivery_audit_receipt", previous),
            ("delivery_audit_receipt",
             delivery_audit_receipt),
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("watch_receipt", watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery audit watch refuses and "
                "never echoes it")
    if delivery_audit_receipt not in (None, "") and \
            delivery_receipts not in (None, ""):
        return _bad(
            "delivery audit watch takes a current "
            "delivery_audit_receipt or fresh "
            "delivery_receipts to re-audit, not both "
            "(refused, never silently ignored)")
    if delivery_audit_receipt not in (None, "") and (
            prior_delivery not in (None, "")
            or watch_receipt not in (None, "")):
        return _bad(
            "prior_delivery/watch_receipt only apply to a "
            "fresh delivery_receipts re-audit, not a "
            "supplied delivery_audit_receipt (refused, "
            "never silently ignored)")
    spec, problem = _delivery_audit_watch_spec(
        label, ack_rate_floor, ack_rate_drop,
        dead_letter_growth, finding_severities)
    if problem:
        return problem
    prev, problem = _delivery_audit_watch_previous(previous)
    if problem:
        return problem
    current = None
    snap = None
    rung_reason = None
    if delivery_audit_receipt not in (None, ""):
        current = delivery_audit_receipt
        if isinstance(current, dict) and isinstance(
                current.get("delivery_audit_receipt"), dict):
            current = current["delivery_audit_receipt"]
        current, unwrap_problem = _audit_unwrap(
            current, "delivery_audit_receipt")
        if unwrap_problem or not isinstance(current, dict) \
                or current.get("kind") != \
                GALLERY_WATCH_DELIVERY_AUDIT_FORMAT:
            current = None
            rung_reason = "current_audit_kind_mismatch"
        else:
            checked = \
                _gallery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False:
                current = None
                rung_reason = "current_audit_underivable"
            elif not checked.get("valid"):
                current = None
                rung_reason = \
                    "current_audit_hash_inconsistent"
    elif delivery_receipts not in (None, ""):
        audited = _gallery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery, watch_receipt)
        if audited.get("ok") is False:
            return audited
        if audited.get("verdict") == "rung_down":
            rung_reason = "no_delivery_receipts_supplied"
        else:
            current = audited["delivery_audit_receipt"]
    else:
        rung_reason = "no_current_audit_supplied"
    if current is not None:
        snap = _delivery_audit_watch_snapshot(current)
        if not _delivery_audit_watch_snapshot_valid(snap):
            current = None
            snap = None
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    names = [row["event"] for row in events]
    primary = names[0]
    carried = snap if snap is not None else (
        prev.get("snapshot") if prev else None)
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)]
    valid = rung_reason is None and bool(
        snap and snap["valid"])
    digest = _delivery_audit_watch_digest(
        primary, names, prev, snap, spec["label"])
    core = {
        "kind": GALLERY_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "spec": spec, "spec_changed": spec_changed,
        "previous_hash": (prev["previous_hash"]
                          if prev else None),
        "previous_spec_hash": (prev["spec_hash"]
                               if prev else None),
        "previous_snapshot": (prev.get("snapshot")
                              if prev else None),
        "previous_rung_down": bool(
            prev and prev.get("rung_down")),
        "snapshot": carried,
        "current_delivery_audit_receipt": current,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "events": events, "event_names": names,
        "primary_event": primary,
        "alert": alert, "severity": severity,
        "valid": valid, "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "caller-owned receipt-only delivery "
                 "audit watch: previous receipt "
                 "hash-verified, thresholds sealed, "
                 "current audit re-derived or "
                 "hash-verified, no server state, no "
                 "sender called; ack != fixed, fixture "
                 "!= live, nothing deployed/published",
    }
    receipt = {**core, "delivery_audit_watch_hash":
               _hash(core)}
    new_findings = next(
        (row.get("findings") for row in events
         if row["event"] == "new_finding"), [])
    resolved = next(
        (row.get("findings") for row in events
         if row["event"] == "finding_resolved"), [])
    return {"ok": True,
            "action":
                "gallery_audit_watch_delivery_audit_watch",
            "status": ("rung_down" if rung_reason
                       else "watching"),
            "valid": valid, "alert": alert,
            "severity": severity,
            "events": events, "event_names": names,
            "primary_event": primary,
            "new_findings": new_findings,
            "resolved_findings": resolved,
            "spec": spec, "spec_changed": spec_changed,
            "snapshot": carried,
            "previous_snapshot": core["previous_snapshot"],
            "previous_hash": core["previous_hash"],
            "current_delivery_audit_receipt": current,
            "delivery_audit_watch_receipt": receipt,
            "delivery_audit_watch_hash":
                receipt["delivery_audit_watch_hash"],
            "digest": digest, "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _gallery_audit_watch_delivery_audit_watch_verify(
        delivery_audit_watch_receipt: Any,
        previous: Any = None,
        delivery_audit_receipt: Any = None,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch receipt: hash, spec seal,
    snapshot consistency, embedded current audit, event
    list recomputed from the bound snapshots + sealed
    thresholds, forged claims refused as findings. When
    previous/current inputs ride along, re-run the whole
    watch and compare hashes. Pure read; a missing receipt
    is a named rung_down."""
    if delivery_audit_watch_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no "
                         "audit-watch receipt: rung_down "
                         "named, nothing claimed, sent, "
                         "fixed, deployed or published"}
    receipt = delivery_audit_watch_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_receipt"),
            dict):
        previous = previous or receipt.get(
            "previous_delivery_audit_receipt")
        delivery_audit_receipt = \
            delivery_audit_receipt or receipt.get(
                "delivery_audit_receipt")
        delivery_receipts = delivery_receipts or receipt.get(
            "delivery_receipts")
        receipt = receipt["delivery_audit_watch_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_watch_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get(
            "kind") != \
            GALLERY_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        return _bad(
            "delivery_audit_watch_receipt must be a "
            f"{GALLERY_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch (POST-only)")
    field = _delivery_audit_secret_field(
        receipt, "delivery_audit_watch_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem "
            "path; verify refuses and never echoes it")
    thresholds = (label, ack_rate_floor, ack_rate_drop,
                  dead_letter_growth, finding_severities)
    rerun_inputs = (previous, delivery_audit_receipt,
                    delivery_receipts)
    if any(value is not None for value in thresholds) \
            and all(value in (None, "")
                    for value in rerun_inputs):
        return _bad(
            "delivery_audit_watch thresholds only apply "
            "to verify with previous/current rerun inputs "
            "(refused, never silently ignored)")
    findings: list[str] = []
    if set(receipt) - _DELIVERY_AUDIT_WATCH_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_hash"):
        findings.append("delivery_audit_watch_hash_mismatch")
    spec = receipt.get("spec") or {}
    resealed, problem = _delivery_audit_watch_spec(
        spec.get("label"), spec.get("ack_rate_floor"),
        spec.get("ack_rate_drop"),
        spec.get("dead_letter_growth"),
        spec.get("finding_severities"))
    if problem or resealed != spec:
        findings.append("spec_seal_mismatch")
        spec = resealed or {
            "label": "", "ack_rate_floor": 0.0,
            "ack_rate_drop": 0.2, "dead_letter_growth": 1,
            "finding_severities": ["critical", "high"],
            "spec_hash": None}
    snap = receipt.get("snapshot")
    if snap is not None and not \
            _delivery_audit_watch_snapshot_valid(snap):
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and not \
            _delivery_audit_watch_snapshot_valid(prev_snap):
        findings.append("previous_snapshot_inconsistent")
    current = receipt.get("current_delivery_audit_receipt")
    if receipt.get("rung_down") is True:
        if current is not None:
            findings.append("rung_down_current_present")
        if snap != prev_snap:
            findings.append("carried_snapshot_mismatch")
        if not receipt.get("rung_reason"):
            findings.append("rung_reason_missing")
    elif receipt.get("rung_down") is False:
        if receipt.get("rung_reason") is not None:
            findings.append("rung_reason_unexpected")
        if not isinstance(current, dict):
            findings.append("current_audit_receipt_missing")
        else:
            checked = \
                _gallery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False or not checked.get(
                    "valid"):
                findings.append(
                    "current_audit_receipt_unverified")
            elif _delivery_audit_watch_snapshot(
                    current) != snap:
                findings.append("snapshot_mismatch")
    else:
        findings.append("rung_down_flag_invalid")
    prev = None
    if receipt.get("previous_hash") is not None:
        prev = {"snapshot": prev_snap,
                "previous_hash": receipt["previous_hash"],
                "spec_hash": receipt.get(
                    "previous_spec_hash"),
                "rung_down": receipt.get(
                    "previous_rung_down") is True}
    elif prev_snap is not None or receipt.get(
            "previous_rung_down"):
        findings.append("baseline_previous_mismatch")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec.get("spec_hash"))
    if receipt.get("spec_changed") is not spec_changed:
        findings.append("spec_changed_mismatch")
    current_snap = None if receipt.get("rung_down") else snap
    events = _delivery_audit_watch_events(
        spec, prev, current_snap,
        receipt.get("rung_reason")
        if receipt.get("rung_down") else None)
    names = [row["event"] for row in events]
    if receipt.get("events") != events:
        findings.append("events_mismatch")
    if receipt.get("event_names") != names:
        findings.append("event_names_mismatch")
    primary = names[0] if names else None
    if receipt.get("primary_event") != primary:
        findings.append("primary_event_mismatch")
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    if receipt.get("alert") is not alert:
        findings.append("alert_mismatch")
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)] if events else "info"
    if receipt.get("severity") != severity:
        findings.append("severity_mismatch")
    valid = receipt.get("rung_down") is False and bool(
        snap and isinstance(snap, dict)
        and snap.get("valid"))
    if receipt.get("valid") is not valid:
        findings.append("valid_flag_mismatch")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _delivery_audit_watch_digest(
        str(primary), names, prev, current_snap,
        str(spec.get("label") or ""))
    if receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    rewatch_hash = None
    if any(value not in (None, "")
           for value in rerun_inputs):
        again = _gallery_audit_watch_delivery_audit_watch(
            previous,
            delivery_audit_receipt=delivery_audit_receipt,
            delivery_receipts=delivery_receipts,
            prior_delivery=prior_delivery,
            watch_receipt=watch_receipt,
            label=(label if label is not None
                   else spec.get("label")),
            ack_rate_floor=(ack_rate_floor
                            if ack_rate_floor is not None
                            else spec.get(
                                "ack_rate_floor")),
            ack_rate_drop=(ack_rate_drop
                           if ack_rate_drop is not None
                           else spec.get("ack_rate_drop")),
            dead_letter_growth=(
                dead_letter_growth
                if dead_letter_growth is not None
                else spec.get("dead_letter_growth")),
            finding_severities=(
                finding_severities
                if finding_severities is not None
                else spec.get("finding_severities")))
        if again.get("ok") is False:
            return again
        rewatch_hash = again["delivery_audit_watch_hash"]
        if rewatch_hash != receipt.get(
                "delivery_audit_watch_hash"):
            findings.append("rewatch_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_verify",
            "valid": not findings, "findings": findings,
            "event_names": receipt.get("event_names"),
            "primary_event": receipt.get("primary_event"),
            "delivery_audit_watch_hash": receipt.get(
                "delivery_audit_watch_hash"),
            "rewatch_hash": rewatch_hash,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "delivery audit watch receipt "
                     "re-derived from bound snapshots + "
                     "sealed thresholds; ack != fixed, "
                     "fixture != live, deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}



# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery (successor slice): the
# delivery seam over a hash-verified delivery-audit-watch
# receipt (PR #186). The watch diffed successive delivery
# audits into closed events; this slice delivers that watch
# receipt -- allowlisted channels (webhook/email/chat/log/
# pager) with masked targets hashed into receipts, a sealed
# spec (label, min_severity, max_attempts, cooldown_seconds,
# fixture), strict-bool authorize, caller-owned dedupe/
# cooldown with the standing fixture_as_live forged claim
# exempt (it alarms every poll, never deduped away), and
# hash-chained ack/nack/partial/dead-letter attempt receipts.
# Attempted only through a caller-injected sender: there is
# no built-in send, so the tool/endpoint surface plans only
# (named planned/rung_down, never a send claim). A tampered
# or unverifiable watch receipt is rung_down with prior state
# carried and no delivery claimed. Ack is not fixed, a
# fixture sender is never live, secret/path input refuses
# with no echo, deployed/published always False, and no
# scheduler, persistence, publish or external-send claim is
# made by the organ itself. The verify action re-derives the
# delivery receipt pure-read (and cross-binds a watch receipt
# when one rides along).
# ------------------------------------------------------------------

GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-watch-"
    "delivery/1")
_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS = {
    "watch_receipt_unverifiable": ("rung_down",),
    "below_min_severity": ("suppressed",),
    "dedupe_cooldown": ("suppressed",),
    "not_authorized": ("planned",),
    "no_sender_injected": ("rung_down",),
    "fixture_sender_ack_not_live": ("acked", "partial"),
    "attempted_via_injected_sender": (
        "acked", "partial", "dead_letter", "failed"),
}
_DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS = {
    "kind", "spec", "spec_changed", "prior_delivery_hash",
    "authorized", "fixture", "live", "deployed", "published",
    "publish_status", "delivery_now", "status", "reason",
    "watch_hash", "classification", "dedupe_key",
    "carried_prior_delivery_hash", "forged_dedupe_exempt",
    "attempts", "attempt_chain_hash", "target_statuses",
    "proof", "delivery_audit_watch_delivery_hash"}


def _delivery_audit_watch_classify(watch: dict) -> dict:
    """Delivery classification over a verified audit-watch
    receipt: closed events, primary under fixed precedence,
    severity re-derived from event severities (new_finding
    carries its gated finding severity), snapshot summary.
    fixture_as_live is the standing forged claim."""
    events = [row for row in watch.get("events") or []
              if isinstance(row, dict)]
    names = [row.get("event") for row in events]
    severities = [row["severity"] for row in events
                  if row.get("severity") in AUDIT_SEVERITIES]
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(name)
        for name in severities)] if severities else "info"
    snap = watch.get("snapshot") or {}
    return {
        "events": names,
        "primary_event": watch.get("primary_event"),
        "alert": watch.get("alert") is True,
        "severity": severity,
        "fixture_as_live": "fixture_as_live" in names,
        "forged_claim": "fixture_as_live" in names,
        "rung_down": watch.get("rung_down") is True,
        "verdict": snap.get("verdict"),
        "findings_total": snap.get("findings_total"),
        "dead_letter_count": snap.get("dead_letter_count"),
        "ack_rate": snap.get("ack_rate"),
        "digest": watch.get("digest"),
    }


def _delivery_audit_watch_delivery_prior(raw: Any):
    """Resolve + hash-verify the caller-owned prior delivery
    receipt for this slice. Returns (receipt_or_None,
    error_or_None); dedupe never trusts an unverified prior."""
    if raw in (None, ""):
        return None, None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_audit_watch_delivery_receipt"),
            dict):
        raw = raw["delivery_audit_watch_delivery_receipt"]
    raw, problem = _audit_unwrap(raw, "prior_delivery")
    if problem:
        return None, _bad(problem)
    if not isinstance(raw, dict) or raw.get("kind") != \
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        return None, _bad(
            "prior_delivery must be a "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "receipt from action=gallery_audit_watch_"
            "delivery_audit_watch_deliver (POST-only)")
    checked = _delivery_audit_watch_delivery_verify(raw)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "prior_delivery failed hash verification ("
            + ",".join(checked.get("findings") or [])
            + "); delivery refuses to dedupe against an "
            "unverified receipt")
    return raw, None


def _delivery_audit_watch_delivery_receipt(core: dict) -> dict:
    return {**core,
            "delivery_audit_watch_delivery_hash": _hash(core)}


def _delivery_audit_watch_delivery_out(receipt: dict) -> dict:
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_deliver",
            "status": receipt["status"],
            "reason": receipt.get("reason"),
            "classification": receipt.get("classification"),
            "dedupe_key": receipt.get("dedupe_key"),
            "spec_changed": receipt.get("spec_changed"),
            "attempts": receipt.get("attempts"),
            "delivery_audit_watch_delivery_receipt": receipt,
            "delivery_audit_watch_delivery_hash":
                receipt["delivery_audit_watch_delivery_hash"],
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": receipt["proof"]}


def _delivery_audit_watch_deliver(
        watch_receipt: Any, delivery_spec: Any = None,
        authorize: Any = False, prior_delivery: Any = None,
        delivery_now: Any = None,
        sender: Any = None) -> dict[str, Any]:
    """Plan or attempt delivery of one verified delivery
    audit-watch receipt through the injected sender only.
    No sender (the tool/endpoint surface) or authorize not
    exactly True means planned/rung_down named, never a
    send claim."""
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean; truthy "
            "values refuse named, never coerced")
    if delivery_now is not None and (
            isinstance(delivery_now, bool)
            or not isinstance(delivery_now, int)
            or delivery_now < 0):
        return _bad(
            "delivery_now must be a non-negative integer "
            "epoch (caller-owned clock)")
    if sender is not None and not callable(sender):
        return _bad(
            "delivery sender must be a callable injected by "
            "the caller; there is no built-in send")
    for name, obj in (
            ("delivery_audit_watch_receipt", watch_receipt),
            ("prior_delivery", prior_delivery)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery refuses and never echoes it")
    spec, raw_targets, problem = _delivery_spec(delivery_spec)
    if problem:
        return problem
    prior, problem = _delivery_audit_watch_delivery_prior(
        prior_delivery)
    if problem:
        return problem
    # Hash-verify the audit-watch receipt before trusting
    # it; tampered/unverifiable is rung_down: delivery not
    # claimed, prior state carried forward.
    watch = watch_receipt
    if isinstance(watch, dict) and isinstance(
            watch.get("delivery_audit_watch_receipt"), dict):
        watch = watch["delivery_audit_watch_receipt"]
    checked = _gallery_audit_watch_delivery_audit_watch_verify(watch)
    spec_changed = bool(
        prior is not None
        and (prior.get("spec") or {}).get("spec_hash")
        != spec["spec_hash"])
    base = {
        "kind": GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "spec": spec,
        "spec_changed": spec_changed,
        "prior_delivery_hash": (
            prior.get(
                "delivery_audit_watch_delivery_hash")
            if prior else None),
        "authorized": authorize,
        "fixture": spec["fixture"],
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "delivery_now": delivery_now,
    }
    if checked.get("ok") is False \
            or not checked.get("valid"):
        findings = checked.get("findings") or [
            str(checked.get("error") or "unverifiable")]
        core = {**base,
                "status": "rung_down",
                "reason": "watch_receipt_unverifiable",
                "watch_hash": (
                    watch.get("delivery_audit_watch_hash")
                    if isinstance(watch, dict) else None),
                "classification": None,
                "dedupe_key": None,
                "forged_dedupe_exempt": False,
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: delivery audit-watch "
                         "receipt failed hash verification ("
                         + ",".join(findings)
                         + "); delivery not claimed, prior "
                         "delivery state carried forward; "
                         "receipt-only, no publish"}
        receipt = _delivery_audit_watch_delivery_receipt(core)
        return _delivery_audit_watch_delivery_out(receipt)
    watch, _ = _audit_unwrap(
        watch, "delivery_audit_watch_receipt")
    classification = _delivery_audit_watch_classify(watch)
    watch_hash = watch.get("delivery_audit_watch_hash")
    dedupe_key = _hash({
        "watch_hash": watch_hash,
        "spec_hash": spec["spec_hash"]})
    forged_exempt = classification["forged_claim"]
    base.update({
        "watch_hash": watch_hash,
        "classification": classification,
        "dedupe_key": dedupe_key,
        "forged_dedupe_exempt": forged_exempt,
        "carried_prior_delivery_hash": None,
    })
    # Severity gate (sealed spec threshold).
    if AUDIT_SEVERITIES.index(classification["severity"]) \
            > AUDIT_SEVERITIES.index(spec["min_severity"]):
        core = {**base, "status": "suppressed",
                "reason": "below_min_severity",
                "attempts": [],
                "proof": "suppressed below the sealed "
                         "min_severity gate; sender not "
                         "called; receipt-only, ack != fixed, "
                         "fixture != live"}
        receipt = _delivery_audit_watch_delivery_receipt(core)
        return _delivery_audit_watch_delivery_out(receipt)
    # Dedupe/cooldown via caller-owned prior delivery. The
    # standing fixture_as_live forged claim alarms every
    # poll: exempt from suppression, named in the receipt.
    if prior is not None and not forged_exempt \
            and prior.get("dedupe_key") == dedupe_key \
            and prior.get("status") in (
                "acked", "partial", "planned", "attempted"):
        prior_now = prior.get("delivery_now")
        within = (
            delivery_now is None or prior_now is None
            or delivery_now - prior_now
            < spec["cooldown_seconds"])
        if within:
            core = {**base, "status": "suppressed",
                    "reason": "dedupe_cooldown",
                    "attempts": [],
                    "proof": "suppressed by caller-owned "
                             "prior delivery dedupe/cooldown; "
                             "sender not called; receipt-only, "
                             "ack != fixed, fixture != live"}
            receipt = \
                _delivery_audit_watch_delivery_receipt(core)
            return _delivery_audit_watch_delivery_out(receipt)
    if not authorize:
        core = {**base, "status": "planned",
                "reason": "not_authorized",
                "attempts": [],
                "proof": "planned only: authorize is not "
                         "exactly True, sender not called; "
                         "planned is not attempted is not "
                         "acked; receipt-only, no publish"}
        receipt = _delivery_audit_watch_delivery_receipt(core)
        return _delivery_audit_watch_delivery_out(receipt)
    if sender is None:
        core = {**base, "status": "rung_down",
                "reason": "no_sender_injected",
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: authorized but no "
                         "sender injected and there is no "
                         "built-in send; delivery not "
                         "claimed, prior state carried; "
                         "receipt-only, no publish"}
        receipt = _delivery_audit_watch_delivery_receipt(core)
        return _delivery_audit_watch_delivery_out(receipt)
    # Attempt per target with bounded retry; hash-chained
    # attempt receipts. No sleeping: retry delays are the
    # sealed plan the caller schedules between calls.
    attempts: list = []
    chain = _hash({"dedupe_key": dedupe_key,
                   "prior": base["prior_delivery_hash"]})
    target_status: dict[int, str] = {}
    for idx, target in enumerate(raw_targets):
        status = "failed"
        for attempt_no in range(1, spec["max_attempts"] + 1):
            envelope = {
                "kind": "world-gallery-audit-watch-"
                        "delivery-audit-watch-delivery-"
                        "envelope/1",
                "channel": target["channel"],
                "target_ref": target["target_ref"],
                "label": spec["label"],
                "fixture": spec["fixture"],
                "watch_hash": watch_hash,
                "primary_event":
                    classification["primary_event"],
                "events": classification["events"],
                "severity": classification["severity"],
                "alert": classification["alert"],
                "fixture_as_live":
                    classification["fixture_as_live"],
                "verdict": classification["verdict"],
                "dead_letter_count":
                    classification["dead_letter_count"],
                "ack_rate": classification["ack_rate"],
                "digest": classification["digest"],
                "attempt": attempt_no,
                "dedupe_key": dedupe_key,
                "deployed": False, "published": False,
                "ack_is_not_fixed": True,
            }
            outcome = "failed"
            retryable = True
            ack_ref_hash = None
            try:
                reply = sender(envelope)
            except Exception:
                reply = None
                outcome = "failed"
            if isinstance(reply, dict):
                claimed = reply.get("status")
                if claimed in ("ack", "acked"):
                    outcome = "acked"
                    retryable = False
                elif claimed in ("partial",):
                    outcome = "partial"
                    retryable = False
                elif claimed in ("nack", "nacked"):
                    outcome = "nacked"
                    retryable = reply.get("retryable") is True
                elif claimed in ("fail", "failed"):
                    outcome = "failed"
                    retryable = reply.get("retryable") is not False
                else:
                    outcome = "failed"
                    retryable = False
                if isinstance(reply.get("ack_ref"), str) \
                        and reply["ack_ref"]:
                    ack_ref_hash = _hash(
                        {"ack_ref": reply["ack_ref"]})
            row_core = {
                "target_index": idx,
                "channel": target["channel"],
                "target_hash":
                    spec["targets"][idx]["target_hash"],
                "attempt": attempt_no,
                "outcome": outcome,
                "retryable": retryable,
                "ack_ref_hash": ack_ref_hash,
                "fixture": spec["fixture"],
                "prev_attempt_hash": chain,
            }
            row = {**row_core,
                   "attempt_hash": _hash(row_core)}
            attempts.append(row)
            chain = row["attempt_hash"]
            status = outcome
            if outcome in ("acked", "partial"):
                break
            if not retryable:
                break
        if status in ("failed", "nacked"):
            # Bounded retry exhausted or permanent nack:
            # dead-letter named, never rounded up.
            status = "dead_letter"
        target_status[idx] = status
    statuses = list(target_status.values())
    if all(s == "acked" for s in statuses):
        status = "acked"
    elif any(s in ("acked", "partial") for s in statuses):
        status = "partial"
    elif all(s == "dead_letter" for s in statuses):
        status = "dead_letter"
    else:
        status = "failed"
    core = {**base, "status": status,
            "reason": ("fixture_sender_ack_not_live"
                       if spec["fixture"]
                       and status in ("acked", "partial")
                       else "attempted_via_injected_sender"),
            "attempts": attempts,
            "attempt_chain_hash": chain,
            "target_statuses": [
                {"target_index": idx,
                 "channel": raw_targets[idx]["channel"],
                 "status": target_status[idx]}
                for idx in range(len(raw_targets))],
            "proof": "attempted only through the caller-"
                     "injected sender; ack is the sender's "
                     "claim, ack != fixed, fixture != live, "
                     "live delivery is not verified by this "
                     "organ; deployed/published always "
                     "false, receipt-only, no publish"}
    receipt = _delivery_audit_watch_delivery_receipt(core)
    return _delivery_audit_watch_delivery_out(receipt)


def _delivery_audit_watch_delivery_verify(
        delivery_receipt: Any,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch delivery receipt: hash,
    spec seal, attempt hash chain, status/reason consistency,
    classification vocabulary/precedence/severity, forged
    exemption, deployed/published/live False. When the
    audit-watch receipt rides along it is hash-verified and
    cross-bound (watch hash + classification re-derived).
    Pure read; a missing receipt is a named rung_down."""
    if delivery_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_"
                    "receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no receipt: "
                         "rung_down named, nothing claimed, "
                         "sent, fixed, deployed or published"}
    receipt = delivery_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get(
                "delivery_audit_watch_delivery_receipt"),
            dict):
        watch_receipt = watch_receipt or receipt.get(
            "delivery_audit_watch_receipt")
        receipt = receipt[
            "delivery_audit_watch_delivery_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_watch_delivery_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get("kind") \
            != GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        return _bad(
            "delivery_audit_watch_delivery_receipt must be a "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch_deliver (POST-only)")
    for name, obj in (
            ("delivery_audit_watch_delivery_receipt", receipt),
            ("delivery_audit_watch_receipt", watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; verify refuses and never echoes it")
    findings: list[str] = []
    if set(receipt) - \
            _DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_hash"):
        findings.append(
            "delivery_audit_watch_delivery_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        findings.append("spec_seal_mismatch")
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        findings.append("spec_targets_invalid")
        targets = []
    for row in targets:
        if not isinstance(row, dict) or row.get("channel") \
                not in GALLERY_WATCH_DELIVERY_CHANNELS:
            findings.append("channel_outside_allowlist")
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest):
            findings.append("target_hash_invalid")
            break
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        findings.append("min_severity_outside_vocabulary")
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        findings.append("max_attempts_out_of_bounds")
        max_attempts = MAX_DELIVERY_ATTEMPTS
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        findings.append("cooldown_out_of_bounds")
    if receipt.get("fixture") is not spec.get("fixture"):
        findings.append("fixture_flag_mismatch")
    if not isinstance(receipt.get("authorized"), bool):
        findings.append("authorized_not_strict_bool")
    if not isinstance(receipt.get("spec_changed"), bool):
        findings.append("spec_changed_not_bool")
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        findings.append("status_outside_vocabulary")
    reason = receipt.get("reason")
    if reason not in _DELIVERY_AUDIT_WATCH_DELIVERY_REASONS:
        findings.append("reason_outside_vocabulary")
    elif status not in \
            _DELIVERY_AUDIT_WATCH_DELIVERY_REASONS[reason]:
        findings.append("reason_status_inconsistent")
    if reason == "not_authorized" and \
            receipt.get("authorized") is not False:
        findings.append("not_authorized_but_authorized")
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            receipt.get("authorized") is not True:
        findings.append("attempted_without_authorize")
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        findings.append("fixture_reason_without_fixture")
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            findings.append(
                "classification_on_unverifiable_watch")
        if receipt.get("dedupe_key") is not None:
            findings.append("dedupe_key_on_unverifiable_watch")
        if receipt.get("carried_prior_delivery_hash") != \
                receipt.get("prior_delivery_hash"):
            findings.append("carried_prior_mismatch")
    elif not isinstance(classification, dict):
        findings.append("classification_missing")
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names or any(
                name not in DELIVERY_AUDIT_WATCH_EVENTS
                for name in names):
            findings.append("event_outside_vocabulary")
            names = []
        ordered = sorted(
            names,
            key=lambda name:
            _DELIVERY_AUDIT_WATCH_PRECEDENCE.index(name)
            if name in _DELIVERY_AUDIT_WATCH_PRECEDENCE
            else len(_DELIVERY_AUDIT_WATCH_PRECEDENCE))
        if names != ordered or len(set(names)) != len(names):
            findings.append("events_out_of_precedence")
        if classification.get("primary_event") != (
                names[0] if names else None):
            findings.append("primary_event_mismatch")
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            findings.append("alert_mismatch")
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            findings.append("fixture_claim_flag_mismatch")
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            findings.append("forged_exempt_mismatch")
        if classification.get("rung_down") is not (
                "rung_down" in names):
            findings.append("rung_down_flag_mismatch")
        # Severity: closed event severities, except
        # new_finding whose gated severity rides the watch
        # receipt; without it any severity at or above the
        # other events is consistent, never below them.
        fixed = [_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]
                 for name in names
                 if name in
                 _DELIVERY_AUDIT_WATCH_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            findings.append("severity_outside_vocabulary")
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                findings.append("severity_mismatch")
        elif fixed and AUDIT_SEVERITIES.index(severity) > \
                min(AUDIT_SEVERITIES.index(name)
                    for name in fixed):
            findings.append("severity_below_events")
        if reason == "below_min_severity" and \
                severity in AUDIT_SEVERITIES and \
                spec.get("min_severity") in AUDIT_SEVERITIES \
                and AUDIT_SEVERITIES.index(severity) <= \
                AUDIT_SEVERITIES.index(
                    spec["min_severity"]):
            findings.append("suppressed_above_min_severity")
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) or \
                not re.fullmatch(r"[0-9a-f]{64}", watch_hash):
            findings.append("watch_hash_invalid")
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            findings.append("dedupe_key_mismatch")
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        findings.append("attempts_missing")
        attempts = []
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        findings.append("attempts_on_unattempted_status")
    if status in ("acked", "partial", "dead_letter",
                  "failed") and not attempts:
        findings.append("attempted_status_without_attempts")
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    per_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            findings.append("attempt_row_invalid")
            break
        if row.get("prev_attempt_hash") != chain:
            findings.append("attempt_chain_mismatch")
            break
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            findings.append("attempt_hash_mismatch")
            break
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            findings.append("attempt_outcome_outside_"
                            "vocabulary")
            break
        idx = row.get("target_index")
        if isinstance(idx, bool) or not isinstance(idx, int) \
                or not 0 <= idx < len(targets):
            findings.append("attempt_target_out_of_range")
            break
        if row.get("channel") != targets[idx].get("channel") \
                or row.get("target_hash") != \
                targets[idx].get("target_hash"):
            findings.append("attempt_target_mismatch")
            break
        if row.get("fixture") is not receipt.get("fixture"):
            findings.append("attempt_fixture_mismatch")
            break
        if not isinstance(row.get("retryable"), bool):
            findings.append("attempt_retryable_not_bool")
            break
        ack_hash = row.get("ack_ref_hash")
        if ack_hash is not None and (
                not isinstance(ack_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    ack_hash)):
            findings.append("ack_ref_hash_invalid")
            break
        per_target.setdefault(idx, []).append(row)
        chain = row["attempt_hash"]
    if attempts and receipt.get("attempt_chain_hash") != chain:
        findings.append("attempt_chain_hash_mismatch")
    for idx, rows in per_target.items():
        if len(rows) > max_attempts or [r.get("attempt")
                                        for r in rows] != \
                list(range(1, len(rows) + 1)):
            findings.append("attempt_sequence_invalid")
            break
        if any(r.get("outcome") in ("acked", "partial")
               for r in rows[:-1]):
            findings.append("attempt_after_terminal_outcome")
            break
    if status in ("acked", "partial", "dead_letter",
                  "failed"):
        derived = []
        for idx in range(len(targets)):
            rows = per_target.get(idx) or []
            if not rows:
                findings.append("target_without_attempts")
                derived.append("failed")
                continue
            last = rows[-1]["outcome"]
            derived.append(
                "dead_letter" if last in ("failed", "nacked")
                else last)
        expected_rows = [
            {"target_index": idx,
             "channel": targets[idx].get("channel"),
             "status": derived[idx]}
            for idx in range(len(targets))]
        if receipt.get("target_statuses") != expected_rows:
            findings.append("target_statuses_mismatch")
        if all(s == "acked" for s in derived):
            expected_status = "acked"
        elif any(s in ("acked", "partial") for s in derived):
            expected_status = "partial"
        elif derived and all(
                s == "dead_letter" for s in derived):
            expected_status = "dead_letter"
        else:
            expected_status = "failed"
        if status != expected_status:
            findings.append("status_inconsistent_with_attempts")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("delivery_audit_watch_receipt"),
                dict):
            watch = watch["delivery_audit_watch_receipt"]
        checked = _gallery_audit_watch_delivery_audit_watch_verify(watch)
        if checked.get("ok") is False:
            return checked
        if not checked.get("valid"):
            findings.append("watch_receipt_unverified")
        else:
            watch, _ = _audit_unwrap(
                watch, "delivery_audit_watch_receipt")
            if watch.get("delivery_audit_watch_hash") != \
                    receipt.get("watch_hash"):
                findings.append("watch_hash_mismatch")
            if reason != "watch_receipt_unverifiable" and \
                    _delivery_audit_watch_classify(watch) \
                    != classification:
                findings.append("classification_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_verify",
            "valid": not findings, "findings": findings,
            "status": status,
            "delivery_audit_watch_delivery_hash": receipt.get(
                "delivery_audit_watch_delivery_hash"),
            "watch_hash": receipt.get("watch_hash"),
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery receipt "
                     "re-derived; ack != fixed, fixture != "
                     "live, deployment requires a host "
                     "receipt this organ cannot issue"}



# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit (successor
# slice): read-only audit over a caller-owned sequence of
# audit-watch delivery receipts (PR #202). Delivery, spec-seal
# and attempt hash chains are recomputed; expected envelopes
# are re-derived from the sealed spec + classification (and,
# when the delivery-audit-watch receipt rides along and
# hash-verifies, from that watch receipt's re-derived
# classification; raw target refs never ride a receipt, so
# envelopes bind sealed target hashes only). Ack/nack/partial/
# dead-letter completeness is checked against the seam status
# algebra, dedupe/cooldown violations are findings with the
# standing fixture_as_live forged claim exempt (it alarms
# every poll, so suppressing one is itself critical),
# fixture-as-live and ack-as-fixed are critical, forged
# deployed/published is critical, secret/path input refuses
# with no echo, findings are a closed vocabulary, and the
# audit receipt is hash-bound with a verify action that
# re-derives it (re-auditing when receipts ride along).
# Unkeyed sha256 hashes prove consistency, never authenticity:
# a rehashed forgery is caught only where re-derivation
# disagrees, and no hash here is a signature. No sender is
# called, no socket is opened, nothing is sent, fixed,
# deployed or published by auditing a delivery.
# ------------------------------------------------------------------

GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-watch-"
    "delivery-audit/1")
MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS = 50
DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    # Critical: claims this organ can never make true.
    "deployed_claim_forged": "critical",
    "published_claim_forged": "critical",
    "publish_status_claim_forged": "critical",
    "live_claim_forged": "critical",
    "fixture_as_live": "critical",
    "ack_as_fixed_claim": "critical",
    "forged_claim_suppressed": "critical",
    "forged_authority_claim": "critical",
    # High: hash-chain / completeness / dedupe breaks.
    "receipt_kind_mismatch": "high",
    "receipt_shape_invalid": "high",
    "delivery_hash_mismatch": "high",
    "spec_seal_mismatch": "high",
    "spec_shape_invalid": "high",
    "channel_outside_allowlist": "high",
    "status_outside_vocabulary": "high",
    "reason_outside_vocabulary": "high",
    "reason_status_inconsistent": "high",
    "attempts_missing": "high",
    "attempt_row_invalid": "high",
    "attempt_hash_mismatch": "high",
    "attempt_chain_mismatch": "high",
    "attempt_chain_hash_mismatch": "high",
    "attempt_outcome_outside_vocabulary": "high",
    "attempt_sequence_gap": "high",
    "attempt_after_terminal": "high",
    "retry_missing": "high",
    "retry_bound_exceeded": "high",
    "attempts_on_unattempted_status": "high",
    "attempted_status_without_attempts": "high",
    "status_inconsistent": "high",
    "target_status_inconsistent": "high",
    "target_missing_attempts": "high",
    "dead_letter_without_exhaustion": "high",
    "envelope_mismatch": "high",
    "dedupe_key_mismatch": "high",
    "classification_mismatch": "high",
    "event_outside_vocabulary": "high",
    "events_out_of_precedence": "high",
    "primary_event_mismatch": "high",
    "alert_mismatch": "high",
    "severity_mismatch": "high",
    "forged_exempt_mismatch": "high",
    "watch_binding_mismatch": "high",
    "watch_receipt_unverifiable": "high",
    "severity_gate_violation": "high",
    "suppressed_without_cause": "high",
    "dedupe_cooldown_violation": "high",
    "prior_chain_break": "high",
    "duplicate_delivery_receipt": "high",
    "fixture_flag_mismatch": "high",
    "authorized_flag_inconsistent": "high",
    # Medium/low: drift that does not forge a claim.
    "unknown_field_present": "medium",
    "spec_changed_unmarked": "medium",
    "delivery_now_regression": "medium",
    "retry_delays_mismatch": "medium",
    "carried_prior_mismatch": "medium",
    "ack_ref_hash_shape_invalid": "low",
}


def _delivery_audit_watch_delivery_audit_unwrap_list(
        raw: Any) -> tuple[Any, Any]:
    """Resolve delivery_audit_watch_delivery_receipts input
    to a list of receipt dicts. Accepts a list, a single
    receipt, a deliver result wrapper, or JSON text of any
    of those. Returns (receipts, error)."""
    raw, problem = _audit_unwrap(
        raw, "delivery_audit_watch_delivery_receipts")
    if problem:
        return None, _bad(problem)
    if raw in (None, ""):
        return [], None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_audit_watch_delivery_"
                    "receipt"), dict):
        raw = [raw["delivery_audit_watch_delivery_receipt"]]
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return None, _bad(
            "delivery_audit_watch_delivery_receipts must "
            "be an audit-watch delivery receipt, a list of "
            "them, or their JSON (POST-only)")
    if len(raw) > \
            MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS:
        return None, _bad(
            "delivery_audit_watch_delivery_receipts "
            "exceeds "
            f"{MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS}"
            " receipts; audit refused named, never "
            "truncated")
    receipts = []
    for row in raw:
        if isinstance(row, dict) and isinstance(
                row.get("delivery_audit_watch_delivery_"
                        "receipt"), dict):
            row = row[
                "delivery_audit_watch_delivery_receipt"]
        row, problem = _audit_unwrap(
            row, "delivery_audit_watch_delivery_receipts")
        if problem:
            return None, _bad(problem)
        receipts.append(row)
    return receipts, None


def _delivery_audit_watch_delivery_expected_envelopes(
        receipt: dict, classification: Any = None) -> list:
    """Re-derive the expected envelope for every attempt
    row from the sealed spec + classification (the
    hash-verified watch receipt's re-derived classification
    when one rides along, else the receipt's own). Raw
    target_ref is never in a receipt, so the expected
    envelope binds the sealed target_hash instead; the
    envelope hash therefore commits to everything the audit
    can recompute and nothing it must not echo."""
    spec = receipt.get("spec") or {}
    targets = spec.get("targets") or []
    if not isinstance(classification, dict):
        classification = receipt.get("classification") or {}
    envelopes = []
    for row in receipt.get("attempts") or []:
        if not isinstance(row, dict):
            continue
        idx = row.get("target_index")
        sealed = (targets[idx] if isinstance(idx, int)
                  and not isinstance(idx, bool)
                  and 0 <= idx < len(targets)
                  and isinstance(targets[idx], dict)
                  else {})
        core = {
            "kind": "world-gallery-audit-watch-delivery-"
                    "audit-watch-delivery-envelope/1",
            "channel": sealed.get("channel"),
            "target_hash": sealed.get("target_hash"),
            "label": spec.get("label"),
            "fixture": spec.get("fixture"),
            "watch_hash": receipt.get("watch_hash"),
            "primary_event": classification.get(
                "primary_event"),
            "events": classification.get("events"),
            "severity": classification.get("severity"),
            "alert": classification.get("alert"),
            "fixture_as_live": classification.get(
                "fixture_as_live"),
            "verdict": classification.get("verdict"),
            "dead_letter_count": classification.get(
                "dead_letter_count"),
            "ack_rate": classification.get("ack_rate"),
            "digest": classification.get("digest"),
            "attempt": row.get("attempt"),
            "target_index": idx,
            "dedupe_key": receipt.get("dedupe_key"),
            "deployed": False, "published": False,
            "ack_is_not_fixed": True,
        }
        envelopes.append({**core,
                          "envelope_hash": _hash(core)})
    return envelopes


def _delivery_audit_watch_delivery_audit_one(
        receipt: Any, index: int, add) -> dict:
    """Audit one audit-watch delivery receipt; returns a
    summary row. ``add(code, detail, index)`` records
    closed findings."""
    summary = {"index": index, "status": None,
               "delivery_hash": None, "attempts": 0,
               "expected_envelopes": []}
    if not isinstance(receipt, dict):
        add("receipt_shape_invalid",
            "audit-watch delivery receipt is not an "
            "object", index)
        return summary
    summary["status"] = receipt.get("status")
    summary["delivery_hash"] = receipt.get(
        "delivery_audit_watch_delivery_hash")
    unknown = sorted(
        set(receipt)
        - _DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS)
    if unknown:
        add("unknown_field_present",
            "delivery receipt carries unknown field(s): "
            + ", ".join(unknown), index)
    if receipt.get("kind") != \
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        add("receipt_kind_mismatch",
            "kind is not "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT}",
            index)
    # Forged-claim criticals first: no hash recomputation
    # can launder a deployed/published/live/fixed claim,
    # and an unkeyed hash is consistency, not a signature.
    if receipt.get("deployed") is not False:
        add("deployed_claim_forged",
            "receipt claims deployed; this organ never "
            "deploys and an ack is not a host receipt",
            index)
    if receipt.get("published") is not False:
        add("published_claim_forged",
            "receipt claims published; this organ never "
            "publishes and an ack is not a host receipt",
            index)
    if receipt.get("publish_status") != "not_published":
        add("publish_status_claim_forged",
            "publish_status is not not_published", index)
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed"):
        if receipt.get(claim):
            add("forged_authority_claim",
                "receipt claims signed/authenticated/live-"
                "proven authority; unkeyed sha256 is "
                "consistency, never authenticity", index)
            break
    spec = receipt.get("spec")
    if not isinstance(spec, dict):
        add("spec_shape_invalid",
            "sealed delivery spec missing or not an "
            "object", index)
        spec = {}
    fixture = spec.get("fixture")
    if receipt.get("fixture") is not fixture:
        add("fixture_flag_mismatch",
            "receipt fixture flag does not match the "
            "sealed spec fixture flag", index)
    if receipt.get("live") is not False:
        if fixture is True or receipt.get("fixture") \
                is True:
            add("fixture_as_live",
                "fixture delivery claimed live; a fixture "
                "sender ack is never live delivery", index)
        add("live_claim_forged",
            "receipt claims live; this organ cannot "
            "verify live delivery and never claims it",
            index)
    if fixture is True and receipt.get("reason") not in (
            None, "fixture_sender_ack_not_live",
            "attempted_via_injected_sender",
            "not_authorized", "no_sender_injected",
            "below_min_severity", "dedupe_cooldown",
            "watch_receipt_unverifiable"):
        add("fixture_as_live",
            "fixture receipt reason claims a non-fixture "
            "delivery outcome", index)
    # Ack-as-fixed: any fixed/resolved claim riding the
    # receipt (or an envelope asserting ack_is_not_fixed
    # False) is critical; an ack is the sender's claim
    # that a message landed, never that a finding is fixed.
    def _fixed_scan(obj: Any) -> bool:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in _DELIVERY_FIXED_KEYS \
                        and value is True:
                    return True
                if key == "ack_is_not_fixed" \
                        and value is False:
                    return True
                if _fixed_scan(value):
                    return True
        elif isinstance(obj, list):
            return any(_fixed_scan(row) for row in obj)
        return False
    if _fixed_scan(receipt):
        add("ack_as_fixed_claim",
            "receipt claims the finding is fixed/resolved "
            "by delivery; ack != fixed", index)
    # Hash-chain recomputation: delivery hash, spec seal.
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_hash"):
        add("delivery_hash_mismatch",
            "delivery_audit_watch_delivery_hash does not "
            "recompute from the receipt core", index)
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        add("spec_seal_mismatch",
            "spec_hash does not recompute from the sealed "
            "spec", index)
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        add("spec_shape_invalid",
            "sealed spec targets must be a list of "
            f"1..{MAX_DELIVERY_TARGETS}", index)
        targets = targets if isinstance(targets, list) \
            else []
    for row in targets:
        if not isinstance(row, dict) \
                or row.get("channel") not in \
                GALLERY_WATCH_DELIVERY_CHANNELS:
            add("channel_outside_allowlist",
                "sealed target channel is outside the "
                "allowlist "
                f"{GALLERY_WATCH_DELIVERY_CHANNELS}", index)
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest):
            add("spec_shape_invalid",
                "sealed target_hash is not a sha256 hex "
                "digest; raw target refs must never ride "
                "a receipt", index)
            break
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) \
            or not isinstance(max_attempts, int) \
            or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        add("spec_shape_invalid",
            "sealed max_attempts outside "
            f"1..{MAX_DELIVERY_ATTEMPTS}", index)
        max_attempts = MAX_DELIVERY_ATTEMPTS
    if spec.get("retry_delays_s") != list(
            _DELIVERY_RETRY_DELAYS_S[:max_attempts]):
        add("retry_delays_mismatch",
            "sealed retry_delays_s does not re-derive "
            "from max_attempts", index)
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) \
            or not isinstance(cooldown, int) \
            or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        add("spec_shape_invalid",
            "sealed cooldown_seconds outside "
            f"0..{MAX_DELIVERY_COOLDOWN_S}", index)
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        add("spec_shape_invalid",
            "sealed min_severity outside the severity "
            "vocabulary", index)
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        add("status_outside_vocabulary",
            "status outside the closed delivery status "
            "vocabulary", index)
    reason = receipt.get("reason")
    if reason not in \
            _DELIVERY_AUDIT_WATCH_DELIVERY_REASONS:
        add("reason_outside_vocabulary",
            "reason outside the closed delivery reason "
            "vocabulary", index)
    elif status not in \
            _DELIVERY_AUDIT_WATCH_DELIVERY_REASONS[reason]:
        add("reason_status_inconsistent",
            "status does not re-derive from the closed "
            "reason/status algebra", index)
    # Classification: closed events under fixed precedence,
    # alert/severity/forged-exempt re-derived.
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            add("classification_mismatch",
                "unverifiable-watch rung_down carries a "
                "classification it could not have "
                "derived", index)
        if receipt.get("dedupe_key") is not None:
            add("dedupe_key_mismatch",
                "unverifiable-watch rung_down carries a "
                "dedupe_key it could not have derived",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                False:
            add("forged_exempt_mismatch",
                "unverifiable-watch rung_down claims the "
                "forged dedupe exemption", index)
        classification = {}
    elif not isinstance(classification, dict):
        add("classification_mismatch",
            "classification missing on a receipt whose "
            "watch verified", index)
        classification = {}
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names \
                or any(name not in
                       DELIVERY_AUDIT_WATCH_EVENTS
                       for name in names):
            add("event_outside_vocabulary",
                "classification events outside the closed "
                "delivery-audit-watch event vocabulary",
                index)
            names = [name for name in names
                     if name in
                     DELIVERY_AUDIT_WATCH_EVENTS] \
                if isinstance(names, list) else []
        ordered = sorted(
            names,
            key=lambda name:
            _DELIVERY_AUDIT_WATCH_PRECEDENCE.index(name))
        if names != ordered \
                or len(set(names)) != len(names):
            add("events_out_of_precedence",
                "classification events are not in fixed "
                "primary precedence order, or repeat",
                index)
        if classification.get("primary_event") != (
                names[0] if names else None):
            add("primary_event_mismatch",
                "primary_event is not the first event "
                "under fixed precedence", index)
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            add("alert_mismatch",
                "alert does not re-derive from the "
                "classification events", index)
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            add("classification_mismatch",
                "fixture_as_live/forged_claim flags do "
                "not match the classification events",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            add("forged_exempt_mismatch",
                "forged_dedupe_exempt does not match the "
                "standing fixture_as_live forged claim",
                index)
        if classification.get("rung_down") is not (
                "rung_down" in names):
            add("classification_mismatch",
                "rung_down flag does not match the "
                "classification events", index)
        fixed = [_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]
                 for name in names
                 if name in
                 _DELIVERY_AUDIT_WATCH_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            add("severity_mismatch",
                "classification severity outside the "
                "vocabulary", index)
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                add("severity_mismatch",
                    "classification severity does not "
                    "re-derive from the event severities",
                    index)
        elif fixed and AUDIT_SEVERITIES.index(severity) \
                > min(AUDIT_SEVERITIES.index(name)
                      for name in fixed):
            add("severity_mismatch",
                "classification severity is below the "
                "fixed event severities", index)
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) \
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    watch_hash):
            add("watch_binding_mismatch",
                "watch_hash is not a sha256 hex digest "
                "binding the audit-watch receipt", index)
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            add("dedupe_key_mismatch",
                "dedupe_key does not re-derive from "
                "watch_hash + spec_hash", index)
    # Attempts: hash chain, sequence, terminal algebra.
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        add("attempts_missing",
            "attempts is not a list", index)
        attempts = []
    summary["attempts"] = len(attempts)
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        add("attempts_on_unattempted_status",
            f"status {status} carries attempt rows; the "
            "sender was never called on that path", index)
    if status in ("acked", "partial", "dead_letter",
                  "failed", "nacked", "attempted") \
            and not attempts:
        add("attempted_status_without_attempts",
            f"status {status} carries no attempt rows; "
            "ack/nack completeness cannot be shown",
            index)
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    by_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            add("attempt_row_invalid",
                "attempt row is not an object", index)
            continue
        extra = sorted(set(row) - _DELIVERY_ATTEMPT_FIELDS)
        if extra:
            add("unknown_field_present",
                "attempt row carries unknown field(s): "
                + ", ".join(extra), index)
        if row.get("prev_attempt_hash") != chain:
            add("attempt_chain_mismatch",
                "attempt prev_attempt_hash breaks the "
                "hash chain", index)
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            add("attempt_hash_mismatch",
                "attempt_hash does not recompute from "
                "the attempt row core", index)
        chain = row.get("attempt_hash")
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            add("attempt_outcome_outside_vocabulary",
                "attempt outcome outside "
                "acked/partial/nacked/failed", index)
        if not isinstance(row.get("retryable"), bool):
            add("attempt_row_invalid",
                "attempt retryable is not a strict "
                "boolean", index)
        ack_ref_hash = row.get("ack_ref_hash")
        if ack_ref_hash is not None and not (
                isinstance(ack_ref_hash, str)
                and re.fullmatch(r"[0-9a-f]{64}",
                                 ack_ref_hash)):
            add("ack_ref_hash_shape_invalid",
                "ack_ref_hash is not a sha256 hex "
                "digest; raw ack refs must never ride "
                "a receipt", index)
        idx = row.get("target_index")
        if isinstance(idx, bool) \
                or not isinstance(idx, int) \
                or not 0 <= idx < max(len(targets), 1):
            add("attempt_row_invalid",
                "attempt target_index outside the "
                "sealed targets", index)
            continue
        sealed_target = targets[idx] \
            if idx < len(targets) \
            and isinstance(targets[idx], dict) else {}
        if row.get("channel") != sealed_target.get(
                "channel") or row.get("target_hash") != \
                sealed_target.get("target_hash") \
                or row.get("fixture") is not fixture:
            add("envelope_mismatch",
                "attempt row does not match the expected "
                "envelope re-derived from the sealed "
                "spec (channel/target_hash/fixture)",
                index)
        by_target.setdefault(idx, []).append(row)
    if attempts and receipt.get(
            "attempt_chain_hash") != chain:
        add("attempt_chain_hash_mismatch",
            "attempt_chain_hash does not recompute to "
            "the final attempt hash", index)
    summary["expected_envelopes"] = \
        _delivery_audit_watch_delivery_expected_envelopes(
            receipt)
    # Per-target completeness: sequence, retry, terminal.
    derived_target_status: dict[int, str] = {}
    for idx in range(len(targets)):
        rows = by_target.get(idx) or []
        if status in ("acked", "partial", "dead_letter",
                      "failed") and not rows:
            add("target_missing_attempts",
                f"sealed target {idx} has no attempt "
                "rows on an attempted receipt", index)
            continue
        if not rows:
            continue
        numbers = [row.get("attempt") for row in rows]
        if numbers != list(range(1, len(rows) + 1)):
            add("attempt_sequence_gap",
                f"target {idx} attempt numbers are not "
                "1..n in order", index)
        if len(rows) > max_attempts:
            add("retry_bound_exceeded",
                f"target {idx} attempts exceed the "
                "sealed max_attempts bound", index)
        for pos, row in enumerate(rows):
            last = pos == len(rows) - 1
            outcome = row.get("outcome")
            if outcome in ("acked", "partial") \
                    and not last:
                add("attempt_after_terminal",
                    f"target {idx} attempted again "
                    "after a terminal ack/partial", index)
            if outcome in ("nacked", "failed"):
                if row.get("retryable") is True \
                        and len(rows) < max_attempts \
                        and last:
                    add("retry_missing",
                        f"target {idx} ended on a "
                        f"retryable {outcome} before the "
                        "sealed attempt bound with no "
                        "retry row", index)
                if row.get("retryable") is False \
                        and not last:
                    add("attempt_after_terminal",
                        f"target {idx} attempted again "
                        "after a non-retryable nack/fail",
                        index)
        final = rows[-1]
        target_status = final.get("outcome")
        if target_status in ("failed", "nacked"):
            exhausted = len(rows) >= max_attempts
            if final.get("retryable") is False \
                    or exhausted:
                target_status = "dead_letter"
            else:
                add("dead_letter_without_exhaustion",
                    f"target {idx} ends "
                    f"{final.get('outcome')} retryable "
                    "and unexhausted; neither "
                    "dead-letter nor complete", index)
        derived_target_status[idx] = target_status
    # Overall status algebra, exactly as the seam derives.
    if attempts and derived_target_status:
        statuses = [derived_target_status[idx]
                    for idx in sorted(
                        derived_target_status)]
        if all(s == "acked" for s in statuses):
            derived = "acked"
        elif any(s in ("acked", "partial")
                 for s in statuses):
            derived = "partial"
        elif all(s == "dead_letter" for s in statuses):
            derived = "dead_letter"
        else:
            derived = "failed"
        if status != derived:
            add("status_inconsistent",
                f"status {status!r} does not re-derive "
                f"from per-target outcomes "
                f"({derived!r}); ack/nack/partial/"
                "dead-letter completeness fails", index)
        recorded = receipt.get("target_statuses")
        expected_rows = [
            {"target_index": idx,
             "channel": (targets[idx].get("channel")
                         if idx < len(targets)
                         and isinstance(targets[idx],
                                        dict)
                         else None),
             "status": derived_target_status[idx]}
            for idx in sorted(derived_target_status)]
        if recorded != expected_rows:
            add("target_status_inconsistent",
                "target_statuses do not re-derive from "
                "attempt rows", index)
        if status == "dead_letter" and any(
                s != "dead_letter" for s in statuses):
            add("dead_letter_without_exhaustion",
                "dead_letter claimed while a target is "
                "not dead-lettered", index)
    # Reason / authorize / gate consistency.
    authorized = receipt.get("authorized")
    if not isinstance(authorized, bool):
        add("authorized_flag_inconsistent",
            "authorized is not a strict boolean", index)
    if status == "planned" and (
            authorized is not False
            or reason != "not_authorized"):
        add("authorized_flag_inconsistent",
            "planned receipt was authorized or carries "
            "a non-planned reason", index)
    if attempts and authorized is not True:
        add("authorized_flag_inconsistent",
            "attempt rows exist without strict "
            "authorization", index)
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            authorized is not True:
        add("authorized_flag_inconsistent",
            "attempted/no-sender receipt without strict "
            "authorization", index)
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        add("fixture_flag_mismatch",
            "fixture_sender_ack_not_live reason on a "
            "non-fixture receipt", index)
    if isinstance(classification, dict) \
            and classification:
        severity = classification.get("severity")
        min_severity = spec.get("min_severity")
        if severity in AUDIT_SEVERITIES \
                and min_severity in AUDIT_SEVERITIES:
            below = AUDIT_SEVERITIES.index(severity) > \
                AUDIT_SEVERITIES.index(min_severity)
            if below and status not in (
                    "suppressed", "rung_down"):
                add("severity_gate_violation",
                    "delivery proceeded below the sealed "
                    "min_severity gate", index)
            if status == "suppressed" and reason == \
                    "below_min_severity" and not below:
                add("suppressed_without_cause",
                    "suppressed below_min_severity while "
                    "classification severity passes the "
                    "sealed gate", index)
        if classification.get("forged_claim") is True \
                and status == "suppressed" \
                and reason == "dedupe_cooldown":
            add("forged_claim_suppressed",
                "standing fixture_as_live forged claim "
                "suppressed by dedupe/cooldown; forged "
                "claims are exempt and alarm every "
                "poll", index)
    if status == "suppressed" and reason not in (
            "below_min_severity", "dedupe_cooldown"):
        add("suppressed_without_cause",
            "suppressed receipt names no suppression "
            "cause", index)
    return summary


def _gallery_audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Read-only audit over a caller-owned sequence of
    audit-watch delivery receipts. Pure read: no sender
    called, nothing sent/fixed/deployed/published. An
    empty sequence is a named rung_down, never clean."""
    receipts, problem = \
        _delivery_audit_watch_delivery_audit_unwrap_list(
            delivery_receipts)
    if problem:
        return problem
    if not receipts:
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_audit",
                "valid": False, "status": "rung_down",
                "verdict": "rung_down",
                "findings": [{
                    "code": "delivery_audit_watch_"
                            "delivery_receipts_missing",
                    "severity": "info",
                    "detail": "no audit-watch delivery "
                              "receipts supplied; "
                              "nothing audited, "
                              "nothing claimed"}],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read audit-watch delivery "
                         "audit with no receipts: "
                         "rung_down named, nothing "
                         "sent, fixed, deployed or "
                         "published"}
    # Secret/path refusal, no echo, before any finding can
    # quote caller text back.
    for label, obj in (
            ("delivery_audit_watch_delivery_receipts",
             receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit-watch delivery audit "
                "refuses and never echoes it")
    anchor = None
    if prior_delivery not in (None, ""):
        anchor, problem = \
            _delivery_audit_watch_delivery_prior(
                prior_delivery)
        if problem:
            return problem
    watch = None
    watch_checked = None
    watch_classification = None
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("delivery_audit_watch_"
                          "receipt"), dict):
            watch = watch["delivery_audit_watch_receipt"]
        watch, problem = _audit_unwrap(
            watch, "delivery_audit_watch_receipt")
        if problem:
            return _bad(problem)
        watch_checked = \
            _gallery_audit_watch_delivery_audit_watch_verify(
                watch)
        if isinstance(watch, dict) \
                and watch_checked.get("valid"):
            watch_classification = \
                _delivery_audit_watch_classify(watch)
    findings: list[dict[str, Any]] = []

    def add(code: str, detail: str, index: int) -> None:
        findings.append({
            "code": code,
            "severity":
                DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[code],
            "receipt_index": index, "detail": detail})

    summaries = []
    seen_hashes: dict[Any, int] = {}
    previous = anchor
    for index, receipt in enumerate(receipts):
        summary = \
            _delivery_audit_watch_delivery_audit_one(
                receipt, index, add)
        if watch_classification is not None \
                and isinstance(receipt, dict):
            # Expected envelopes re-derived from the
            # hash-verified watch receipt + sealed spec.
            summary["expected_envelopes"] = \
                _delivery_audit_watch_delivery_expected_envelopes(
                    receipt, watch_classification)
        summaries.append(summary)
        if not isinstance(receipt, dict):
            previous = None
            continue
        delivery_hash = receipt.get(
            "delivery_audit_watch_delivery_hash")
        if delivery_hash in seen_hashes:
            add("duplicate_delivery_receipt",
                "same delivery_audit_watch_delivery_"
                "hash appears twice in the audited "
                "sequence", index)
        seen_hashes[delivery_hash] = index
        # Prior chain: each receipt binds its predecessor.
        if previous is not None and receipt.get(
                "prior_delivery_hash") != previous.get(
                "delivery_audit_watch_delivery_hash"):
            add("prior_chain_break",
                "prior_delivery_hash does not bind the "
                "preceding receipt in the sequence",
                index)
        if previous is not None:
            prev_spec = (previous.get("spec") or {}).get(
                "spec_hash")
            cur_spec = (receipt.get("spec") or {}).get(
                "spec_hash")
            if receipt.get("prior_delivery_hash") == \
                    previous.get(
                        "delivery_audit_watch_"
                        "delivery_hash") and \
                    receipt.get("spec_changed") is not \
                    bool(prev_spec != cur_spec):
                add("spec_changed_unmarked",
                    "spec_changed does not match the "
                    "sealed spec hash movement from the "
                    "prior receipt", index)
            prev_now = previous.get("delivery_now")
            cur_now = receipt.get("delivery_now")
            if isinstance(prev_now, int) \
                    and isinstance(cur_now, int) \
                    and cur_now < prev_now:
                add("delivery_now_regression",
                    "delivery_now moves backwards across "
                    "the sequence", index)
            # Dedupe/cooldown across the sequence: a
            # repeat of the same dedupe_key inside
            # cooldown must have been suppressed, unless
            # the standing fixture_as_live claim is
            # forged (exempt: alarms every poll).
            classification = receipt.get(
                "classification") or {}
            forged = classification.get(
                "forged_claim") is True
            same_dedupe = receipt.get("dedupe_key") \
                is not None and receipt.get(
                    "dedupe_key") == previous.get(
                    "dedupe_key")
            cooldown = (receipt.get("spec") or {}).get(
                "cooldown_seconds")
            within = (
                cur_now is None or prev_now is None
                or not isinstance(cooldown, int)
                or cur_now - prev_now < cooldown)
            if same_dedupe and within and not forged \
                    and previous.get("status") in (
                        "acked", "partial", "planned",
                        "attempted") \
                    and receipt.get("status") not in (
                        "suppressed", "rung_down"):
                add("dedupe_cooldown_violation",
                    "same dedupe_key delivered again "
                    "inside the sealed cooldown without "
                    "suppression (the fixture_as_live "
                    "forged claim is exempt; this one "
                    "is not forged)", index)
            if receipt.get("status") == "suppressed" \
                    and receipt.get("reason") == \
                    "dedupe_cooldown" and not (
                        same_dedupe and within):
                add("suppressed_without_cause",
                    "suppressed dedupe_cooldown but the "
                    "prior receipt does not establish "
                    "the same dedupe_key inside "
                    "cooldown", index)
        if receipt.get("status") == "rung_down":
            carried = receipt.get(
                "carried_prior_delivery_hash")
            if carried is not None and carried != \
                    receipt.get("prior_delivery_hash"):
                add("carried_prior_mismatch",
                    "rung_down carried prior hash does "
                    "not match prior_delivery_hash",
                    index)
        # Watch cross-binding + expected classification
        # re-derived from the hash-verified watch receipt.
        if watch is not None:
            if not watch_checked.get("valid"):
                if receipt.get("status") != "rung_down":
                    add("watch_receipt_unverifiable",
                        "supplied delivery-audit-watch "
                        "receipt fails hash verification "
                        "yet delivery was not rung_down",
                        index)
            else:
                if receipt.get("watch_hash") != \
                        watch.get(
                            "delivery_audit_watch_hash"):
                    add("watch_binding_mismatch",
                        "receipt watch_hash does not "
                        "bind the supplied delivery-"
                        "audit-watch receipt", index)
                if receipt.get("reason") != \
                        "watch_receipt_unverifiable" \
                        and receipt.get(
                            "classification") != \
                        watch_classification:
                    add("classification_mismatch",
                        "classification does not "
                        "re-derive from the supplied "
                        "hash-verified watch receipt",
                        index)
        previous = receipt
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in findings:
        counts[row["severity"]] += 1
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    valid = verdict in ("clean", "warnings")
    status_counts: dict[str, int] = {}
    for row in summaries:
        key = str(row.get("status"))
        status_counts[key] = status_counts.get(key, 0) + 1
    digest = (
        f"gallery delivery audit-watch delivery audit "
        f"[{verdict}] receipts={len(receipts)} "
        f"statuses={','.join(sorted(status_counts))} "
        f"findings critical={counts['critical']} "
        f"high={counts['high']} "
        f"medium={counts['medium']} "
        f"low={counts['low']} info={counts['info']}; "
        "ack!=fixed fixture!=live deployed=false "
        "published=false")
    core = {
        "kind":
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "receipts_checked": len(receipts),
        "delivery_hashes": [
            row.get("delivery_hash") for row in summaries],
        "status_counts": status_counts,
        "attempts_checked": sum(
            row.get("attempts") or 0 for row in summaries),
        "expected_envelopes": [
            {"receipt_index": row["index"],
             "envelope_hashes": [
                 env["envelope_hash"]
                 for env in row["expected_envelopes"]]}
            for row in summaries],
        "anchor_delivery_hash": (
            anchor.get(
                "delivery_audit_watch_delivery_hash")
            if anchor else None),
        "watch_hash": (
            watch.get("delivery_audit_watch_hash")
            if isinstance(watch, dict) else None),
        "findings": findings,
        "severity_counts": counts,
        "verdict": verdict, "valid": valid,
        "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "read-only recomputation over "
                 "caller-owned audit-watch delivery "
                 "receipts: hash chains, expected "
                 "envelopes from the sealed spec and "
                 "hash-verified watch classification, "
                 "ack/nack/partial/dead-letter "
                 "completeness, dedupe/cooldown with "
                 "the fixture_as_live forged claim "
                 "exempt; unkeyed sha256 is consistency "
                 "not authenticity; no sender called, "
                 "ack != fixed, fixture != live, "
                 "nothing deployed/published",
    }
    receipt = {**core,
               "delivery_audit_watch_delivery_audit_hash":
                   _hash(core)}
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit",
            "valid": valid, "verdict": verdict,
            "findings": findings,
            "severity_counts": counts,
            "receipts_checked": len(receipts),
            "status_counts": status_counts,
            "attempts_checked": core["attempts_checked"],
            "expected_envelopes":
                core["expected_envelopes"],
            "delivery_audit_watch_delivery_audit_receipt":
                receipt,
            "delivery_audit_watch_delivery_audit_hash":
                receipt[
                    "delivery_audit_watch_delivery_"
                    "audit_hash"],
            "digest": digest,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _gallery_audit_watch_delivery_audit_watch_delivery_audit_verify(
        delivery_audit_receipt: Any,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch delivery-audit receipt:
    hash, closed finding vocabulary/severities, verdict/
    count consistency, forged-claim fields False. When
    the audited receipts ride along, re-run the audit and
    compare hashes. Pure read; a missing receipt is a
    named rung_down."""
    if delivery_audit_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_"
                          "delivery_audit_watch_"
                          "delivery_audit_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_"
                    "audit_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no audit "
                         "receipt: rung_down named, "
                         "nothing claimed, sent, fixed, "
                         "deployed or published"}
    receipt = delivery_audit_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_delivery_"
                        "audit_receipt"), dict):
        delivery_receipts = delivery_receipts or \
            receipt.get(
                "delivery_audit_watch_delivery_receipts")
        receipt = receipt[
            "delivery_audit_watch_delivery_audit_receipt"]
    receipt, problem = _audit_unwrap(
        receipt,
        "delivery_audit_watch_delivery_audit_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) \
            or receipt.get("kind") != \
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        return _bad(
            "delivery_audit_watch_delivery_audit_"
            "receipt must be a "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT}"
            " from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit (POST-only)")
    for label, obj in (
            ("delivery_audit_watch_delivery_audit_"
             "receipt", receipt),
            ("delivery_audit_watch_delivery_receipts",
             delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or "
                "filesystem path; verify refuses and "
                "never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_"
                    "audit_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_hash"):
        findings.append(
            "delivery_audit_watch_delivery_audit_"
            "hash_mismatch")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in receipt.get("findings") or []:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY:
            findings.append("finding_outside_vocabulary")
            break
        if row.get("severity") != \
                DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[row["code"]]:
            findings.append("finding_severity_mismatch")
            break
        counts[row["severity"]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if receipt.get("verdict") != verdict:
        findings.append("verdict_mismatch")
    if receipt.get("valid") is not (
            verdict in ("clean", "warnings")):
        findings.append("valid_flag_mismatch")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if delivery_receipts not in (None, ""):
        rerun = \
            _gallery_audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                watch_receipt)
        if rerun.get("ok") is False:
            return rerun
        if rerun.get(
                "delivery_audit_watch_delivery_"
                "audit_hash") != receipt.get(
                "delivery_audit_watch_delivery_"
                "audit_hash"):
            findings.append("reaudit_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "verify",
            "valid": not findings, "findings": findings,
            "verdict": receipt.get("verdict"),
            "delivery_audit_watch_delivery_audit_hash":
                receipt.get(
                    "delivery_audit_watch_delivery_"
                    "audit_hash"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery audit receipt "
                     "re-derived; unkeyed sha256 is "
                     "consistency not authenticity; ack "
                     "!= fixed, fixture != live, "
                     "deployment requires a host receipt "
                     "this organ cannot issue"}



# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit watch (successor
# slice): the watch seam over the audit-watch delivery audit
# (PR #207). A current audit-watch delivery-audit receipt
# (hash-verified, or fresh audit-watch delivery receipts
# re-audited with optional prior anchor + delivery-audit-watch
# cross-binding) is diffed against the caller's previous
# audit / audit-watch receipt (hash-verified before diffing;
# a tampered previous refuses named, never diffs) under sealed
# thresholds (label, ack-rate floor/drop, dead-letter growth,
# gated finding severities; a spec change is named, never
# silent) into closed events baseline/no_change/new_finding/
# finding_resolved/dead_letter_growth/ack_rate_drop/
# fixture_as_live/recovered/rung_down under fixed primary
# precedence. Receipt-only: caller owns previous state, no
# scheduler, persistence or sender; an underivable current
# audit is rung_down carrying the last comparable snapshot,
# never clean. The hash-bound watch receipt re-derives in
# verify (re-watch with previous+current inputs); unkeyed
# sha256 is consistency, never authenticity. Ack is not
# fixed, a fixture is never live, secret/path input refuses
# with no echo, deployed/published always False, and nothing
# is sent, fixed, deployed or published by watching.
# ------------------------------------------------------------------

GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch/1")
DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down")
_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE = (
    "fixture_as_live", "dead_letter_growth", "new_finding",
    "ack_rate_drop", "rung_down", "recovered",
    "finding_resolved", "baseline", "no_change")
_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY = {
    "fixture_as_live": "critical",
    "dead_letter_growth": "high", "rung_down": "high",
    "ack_rate_drop": "medium", "baseline": "low",
    "finding_resolved": "low", "recovered": "low",
    "no_change": "info"}
MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL = 80
MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DEAD_GROWTH = (
    MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS)
MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FINDING_COUNT = (
    MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS * 64)
_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_TERMINAL = (
    "acked", "partial", "dead_letter", "failed", "nacked")
_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SNAPSHOT_FIELDS = {
    "delivery_audit_watch_delivery_audit_hash", "verdict", "valid",
    "receipts_checked", "attempts_checked", "status_counts",
    "findings_by_code", "severity_counts", "findings_total",
    "dead_letter_count", "acked_count", "ack_rate",
    "fixture_as_live"}
_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FIELDS = {
    "kind", "spec", "spec_changed", "previous_hash",
    "previous_spec_hash", "previous_snapshot",
    "previous_rung_down", "snapshot",
    "current_delivery_audit_watch_delivery_audit_receipt", "rung_down",
    "rung_reason", "events", "event_names", "primary_event",
    "alert", "severity", "valid", "digest", "live",
    "deployed", "published", "publish_status", "proof",
    "delivery_audit_watch_delivery_audit_watch_hash"}


def _delivery_audit_watch_delivery_audit_watch_rate(name: str, value: Any,
                               default: float):
    """Sealed ack-rate threshold: a real number 0..1.
    Booleans are not numbers; refused, never clamped."""
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) \
            or not math.isfinite(float(value)) \
            or not 0 <= float(value) <= 1:
        return None, _bad(
            f"{name} must be a number 0..1; booleans are "
            "not numbers, refused never clamped")
    return float(value), None


def _delivery_audit_watch_delivery_audit_watch_spec(label: Any, ack_floor: Any,
                               ack_drop: Any,
                               dead_growth: Any,
                               severities: Any):
    """Validate + seal the watch thresholds. Returns
    (sealed_spec, error). The seal binds every threshold, so
    changing one after the fact breaks the spec hash."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(label.strip()) > \
            MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL:
        return None, _bad(
            "delivery_audit_watch_delivery_audit_watch_label must be a string "
            f"<= {MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL} chars")
    if _delivery_audit_secret_field(
            label, "delivery_audit_watch_delivery_"
            "audit_watch_label") or re.search(
            r"(?i)\b(?:token|password|passwd|secret|"
            r"api[_-]?key|credential)\b", label):
        return None, _bad(
            "delivery_audit_watch_delivery_audit_watch_label carries a secret "
            "or filesystem path; refused and never echoed")
    floor, problem = _delivery_audit_watch_delivery_audit_watch_rate(
        "delivery_audit_watch_delivery_audit_"
        "watch_ack_rate_floor", ack_floor, 0.0)
    if problem:
        return None, problem
    drop, problem = _delivery_audit_watch_delivery_audit_watch_rate(
        "delivery_audit_watch_delivery_audit_"
        "watch_ack_rate_drop", ack_drop, 0.2)
    if problem:
        return None, problem
    if dead_growth is None:
        dead_growth = 1
    if isinstance(dead_growth, bool) or not isinstance(
            dead_growth, int) or not 1 <= dead_growth <= \
            MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DEAD_GROWTH:
        return None, _bad(
            "delivery_audit_watch_delivery_audit_"
            "watch_dead_letter_growth must "
            "be an integer 1.."
            f"{MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DEAD_GROWTH} "
            "(refused, never clamped)")
    if severities in (None, ""):
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [part.strip() for part in
                  severities.split(",") if part.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            sev not in AUDIT_SEVERITIES for sev in chosen):
        return None, _bad(
            "delivery_audit_watch_delivery_audit_"
            "watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(AUDIT_SEVERITIES)}")
    spec = {
        "label": label.strip(),
        "ack_rate_floor": floor,
        "ack_rate_drop": drop,
        "dead_letter_growth": dead_growth,
        "finding_severities": [
            sev for sev in AUDIT_SEVERITIES if sev in chosen],
    }
    spec["spec_hash"] = _hash(spec)
    return spec, None


def _delivery_audit_watch_delivery_audit_watch_snapshot(receipt: dict) -> dict:
    """Comparable snapshot of one delivery-audit receipt:
    counts and rates only, no caller free text. ack_rate is
    acked over terminal attempted receipts (acked, partial,
    dead_letter, failed, nacked); planned/suppressed/
    rung_down receipts never inflate or deflate it, and an
    empty denominator is None (unknown), never 0 or 1."""
    by_code: dict[str, int] = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code") in \
                DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY:
            by_code[row["code"]] = \
                by_code.get(row["code"], 0) + 1
    status_counts = dict(receipt.get("status_counts") or {})
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_TERMINAL)
    return {
        "delivery_audit_watch_delivery_audit_hash":
            receipt.get("delivery_audit_watch_delivery_audit_hash"),
        "verdict": receipt.get("verdict"),
        "valid": receipt.get("valid"),
        "receipts_checked": receipt.get("receipts_checked"),
        "attempts_checked": receipt.get("attempts_checked"),
        "status_counts": status_counts,
        "findings_by_code": by_code,
        "severity_counts":
            dict(receipt.get("severity_counts") or {}),
        "findings_total": sum(by_code.values()),
        "dead_letter_count":
            status_counts.get("dead_letter", 0),
        "acked_count": acked,
        "ack_rate": (round(acked / terminal, 6)
                     if terminal else None),
        "fixture_as_live": by_code.get(
            "fixture_as_live", 0) > 0,
    }


def _delivery_audit_watch_delivery_audit_watch_snapshot_valid(
        snap: Any) -> bool:
    """Snapshot consistency against the closed finding
    vocabulary: counts, verdict, rates all re-derive."""
    if not isinstance(snap, dict) or set(snap) != \
            _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SNAPSHOT_FIELDS:
        return False
    by_code = snap.get("findings_by_code")
    status_counts = snap.get("status_counts")
    if not isinstance(by_code, dict) or not isinstance(
            status_counts, dict):
        return False
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for code, num in by_code.items():
        if code not in DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
                or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= \
                MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FINDING_COUNT:
            return False
        sev = DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY
        counts[sev[code]] += num
    if snap.get("severity_counts") != counts or snap.get(
            "findings_total") != sum(counts.values()):
        return False
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if snap.get("verdict") != verdict or snap.get(
            "valid") is not (verdict in ("clean", "warnings")):
        return False
    for status, num in status_counts.items():
        if status not in GALLERY_WATCH_DELIVERY_STATUSES \
                + ("None",) or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= \
                MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS:
            return False
    if snap.get("receipts_checked") != sum(
            status_counts.values()) or not 0 < snap.get(
            "receipts_checked", 0) \
            <= MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS:
        return False
    attempts = snap.get("attempts_checked")
    if isinstance(attempts, bool) or not isinstance(
            attempts, int) or not 0 <= attempts <= \
            MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS * \
            MAX_DELIVERY_TARGETS * MAX_DELIVERY_ATTEMPTS:
        return False
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_TERMINAL)
    if snap.get("dead_letter_count") != status_counts.get(
            "dead_letter", 0) or snap.get(
            "acked_count") != acked:
        return False
    rate = round(acked / terminal, 6) if terminal else None
    if snap.get("ack_rate") != rate:
        return False
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return False
    digest = snap.get("delivery_audit_watch_delivery_audit_hash")
    return isinstance(digest, str) and re.fullmatch(
        r"[0-9a-f]{64}", digest) is not None


def _delivery_audit_watch_delivery_audit_watch_previous(previous: Any):
    """Resolve + hash-verify the caller's previous receipt.
    Accepts a delivery-audit receipt or a previous
    audit-watch receipt (chaining: its carried snapshot is
    the baseline). Returns (previous_or_None, error). A
    tampered previous refuses named, never diffs."""
    if previous in (None, ""):
        return None, None
    if isinstance(previous, dict):
        for key in ("delivery_audit_watch_delivery_audit_watch_receipt",
                    "delivery_audit_watch_delivery_audit_receipt"):
            if isinstance(previous.get(key), dict):
                previous = previous[key]
                break
    previous, problem = _audit_unwrap(
        previous, "previous_delivery_audit_watch_delivery_audit_receipt")
    if problem:
        return None, _bad(problem)
    if isinstance(previous, dict) and previous.get(
            "kind") == \
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        checked = (
        _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            previous))
        if checked.get("ok") is False:
            return None, checked
        if not checked.get("valid"):
            return None, _bad(
                "previous audit-watch receipt failed hash "
                "verification ("
                + ",".join(checked.get("findings") or [])
                + "); watch refuses to diff against an "
                "unverified receipt -- re-watch to "
                "re-baseline")
        return {"snapshot": previous.get("snapshot"),
                "previous_hash": previous.get(
                    "delivery_audit_watch_delivery_audit_watch_hash"),
                "spec_hash": (previous.get("spec") or {}).get(
                    "spec_hash"),
                "rung_down": previous.get(
                    "rung_down") is True}, None
    if not isinstance(previous, dict) or previous.get(
            "kind") != GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        return None, _bad(
            "previous_delivery_audit_watch_delivery_audit_receipt must be a "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT} receipt "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit "
            "(or a previous audit-watch receipt to chain), "
            "POST-only")
    checked = _gallery_audit_watch_delivery_audit_watch_delivery_audit_verify(
        previous)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "previous_delivery_audit_watch_delivery_audit_receipt failed hash "
            "verification ("
            + ",".join(checked.get("findings") or [])
            + "); watch refuses to diff against an "
            "unverified receipt -- re-audit to re-baseline")
    snap = _delivery_audit_watch_delivery_audit_watch_snapshot(previous)
    if not _delivery_audit_watch_delivery_audit_watch_snapshot_valid(snap):
        return None, _bad(
            "previous_delivery_audit_watch_delivery_audit_receipt snapshot is "
            "inconsistent with the closed finding "
            "vocabulary; watch refuses to diff against it")
    return {"snapshot": snap,
            "previous_hash": previous.get(
                "delivery_audit_watch_delivery_audit_hash"),
            "spec_hash": None, "rung_down": False}, None


def _dawda_finding_severity(code: str) -> str:
    return DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[code]


def _delivery_audit_watch_delivery_audit_watch_events(spec: dict, prev: Any,
                                 snap: Any,
                                 rung_reason: Any) -> list:
    """Closed event list for one poll, in fixed primary
    precedence. Pure re-derivation from spec + snapshots,
    so verify recomputes it exactly."""
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        row = {"event": name,
               "severity":
                   _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY
                   .get(
                       name, "info")}
        row.update(detail)
        events.append(row)

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=bool(
                 prev and prev.get("snapshot") is not None),
             note="current audit-watch delivery audit underivable or "
                  "unverifiable; comparison not claimed, "
                  "last comparable snapshot carried, "
                  "nothing claimed clean")
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"][
                 "fixture_as_live"],
             note="fixture delivery claimed live; fixture "
                  "is never live delivery")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["verdict"] == "clean" \
                and not snap["fixture_as_live"]:
            emit("recovered",
                 note="previous poll rung-down, delivery "
                      "audit clean again; no baseline was "
                      "carried")
        else:
            emit("baseline", verdict=snap["verdict"],
                 findings_total=snap["findings_total"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return sorted(
            events,
            key=lambda row:
            _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE
            .index(
                row["event"]))
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now = snap["findings_by_code"].get(code, 0)
        if now > was:
            row = {"code": code,
                   "severity": _dawda_finding_severity(code),
                   "was": was, "now": now}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now < was:
            resolved_codes.append(
                {"code": code,
                 "severity": _dawda_finding_severity(code),
                 "was": was, "now": now})
    if new_codes:
        severity = AUDIT_SEVERITIES[min(
            AUDIT_SEVERITIES.index(row["severity"])
            for row in new_codes)]
        events.append({
            "event": "new_finding", "severity": severity,
            "findings": new_codes,
            "below_severity": below})
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes,
             note="finding count fell; ack alone never "
                  "resolves a finding")
    dead_was = before["dead_letter_count"]
    dead_now = snap["dead_letter_count"]
    if dead_now - dead_was >= spec["dead_letter_growth"]:
        emit("dead_letter_growth", was=dead_was,
             now=dead_now, growth=dead_now - dead_was,
             threshold=spec["dead_letter_growth"])
    rate_was, rate_now = before["ack_rate"], snap["ack_rate"]
    triggers = []
    if rate_was is not None and rate_now is not None \
            and rate_was > rate_now \
            and rate_was - rate_now >= spec["ack_rate_drop"]:
        triggers.append("drop")
    if rate_now is not None and spec["ack_rate_floor"] > 0 \
            and rate_now < spec["ack_rate_floor"]:
        triggers.append("floor")
    if triggers:
        emit("ack_rate_drop", was=rate_was, now=rate_now,
             triggers=triggers,
             floor=spec["ack_rate_floor"],
             drop_threshold=spec["ack_rate_drop"],
             note="ack rate fell; ack is acknowledgement, "
                  "never a fix")
    if snap["verdict"] == "clean" \
            and not snap["fixture_as_live"] and (
                prev.get("rung_down")
                or before["verdict"] in (
                    "critical", "failed", "warnings")):
        emit("recovered",
             note="audit-watch delivery audit verdict clean again and "
                  "fixture claim cleared")
    if not events:
        emit("no_change", verdict=snap["verdict"],
             findings_total=snap["findings_total"],
             below_severity_new=below,
             ack_rate_unknown=rate_now is None
             or rate_was is None,
             note="no gated change at or above the sealed "
                  "thresholds; below-threshold deltas "
                  "named")
    return sorted(
        events,
        key=lambda row:
        _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE
            .index(row["event"]))


def _delivery_audit_watch_delivery_audit_watch_digest(
        primary: str, names: list,
                                 prev: Any, snap: Any,
                                 label: str) -> str:
    before = (prev or {}).get("snapshot") or {}
    return (f"gallery delivery audit-watch delivery audit watch [{primary}] "
            f"events={','.join(names)} "
            f"verdict {before.get('verdict') or 'none'}->"
            f"{(snap or {}).get('verdict') or 'rung_down'} "
            f"label={_audit_escape(label)}; "
            "ack!=fixed fixture!=live deployed=false "
            "published=false")


def _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous: Any = None,
        delivery_audit_watch_delivery_audit_receipt: Any = None,
        delivery_audit_watch_delivery_receipts: Any = None,
        prior_delivery: Any = None,
        delivery_audit_watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """One audit-watch delivery-audit poll vs caller-owned previous
    state. Receipt-only: no scheduler, persistence or
    sender; nothing sent, fixed, deployed or published."""
    for name, obj in (
            ("previous_delivery_audit_watch_delivery_audit_receipt", previous),
            ("delivery_audit_watch_delivery_audit_receipt",
             delivery_audit_watch_delivery_audit_receipt),
            ("delivery_audit_watch_delivery_receipts",
             delivery_audit_watch_delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_receipt", delivery_audit_watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit-watch delivery audit watch refuses and "
                "never echoes it")
    if delivery_audit_watch_delivery_audit_receipt not in (None, "") and \
            delivery_audit_watch_delivery_receipts not in (None, ""):
        return _bad(
            "audit-watch delivery audit watch takes a current "
            "delivery_audit_watch_delivery_audit_receipt or fresh "
            "delivery_audit_watch_delivery_receipts to re-audit, not both "
            "(refused, never silently ignored)")
    if delivery_audit_watch_delivery_audit_receipt not in (None, "") and (
            prior_delivery not in (None, "")
            or delivery_audit_watch_receipt not in (None, "")):
        return _bad(
            "prior_delivery/delivery_audit_watch_receipt only apply to a "
            "fresh delivery_audit_watch_delivery_receipts re-audit, not a "
            "supplied delivery_audit_watch_delivery_audit_receipt (refused, "
            "never silently ignored)")
    spec, problem = _delivery_audit_watch_delivery_audit_watch_spec(
        label, ack_rate_floor, ack_rate_drop,
        dead_letter_growth, finding_severities)
    if problem:
        return problem
    prev, problem = \
        _delivery_audit_watch_delivery_audit_watch_previous(previous)
    if problem:
        return problem
    current = None
    snap = None
    rung_reason = None
    if delivery_audit_watch_delivery_audit_receipt not in (None, ""):
        current = delivery_audit_watch_delivery_audit_receipt
        if isinstance(current, dict) and isinstance(
                current.get("delivery_audit_watch_"
                            "delivery_audit_receipt"), dict):
            current = current["delivery_audit_watch_delivery_audit_receipt"]
        current, unwrap_problem = _audit_unwrap(
            current, "delivery_audit_watch_delivery_audit_receipt")
        if unwrap_problem or not isinstance(current, dict) \
                or current.get("kind") != \
                GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
            current = None
            rung_reason = "current_audit_kind_mismatch"
        else:
            checked = \
            _gallery_audit_watch_delivery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False:
                current = None
                rung_reason = "current_audit_underivable"
            elif not checked.get("valid"):
                current = None
                rung_reason = \
                    "current_audit_hash_inconsistent"
    elif delivery_audit_watch_delivery_receipts not in (None, ""):
        audited = _gallery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_receipt)
        if audited.get("ok") is False:
            return audited
        if audited.get("verdict") == "rung_down":
            rung_reason = "no_delivery_audit_watch_delivery_receipts_supplied"
        else:
            current = audited["delivery_audit_watch_delivery_audit_receipt"]
    else:
        rung_reason = "no_current_audit_supplied"
    if current is not None:
        snap = _delivery_audit_watch_delivery_audit_watch_snapshot(current)
        if not _delivery_audit_watch_delivery_audit_watch_snapshot_valid(snap):
            current = None
            snap = None
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    names = [row["event"] for row in events]
    primary = names[0]
    carried = snap if snap is not None else (
        prev.get("snapshot") if prev else None)
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)]
    valid = rung_reason is None and bool(
        snap and snap["valid"])
    digest = _delivery_audit_watch_delivery_audit_watch_digest(
        primary, names, prev, snap, spec["label"])
    core = {
        "kind": GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT,
        "spec": spec, "spec_changed": spec_changed,
        "previous_hash": (prev["previous_hash"]
                          if prev else None),
        "previous_spec_hash": (prev["spec_hash"]
                               if prev else None),
        "previous_snapshot": (prev.get("snapshot")
                              if prev else None),
        "previous_rung_down": bool(
            prev and prev.get("rung_down")),
        "snapshot": carried,
        "current_delivery_audit_watch_delivery_audit_receipt": current,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "events": events, "event_names": names,
        "primary_event": primary,
        "alert": alert, "severity": severity,
        "valid": valid, "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "caller-owned receipt-only audit-watch delivery "
                 "audit watch: previous receipt "
                 "hash-verified, thresholds sealed, "
                 "current audit re-derived or "
                 "hash-verified, no server state, no "
                 "sender called; ack != fixed, fixture "
                 "!= live, nothing deployed/published",
    }
    receipt = {**core, "delivery_audit_watch_delivery_audit_watch_hash":
               _hash(core)}
    new_findings = next(
        (row.get("findings") for row in events
         if row["event"] == "new_finding"), [])
    resolved = next(
        (row.get("findings") for row in events
         if row["event"] == "finding_resolved"), [])
    return {"ok": True,
            "action":
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch",
            "status": ("rung_down" if rung_reason
                       else "watching"),
            "valid": valid, "alert": alert,
            "severity": severity,
            "events": events, "event_names": names,
            "primary_event": primary,
            "new_findings": new_findings,
            "resolved_findings": resolved,
            "spec": spec, "spec_changed": spec_changed,
            "snapshot": carried,
            "previous_snapshot": core["previous_snapshot"],
            "previous_hash": core["previous_hash"],
            "current_delivery_audit_watch_delivery_audit_receipt": current,
            "delivery_audit_watch_delivery_audit_watch_receipt": receipt,
            "delivery_audit_watch_delivery_audit_watch_hash":
                receipt["delivery_audit_watch_delivery_audit_watch_hash"],
            "digest": digest, "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
        delivery_audit_watch_delivery_audit_watch_receipt: Any,
        previous: Any = None,
        delivery_audit_watch_delivery_audit_receipt: Any = None,
        delivery_audit_watch_delivery_receipts: Any = None,
        prior_delivery: Any = None,
        delivery_audit_watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch receipt: hash, spec seal,
    snapshot consistency, embedded current audit, event
    list recomputed from the bound snapshots + sealed
    thresholds, forged claims refused as findings. When
    previous/current inputs ride along, re-run the whole
    watch and compare hashes. Pure read; a missing receipt
    is a named rung_down."""
    if delivery_audit_watch_delivery_audit_watch_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_"
                          "audit_watch_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no "
                         "audit-watch receipt: rung_down "
                         "named, nothing claimed, sent, "
                         "fixed, deployed or published"}
    receipt = delivery_audit_watch_delivery_audit_watch_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_delivery_audit_watch_receipt"),
            dict):
        previous = previous or receipt.get(
            "previous_delivery_audit_watch_delivery_audit_receipt")
        delivery_audit_watch_delivery_audit_receipt = \
            delivery_audit_watch_delivery_audit_receipt or receipt.get(
                "delivery_audit_watch_delivery_audit_receipt")
        delivery_audit_watch_delivery_receipts = \
            delivery_audit_watch_delivery_receipts or receipt.get(
            "delivery_audit_watch_delivery_receipts")
        receipt = receipt["delivery_audit_watch_delivery_audit_watch_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_watch_delivery_audit_watch_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get(
            "kind") != \
            GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT:
        return _bad(
            "delivery_audit_watch_delivery_audit_watch_receipt must be a "
            f"{GALLERY_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT} "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch (POST-only)")
    field = _delivery_audit_secret_field(
        receipt, "delivery_audit_watch_delivery_audit_watch_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem "
            "path; verify refuses and never echoes it")
    thresholds = (label, ack_rate_floor, ack_rate_drop,
                  dead_letter_growth, finding_severities)
    rerun_inputs = (previous, delivery_audit_watch_delivery_audit_receipt,
                    delivery_audit_watch_delivery_receipts)
    if any(value is not None for value in thresholds) \
            and all(value in (None, "")
                    for value in rerun_inputs):
        return _bad(
            "delivery_audit_watch_delivery_audit_watch thresholds only apply "
            "to verify with previous/current rerun inputs "
            "(refused, never silently ignored)")
    findings: list[str] = []
    if set(receipt) - _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_hash"):
        findings.append("delivery_audit_watch_"
                        "delivery_audit_watch_hash_mismatch")
    spec = receipt.get("spec") or {}
    resealed, problem = _delivery_audit_watch_delivery_audit_watch_spec(
        spec.get("label"), spec.get("ack_rate_floor"),
        spec.get("ack_rate_drop"),
        spec.get("dead_letter_growth"),
        spec.get("finding_severities"))
    if problem or resealed != spec:
        findings.append("spec_seal_mismatch")
        spec = resealed or {
            "label": "", "ack_rate_floor": 0.0,
            "ack_rate_drop": 0.2, "dead_letter_growth": 1,
            "finding_severities": ["critical", "high"],
            "spec_hash": None}
    snap = receipt.get("snapshot")
    if snap is not None and not \
            _delivery_audit_watch_delivery_audit_watch_snapshot_valid(snap):
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and not \
            _delivery_audit_watch_delivery_audit_watch_snapshot_valid(
                prev_snap):
        findings.append("previous_snapshot_inconsistent")
    current = receipt.get("current_delivery_"
                          "audit_watch_delivery_audit_receipt")
    if receipt.get("rung_down") is True:
        if current is not None:
            findings.append("rung_down_current_present")
        if snap != prev_snap:
            findings.append("carried_snapshot_mismatch")
        if not receipt.get("rung_reason"):
            findings.append("rung_reason_missing")
    elif receipt.get("rung_down") is False:
        if receipt.get("rung_reason") is not None:
            findings.append("rung_reason_unexpected")
        if not isinstance(current, dict):
            findings.append("current_audit_receipt_missing")
        else:
            checked = \
            _gallery_audit_watch_delivery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False or not checked.get(
                    "valid"):
                findings.append(
                    "current_audit_receipt_unverified")
            elif _delivery_audit_watch_delivery_audit_watch_snapshot(
                    current) != snap:
                findings.append("snapshot_mismatch")
    else:
        findings.append("rung_down_flag_invalid")
    prev = None
    if receipt.get("previous_hash") is not None:
        prev = {"snapshot": prev_snap,
                "previous_hash": receipt["previous_hash"],
                "spec_hash": receipt.get(
                    "previous_spec_hash"),
                "rung_down": receipt.get(
                    "previous_rung_down") is True}
    elif prev_snap is not None or receipt.get(
            "previous_rung_down"):
        findings.append("baseline_previous_mismatch")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec.get("spec_hash"))
    if receipt.get("spec_changed") is not spec_changed:
        findings.append("spec_changed_mismatch")
    current_snap = None if receipt.get("rung_down") else snap
    events = _delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, current_snap,
        receipt.get("rung_reason")
        if receipt.get("rung_down") else None)
    names = [row["event"] for row in events]
    if receipt.get("events") != events:
        findings.append("events_mismatch")
    if receipt.get("event_names") != names:
        findings.append("event_names_mismatch")
    primary = names[0] if names else None
    if receipt.get("primary_event") != primary:
        findings.append("primary_event_mismatch")
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    if receipt.get("alert") is not alert:
        findings.append("alert_mismatch")
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)] if events else "info"
    if receipt.get("severity") != severity:
        findings.append("severity_mismatch")
    valid = receipt.get("rung_down") is False and bool(
        snap and isinstance(snap, dict)
        and snap.get("valid"))
    if receipt.get("valid") is not valid:
        findings.append("valid_flag_mismatch")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _delivery_audit_watch_delivery_audit_watch_digest(
        str(primary), names, prev, current_snap,
        str(spec.get("label") or ""))
    if receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    rewatch_hash = None
    if any(value not in (None, "")
           for value in rerun_inputs):
        again = _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            previous,
            delivery_audit_watch_delivery_audit_receipt=\
            delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_receipts=\
            delivery_audit_watch_delivery_receipts,
            prior_delivery=prior_delivery,
            delivery_audit_watch_receipt=
                           delivery_audit_watch_receipt,
            label=(label if label is not None
                   else spec.get("label")),
            ack_rate_floor=(ack_rate_floor
                            if ack_rate_floor is not None
                            else spec.get(
                                "ack_rate_floor")),
            ack_rate_drop=(ack_rate_drop
                           if ack_rate_drop is not None
                           else spec.get("ack_rate_drop")),
            dead_letter_growth=(
                dead_letter_growth
                if dead_letter_growth is not None
                else spec.get("dead_letter_growth")),
            finding_severities=(
                finding_severities
                if finding_severities is not None
                else spec.get("finding_severities")))
        if again.get("ok") is False:
            return again
        rewatch_hash = again["delivery_audit_watch_delivery_audit_watch_hash"]
        if rewatch_hash != receipt.get(
                "delivery_audit_watch_delivery_audit_watch_hash"):
            findings.append("rewatch_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_"
                      "audit_watch_verify",
            "valid": not findings, "findings": findings,
            "event_names": receipt.get("event_names"),
            "primary_event": receipt.get("primary_event"),
            "delivery_audit_watch_delivery_audit_watch_hash": receipt.get(
                "delivery_audit_watch_delivery_audit_watch_hash"),
            "rewatch_hash": rewatch_hash,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery audit watch receipt "
                     "re-derived from bound snapshots + "
                     "sealed thresholds; ack != fixed, "
                     "fixture != live, deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}


# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit-watch delivery
# (successor slice, stacked on PR #222): the delivery seam
# over a hash-verified audit-watch delivery-audit-watch
# receipt. The watch diffed successive audit-watch delivery
# audits into closed events; this slice delivers that watch
# receipt -- allowlisted channels (webhook/email/chat/log/
# pager) with masked targets hashed into receipts, a sealed
# spec (label, min_severity, max_attempts, cooldown_seconds,
# fixture), strict-bool authorize, caller-owned dedupe/
# cooldown with the standing fixture_as_live forged claim
# exempt (it alarms every poll, never deduped away), and
# hash-chained ack/nack/partial/dead-letter attempt receipts.
# Attempted only through a caller-injected sender: there is
# no built-in send, so the tool/endpoint surface plans only
# (named planned/rung_down, never a send claim). A tampered
# or unverifiable watch receipt is rung_down with prior state
# carried and no delivery claimed. Ack is not fixed, a
# fixture sender is never live, secret/path input refuses
# with no echo, deployed/published always False, and no
# scheduler, persistence, publish or external-send claim is
# made by the organ itself. The verify action re-derives the
# delivery receipt pure-read (and cross-binds a watch receipt
# when one rides along).
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery/1")
_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS = {
    "watch_receipt_unverifiable": ("rung_down",),
    "below_min_severity": ("suppressed",),
    "dedupe_cooldown": ("suppressed",),
    "not_authorized": ("planned",),
    "no_sender_injected": ("rung_down",),
    "fixture_sender_ack_not_live": ("acked", "partial"),
    "attempted_via_injected_sender": (
        "acked", "partial", "dead_letter", "failed"),
}
_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS = {
    "kind", "spec", "spec_changed", "prior_delivery_hash",
    "authorized", "fixture", "live", "deployed", "published",
    "publish_status", "delivery_now", "status", "reason",
    "watch_hash", "classification", "dedupe_key",
    "carried_prior_delivery_hash", "forged_dedupe_exempt",
    "attempts", "attempt_chain_hash", "target_statuses",
    "proof", "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash"}


# Internal helpers abbreviate the slice prefix to keep
# lines bounded; action/kind/receipt names stay full.
_audit_watch_delivery_audit_watch_verify = (
    _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify)


def _audit_watch_delivery_audit_watch_classify(watch: dict) -> dict:
    """Delivery classification over a verified audit-watch
    delivery-audit-watch
    receipt: closed events, primary under fixed precedence,
    severity re-derived from event severities (new_finding
    carries its gated finding severity), snapshot summary.
    fixture_as_live is the standing forged claim."""
    events = [row for row in watch.get("events") or []
              if isinstance(row, dict)]
    names = [row.get("event") for row in events]
    severities = [row["severity"] for row in events
                  if row.get("severity") in AUDIT_SEVERITIES]
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(name)
        for name in severities)] if severities else "info"
    snap = watch.get("snapshot") or {}
    return {
        "events": names,
        "primary_event": watch.get("primary_event"),
        "alert": watch.get("alert") is True,
        "severity": severity,
        "fixture_as_live": "fixture_as_live" in names,
        "forged_claim": "fixture_as_live" in names,
        "rung_down": watch.get("rung_down") is True,
        "verdict": snap.get("verdict"),
        "findings_total": snap.get("findings_total"),
        "dead_letter_count": snap.get("dead_letter_count"),
        "ack_rate": snap.get("ack_rate"),
        "digest": watch.get("digest"),
    }


def _audit_watch_delivery_audit_watch_delivery_prior(raw: Any):
    """Resolve + hash-verify the caller-owned prior delivery
    receipt for this slice. Returns (receipt_or_None,
    error_or_None); dedupe never trusts an unverified prior."""
    if raw in (None, ""):
        return None, None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"),
            dict):
        raw = raw["delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
    raw, problem = _audit_unwrap(raw, "prior_delivery")
    if problem:
        return None, _bad(problem)
    if not isinstance(raw, dict) or raw.get("kind") != \
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        return None, _bad(
            "prior_delivery must be a "
            f"{GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "receipt from action=gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver (POST-only)")
    checked = _audit_watch_delivery_audit_watch_delivery_verify(raw)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "prior_delivery failed hash verification ("
            + ",".join(checked.get("findings") or [])
            + "); delivery refuses to dedupe against an "
            "unverified receipt")
    return raw, None


def _audit_watch_delivery_audit_watch_delivery_receipt(core: dict) -> dict:
    return {**core,
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash": _hash(core)}


def _audit_watch_delivery_audit_watch_delivery_out(receipt: dict) -> dict:
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_deliver",
            "status": receipt["status"],
            "reason": receipt.get("reason"),
            "classification": receipt.get("classification"),
            "dedupe_key": receipt.get("dedupe_key"),
            "spec_changed": receipt.get("spec_changed"),
            "attempts": receipt.get("attempts"),
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt": receipt,
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash":
                receipt["delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash"],
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": receipt["proof"]}


def _audit_watch_delivery_audit_watch_deliver(
        watch_receipt: Any, delivery_spec: Any = None,
        authorize: Any = False, prior_delivery: Any = None,
        delivery_now: Any = None,
        sender: Any = None) -> dict[str, Any]:
    """Plan or attempt delivery of one verified audit-watch
    delivery-audit-watch receipt through the injected sender only.
    No sender (the tool/endpoint surface) or authorize not
    exactly True means planned/rung_down named, never a
    send claim."""
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean; truthy "
            "values refuse named, never coerced")
    if delivery_now is not None and (
            isinstance(delivery_now, bool)
            or not isinstance(delivery_now, int)
            or delivery_now < 0):
        return _bad(
            "delivery_now must be a non-negative integer "
            "epoch (caller-owned clock)")
    if sender is not None and not callable(sender):
        return _bad(
            "delivery sender must be a callable injected by "
            "the caller; there is no built-in send")
    for name, obj in (
            ("delivery_audit_watch_delivery_audit_"
             "watch_receipt", watch_receipt),
            ("prior_delivery", prior_delivery)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery refuses and never echoes it")
    spec, raw_targets, problem = _delivery_spec(delivery_spec)
    if problem:
        return problem
    prior, problem = _audit_watch_delivery_audit_watch_delivery_prior(
        prior_delivery)
    if problem:
        return problem
    # Hash-verify the audit-watch receipt before trusting
    # it; tampered/unverifiable is rung_down: delivery not
    # claimed, prior state carried forward.
    watch = watch_receipt
    if isinstance(watch, dict) and isinstance(
            watch.get("delivery_audit_watch_delivery_"
                      "audit_watch_receipt"), dict):
        watch = watch["delivery_audit_watch_delivery_audit_watch_receipt"]
    checked = _audit_watch_delivery_audit_watch_verify(watch)
    spec_changed = bool(
        prior is not None
        and (prior.get("spec") or {}).get("spec_hash")
        != spec["spec_hash"])
    base = {
        "kind": GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT,
        "spec": spec,
        "spec_changed": spec_changed,
        "prior_delivery_hash": (
            prior.get(
                "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash")
            if prior else None),
        "authorized": authorize,
        "fixture": spec["fixture"],
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "delivery_now": delivery_now,
    }
    if checked.get("ok") is False \
            or not checked.get("valid"):
        findings = checked.get("findings") or [
            str(checked.get("error") or "unverifiable")]
        core = {**base,
                "status": "rung_down",
                "reason": "watch_receipt_unverifiable",
                "watch_hash": (
                    watch.get("delivery_audit_watch_delivery_audit_watch_hash")
                    if isinstance(watch, dict) else None),
                "classification": None,
                "dedupe_key": None,
                "forged_dedupe_exempt": False,
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: audit-watch delivery "
                         "receipt failed hash verification ("
                         + ",".join(findings)
                         + "); delivery not claimed, prior "
                         "delivery state carried forward; "
                         "receipt-only, no publish"}
        receipt = _audit_watch_delivery_audit_watch_delivery_receipt(core)
        return _audit_watch_delivery_audit_watch_delivery_out(receipt)
    watch, _ = _audit_unwrap(
        watch, "delivery_audit_watch_delivery_audit_watch_receipt")
    classification = _audit_watch_delivery_audit_watch_classify(watch)
    watch_hash = watch.get("delivery_audit_watch_delivery_audit_watch_hash")
    dedupe_key = _hash({
        "watch_hash": watch_hash,
        "spec_hash": spec["spec_hash"]})
    forged_exempt = classification["forged_claim"]
    base.update({
        "watch_hash": watch_hash,
        "classification": classification,
        "dedupe_key": dedupe_key,
        "forged_dedupe_exempt": forged_exempt,
        "carried_prior_delivery_hash": None,
    })
    # Severity gate (sealed spec threshold).
    if AUDIT_SEVERITIES.index(classification["severity"]) \
            > AUDIT_SEVERITIES.index(spec["min_severity"]):
        core = {**base, "status": "suppressed",
                "reason": "below_min_severity",
                "attempts": [],
                "proof": "suppressed below the sealed "
                         "min_severity gate; sender not "
                         "called; receipt-only, ack != fixed, "
                         "fixture != live"}
        receipt = _audit_watch_delivery_audit_watch_delivery_receipt(core)
        return _audit_watch_delivery_audit_watch_delivery_out(receipt)
    # Dedupe/cooldown via caller-owned prior delivery. The
    # standing fixture_as_live forged claim alarms every
    # poll: exempt from suppression, named in the receipt.
    if prior is not None and not forged_exempt \
            and prior.get("dedupe_key") == dedupe_key \
            and prior.get("status") in (
                "acked", "partial", "planned", "attempted"):
        prior_now = prior.get("delivery_now")
        within = (
            delivery_now is None or prior_now is None
            or delivery_now - prior_now
            < spec["cooldown_seconds"])
        if within:
            core = {**base, "status": "suppressed",
                    "reason": "dedupe_cooldown",
                    "attempts": [],
                    "proof": "suppressed by caller-owned "
                             "prior delivery dedupe/cooldown; "
                             "sender not called; receipt-only, "
                             "ack != fixed, fixture != live"}
            receipt = \
                _audit_watch_delivery_audit_watch_delivery_receipt(core)
            return _audit_watch_delivery_audit_watch_delivery_out(receipt)
    if not authorize:
        core = {**base, "status": "planned",
                "reason": "not_authorized",
                "attempts": [],
                "proof": "planned only: authorize is not "
                         "exactly True, sender not called; "
                         "planned is not attempted is not "
                         "acked; receipt-only, no publish"}
        receipt = _audit_watch_delivery_audit_watch_delivery_receipt(core)
        return _audit_watch_delivery_audit_watch_delivery_out(receipt)
    if sender is None:
        core = {**base, "status": "rung_down",
                "reason": "no_sender_injected",
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: authorized but no "
                         "sender injected and there is no "
                         "built-in send; delivery not "
                         "claimed, prior state carried; "
                         "receipt-only, no publish"}
        receipt = _audit_watch_delivery_audit_watch_delivery_receipt(core)
        return _audit_watch_delivery_audit_watch_delivery_out(receipt)
    # Attempt per target with bounded retry; hash-chained
    # attempt receipts. No sleeping: retry delays are the
    # sealed plan the caller schedules between calls.
    attempts: list = []
    chain = _hash({"dedupe_key": dedupe_key,
                   "prior": base["prior_delivery_hash"]})
    target_status: dict[int, str] = {}
    for idx, target in enumerate(raw_targets):
        status = "failed"
        for attempt_no in range(1, spec["max_attempts"] + 1):
            envelope = {
                "kind": "world-gallery-audit-watch-"
                        "delivery-audit-watch-"
                        "delivery-audit-watch-"
                        "delivery-envelope/1",
                "channel": target["channel"],
                "target_ref": target["target_ref"],
                "label": spec["label"],
                "fixture": spec["fixture"],
                "watch_hash": watch_hash,
                "primary_event":
                    classification["primary_event"],
                "events": classification["events"],
                "severity": classification["severity"],
                "alert": classification["alert"],
                "fixture_as_live":
                    classification["fixture_as_live"],
                "verdict": classification["verdict"],
                "dead_letter_count":
                    classification["dead_letter_count"],
                "ack_rate": classification["ack_rate"],
                "digest": classification["digest"],
                "attempt": attempt_no,
                "dedupe_key": dedupe_key,
                "deployed": False, "published": False,
                "ack_is_not_fixed": True,
            }
            outcome = "failed"
            retryable = True
            ack_ref_hash = None
            try:
                reply = sender(envelope)
            except Exception:
                reply = None
                outcome = "failed"
            if isinstance(reply, dict):
                claimed = reply.get("status")
                if claimed in ("ack", "acked"):
                    outcome = "acked"
                    retryable = False
                elif claimed in ("partial",):
                    outcome = "partial"
                    retryable = False
                elif claimed in ("nack", "nacked"):
                    outcome = "nacked"
                    retryable = reply.get("retryable") is True
                elif claimed in ("fail", "failed"):
                    outcome = "failed"
                    retryable = reply.get("retryable") is not False
                else:
                    outcome = "failed"
                    retryable = False
                if isinstance(reply.get("ack_ref"), str) \
                        and reply["ack_ref"]:
                    ack_ref_hash = _hash(
                        {"ack_ref": reply["ack_ref"]})
            row_core = {
                "target_index": idx,
                "channel": target["channel"],
                "target_hash":
                    spec["targets"][idx]["target_hash"],
                "attempt": attempt_no,
                "outcome": outcome,
                "retryable": retryable,
                "ack_ref_hash": ack_ref_hash,
                "fixture": spec["fixture"],
                "prev_attempt_hash": chain,
            }
            row = {**row_core,
                   "attempt_hash": _hash(row_core)}
            attempts.append(row)
            chain = row["attempt_hash"]
            status = outcome
            if outcome in ("acked", "partial"):
                break
            if not retryable:
                break
        if status in ("failed", "nacked"):
            # Bounded retry exhausted or permanent nack:
            # dead-letter named, never rounded up.
            status = "dead_letter"
        target_status[idx] = status
    statuses = list(target_status.values())
    if all(s == "acked" for s in statuses):
        status = "acked"
    elif any(s in ("acked", "partial") for s in statuses):
        status = "partial"
    elif all(s == "dead_letter" for s in statuses):
        status = "dead_letter"
    else:
        status = "failed"
    core = {**base, "status": status,
            "reason": ("fixture_sender_ack_not_live"
                       if spec["fixture"]
                       and status in ("acked", "partial")
                       else "attempted_via_injected_sender"),
            "attempts": attempts,
            "attempt_chain_hash": chain,
            "target_statuses": [
                {"target_index": idx,
                 "channel": raw_targets[idx]["channel"],
                 "status": target_status[idx]}
                for idx in range(len(raw_targets))],
            "proof": "attempted only through the caller-"
                     "injected sender; ack is the sender's "
                     "claim, ack != fixed, fixture != live, "
                     "live delivery is not verified by this "
                     "organ; deployed/published always "
                     "false, receipt-only, no publish"}
    receipt = _audit_watch_delivery_audit_watch_delivery_receipt(core)
    return _audit_watch_delivery_audit_watch_delivery_out(receipt)


def _audit_watch_delivery_audit_watch_delivery_verify(
        delivery_receipt: Any,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch delivery-audit-watch
    delivery receipt: hash,
    spec seal, attempt hash chain, status/reason consistency,
    classification vocabulary/precedence/severity, forged
    exemption, deployed/published/live False. When the
    audit-watch receipt rides along it is hash-verified and
    cross-bound (watch hash + classification re-derived).
    Pure read; a missing receipt is a named rung_down."""
    if delivery_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_"
                          "audit_watch_delivery_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_audit_"
                    "watch_delivery_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no receipt: "
                         "rung_down named, nothing claimed, "
                         "sent, fixed, deployed or published"}
    receipt = delivery_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get(
                "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"),
            dict):
        watch_receipt = watch_receipt or receipt.get(
            "delivery_audit_watch_delivery_audit_watch_receipt")
        receipt = receipt[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get("kind") \
            != GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        return _bad(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt must be a "
            f"{GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT} "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_deliver "
            "(POST-only)")
    for name, obj in (
            ("delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt", receipt),
            ("delivery_audit_watch_delivery_audit_"
             "watch_receipt", watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; verify refuses and never echoes it")
    findings: list[str] = []
    if set(receipt) - \
            _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash"):
        findings.append(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        findings.append("spec_seal_mismatch")
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        findings.append("spec_targets_invalid")
        targets = []
    for row in targets:
        if not isinstance(row, dict) or row.get("channel") \
                not in GALLERY_WATCH_DELIVERY_CHANNELS:
            findings.append("channel_outside_allowlist")
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest):
            findings.append("target_hash_invalid")
            break
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        findings.append("min_severity_outside_vocabulary")
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        findings.append("max_attempts_out_of_bounds")
        max_attempts = MAX_DELIVERY_ATTEMPTS
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        findings.append("cooldown_out_of_bounds")
    if receipt.get("fixture") is not spec.get("fixture"):
        findings.append("fixture_flag_mismatch")
    if not isinstance(receipt.get("authorized"), bool):
        findings.append("authorized_not_strict_bool")
    if not isinstance(receipt.get("spec_changed"), bool):
        findings.append("spec_changed_not_bool")
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        findings.append("status_outside_vocabulary")
    reason = receipt.get("reason")
    if reason not in _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS:
        findings.append("reason_outside_vocabulary")
    elif status not in \
            _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS[reason]:
        findings.append("reason_status_inconsistent")
    if reason == "not_authorized" and \
            receipt.get("authorized") is not False:
        findings.append("not_authorized_but_authorized")
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            receipt.get("authorized") is not True:
        findings.append("attempted_without_authorize")
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        findings.append("fixture_reason_without_fixture")
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            findings.append(
                "classification_on_unverifiable_watch")
        if receipt.get("dedupe_key") is not None:
            findings.append("dedupe_key_on_unverifiable_watch")
        if receipt.get("carried_prior_delivery_hash") != \
                receipt.get("prior_delivery_hash"):
            findings.append("carried_prior_mismatch")
    elif not isinstance(classification, dict):
        findings.append("classification_missing")
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names or any(
                name not in DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
                for name in names):
            findings.append("event_outside_vocabulary")
            names = []
        ordered = sorted(
            names,
            key=lambda name:
            _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE.index(name)
            if name in _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE
            else len(_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE))
        if names != ordered or len(set(names)) != len(names):
            findings.append("events_out_of_precedence")
        if classification.get("primary_event") != (
                names[0] if names else None):
            findings.append("primary_event_mismatch")
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            findings.append("alert_mismatch")
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            findings.append("fixture_claim_flag_mismatch")
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            findings.append("forged_exempt_mismatch")
        if classification.get("rung_down") is not (
                "rung_down" in names):
            findings.append("rung_down_flag_mismatch")
        # Severity: closed event severities, except
        # new_finding whose gated severity rides the watch
        # receipt; without it any severity at or above the
        # other events is consistent, never below them.
        fixed = [
            _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY[name]
                 for name in names
                 if name in
                 _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            findings.append("severity_outside_vocabulary")
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                findings.append("severity_mismatch")
        elif fixed and AUDIT_SEVERITIES.index(severity) > \
                min(AUDIT_SEVERITIES.index(name)
                    for name in fixed):
            findings.append("severity_below_events")
        if reason == "below_min_severity" and \
                severity in AUDIT_SEVERITIES and \
                spec.get("min_severity") in AUDIT_SEVERITIES \
                and AUDIT_SEVERITIES.index(severity) <= \
                AUDIT_SEVERITIES.index(
                    spec["min_severity"]):
            findings.append("suppressed_above_min_severity")
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) or \
                not re.fullmatch(r"[0-9a-f]{64}", watch_hash):
            findings.append("watch_hash_invalid")
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            findings.append("dedupe_key_mismatch")
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        findings.append("attempts_missing")
        attempts = []
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        findings.append("attempts_on_unattempted_status")
    if status in ("acked", "partial", "dead_letter",
                  "failed") and not attempts:
        findings.append("attempted_status_without_attempts")
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    per_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            findings.append("attempt_row_invalid")
            break
        if row.get("prev_attempt_hash") != chain:
            findings.append("attempt_chain_mismatch")
            break
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            findings.append("attempt_hash_mismatch")
            break
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            findings.append("attempt_outcome_outside_"
                            "vocabulary")
            break
        idx = row.get("target_index")
        if isinstance(idx, bool) or not isinstance(idx, int) \
                or not 0 <= idx < len(targets):
            findings.append("attempt_target_out_of_range")
            break
        if row.get("channel") != targets[idx].get("channel") \
                or row.get("target_hash") != \
                targets[idx].get("target_hash"):
            findings.append("attempt_target_mismatch")
            break
        if row.get("fixture") is not receipt.get("fixture"):
            findings.append("attempt_fixture_mismatch")
            break
        if not isinstance(row.get("retryable"), bool):
            findings.append("attempt_retryable_not_bool")
            break
        ack_hash = row.get("ack_ref_hash")
        if ack_hash is not None and (
                not isinstance(ack_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    ack_hash)):
            findings.append("ack_ref_hash_invalid")
            break
        per_target.setdefault(idx, []).append(row)
        chain = row["attempt_hash"]
    if attempts and receipt.get("attempt_chain_hash") != chain:
        findings.append("attempt_chain_hash_mismatch")
    for idx, rows in per_target.items():
        if len(rows) > max_attempts or [r.get("attempt")
                                        for r in rows] != \
                list(range(1, len(rows) + 1)):
            findings.append("attempt_sequence_invalid")
            break
        if any(r.get("outcome") in ("acked", "partial")
               for r in rows[:-1]):
            findings.append("attempt_after_terminal_outcome")
            break
    if status in ("acked", "partial", "dead_letter",
                  "failed"):
        derived = []
        for idx in range(len(targets)):
            rows = per_target.get(idx) or []
            if not rows:
                findings.append("target_without_attempts")
                derived.append("failed")
                continue
            last = rows[-1]["outcome"]
            derived.append(
                "dead_letter" if last in ("failed", "nacked")
                else last)
        expected_rows = [
            {"target_index": idx,
             "channel": targets[idx].get("channel"),
             "status": derived[idx]}
            for idx in range(len(targets))]
        if receipt.get("target_statuses") != expected_rows:
            findings.append("target_statuses_mismatch")
        if all(s == "acked" for s in derived):
            expected_status = "acked"
        elif any(s in ("acked", "partial") for s in derived):
            expected_status = "partial"
        elif derived and all(
                s == "dead_letter" for s in derived):
            expected_status = "dead_letter"
        else:
            expected_status = "failed"
        if status != expected_status:
            findings.append("status_inconsistent_with_attempts")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("delivery_audit_watch_delivery_audit_watch_receipt"),
                dict):
            watch = watch["delivery_audit_watch_delivery_audit_watch_receipt"]
        checked = _audit_watch_delivery_audit_watch_verify(watch)
        if checked.get("ok") is False:
            return checked
        if not checked.get("valid"):
            findings.append("watch_receipt_unverified")
        else:
            watch, _ = _audit_unwrap(
                watch, "delivery_audit_watch_delivery_audit_watch_receipt")
            if watch.get("delivery_audit_watch_delivery_audit_watch_hash") != \
                    receipt.get("watch_hash"):
                findings.append("watch_hash_mismatch")
            if reason != "watch_receipt_unverifiable" and \
                    _audit_watch_delivery_audit_watch_classify(watch) \
                    != classification:
                findings.append("classification_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_verify",
            "valid": not findings, "findings": findings,
            "status": status,
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash": receipt.get(
                "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash"),
            "watch_hash": receipt.get("watch_hash"),
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery-audit-watch "
                     "delivery receipt "
                     "re-derived; ack != fixed, fixture != "
                     "live, deployment requires a host "
                     "receipt this organ cannot issue"}


# Gallery delivery audit-watch delivery audit-watch
# delivery audit (successor slice, stacked on PR #229):
# read-only audit over a caller-owned sequence of
# audit-watch delivery-audit-watch delivery receipts.
# Delivery, spec-seal and attempt hash chains are
# recomputed; expected envelopes are re-derived from the
# sealed spec + classification (and, when the
# delivery-audit-watch delivery-audit-watch receipt rides
# along and hash-verifies, from that watch receipt's
# re-derived classification; raw target refs never ride a
# receipt, so envelopes bind sealed target hashes only).
# Ack/nack/partial/dead-letter completeness is checked
# against the seam status algebra, dedupe/cooldown
# violations are findings with the standing fixture_as_live
# forged claim exempt (it alarms every poll, so
# suppressing one is itself critical), fixture-as-live and
# ack-as-fixed are critical, forged deployed/published is
# critical, secret/path input refuses with no echo,
# findings are a closed vocabulary, and the audit receipt
# is hash-bound with a verify action that re-derives it
# (re-auditing when receipts ride along). Unkeyed sha256
# hashes prove consistency, never authenticity: a rehashed
# forgery is caught only where re-derivation disagrees,
# and no hash here is a signature. No sender is called, no
# socket is opened, nothing is sent, fixed, deployed or
# published by auditing a delivery.
# Internal helpers abbreviate the slice prefix to keep
# lines bounded; action/kind/receipt names stay full.
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery-audit/1")
MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS = 50
AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    # Critical: claims this organ can never make true.
    "deployed_claim_forged": "critical",
    "published_claim_forged": "critical",
    "publish_status_claim_forged": "critical",
    "live_claim_forged": "critical",
    "fixture_as_live": "critical",
    "ack_as_fixed_claim": "critical",
    "forged_claim_suppressed": "critical",
    "forged_authority_claim": "critical",
    # High: hash-chain / completeness / dedupe breaks.
    "receipt_kind_mismatch": "high",
    "receipt_shape_invalid": "high",
    "delivery_hash_mismatch": "high",
    "spec_seal_mismatch": "high",
    "spec_shape_invalid": "high",
    "channel_outside_allowlist": "high",
    "status_outside_vocabulary": "high",
    "reason_outside_vocabulary": "high",
    "reason_status_inconsistent": "high",
    "attempts_missing": "high",
    "attempt_row_invalid": "high",
    "attempt_hash_mismatch": "high",
    "attempt_chain_mismatch": "high",
    "attempt_chain_hash_mismatch": "high",
    "attempt_outcome_outside_vocabulary": "high",
    "attempt_sequence_gap": "high",
    "attempt_after_terminal": "high",
    "retry_missing": "high",
    "retry_bound_exceeded": "high",
    "attempts_on_unattempted_status": "high",
    "attempted_status_without_attempts": "high",
    "status_inconsistent": "high",
    "target_status_inconsistent": "high",
    "target_missing_attempts": "high",
    "dead_letter_without_exhaustion": "high",
    "envelope_mismatch": "high",
    "dedupe_key_mismatch": "high",
    "classification_mismatch": "high",
    "event_outside_vocabulary": "high",
    "events_out_of_precedence": "high",
    "primary_event_mismatch": "high",
    "alert_mismatch": "high",
    "severity_mismatch": "high",
    "forged_exempt_mismatch": "high",
    "watch_binding_mismatch": "high",
    "watch_receipt_unverifiable": "high",
    "severity_gate_violation": "high",
    "suppressed_without_cause": "high",
    "dedupe_cooldown_violation": "high",
    "prior_chain_break": "high",
    "duplicate_delivery_receipt": "high",
    "fixture_flag_mismatch": "high",
    "authorized_flag_inconsistent": "high",
    # Medium/low: drift that does not forge a claim.
    "unknown_field_present": "medium",
    "spec_changed_unmarked": "medium",
    "delivery_now_regression": "medium",
    "retry_delays_mismatch": "medium",
    "carried_prior_mismatch": "medium",
    "ack_ref_hash_shape_invalid": "low",
}


# Short internal aliases; receipt/action names stay full.
_DAWDA_FINDING_SEVERITY = (
    AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY)
_DAW_EVENT_SEVERITY = (
    _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENT_SEVERITY)
_DAWDA_MAX_RECEIPTS = (
    MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS)


def _audit_watch_delivery_audit_watch_delivery_audit_unwrap_list(
        raw: Any) -> tuple[Any, Any]:
    """Resolve the delivery-audit-watch delivery-
    audit-watch delivery receipts input to a list of
    receipt dicts. Accepts a list, a single receipt, a
    deliver result wrapper, or JSON text of any of
    those. Returns (receipts, error)."""
    raw, problem = _audit_unwrap(
        raw, "delivery_audit_watch_delivery_"
        "audit_watch_delivery_receipts")
    if problem:
        return None, _bad(problem)
    if raw in (None, ""):
        return [], None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipt"), dict):
        raw = [raw["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt"]]
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return None, _bad(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_receipts must "
            "be an audit-watch delivery-audit-watch "
            "delivery receipt, a list of "
            "them, or their JSON (POST-only)")
    if len(raw) > \
            MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS:
        return None, _bad(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_receipts "
            "exceeds "
            f"{MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS}"
            " receipts; audit refused named, never "
            "truncated")
    receipts = []
    for row in raw:
        if isinstance(row, dict) and isinstance(
                row.get("delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipt"), dict):
            row = row[
                "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        row, problem = _audit_unwrap(
            row, "delivery_audit_watch_delivery_"
            "audit_watch_delivery_receipts")
        if problem:
            return None, _bad(problem)
        receipts.append(row)
    return receipts, None


def _audit_watch_delivery_audit_watch_delivery_expected_envelopes(
        receipt: dict, classification: Any = None) -> list:
    """Re-derive the expected envelope for every attempt
    row from the sealed spec + classification (the
    hash-verified watch receipt's re-derived classification
    when one rides along, else the receipt's own). Raw
    target_ref is never in a receipt, so the expected
    envelope binds the sealed target_hash instead; the
    envelope hash therefore commits to everything the audit
    can recompute and nothing it must not echo."""
    spec = receipt.get("spec") or {}
    targets = spec.get("targets") or []
    if not isinstance(classification, dict):
        classification = receipt.get("classification") or {}
    envelopes = []
    for row in receipt.get("attempts") or []:
        if not isinstance(row, dict):
            continue
        idx = row.get("target_index")
        sealed = (targets[idx] if isinstance(idx, int)
                  and not isinstance(idx, bool)
                  and 0 <= idx < len(targets)
                  and isinstance(targets[idx], dict)
                  else {})
        core = {
            "kind": "world-gallery-audit-watch-delivery-"
                    "audit-watch-delivery-audit-"
                    "watch-delivery-envelope/1",
            "channel": sealed.get("channel"),
            "target_hash": sealed.get("target_hash"),
            "label": spec.get("label"),
            "fixture": spec.get("fixture"),
            "watch_hash": receipt.get("watch_hash"),
            "primary_event": classification.get(
                "primary_event"),
            "events": classification.get("events"),
            "severity": classification.get("severity"),
            "alert": classification.get("alert"),
            "fixture_as_live": classification.get(
                "fixture_as_live"),
            "verdict": classification.get("verdict"),
            "dead_letter_count": classification.get(
                "dead_letter_count"),
            "ack_rate": classification.get("ack_rate"),
            "digest": classification.get("digest"),
            "attempt": row.get("attempt"),
            "target_index": idx,
            "dedupe_key": receipt.get("dedupe_key"),
            "deployed": False, "published": False,
            "ack_is_not_fixed": True,
        }
        envelopes.append({**core,
                          "envelope_hash": _hash(core)})
    return envelopes


def _audit_watch_delivery_audit_watch_delivery_audit_one(
        receipt: Any, index: int, add) -> dict:
    """Audit one audit-watch delivery-audit-watch
    delivery receipt; returns a
    summary row. ``add(code, detail, index)`` records
    closed findings."""
    summary = {"index": index, "status": None,
               "delivery_hash": None, "attempts": 0,
               "expected_envelopes": []}
    if not isinstance(receipt, dict):
        add("receipt_shape_invalid",
            "audit-watch delivery-audit-watch "
            "delivery receipt is not an "
            "object", index)
        return summary
    summary["status"] = receipt.get("status")
    summary["delivery_hash"] = receipt.get(
        "delivery_audit_watch_delivery_audit_watch_delivery_hash")
    unknown = sorted(
        set(receipt)
        - _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FIELDS)
    if unknown:
        add("unknown_field_present",
            "delivery receipt carries unknown field(s): "
            + ", ".join(unknown), index)
    if receipt.get("kind") != \
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT:
        add("receipt_kind_mismatch",
            "kind is not "
            f"{GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT}",
            index)
    # Forged-claim criticals first: no hash recomputation
    # can launder a deployed/published/live/fixed claim,
    # and an unkeyed hash is consistency, not a signature.
    if receipt.get("deployed") is not False:
        add("deployed_claim_forged",
            "receipt claims deployed; this organ never "
            "deploys and an ack is not a host receipt",
            index)
    if receipt.get("published") is not False:
        add("published_claim_forged",
            "receipt claims published; this organ never "
            "publishes and an ack is not a host receipt",
            index)
    if receipt.get("publish_status") != "not_published":
        add("publish_status_claim_forged",
            "publish_status is not not_published", index)
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed"):
        if receipt.get(claim):
            add("forged_authority_claim",
                "receipt claims signed/authenticated/live-"
                "proven authority; unkeyed sha256 is "
                "consistency, never authenticity", index)
            break
    spec = receipt.get("spec")
    if not isinstance(spec, dict):
        add("spec_shape_invalid",
            "sealed delivery spec missing or not an "
            "object", index)
        spec = {}
    fixture = spec.get("fixture")
    if receipt.get("fixture") is not fixture:
        add("fixture_flag_mismatch",
            "receipt fixture flag does not match the "
            "sealed spec fixture flag", index)
    if receipt.get("live") is not False:
        if fixture is True or receipt.get("fixture") \
                is True:
            add("fixture_as_live",
                "fixture delivery claimed live; a fixture "
                "sender ack is never live delivery", index)
        add("live_claim_forged",
            "receipt claims live; this organ cannot "
            "verify live delivery and never claims it",
            index)
    if fixture is True and receipt.get("reason") not in (
            None, "fixture_sender_ack_not_live",
            "attempted_via_injected_sender",
            "not_authorized", "no_sender_injected",
            "below_min_severity", "dedupe_cooldown",
            "watch_receipt_unverifiable"):
        add("fixture_as_live",
            "fixture receipt reason claims a non-fixture "
            "delivery outcome", index)
    # Ack-as-fixed: any fixed/resolved claim riding the
    # receipt (or an envelope asserting ack_is_not_fixed
    # False) is critical; an ack is the sender's claim
    # that a message landed, never that a finding is fixed.
    def _fixed_scan(obj: Any) -> bool:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in _DELIVERY_FIXED_KEYS \
                        and value is True:
                    return True
                if key == "ack_is_not_fixed" \
                        and value is False:
                    return True
                if _fixed_scan(value):
                    return True
        elif isinstance(obj, list):
            return any(_fixed_scan(row) for row in obj)
        return False
    if _fixed_scan(receipt):
        add("ack_as_fixed_claim",
            "receipt claims the finding is fixed/resolved "
            "by delivery; ack != fixed", index)
    # Hash-chain recomputation: delivery hash, spec seal.
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_delivery_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_delivery_hash"):
        add("delivery_hash_mismatch",
            "delivery_audit_watch_delivery_audit_watch_delivery_hash does not "
            "recompute from the receipt core", index)
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        add("spec_seal_mismatch",
            "spec_hash does not recompute from the sealed "
            "spec", index)
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        add("spec_shape_invalid",
            "sealed spec targets must be a list of "
            f"1..{MAX_DELIVERY_TARGETS}", index)
        targets = targets if isinstance(targets, list) \
            else []
    for row in targets:
        if not isinstance(row, dict) \
                or row.get("channel") not in \
                GALLERY_WATCH_DELIVERY_CHANNELS:
            add("channel_outside_allowlist",
                "sealed target channel is outside the "
                "allowlist "
                f"{GALLERY_WATCH_DELIVERY_CHANNELS}", index)
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest):
            add("spec_shape_invalid",
                "sealed target_hash is not a sha256 hex "
                "digest; raw target refs must never ride "
                "a receipt", index)
            break
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) \
            or not isinstance(max_attempts, int) \
            or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        add("spec_shape_invalid",
            "sealed max_attempts outside "
            f"1..{MAX_DELIVERY_ATTEMPTS}", index)
        max_attempts = MAX_DELIVERY_ATTEMPTS
    if spec.get("retry_delays_s") != list(
            _DELIVERY_RETRY_DELAYS_S[:max_attempts]):
        add("retry_delays_mismatch",
            "sealed retry_delays_s does not re-derive "
            "from max_attempts", index)
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) \
            or not isinstance(cooldown, int) \
            or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        add("spec_shape_invalid",
            "sealed cooldown_seconds outside "
            f"0..{MAX_DELIVERY_COOLDOWN_S}", index)
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        add("spec_shape_invalid",
            "sealed min_severity outside the severity "
            "vocabulary", index)
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        add("status_outside_vocabulary",
            "status outside the closed delivery status "
            "vocabulary", index)
    reason = receipt.get("reason")
    if reason not in \
            _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS:
        add("reason_outside_vocabulary",
            "reason outside the closed delivery reason "
            "vocabulary", index)
    elif status not in \
            _AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_REASONS[reason]:
        add("reason_status_inconsistent",
            "status does not re-derive from the closed "
            "reason/status algebra", index)
    # Classification: closed events under fixed precedence,
    # alert/severity/forged-exempt re-derived.
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            add("classification_mismatch",
                "unverifiable-watch rung_down carries a "
                "classification it could not have "
                "derived", index)
        if receipt.get("dedupe_key") is not None:
            add("dedupe_key_mismatch",
                "unverifiable-watch rung_down carries a "
                "dedupe_key it could not have derived",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                False:
            add("forged_exempt_mismatch",
                "unverifiable-watch rung_down claims the "
                "forged dedupe exemption", index)
        classification = {}
    elif not isinstance(classification, dict):
        add("classification_mismatch",
            "classification missing on a receipt whose "
            "watch verified", index)
        classification = {}
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names \
                or any(name not in
                       DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
                       for name in names):
            add("event_outside_vocabulary",
                "classification events outside the closed "
                "delivery-audit-watch delivery-audit-"
                "watch event vocabulary",
                index)
            names = [name for name in names
                     if name in
                     DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS] \
                if isinstance(names, list) else []
        ordered = sorted(
            names,
            key=lambda name:
            _DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_PRECEDENCE.index(name))
        if names != ordered \
                or len(set(names)) != len(names):
            add("events_out_of_precedence",
                "classification events are not in fixed "
                "primary precedence order, or repeat",
                index)
        if classification.get("primary_event") != (
                names[0] if names else None):
            add("primary_event_mismatch",
                "primary_event is not the first event "
                "under fixed precedence", index)
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            add("alert_mismatch",
                "alert does not re-derive from the "
                "classification events", index)
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            add("classification_mismatch",
                "fixture_as_live/forged_claim flags do "
                "not match the classification events",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            add("forged_exempt_mismatch",
                "forged_dedupe_exempt does not match the "
                "standing fixture_as_live forged claim",
                index)
        if classification.get("rung_down") is not (
                "rung_down" in names):
            add("classification_mismatch",
                "rung_down flag does not match the "
                "classification events", index)
        fixed = [_DAW_EVENT_SEVERITY[name]
                 for name in names
                 if name in
                 _DAW_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            add("severity_mismatch",
                "classification severity outside the "
                "vocabulary", index)
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                add("severity_mismatch",
                    "classification severity does not "
                    "re-derive from the event severities",
                    index)
        elif fixed and AUDIT_SEVERITIES.index(severity) \
                > min(AUDIT_SEVERITIES.index(name)
                      for name in fixed):
            add("severity_mismatch",
                "classification severity is below the "
                "fixed event severities", index)
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) \
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    watch_hash):
            add("watch_binding_mismatch",
                "watch_hash is not a sha256 hex digest "
                "binding the audit-watch receipt", index)
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            add("dedupe_key_mismatch",
                "dedupe_key does not re-derive from "
                "watch_hash + spec_hash", index)
    # Attempts: hash chain, sequence, terminal algebra.
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        add("attempts_missing",
            "attempts is not a list", index)
        attempts = []
    summary["attempts"] = len(attempts)
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        add("attempts_on_unattempted_status",
            f"status {status} carries attempt rows; the "
            "sender was never called on that path", index)
    if status in ("acked", "partial", "dead_letter",
                  "failed", "nacked", "attempted") \
            and not attempts:
        add("attempted_status_without_attempts",
            f"status {status} carries no attempt rows; "
            "ack/nack completeness cannot be shown",
            index)
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    by_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            add("attempt_row_invalid",
                "attempt row is not an object", index)
            continue
        extra = sorted(set(row) - _DELIVERY_ATTEMPT_FIELDS)
        if extra:
            add("unknown_field_present",
                "attempt row carries unknown field(s): "
                + ", ".join(extra), index)
        if row.get("prev_attempt_hash") != chain:
            add("attempt_chain_mismatch",
                "attempt prev_attempt_hash breaks the "
                "hash chain", index)
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            add("attempt_hash_mismatch",
                "attempt_hash does not recompute from "
                "the attempt row core", index)
        chain = row.get("attempt_hash")
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            add("attempt_outcome_outside_vocabulary",
                "attempt outcome outside "
                "acked/partial/nacked/failed", index)
        if not isinstance(row.get("retryable"), bool):
            add("attempt_row_invalid",
                "attempt retryable is not a strict "
                "boolean", index)
        ack_ref_hash = row.get("ack_ref_hash")
        if ack_ref_hash is not None and not (
                isinstance(ack_ref_hash, str)
                and re.fullmatch(r"[0-9a-f]{64}",
                                 ack_ref_hash)):
            add("ack_ref_hash_shape_invalid",
                "ack_ref_hash is not a sha256 hex "
                "digest; raw ack refs must never ride "
                "a receipt", index)
        idx = row.get("target_index")
        if isinstance(idx, bool) \
                or not isinstance(idx, int) \
                or not 0 <= idx < max(len(targets), 1):
            add("attempt_row_invalid",
                "attempt target_index outside the "
                "sealed targets", index)
            continue
        sealed_target = targets[idx] \
            if idx < len(targets) \
            and isinstance(targets[idx], dict) else {}
        if row.get("channel") != sealed_target.get(
                "channel") or row.get("target_hash") != \
                sealed_target.get("target_hash") \
                or row.get("fixture") is not fixture:
            add("envelope_mismatch",
                "attempt row does not match the expected "
                "envelope re-derived from the sealed "
                "spec (channel/target_hash/fixture)",
                index)
        by_target.setdefault(idx, []).append(row)
    if attempts and receipt.get(
            "attempt_chain_hash") != chain:
        add("attempt_chain_hash_mismatch",
            "attempt_chain_hash does not recompute to "
            "the final attempt hash", index)
    summary["expected_envelopes"] = \
        _audit_watch_delivery_audit_watch_delivery_expected_envelopes(
            receipt)
    # Per-target completeness: sequence, retry, terminal.
    derived_target_status: dict[int, str] = {}
    for idx in range(len(targets)):
        rows = by_target.get(idx) or []
        if status in ("acked", "partial", "dead_letter",
                      "failed") and not rows:
            add("target_missing_attempts",
                f"sealed target {idx} has no attempt "
                "rows on an attempted receipt", index)
            continue
        if not rows:
            continue
        numbers = [row.get("attempt") for row in rows]
        if numbers != list(range(1, len(rows) + 1)):
            add("attempt_sequence_gap",
                f"target {idx} attempt numbers are not "
                "1..n in order", index)
        if len(rows) > max_attempts:
            add("retry_bound_exceeded",
                f"target {idx} attempts exceed the "
                "sealed max_attempts bound", index)
        for pos, row in enumerate(rows):
            last = pos == len(rows) - 1
            outcome = row.get("outcome")
            if outcome in ("acked", "partial") \
                    and not last:
                add("attempt_after_terminal",
                    f"target {idx} attempted again "
                    "after a terminal ack/partial", index)
            if outcome in ("nacked", "failed"):
                if row.get("retryable") is True \
                        and len(rows) < max_attempts \
                        and last:
                    add("retry_missing",
                        f"target {idx} ended on a "
                        f"retryable {outcome} before the "
                        "sealed attempt bound with no "
                        "retry row", index)
                if row.get("retryable") is False \
                        and not last:
                    add("attempt_after_terminal",
                        f"target {idx} attempted again "
                        "after a non-retryable nack/fail",
                        index)
        final = rows[-1]
        target_status = final.get("outcome")
        if target_status in ("failed", "nacked"):
            exhausted = len(rows) >= max_attempts
            if final.get("retryable") is False \
                    or exhausted:
                target_status = "dead_letter"
            else:
                add("dead_letter_without_exhaustion",
                    f"target {idx} ends "
                    f"{final.get('outcome')} retryable "
                    "and unexhausted; neither "
                    "dead-letter nor complete", index)
        derived_target_status[idx] = target_status
    # Overall status algebra, exactly as the seam derives.
    if attempts and derived_target_status:
        statuses = [derived_target_status[idx]
                    for idx in sorted(
                        derived_target_status)]
        if all(s == "acked" for s in statuses):
            derived = "acked"
        elif any(s in ("acked", "partial")
                 for s in statuses):
            derived = "partial"
        elif all(s == "dead_letter" for s in statuses):
            derived = "dead_letter"
        else:
            derived = "failed"
        if status != derived:
            add("status_inconsistent",
                f"status {status!r} does not re-derive "
                f"from per-target outcomes "
                f"({derived!r}); ack/nack/partial/"
                "dead-letter completeness fails", index)
        recorded = receipt.get("target_statuses")
        expected_rows = [
            {"target_index": idx,
             "channel": (targets[idx].get("channel")
                         if idx < len(targets)
                         and isinstance(targets[idx],
                                        dict)
                         else None),
             "status": derived_target_status[idx]}
            for idx in sorted(derived_target_status)]
        if recorded != expected_rows:
            add("target_status_inconsistent",
                "target_statuses do not re-derive from "
                "attempt rows", index)
        if status == "dead_letter" and any(
                s != "dead_letter" for s in statuses):
            add("dead_letter_without_exhaustion",
                "dead_letter claimed while a target is "
                "not dead-lettered", index)
    # Reason / authorize / gate consistency.
    authorized = receipt.get("authorized")
    if not isinstance(authorized, bool):
        add("authorized_flag_inconsistent",
            "authorized is not a strict boolean", index)
    if status == "planned" and (
            authorized is not False
            or reason != "not_authorized"):
        add("authorized_flag_inconsistent",
            "planned receipt was authorized or carries "
            "a non-planned reason", index)
    if attempts and authorized is not True:
        add("authorized_flag_inconsistent",
            "attempt rows exist without strict "
            "authorization", index)
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            authorized is not True:
        add("authorized_flag_inconsistent",
            "attempted/no-sender receipt without strict "
            "authorization", index)
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        add("fixture_flag_mismatch",
            "fixture_sender_ack_not_live reason on a "
            "non-fixture receipt", index)
    if isinstance(classification, dict) \
            and classification:
        severity = classification.get("severity")
        min_severity = spec.get("min_severity")
        if severity in AUDIT_SEVERITIES \
                and min_severity in AUDIT_SEVERITIES:
            below = AUDIT_SEVERITIES.index(severity) > \
                AUDIT_SEVERITIES.index(min_severity)
            if below and status not in (
                    "suppressed", "rung_down"):
                add("severity_gate_violation",
                    "delivery proceeded below the sealed "
                    "min_severity gate", index)
            if status == "suppressed" and reason == \
                    "below_min_severity" and not below:
                add("suppressed_without_cause",
                    "suppressed below_min_severity while "
                    "classification severity passes the "
                    "sealed gate", index)
        if classification.get("forged_claim") is True \
                and status == "suppressed" \
                and reason == "dedupe_cooldown":
            add("forged_claim_suppressed",
                "standing fixture_as_live forged claim "
                "suppressed by dedupe/cooldown; forged "
                "claims are exempt and alarm every "
                "poll", index)
    if status == "suppressed" and reason not in (
            "below_min_severity", "dedupe_cooldown"):
        add("suppressed_without_cause",
            "suppressed receipt names no suppression "
            "cause", index)
    return summary


def _audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Read-only audit over a caller-owned sequence of
    audit-watch delivery-audit-watch delivery receipts. Pure read: no sender
    called, nothing sent/fixed/deployed/published. An
    empty sequence is a named rung_down, never clean."""
    receipts, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_unwrap_list(
            delivery_receipts)
    if problem:
        return problem
    if not receipts:
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit",
                "valid": False, "status": "rung_down",
                "verdict": "rung_down",
                "findings": [{
                    "code": "delivery_audit_watch_delivery_"
                            "audit_watch_delivery_"
                            "receipts_missing",
                    "severity": "info",
                    "detail": "no audit-watch delivery-"
                              "audit-watch delivery "
                              "receipts supplied; "
                              "nothing audited, "
                              "nothing claimed"}],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read audit-watch delivery-"
                         "audit-watch delivery "
                         "audit with no receipts: "
                         "rung_down named, nothing "
                         "sent, fixed, deployed or "
                         "published"}
    # Secret/path refusal, no echo, before any finding can
    # quote caller text back.
    for label, obj in (
            ("delivery_audit_watch_delivery_audit_watch_delivery_receipts",
             receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit-watch delivery-audit-"
                "watch delivery audit "
                "refuses and never echoes it")
    anchor = None
    if prior_delivery not in (None, ""):
        anchor, problem = \
            _audit_watch_delivery_audit_watch_delivery_prior(
                prior_delivery)
        if problem:
            return problem
    watch = None
    watch_checked = None
    watch_classification = None
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("delivery_audit_watch_delivery_"
                          "audit_watch_receipt"), dict):
            watch = watch["delivery_audit_watch_delivery_audit_watch_receipt"]
        watch, problem = _audit_unwrap(
            watch, "delivery_audit_watch_delivery_audit_watch_receipt")
        if problem:
            return _bad(problem)
        watch_checked = \
            _audit_watch_delivery_audit_watch_verify(
                watch)
        if isinstance(watch, dict) \
                and watch_checked.get("valid"):
            watch_classification = \
                _audit_watch_delivery_audit_watch_classify(watch)
    findings: list[dict[str, Any]] = []

    def add(code: str, detail: str, index: int) -> None:
        findings.append({
            "code": code,
            "severity":
                _DAWDA_FINDING_SEVERITY[code],
            "receipt_index": index, "detail": detail})

    summaries = []
    seen_hashes: dict[Any, int] = {}
    previous = anchor
    for index, receipt in enumerate(receipts):
        summary = \
            _audit_watch_delivery_audit_watch_delivery_audit_one(
                receipt, index, add)
        if watch_classification is not None \
                and isinstance(receipt, dict):
            # Expected envelopes re-derived from the
            # hash-verified watch receipt + sealed spec.
            summary["expected_envelopes"] = \
                _audit_watch_delivery_audit_watch_delivery_expected_envelopes(
                    receipt, watch_classification)
        summaries.append(summary)
        if not isinstance(receipt, dict):
            previous = None
            continue
        delivery_hash = receipt.get(
            "delivery_audit_watch_delivery_audit_watch_delivery_hash")
        if delivery_hash in seen_hashes:
            add("duplicate_delivery_receipt",
                "same delivery_audit_watch_delivery_"
                "audit_watch_delivery_hash appears "
                "twice in the audited "
                "sequence", index)
        seen_hashes[delivery_hash] = index
        # Prior chain: each receipt binds its predecessor.
        if previous is not None and receipt.get(
                "prior_delivery_hash") != previous.get(
                "delivery_audit_watch_delivery_audit_watch_delivery_hash"):
            add("prior_chain_break",
                "prior_delivery_hash does not bind the "
                "preceding receipt in the sequence",
                index)
        if previous is not None:
            prev_spec = (previous.get("spec") or {}).get(
                "spec_hash")
            cur_spec = (receipt.get("spec") or {}).get(
                "spec_hash")
            if receipt.get("prior_delivery_hash") == \
                    previous.get(
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_hash") and \
                    receipt.get("spec_changed") is not \
                    bool(prev_spec != cur_spec):
                add("spec_changed_unmarked",
                    "spec_changed does not match the "
                    "sealed spec hash movement from the "
                    "prior receipt", index)
            prev_now = previous.get("delivery_now")
            cur_now = receipt.get("delivery_now")
            if isinstance(prev_now, int) \
                    and isinstance(cur_now, int) \
                    and cur_now < prev_now:
                add("delivery_now_regression",
                    "delivery_now moves backwards across "
                    "the sequence", index)
            # Dedupe/cooldown across the sequence: a
            # repeat of the same dedupe_key inside
            # cooldown must have been suppressed, unless
            # the standing fixture_as_live claim is
            # forged (exempt: alarms every poll).
            classification = receipt.get(
                "classification") or {}
            forged = classification.get(
                "forged_claim") is True
            same_dedupe = receipt.get("dedupe_key") \
                is not None and receipt.get(
                    "dedupe_key") == previous.get(
                    "dedupe_key")
            cooldown = (receipt.get("spec") or {}).get(
                "cooldown_seconds")
            within = (
                cur_now is None or prev_now is None
                or not isinstance(cooldown, int)
                or cur_now - prev_now < cooldown)
            if same_dedupe and within and not forged \
                    and previous.get("status") in (
                        "acked", "partial", "planned",
                        "attempted") \
                    and receipt.get("status") not in (
                        "suppressed", "rung_down"):
                add("dedupe_cooldown_violation",
                    "same dedupe_key delivered again "
                    "inside the sealed cooldown without "
                    "suppression (the fixture_as_live "
                    "forged claim is exempt; this one "
                    "is not forged)", index)
            if receipt.get("status") == "suppressed" \
                    and receipt.get("reason") == \
                    "dedupe_cooldown" and not (
                        same_dedupe and within):
                add("suppressed_without_cause",
                    "suppressed dedupe_cooldown but the "
                    "prior receipt does not establish "
                    "the same dedupe_key inside "
                    "cooldown", index)
        if receipt.get("status") == "rung_down":
            carried = receipt.get(
                "carried_prior_delivery_hash")
            if carried is not None and carried != \
                    receipt.get("prior_delivery_hash"):
                add("carried_prior_mismatch",
                    "rung_down carried prior hash does "
                    "not match prior_delivery_hash",
                    index)
        # Watch cross-binding + expected classification
        # re-derived from the hash-verified watch receipt.
        if watch is not None:
            if not watch_checked.get("valid"):
                if receipt.get("status") != "rung_down":
                    add("watch_receipt_unverifiable",
                        "supplied delivery-audit-watch "
                        "delivery-audit-watch "
                        "receipt fails hash verification "
                        "yet delivery was not rung_down",
                        index)
            else:
                if receipt.get("watch_hash") != \
                        watch.get(
                            "delivery_audit_watch_delivery_audit_watch_hash"):
                    add("watch_binding_mismatch",
                        "receipt watch_hash does not "
                        "bind the supplied delivery-"
                        "audit-watch receipt", index)
                if receipt.get("reason") != \
                        "watch_receipt_unverifiable" \
                        and receipt.get(
                            "classification") != \
                        watch_classification:
                    add("classification_mismatch",
                        "classification does not "
                        "re-derive from the supplied "
                        "hash-verified watch receipt",
                        index)
        previous = receipt
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in findings:
        counts[row["severity"]] += 1
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    valid = verdict in ("clean", "warnings")
    status_counts: dict[str, int] = {}
    for row in summaries:
        key = str(row.get("status"))
        status_counts[key] = status_counts.get(key, 0) + 1
    digest = (
        f"gallery delivery audit-watch delivery "
        f"audit-watch delivery audit "
        f"[{verdict}] receipts={len(receipts)} "
        f"statuses={','.join(sorted(status_counts))} "
        f"findings critical={counts['critical']} "
        f"high={counts['high']} "
        f"medium={counts['medium']} "
        f"low={counts['low']} info={counts['info']}; "
        "ack!=fixed fixture!=live deployed=false "
        "published=false")
    core = {
        "kind":
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,
        "receipts_checked": len(receipts),
        "delivery_hashes": [
            row.get("delivery_hash") for row in summaries],
        "status_counts": status_counts,
        "attempts_checked": sum(
            row.get("attempts") or 0 for row in summaries),
        "expected_envelopes": [
            {"receipt_index": row["index"],
             "envelope_hashes": [
                 env["envelope_hash"]
                 for env in row["expected_envelopes"]]}
            for row in summaries],
        "anchor_delivery_hash": (
            anchor.get(
                "delivery_audit_watch_delivery_audit_watch_delivery_hash")
            if anchor else None),
        "watch_hash": (
            watch.get("delivery_audit_watch_delivery_audit_watch_hash")
            if isinstance(watch, dict) else None),
        "findings": findings,
        "severity_counts": counts,
        "verdict": verdict, "valid": valid,
        "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "read-only recomputation over "
                 "caller-owned audit-watch delivery-"
                 "audit-watch delivery "
                 "receipts: hash chains, expected "
                 "envelopes from the sealed spec and "
                 "hash-verified watch classification, "
                 "ack/nack/partial/dead-letter "
                 "completeness, dedupe/cooldown with "
                 "the fixture_as_live forged claim "
                 "exempt; unkeyed sha256 is consistency "
                 "not authenticity; no sender called, "
                 "ack != fixed, fixture != live, "
                 "nothing deployed/published",
    }
    receipt = {**core,
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
                   _hash(core)}
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit",
            "valid": valid, "verdict": verdict,
            "findings": findings,
            "severity_counts": counts,
            "receipts_checked": len(receipts),
            "status_counts": status_counts,
            "attempts_checked": core["attempts_checked"],
            "expected_envelopes":
                core["expected_envelopes"],
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":
                receipt,
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
                receipt[
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_hash"],
            "digest": digest,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _audit_watch_delivery_audit_watch_delivery_audit_verify(
        delivery_audit_receipt: Any,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch delivery-audit-watch
    delivery-audit receipt:
    hash, closed finding vocabulary/severities, verdict/
    count consistency, forged-claim fields False. When
    the audited receipts ride along, re-run the audit and
    compare hashes. Pure read; a missing receipt is a
    named rung_down."""
    if delivery_audit_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no audit "
                         "receipt: rung_down named, "
                         "nothing claimed, sent, fixed, "
                         "deployed or published"}
    receipt = delivery_audit_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "receipt"), dict):
        delivery_receipts = delivery_receipts or \
            receipt.get(
                "delivery_audit_watch_delivery_audit_watch_delivery_receipts")
        receipt = receipt[
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
    receipt, problem = _audit_unwrap(
        receipt,
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) \
            or receipt.get("kind") != \
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:
        return _bad(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_receipt "
            "must be a "
            f"{GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT}"
            " from action=gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit (POST-only)")
    for label, obj in (
            ("delivery_audit_watch_delivery_"
             "audit_watch_delivery_audit_receipt",
             receipt),
            ("delivery_audit_watch_delivery_audit_watch_delivery_receipts",
             delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or "
                "filesystem path; verify refuses and "
                "never echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"):
        findings.append(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "hash_mismatch")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in receipt.get("findings") or []:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                _DAWDA_FINDING_SEVERITY:
            findings.append("finding_outside_vocabulary")
            break
        if row.get("severity") != \
                _DAWDA_FINDING_SEVERITY[row["code"]]:
            findings.append("finding_severity_mismatch")
            break
        counts[row["severity"]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if receipt.get("verdict") != verdict:
        findings.append("verdict_mismatch")
    if receipt.get("valid") is not (
            verdict in ("clean", "warnings")):
        findings.append("valid_flag_mismatch")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if delivery_receipts not in (None, ""):
        rerun = \
            _audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                watch_receipt)
        if rerun.get("ok") is False:
            return rerun
        if rerun.get(
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_hash") != receipt.get(
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_hash"):
            findings.append("reaudit_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_verify",
            "valid": not findings, "findings": findings,
            "verdict": receipt.get("verdict"),
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
                receipt.get(
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_hash"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery-audit-watch "
                     "delivery audit receipt "
                     "re-derived; unkeyed sha256 is "
                     "consistency not authenticity; ack "
                     "!= fixed, fixture != live, "
                     "deployment requires a host receipt "
                     "this organ cannot issue"}



# ------------------------------------------------------------------


# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit-watch delivery
# audit watch (successor slice, stacked on PR #239): the watch
# seam over the audit-watch delivery-audit-watch delivery
# audit. A current audit receipt (hash-verified, or fresh
# audit-watch delivery-audit-watch delivery receipts
# re-audited with optional prior anchor + audit-watch
# delivery-audit-watch cross-binding) is diffed against the
# caller's previous audit / audit-watch receipt
# (hash-verified before diffing; a tampered previous refuses
# named, never diffs) under sealed thresholds (label,
# ack-rate floor/drop, dead-letter growth, gated finding
# severities; a spec change is named, never silent) into
# closed events baseline/no_change/new_finding/
# finding_resolved/dead_letter_growth/ack_rate_drop/
# fixture_as_live/recovered/rung_down under fixed primary
# precedence. Receipt-only: caller owns previous state, no
# scheduler, persistence or sender; an underivable current
# audit is rung_down carrying the last comparable snapshot,
# never clean. The hash-bound watch receipt re-derives in
# verify (re-watch with previous+current inputs); unkeyed
# sha256 is consistency, never authenticity. Ack is not
# fixed, a fixture is never live, secret/path input refuses
# with no echo, deployed/published always False, and nothing
# is sent, fixed, deployed or published by watching.
# Internal helpers/params abbreviate the slice prefix to
# keep lines bounded; action/kind/receipt names stay full.
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery-"
    "audit-watch/1")
AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down")
_AWDAW_EVENTS = (
    AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS)
_AWDAW_FINDING_SEVERITY = (
    AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY)
_AWDAW_MAX_RECEIPTS = (
    MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS)
_AWDAW_FORMAT = (
    GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT)
_AWDAW_AUDIT_FORMAT = (
    GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT)
_AWDAW_PRECEDENCE = (
    "fixture_as_live", "dead_letter_growth", "new_finding",
    "ack_rate_drop", "rung_down", "recovered",
    "finding_resolved", "baseline", "no_change")
_AWDAW_EVENT_SEVERITY = {
    "fixture_as_live": "critical",
    "dead_letter_growth": "high", "rung_down": "high",
    "ack_rate_drop": "medium", "baseline": "low",
    "finding_resolved": "low", "recovered": "low",
    "no_change": "info"}
_AWDAW_MAX_LABEL = 80
_AWDAW_MAX_DEAD_GROWTH = (
    _AWDAW_MAX_RECEIPTS)
_AWDAW_MAX_FINDING_COUNT = (
    _AWDAW_MAX_RECEIPTS * 64)
_AWDAW_TERMINAL = (
    "acked", "partial", "dead_letter", "failed", "nacked")
_AWDAW_SNAPSHOT_FIELDS = {
    "delivery_audit_watch_delivery_audit_watch_delivery_" \
        "audit_hash", "verdict", "valid",
    "receipts_checked", "attempts_checked", "status_counts",
    "findings_by_code", "severity_counts", "findings_total",
    "dead_letter_count", "acked_count", "ack_rate",
    "fixture_as_live"}
_AWDAW_FIELDS = {
    "kind", "spec", "spec_changed", "previous_hash",
    "previous_spec_hash", "previous_snapshot",
    "previous_rung_down", "snapshot",
    "current_delivery_audit_watch_delivery_audit_watch_delivery_" \
        "audit_receipt", "rung_down",
    "rung_reason", "events", "event_names", "primary_event",
    "alert", "severity", "valid", "digest", "live",
    "deployed", "published", "publish_status", "proof",
    "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"}

# Short internal aliases above; names stay full.


def _audit_watch_delivery_audit_watch_delivery_audit_watch_rate(
        name: str, value: Any,
                               default: float):
    """Sealed ack-rate threshold: a real number 0..1.
    Booleans are not numbers; refused, never clamped."""
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) \
            or not math.isfinite(float(value)) \
            or not 0 <= float(value) <= 1:
        return None, _bad(
            f"{name} must be a number 0..1; booleans are "
            "not numbers, refused never clamped")
    return float(value), None


def _audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
        label: Any, ack_floor: Any,
                               ack_drop: Any,
                               dead_growth: Any,
                               severities: Any):
    """Validate + seal the watch thresholds. Returns
    (sealed_spec, error). The seal binds every threshold, so
    changing one after the fact breaks the spec hash."""
    if label is None:
        label = ""
    if not isinstance(label, str) or len(label.strip()) > \
            _AWDAW_MAX_LABEL:
        return None, _bad(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_label "
            "must be a string "
            f"<= {_AWDAW_MAX_LABEL} chars")
    if _delivery_audit_secret_field(
            label, "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_label") or re.search(
            r"(?i)\b(?:token|password|passwd|secret|"
            r"api[_-]?key|credential)\b", label):
        return None, _bad(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_label "
            "carries a secret "
            "or filesystem path; refused and never echoed")
    floor, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_rate(
        "audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_ack_rate_floor", ack_floor, 0.0)
    if problem:
        return None, problem
    drop, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_rate(
        "audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_ack_rate_drop", ack_drop, 0.2)
    if problem:
        return None, problem
    if dead_growth is None:
        dead_growth = 1
    if isinstance(dead_growth, bool) or not isinstance(
            dead_growth, int) or not 1 <= dead_growth <= \
            _AWDAW_MAX_DEAD_GROWTH:
        return None, _bad(
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_dead_letter_growth must "
            "be an integer 1.."
            f"{_AWDAW_MAX_DEAD_GROWTH} "
            "(refused, never clamped)")
    if severities in (None, ""):
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [part.strip() for part in
                  severities.split(",") if part.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            sev not in AUDIT_SEVERITIES for sev in chosen):
        return None, _bad(
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_finding_severities must "
            "be a duplicate-free subset of "
            f"{list(AUDIT_SEVERITIES)}")
    spec = {
        "label": label.strip(),
        "ack_rate_floor": floor,
        "ack_rate_drop": drop,
        "dead_letter_growth": dead_growth,
        "finding_severities": [
            sev for sev in AUDIT_SEVERITIES if sev in chosen],
    }
    spec["spec_hash"] = _hash(spec)
    return spec, None


def _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot(
        receipt: dict) -> dict:
    """Comparable snapshot of one delivery-audit receipt:
    counts and rates only, no caller free text. ack_rate is
    acked over terminal attempted receipts (acked, partial,
    dead_letter, failed, nacked); planned/suppressed/
    rung_down receipts never inflate or deflate it, and an
    empty denominator is None (unknown), never 0 or 1."""
    by_code: dict[str, int] = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code") in \
                _AWDAW_FINDING_SEVERITY:
            by_code[row["code"]] = \
                by_code.get(row["code"], 0) + 1
    status_counts = dict(receipt.get("status_counts") or {})
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _AWDAW_TERMINAL)
    return {
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            receipt.get("delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_hash"),
        "verdict": receipt.get("verdict"),
        "valid": receipt.get("valid"),
        "receipts_checked": receipt.get("receipts_checked"),
        "attempts_checked": receipt.get("attempts_checked"),
        "status_counts": status_counts,
        "findings_by_code": by_code,
        "severity_counts":
            dict(receipt.get("severity_counts") or {}),
        "findings_total": sum(by_code.values()),
        "dead_letter_count":
            status_counts.get("dead_letter", 0),
        "acked_count": acked,
        "ack_rate": (round(acked / terminal, 6)
                     if terminal else None),
        "fixture_as_live": by_code.get(
            "fixture_as_live", 0) > 0,
    }


def _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot_valid(
        snap: Any) -> bool:
    """Snapshot consistency against the closed finding
    vocabulary: counts, verdict, rates all re-derive."""
    if not isinstance(snap, dict) or set(snap) != \
            _AWDAW_SNAPSHOT_FIELDS:
        return False
    by_code = snap.get("findings_by_code")
    status_counts = snap.get("status_counts")
    if not isinstance(by_code, dict) or not isinstance(
            status_counts, dict):
        return False
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for code, num in by_code.items():
        if code not in _AWDAW_FINDING_SEVERITY \
                or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= \
                _AWDAW_MAX_FINDING_COUNT:
            return False
        sev = _AWDAW_FINDING_SEVERITY
        counts[sev[code]] += num
    if snap.get("severity_counts") != counts or snap.get(
            "findings_total") != sum(counts.values()):
        return False
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if snap.get("verdict") != verdict or snap.get(
            "valid") is not (verdict in ("clean", "warnings")):
        return False
    for status, num in status_counts.items():
        if status not in GALLERY_WATCH_DELIVERY_STATUSES \
                + ("None",) or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= \
                _AWDAW_MAX_RECEIPTS:
            return False
    if snap.get("receipts_checked") != sum(
            status_counts.values()) or not 0 < snap.get(
            "receipts_checked", 0) \
            <= _AWDAW_MAX_RECEIPTS:
        return False
    attempts = snap.get("attempts_checked")
    if isinstance(attempts, bool) or not isinstance(
            attempts, int) or not 0 <= attempts <= \
            _AWDAW_MAX_RECEIPTS * \
            MAX_DELIVERY_TARGETS * MAX_DELIVERY_ATTEMPTS:
        return False
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in
                   _AWDAW_TERMINAL)
    if snap.get("dead_letter_count") != status_counts.get(
            "dead_letter", 0) or snap.get(
            "acked_count") != acked:
        return False
    rate = round(acked / terminal, 6) if terminal else None
    if snap.get("ack_rate") != rate:
        return False
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return False
    digest = snap.get("delivery_audit_watch_delivery_audit_watch_delivery_" \
        "audit_hash")
    return isinstance(digest, str) and re.fullmatch(
        r"[0-9a-f]{64}", digest) is not None


def _audit_watch_delivery_audit_watch_delivery_audit_watch_previous(
        previous: Any):
    """Resolve + hash-verify the caller's previous receipt.
    Accepts a delivery-audit receipt or a previous
    audit-watch receipt (chaining: its carried snapshot is
    the baseline). Returns (previous_or_None, error). A
    tampered previous refuses named, never diffs."""
    if previous in (None, ""):
        return None, None
    if isinstance(previous, dict):
        for key in ("delivery_audit_watch_delivery_audit_watch_delivery_audit_"
            "watch_receipt",
           "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"):
            if isinstance(previous.get(key), dict):
                previous = previous[key]
                break
    previous, problem = _audit_unwrap(
        previous, "previous_audit_watch_delivery_audit_watch_delivery_" \
            "audit_receipt")
    if problem:
        return None, _bad(problem)
    if isinstance(previous, dict) and previous.get(
            "kind") == \
            _AWDAW_FORMAT:
        checked = (
        _audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            previous))
        if checked.get("ok") is False:
            return None, checked
        if not checked.get("valid"):
            return None, _bad(
                "previous audit-watch receipt failed hash "
                "verification ("
                + ",".join(checked.get("findings") or [])
                + "); watch refuses to diff against an "
                "unverified receipt -- re-watch to "
                "re-baseline")
        return {"snapshot": previous.get("snapshot"),
                "previous_hash": previous.get(
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
                "spec_hash": (previous.get("spec") or {}).get(
                    "spec_hash"),
                "rung_down": previous.get(
                    "rung_down") is True}, None
    if not isinstance(previous, dict) or previous.get(
            "kind") != _AWDAW_AUDIT_FORMAT:
        return None, _bad(
          "previous_audit_watch_delivery_audit_watch_delivery_audit_receipt " \
                "must be a "
            f"{_AWDAW_AUDIT_FORMAT} receipt "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit "
            "(or a previous audit-watch receipt to chain), "
            "POST-only")
    checked = _audit_watch_delivery_audit_watch_delivery_audit_verify(
        previous)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
          "previous_audit_watch_delivery_audit_watch_delivery_audit_receipt " \
                "failed hash "
            "verification ("
            + ",".join(checked.get("findings") or [])
            + "); watch refuses to diff against an "
            "unverified receipt -- re-audit to re-baseline")
    snap = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot(
            previous)
    if not \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot_valid(
            snap):
        return None, _bad(
          "previous_audit_watch_delivery_audit_watch_delivery_audit_receipt " \
                "snapshot is "
            "inconsistent with the closed finding "
            "vocabulary; watch refuses to diff against it")
    return {"snapshot": snap,
            "previous_hash": previous.get(
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
            "spec_hash": None, "rung_down": False}, None


def _awdawda_finding_severity(code: str) -> str:
    return _AWDAW_FINDING_SEVERITY[code]


def _audit_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec: dict, prev: Any,
                                 snap: Any,
                                 rung_reason: Any) -> list:
    """Closed event list for one poll, in fixed primary
    precedence. Pure re-derivation from spec + snapshots,
    so verify recomputes it exactly."""
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        row = {"event": name,
               "severity":
                   _AWDAW_EVENT_SEVERITY
                   .get(
                       name, "info")}
        row.update(detail)
        events.append(row)

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=bool(
                 prev and prev.get("snapshot") is not None),
             note="current audit-watch delivery-audit-watch delivery audit " \
                 "underivable or "
                  "unverifiable; comparison not claimed, "
                  "last comparable snapshot carried, "
                  "nothing claimed clean")
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"][
                 "fixture_as_live"],
             note="fixture delivery claimed live; fixture "
                  "is never live delivery")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["verdict"] == "clean" \
                and not snap["fixture_as_live"]:
            emit("recovered",
                 note="previous poll rung-down, delivery "
                      "audit clean again; no baseline was "
                      "carried")
        else:
            emit("baseline", verdict=snap["verdict"],
                 findings_total=snap["findings_total"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return sorted(
            events,
            key=lambda row:
            _AWDAW_PRECEDENCE
            .index(
                row["event"]))
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now = snap["findings_by_code"].get(code, 0)
        if now > was:
            row = {"code": code,
                   "severity": _awdawda_finding_severity(code),
                   "was": was, "now": now}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now < was:
            resolved_codes.append(
                {"code": code,
                 "severity": _awdawda_finding_severity(code),
                 "was": was, "now": now})
    if new_codes:
        severity = AUDIT_SEVERITIES[min(
            AUDIT_SEVERITIES.index(row["severity"])
            for row in new_codes)]
        events.append({
            "event": "new_finding", "severity": severity,
            "findings": new_codes,
            "below_severity": below})
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes,
             note="finding count fell; ack alone never "
                  "resolves a finding")
    dead_was = before["dead_letter_count"]
    dead_now = snap["dead_letter_count"]
    if dead_now - dead_was >= spec["dead_letter_growth"]:
        emit("dead_letter_growth", was=dead_was,
             now=dead_now, growth=dead_now - dead_was,
             threshold=spec["dead_letter_growth"])
    rate_was, rate_now = before["ack_rate"], snap["ack_rate"]
    triggers = []
    if rate_was is not None and rate_now is not None \
            and rate_was > rate_now \
            and rate_was - rate_now >= spec["ack_rate_drop"]:
        triggers.append("drop")
    if rate_now is not None and spec["ack_rate_floor"] > 0 \
            and rate_now < spec["ack_rate_floor"]:
        triggers.append("floor")
    if triggers:
        emit("ack_rate_drop", was=rate_was, now=rate_now,
             triggers=triggers,
             floor=spec["ack_rate_floor"],
             drop_threshold=spec["ack_rate_drop"],
             note="ack rate fell; ack is acknowledgement, "
                  "never a fix")
    if snap["verdict"] == "clean" \
            and not snap["fixture_as_live"] and (
                prev.get("rung_down")
                or before["verdict"] in (
                    "critical", "failed", "warnings")):
        emit("recovered",
             note="audit-watch delivery-audit-watch delivery "
                  "audit verdict clean again and "
                  "fixture claim cleared")
    if not events:
        emit("no_change", verdict=snap["verdict"],
             findings_total=snap["findings_total"],
             below_severity_new=below,
             ack_rate_unknown=rate_now is None
             or rate_was is None,
             note="no gated change at or above the sealed "
                  "thresholds; below-threshold deltas "
                  "named")
    return sorted(
        events,
        key=lambda row:
        _AWDAW_PRECEDENCE
            .index(row["event"]))


def _audit_watch_delivery_audit_watch_delivery_audit_watch_digest(
        primary: str, names: list,
                                 prev: Any, snap: Any,
                                 label: str) -> str:
    before = (prev or {}).get("snapshot") or {}
    return (f"gallery delivery audit-watch delivery audit-watch delivery "
        "audit watch "
        f"[{primary}] "
            f"events={','.join(names)} "
            f"verdict {before.get('verdict') or 'none'}->"
            f"{(snap or {}).get('verdict') or 'rung_down'} "
            f"label={_audit_escape(label)}; "
            "ack!=fixed fixture!=live deployed=false "
            "published=false")


def _audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous: Any = None,
        delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
            Any = None,
        delivery_audit_watch_delivery_audit_watch_delivery_receipts:
            Any = None,
        prior_delivery: Any = None,
        delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """One audit-watch delivery-audit-watch
    delivery-audit poll vs caller-owned previous
    state. Receipt-only: no scheduler, persistence or
    sender; nothing sent, fixed, deployed or published."""
    for name, obj in (
            ("previous_audit_watch_delivery_audit_watch_delivery_" \
                "audit_receipt", previous),
            ("delivery_audit_watch_delivery_audit_watch_delivery_"
                "audit_receipt",
             delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt),
            ("delivery_audit_watch_delivery_audit_watch_delivery_receipts",
             delivery_audit_watch_delivery_audit_watch_delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_delivery_audit_" \
          "watch_receipt", delivery_audit_watch_delivery_audit_watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit-watch delivery-audit-watch delivery "
                "audit watch refuses and "
                "never echoes it")
    if delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
        not in (None, "") and \
            delivery_audit_watch_delivery_audit_watch_delivery_receipts \
                not in (None, ""):
        return _bad(
            "audit-watch delivery-audit-watch delivery "
            "audit watch takes a current "
          "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt " \
                "or fresh "
            "delivery_audit_watch_delivery_audit_watch_delivery_receipts to " \
                "re-audit, not both "
            "(refused, never silently ignored)")
    if delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
        not in (None, "") and (
            prior_delivery not in (None, "")
            or delivery_audit_watch_delivery_audit_watch_receipt \
                not in (None, "")):
        return _bad(
          "prior_delivery/delivery_audit_watch_delivery_audit_watch_receipt " \
                "only apply to a "
         "fresh delivery_audit_watch_delivery_audit_watch_delivery_receipts " \
                "re-audit, not a "
            "supplied delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_receipt (refused, "
            "never silently ignored)")
    spec, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
        label, ack_rate_floor, ack_rate_drop,
        dead_letter_growth, finding_severities)
    if problem:
        return problem
    prev, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_previous(
            previous)
    if problem:
        return problem
    current = None
    snap = None
    rung_reason = None
    if delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
        not in (None, ""):
        current = \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt
        if isinstance(current, dict) and isinstance(
                current.get("delivery_audit_watch_"
                            "delivery_audit_receipt"), dict):
            current = current["delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_receipt"]
        current, unwrap_problem = _audit_unwrap(
            current, "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_receipt")
        if unwrap_problem or not isinstance(current, dict) \
                or current.get("kind") != \
                _AWDAW_AUDIT_FORMAT:
            current = None
            rung_reason = "current_audit_kind_mismatch"
        else:
            checked = \
            _audit_watch_delivery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False:
                current = None
                rung_reason = "current_audit_underivable"
            elif not checked.get("valid"):
                current = None
                rung_reason = \
                    "current_audit_hash_inconsistent"
    elif delivery_audit_watch_delivery_audit_watch_delivery_receipts \
        not in (None, ""):
        audited = _audit_watch_delivery_audit_watch_delivery_audit(
            delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_delivery_audit_watch_receipt)
        if audited.get("ok") is False:
            return audited
        if audited.get("verdict") == "rung_down":
            rung_reason = "no_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_receipts_supplied"
        else:
            current = audited["delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_receipt"]
    else:
        rung_reason = "no_current_audit_supplied"
    if current is not None:
        snap = \
            _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot(
                current)
        if not \
         _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot_valid(
                snap):
            current = None
            snap = None
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _audit_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, snap, rung_reason)
    names = [row["event"] for row in events]
    primary = names[0]
    carried = snap if snap is not None else (
        prev.get("snapshot") if prev else None)
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)]
    valid = rung_reason is None and bool(
        snap and snap["valid"])
    digest = _audit_watch_delivery_audit_watch_delivery_audit_watch_digest(
        primary, names, prev, snap, spec["label"])
    core = {
        "kind": _AWDAW_FORMAT,
        "spec": spec, "spec_changed": spec_changed,
        "previous_hash": (prev["previous_hash"]
                          if prev else None),
        "previous_spec_hash": (prev["spec_hash"]
                               if prev else None),
        "previous_snapshot": (prev.get("snapshot")
                              if prev else None),
        "previous_rung_down": bool(
            prev and prev.get("rung_down")),
        "snapshot": carried,
        "current_delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_receipt": current,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "events": events, "event_names": names,
        "primary_event": primary,
        "alert": alert, "severity": severity,
        "valid": valid, "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "caller-owned receipt-only audit-watch " \
            "delivery-audit-watch " \
            "delivery "
                 "audit watch: previous receipt "
                 "hash-verified, thresholds sealed, "
                 "current audit re-derived or "
                 "hash-verified, no server state, no "
                 "sender called; ack != fixed, fixture "
                 "!= live, nothing deployed/published",
    }
    receipt = {**core, "delivery_audit_watch_delivery_audit_watch_delivery_"
        "audit_watch_hash":
               _hash(core)}
    new_findings = next(
        (row.get("findings") for row in events
         if row["event"] == "new_finding"), [])
    resolved = next(
        (row.get("findings") for row in events
         if row["event"] == "finding_resolved"), [])
    return {"ok": True,
            "action":
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch",
            "status": ("rung_down" if rung_reason
                       else "watching"),
            "valid": valid, "alert": alert,
            "severity": severity,
            "events": events, "event_names": names,
            "primary_event": primary,
            "new_findings": new_findings,
            "resolved_findings": resolved,
            "spec": spec, "spec_changed": spec_changed,
            "snapshot": carried,
            "previous_snapshot": core["previous_snapshot"],
            "previous_hash": core["previous_hash"],
            "current_delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_receipt": current,
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_receipt": receipt,
         "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                receipt["delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_hash"],
            "digest": digest, "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
        audit_watch_delivery_audit_watch_delivery_audit_watch_receipt: Any,
        previous: Any = None,
        delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
            Any = None,
        delivery_audit_watch_delivery_audit_watch_delivery_receipts:
            Any = None,
        prior_delivery: Any = None,
        delivery_audit_watch_delivery_audit_watch_receipt: Any = None,
        label: Any = None, ack_rate_floor: Any = None,
        ack_rate_drop: Any = None,
        dead_letter_growth: Any = None,
        finding_severities: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch receipt: hash, spec seal,
    snapshot consistency, embedded current audit, event
    list recomputed from the bound snapshots + sealed
    thresholds, forged claims refused as findings. When
    previous/current inputs ride along, re-run the whole
    watch and compare hashes. Pure read; a missing receipt
    is a named rung_down."""
    if audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
        in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_"
                          "audit_watch_delivery_"
                          "audit_watch_delivery_"
                          "audit_watch_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_receipt_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no "
                         "audit-watch receipt: rung_down "
                         "named, nothing claimed, sent, "
                         "fixed, deployed or published"}
    receipt = audit_watch_delivery_audit_watch_delivery_audit_watch_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_receipt"),
            dict):
        previous = previous or receipt.get(
            "previous_audit_watch_delivery_audit_watch_delivery_audit_receipt")
        delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt = \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
                or receipt.get(
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")
        delivery_audit_watch_delivery_audit_watch_delivery_receipts = \
            delivery_audit_watch_delivery_audit_watch_delivery_receipts \
                or receipt.get(
            "delivery_audit_watch_delivery_audit_watch_delivery_receipts")
        receipt = receipt["delivery_audit_watch_delivery_audit_watch_"
            "delivery_" \
            "audit_watch_receipt"]
    receipt, problem = _audit_unwrap(
        receipt, "delivery_audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get(
            "kind") != \
            _AWDAW_FORMAT:
        return _bad(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt " \
                "must be a "
            f"{_AWDAW_FORMAT} "
            "from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch (POST-only)")
    field = _delivery_audit_secret_field(
        receipt, "delivery_audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_receipt")
    if field:
        return _bad(
            f"{field} carries a secret or filesystem "
            "path; verify refuses and never echoes it")
    thresholds = (label, ack_rate_floor, ack_rate_drop,
                  dead_letter_growth, finding_severities)
    rerun_inputs = (previous, \
        delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                   delivery_audit_watch_delivery_audit_watch_delivery_receipts)
    if any(value is not None for value in thresholds) \
            and all(value in (None, "")
                    for value in rerun_inputs):
        return _bad(
            "audit_watch_delivery_audit_watch_delivery_audit_watch "
            "thresholds only apply "
            "to verify with previous/current rerun inputs "
            "(refused, never silently ignored)")
    findings: list[str] = []
    if set(receipt) - _AWDAW_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_" \
                "watch_hash"}
    if _hash(core) != receipt.get(
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"):
        findings.append("delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_hash_mismatch")
    spec = receipt.get("spec") or {}
    resealed, problem = \
        _audit_watch_delivery_audit_watch_delivery_audit_watch_spec(
        spec.get("label"), spec.get("ack_rate_floor"),
        spec.get("ack_rate_drop"),
        spec.get("dead_letter_growth"),
        spec.get("finding_severities"))
    if problem or resealed != spec:
        findings.append("spec_seal_mismatch")
        spec = resealed or {
            "label": "", "ack_rate_floor": 0.0,
            "ack_rate_drop": 0.2, "dead_letter_growth": 1,
            "finding_severities": ["critical", "high"],
            "spec_hash": None}
    snap = receipt.get("snapshot")
    if snap is not None and not \
         _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot_valid(
                snap):
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and not \
         _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot_valid(
                prev_snap):
        findings.append("previous_snapshot_inconsistent")
    current = receipt.get("current_delivery_audit_watch_"
                          "delivery_audit_watch_"
                          "delivery_audit_receipt")
    if receipt.get("rung_down") is True:
        if current is not None:
            findings.append("rung_down_current_present")
        if snap != prev_snap:
            findings.append("carried_snapshot_mismatch")
        if not receipt.get("rung_reason"):
            findings.append("rung_reason_missing")
    elif receipt.get("rung_down") is False:
        if receipt.get("rung_reason") is not None:
            findings.append("rung_reason_unexpected")
        if not isinstance(current, dict):
            findings.append("current_audit_receipt_missing")
        else:
            checked = \
            _audit_watch_delivery_audit_watch_delivery_audit_verify(
                    current)
            if checked.get("ok") is False or not checked.get(
                    "valid"):
                findings.append(
                    "current_audit_receipt_unverified")
            elif \
               _audit_watch_delivery_audit_watch_delivery_audit_watch_snapshot(
                    current) != snap:
                findings.append("snapshot_mismatch")
    else:
        findings.append("rung_down_flag_invalid")
    prev = None
    if receipt.get("previous_hash") is not None:
        prev = {"snapshot": prev_snap,
                "previous_hash": receipt["previous_hash"],
                "spec_hash": receipt.get(
                    "previous_spec_hash"),
                "rung_down": receipt.get(
                    "previous_rung_down") is True}
    elif prev_snap is not None or receipt.get(
            "previous_rung_down"):
        findings.append("baseline_previous_mismatch")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec.get("spec_hash"))
    if receipt.get("spec_changed") is not spec_changed:
        findings.append("spec_changed_mismatch")
    current_snap = None if receipt.get("rung_down") else snap
    events = _audit_watch_delivery_audit_watch_delivery_audit_watch_events(
        spec, prev, current_snap,
        receipt.get("rung_reason")
        if receipt.get("rung_down") else None)
    names = [row["event"] for row in events]
    if receipt.get("events") != events:
        findings.append("events_mismatch")
    if receipt.get("event_names") != names:
        findings.append("event_names_mismatch")
    primary = names[0] if names else None
    if receipt.get("primary_event") != primary:
        findings.append("primary_event_mismatch")
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    if receipt.get("alert") is not alert:
        findings.append("alert_mismatch")
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)] if events else "info"
    if receipt.get("severity") != severity:
        findings.append("severity_mismatch")
    valid = receipt.get("rung_down") is False and bool(
        snap and isinstance(snap, dict)
        and snap.get("valid"))
    if receipt.get("valid") is not valid:
        findings.append("valid_flag_mismatch")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _audit_watch_delivery_audit_watch_delivery_audit_watch_digest(
        str(primary), names, prev, current_snap,
        str(spec.get("label") or ""))
    if receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    rewatch_hash = None
    if any(value not in (None, "")
           for value in rerun_inputs):
        again = _audit_watch_delivery_audit_watch_delivery_audit_watch(
            previous,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=\
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=\
            delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery=prior_delivery,
            delivery_audit_watch_delivery_audit_watch_receipt=
                           delivery_audit_watch_delivery_audit_watch_receipt,
            label=(label if label is not None
                   else spec.get("label")),
            ack_rate_floor=(ack_rate_floor
                            if ack_rate_floor is not None
                            else spec.get(
                                "ack_rate_floor")),
            ack_rate_drop=(ack_rate_drop
                           if ack_rate_drop is not None
                           else spec.get("ack_rate_drop")),
            dead_letter_growth=(
                dead_letter_growth
                if dead_letter_growth is not None
                else spec.get("dead_letter_growth")),
            finding_severities=(
                finding_severities
                if finding_severities is not None
                else spec.get("finding_severities")))
        if again.get("ok") is False:
            return again
        rewatch_hash = again["delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_hash"]
        if rewatch_hash != receipt.get(
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"):
            findings.append("rewatch_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_"
                      "audit_watch_delivery_"
                      "audit_watch_verify",
            "valid": not findings, "findings": findings,
            "event_names": receipt.get("event_names"),
            "primary_event": receipt.get("primary_event"),
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_"
                "watch_hash": receipt.get(
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "rewatch_hash": rewatch_hash,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery-audit-watch delivery audit watch " \
                "receipt "
                     "re-derived from bound snapshots + "
                     "sealed thresholds; ack != fixed, "
                     "fixture != live, deployment "
                     "requires a host receipt this organ "
                     "cannot issue"}

# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit-watch delivery
# audit-watch delivery (successor slice, stacked on PR #255):
# the delivery seam over a hash-verified audit-watch
# delivery-audit-watch delivery-audit-watch receipt. The
# watch diffed successive audit-watch delivery-audit-watch
# delivery audits into closed events; this slice delivers
# that watch receipt -- allowlisted channels (webhook/email/
# chat/log/pager) with masked targets hashed into receipts,
# a sealed spec (label, min_severity, max_attempts,
# cooldown_seconds, fixture), strict-bool authorize,
# caller-owned dedupe/cooldown with the standing
# fixture_as_live forged claim exempt (it alarms every
# poll, never deduped away), and hash-chained
# ack/nack/partial/dead-letter attempt receipts. Attempted
# only through a caller-injected sender: there is no
# built-in send, so the tool/endpoint surface plans only
# (named planned/rung_down, never a send claim). A tampered
# or unverifiable watch receipt is rung_down with prior
# state carried, sender not called, and no delivery
# claimed. Ack is not fixed, a fixture sender is never
# live, secret/path input refuses with no echo,
# deployed/published always False, and no scheduler,
# persistence, publish or external-send claim is made by
# the organ itself. The verify action re-derives the
# delivery receipt pure-read (and cross-binds a watch
# receipt when one rides along). Unkeyed sha256 is
# consistency, never authenticity.
# Internal helpers abbreviate the slice prefix to keep
# lines bounded; action/kind/receipt names stay full.
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT = (  # noqa: E501
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery-"
    "audit-watch-delivery/1")
_AWDAWD_FORMAT = (
    GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_FORMAT)  # noqa: E501
_AWDAWD_REASONS = {
    "watch_receipt_unverifiable": ("rung_down",),
    "below_min_severity": ("suppressed",),
    "dedupe_cooldown": ("suppressed",),
    "not_authorized": ("planned",),
    "no_sender_injected": ("rung_down",),
    "fixture_sender_ack_not_live": ("acked", "partial"),
    "attempted_via_injected_sender": (
        "acked", "partial", "dead_letter", "failed"),
}
_AWDAWD_RECEIPT_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_receipt")
_AWDAWD_HASH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_hash")
_AWDAWD_WATCH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_receipt")
_AWDAWD_WATCH_HASH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_hash")
_AWDAWD_DELIVER_ACTION = (
    "gallery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_deliver")
_AWDAWD_VERIFY_ACTION = (
    "gallery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_verify")
_AWDAWD_FIELDS = {
    "kind", "spec", "spec_changed", "prior_delivery_hash",
    "authorized", "fixture", "live", "deployed", "published",
    "publish_status", "delivery_now", "status", "reason",
    "watch_hash", "classification", "dedupe_key",
    "carried_prior_delivery_hash", "forged_dedupe_exempt",
    "attempts", "attempt_chain_hash", "target_statuses",
    "proof", _AWDAWD_HASH_KEY}

_awdaw_watch_verify = (
    _audit_watch_delivery_audit_watch_delivery_audit_watch_verify)


def _awdawd_classify(watch: dict) -> dict:
    """Delivery classification over a verified audit-watch
    delivery-audit-watch delivery-audit-watch receipt:
    closed events, primary under fixed precedence, severity
    re-derived from event severities (new_finding carries
    its gated finding severity), snapshot summary.
    fixture_as_live is the standing forged claim."""
    events = [row for row in watch.get("events") or []
              if isinstance(row, dict)]
    names = [row.get("event") for row in events]
    severities = [row["severity"] for row in events
                  if row.get("severity") in AUDIT_SEVERITIES]
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(name)
        for name in severities)] if severities else "info"
    snap = watch.get("snapshot") or {}
    return {
        "events": names,
        "primary_event": watch.get("primary_event"),
        "alert": watch.get("alert") is True,
        "severity": severity,
        "fixture_as_live": "fixture_as_live" in names,
        "forged_claim": "fixture_as_live" in names,
        "rung_down": watch.get("rung_down") is True,
        "verdict": snap.get("verdict"),
        "findings_total": snap.get("findings_total"),
        "dead_letter_count": snap.get("dead_letter_count"),
        "ack_rate": snap.get("ack_rate"),
        "digest": watch.get("digest"),
    }


def _awdawd_prior(raw: Any):
    """Resolve + hash-verify the caller-owned prior delivery
    receipt for this slice. Returns (receipt_or_None,
    error_or_None); dedupe never trusts an unverified
    prior."""
    if raw in (None, ""):
        return None, None
    if isinstance(raw, dict) and isinstance(
            raw.get(_AWDAWD_RECEIPT_KEY), dict):
        raw = raw[_AWDAWD_RECEIPT_KEY]
    raw, problem = _audit_unwrap(raw, "prior_delivery")
    if problem:
        return None, _bad(problem)
    if not isinstance(raw, dict) \
            or raw.get("kind") != _AWDAWD_FORMAT:
        return None, _bad(
            "prior_delivery must be a "
            f"{_AWDAWD_FORMAT} receipt from "
            f"action={_AWDAWD_DELIVER_ACTION} (POST-only)")
    checked = _awdawd_delivery_verify(raw)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            "prior_delivery failed hash verification ("
            + ",".join(checked.get("findings") or [])
            + "); delivery refuses to dedupe against an "
            "unverified receipt")
    return raw, None


def _awdawd_receipt(core: dict) -> dict:
    return {**core, _AWDAWD_HASH_KEY: _hash(core)}


def _awdawd_out(receipt: dict) -> dict:
    return {"ok": True,
            "action": _AWDAWD_DELIVER_ACTION,
            "status": receipt["status"],
            "reason": receipt.get("reason"),
            "classification": receipt.get("classification"),
            "dedupe_key": receipt.get("dedupe_key"),
            "spec_changed": receipt.get("spec_changed"),
            "attempts": receipt.get("attempts"),
            _AWDAWD_RECEIPT_KEY: receipt,
            _AWDAWD_HASH_KEY: receipt[_AWDAWD_HASH_KEY],
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": receipt["proof"]}



def _awdawd_deliver(watch_receipt: Any,
                    delivery_spec: Any = None,
                    authorize: Any = False,
                    prior_delivery: Any = None,
                    delivery_now: Any = None,
                    sender: Any = None) -> dict[str, Any]:
    """Plan or attempt delivery of one verified audit-watch
    delivery-audit-watch delivery-audit-watch receipt
    through the injected sender only. No sender (the
    tool/endpoint surface) or authorize not exactly True
    means planned/rung_down named, never a send claim."""
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean; truthy "
            "values refuse named, never coerced")
    if delivery_now is not None and (
            isinstance(delivery_now, bool)
            or not isinstance(delivery_now, int)
            or delivery_now < 0):
        return _bad(
            "delivery_now must be a non-negative integer "
            "epoch (caller-owned clock)")
    if sender is not None and not callable(sender):
        return _bad(
            "delivery sender must be a callable injected by "
            "the caller; there is no built-in send")
    for name, obj in (
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_receipt", watch_receipt),
            ("prior_delivery", prior_delivery)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery refuses and never echoes it")
    spec, raw_targets, problem = _delivery_spec(delivery_spec)
    if problem:
        return problem
    prior, problem = _awdawd_prior(prior_delivery)
    if problem:
        return problem
    # Hash-verify the watch receipt before trusting it;
    # tampered/unverifiable is rung_down: delivery not
    # claimed, sender not called, prior state carried.
    watch = watch_receipt
    if isinstance(watch, dict) and isinstance(
            watch.get(_AWDAWD_WATCH_KEY), dict):
        watch = watch[_AWDAWD_WATCH_KEY]
    checked = _awdaw_watch_verify(watch)
    spec_changed = bool(
        prior is not None
        and (prior.get("spec") or {}).get("spec_hash")
        != spec["spec_hash"])
    base = {
        "kind": _AWDAWD_FORMAT,
        "spec": spec,
        "spec_changed": spec_changed,
        "prior_delivery_hash": (
            prior.get(_AWDAWD_HASH_KEY) if prior else None),
        "authorized": authorize,
        "fixture": spec["fixture"],
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "delivery_now": delivery_now,
    }
    if checked.get("ok") is False \
            or not checked.get("valid"):
        findings = checked.get("findings") or [
            str(checked.get("error") or "unverifiable")]
        core = {**base,
                "status": "rung_down",
                "reason": "watch_receipt_unverifiable",
                "watch_hash": (
                    watch.get(_AWDAWD_WATCH_HASH_KEY)
                    if isinstance(watch, dict) else None),
                "classification": None,
                "dedupe_key": None,
                "forged_dedupe_exempt": False,
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: audit-watch delivery-"
                         "audit-watch delivery-audit-watch "
                         "receipt failed hash verification ("
                         + ",".join(findings)
                         + "); delivery not claimed, sender "
                         "not called, prior delivery state "
                         "carried forward; receipt-only, "
                         "no publish"}
        return _awdawd_out(_awdawd_receipt(core))
    watch, _ = _audit_unwrap(
        watch, "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_receipt")
    classification = _awdawd_classify(watch)
    watch_hash = watch.get(_AWDAWD_WATCH_HASH_KEY)
    dedupe_key = _hash({
        "watch_hash": watch_hash,
        "spec_hash": spec["spec_hash"]})
    forged_exempt = classification["forged_claim"]
    base.update({
        "watch_hash": watch_hash,
        "classification": classification,
        "dedupe_key": dedupe_key,
        "forged_dedupe_exempt": forged_exempt,
        "carried_prior_delivery_hash": None,
    })
    # Severity gate (sealed spec threshold).
    if AUDIT_SEVERITIES.index(classification["severity"]) \
            > AUDIT_SEVERITIES.index(spec["min_severity"]):
        core = {**base, "status": "suppressed",
                "reason": "below_min_severity",
                "attempts": [],
                "proof": "suppressed below the sealed "
                         "min_severity gate; sender not "
                         "called; receipt-only, ack != "
                         "fixed, fixture != live"}
        return _awdawd_out(_awdawd_receipt(core))
    # Dedupe/cooldown via caller-owned prior delivery. The
    # standing fixture_as_live forged claim alarms every
    # poll: exempt from suppression, named in the receipt.
    if prior is not None and not forged_exempt \
            and prior.get("dedupe_key") == dedupe_key \
            and prior.get("status") in (
                "acked", "partial", "planned", "attempted"):
        prior_now = prior.get("delivery_now")
        within = (
            delivery_now is None or prior_now is None
            or delivery_now - prior_now
            < spec["cooldown_seconds"])
        if within:
            core = {**base, "status": "suppressed",
                    "reason": "dedupe_cooldown",
                    "attempts": [],
                    "proof": "suppressed by caller-owned "
                             "prior delivery dedupe/"
                             "cooldown; sender not called; "
                             "receipt-only, ack != fixed, "
                             "fixture != live"}
            return _awdawd_out(_awdawd_receipt(core))
    if not authorize:
        core = {**base, "status": "planned",
                "reason": "not_authorized",
                "attempts": [],
                "proof": "planned only: authorize is not "
                         "exactly True, sender not called; "
                         "planned is not attempted is not "
                         "acked; receipt-only, no publish"}
        return _awdawd_out(_awdawd_receipt(core))
    if sender is None:
        core = {**base, "status": "rung_down",
                "reason": "no_sender_injected",
                "attempts": [],
                "carried_prior_delivery_hash":
                    base["prior_delivery_hash"],
                "proof": "rung_down: authorized but no "
                         "sender injected and there is no "
                         "built-in send; delivery not "
                         "claimed, prior state carried; "
                         "receipt-only, no publish"}
        return _awdawd_out(_awdawd_receipt(core))
    # Attempt per target with bounded retry; hash-chained
    # attempt receipts. No sleeping: retry delays are the
    # sealed plan the caller schedules between calls.
    attempts: list = []
    chain = _hash({"dedupe_key": dedupe_key,
                   "prior": base["prior_delivery_hash"]})
    target_status: dict[int, str] = {}
    for idx, target in enumerate(raw_targets):
        status = "failed"
        for attempt_no in range(1, spec["max_attempts"] + 1):
            envelope = {
                "kind": "world-gallery-audit-watch-"
                        "delivery-audit-watch-"
                        "delivery-audit-watch-"
                        "delivery-audit-watch-"
                        "delivery-envelope/1",
                "channel": target["channel"],
                "target_ref": target["target_ref"],
                "label": spec["label"],
                "fixture": spec["fixture"],
                "watch_hash": watch_hash,
                "primary_event":
                    classification["primary_event"],
                "events": classification["events"],
                "severity": classification["severity"],
                "alert": classification["alert"],
                "fixture_as_live":
                    classification["fixture_as_live"],
                "verdict": classification["verdict"],
                "dead_letter_count":
                    classification["dead_letter_count"],
                "ack_rate": classification["ack_rate"],
                "digest": classification["digest"],
                "attempt": attempt_no,
                "dedupe_key": dedupe_key,
                "deployed": False, "published": False,
                "ack_is_not_fixed": True,
            }
            outcome = "failed"
            retryable = True
            ack_ref_hash = None
            try:
                reply = sender(envelope)
            except Exception:
                reply = None
                outcome = "failed"
            if isinstance(reply, dict):
                claimed = reply.get("status")
                if claimed in ("ack", "acked"):
                    outcome = "acked"
                    retryable = False
                elif claimed in ("partial",):
                    outcome = "partial"
                    retryable = False
                elif claimed in ("nack", "nacked"):
                    outcome = "nacked"
                    retryable = reply.get("retryable") is True
                elif claimed in ("fail", "failed"):
                    outcome = "failed"
                    retryable = reply.get("retryable") is not False
                else:
                    outcome = "failed"
                    retryable = False
                if isinstance(reply.get("ack_ref"), str) \
                        and reply["ack_ref"]:
                    ack_ref_hash = _hash(
                        {"ack_ref": reply["ack_ref"]})
            row_core = {
                "target_index": idx,
                "channel": target["channel"],
                "target_hash":
                    spec["targets"][idx]["target_hash"],
                "attempt": attempt_no,
                "outcome": outcome,
                "retryable": retryable,
                "ack_ref_hash": ack_ref_hash,
                "fixture": spec["fixture"],
                "prev_attempt_hash": chain,
            }
            row = {**row_core,
                   "attempt_hash": _hash(row_core)}
            attempts.append(row)
            chain = row["attempt_hash"]
            status = outcome
            if outcome in ("acked", "partial"):
                break
            if not retryable:
                break
        if status in ("failed", "nacked"):
            # Bounded retry exhausted or permanent nack:
            # dead-letter named, never rounded up.
            status = "dead_letter"
        target_status[idx] = status
    statuses = list(target_status.values())
    if all(s == "acked" for s in statuses):
        status = "acked"
    elif any(s in ("acked", "partial") for s in statuses):
        status = "partial"
    elif all(s == "dead_letter" for s in statuses):
        status = "dead_letter"
    else:
        status = "failed"
    core = {**base, "status": status,
            "reason": ("fixture_sender_ack_not_live"
                       if spec["fixture"]
                       and status in ("acked", "partial")
                       else "attempted_via_injected_sender"),
            "attempts": attempts,
            "attempt_chain_hash": chain,
            "target_statuses": [
                {"target_index": idx,
                 "channel": raw_targets[idx]["channel"],
                 "status": target_status[idx]}
                for idx in range(len(raw_targets))],
            "proof": "attempted only through the caller-"
                     "injected sender; ack is the sender's "
                     "claim, ack != fixed, fixture != "
                     "live, live delivery is not verified "
                     "by this organ; deployed/published "
                     "always false, receipt-only, "
                     "no publish"}
    return _awdawd_out(_awdawd_receipt(core))


def _awdawd_delivery_verify(delivery_receipt: Any,
                            watch_receipt: Any = None
                            ) -> dict[str, Any]:
    """Re-derive an audit-watch delivery-audit-watch
    delivery-audit-watch delivery receipt: hash, spec seal,
    attempt hash chain, status/reason consistency,
    classification vocabulary/precedence/severity, forged
    exemption, deployed/published/live False. When the
    watch receipt rides along it is hash-verified and
    cross-bound (watch hash + classification re-derived).
    Pure read; a missing receipt is a named rung_down."""
    if delivery_receipt in (None, ""):
        return {"ok": True,
                "action": _AWDAWD_VERIFY_ACTION,
                "valid": False, "status": "rung_down",
                "findings": [_AWDAWD_RECEIPT_KEY + "_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no receipt: "
                         "rung_down named, nothing claimed, "
                         "sent, fixed, deployed or "
                         "published"}
    receipt = delivery_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get(_AWDAWD_RECEIPT_KEY), dict):
        watch_receipt = watch_receipt or receipt.get(
            _AWDAWD_WATCH_KEY)
        receipt = receipt[_AWDAWD_RECEIPT_KEY]
    receipt, problem = _audit_unwrap(
        receipt, _AWDAWD_RECEIPT_KEY)
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) \
            or receipt.get("kind") != _AWDAWD_FORMAT:
        return _bad(
            f"{_AWDAWD_RECEIPT_KEY} must be a "
            f"{_AWDAWD_FORMAT} from "
            f"action={_AWDAWD_DELIVER_ACTION} (POST-only)")
    for name, obj in (
            (_AWDAWD_RECEIPT_KEY, receipt),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_receipt", watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; verify refuses and never echoes it")
    findings: list[str] = []
    if set(receipt) - _AWDAWD_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != _AWDAWD_HASH_KEY}
    if _hash(core) != receipt.get(_AWDAWD_HASH_KEY):
        findings.append(_AWDAWD_HASH_KEY + "_mismatch")
    spec = receipt.get("spec") or {}
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        findings.append("spec_seal_mismatch")
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        findings.append("spec_targets_invalid")
        targets = []
    for row in targets:
        if not isinstance(row, dict) or row.get("channel") \
                not in GALLERY_WATCH_DELIVERY_CHANNELS:
            findings.append("channel_outside_allowlist")
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", digest):
            findings.append("target_hash_invalid")
            break
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        findings.append("min_severity_outside_vocabulary")
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        findings.append("max_attempts_out_of_bounds")
        max_attempts = MAX_DELIVERY_ATTEMPTS
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        findings.append("cooldown_out_of_bounds")
    if receipt.get("fixture") is not spec.get("fixture"):
        findings.append("fixture_flag_mismatch")
    if not isinstance(receipt.get("authorized"), bool):
        findings.append("authorized_not_strict_bool")
    if not isinstance(receipt.get("spec_changed"), bool):
        findings.append("spec_changed_not_bool")
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        findings.append("status_outside_vocabulary")
    reason = receipt.get("reason")
    if reason not in _AWDAWD_REASONS:
        findings.append("reason_outside_vocabulary")
    elif status not in _AWDAWD_REASONS[reason]:
        findings.append("reason_status_inconsistent")
    if reason == "not_authorized" and \
            receipt.get("authorized") is not False:
        findings.append("not_authorized_but_authorized")
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            receipt.get("authorized") is not True:
        findings.append("attempted_without_authorize")
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        findings.append("fixture_reason_without_fixture")
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            findings.append(
                "classification_on_unverifiable_watch")
        if receipt.get("dedupe_key") is not None:
            findings.append("dedupe_key_on_unverifiable_watch")
        if receipt.get("carried_prior_delivery_hash") != \
                receipt.get("prior_delivery_hash"):
            findings.append("carried_prior_mismatch")
    elif not isinstance(classification, dict):
        findings.append("classification_missing")
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names or any(
                name not in _AWDAW_EVENTS for name in names):
            findings.append("event_outside_vocabulary")
            names = []
        ordered = sorted(
            names,
            key=lambda name:
            _AWDAW_PRECEDENCE.index(name)
            if name in _AWDAW_PRECEDENCE
            else len(_AWDAW_PRECEDENCE))
        if names != ordered or len(set(names)) != len(names):
            findings.append("events_out_of_precedence")
        if classification.get("primary_event") != (
                names[0] if names else None):
            findings.append("primary_event_mismatch")
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            findings.append("alert_mismatch")
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            findings.append("fixture_claim_flag_mismatch")
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            findings.append("forged_exempt_mismatch")
        if classification.get("rung_down") is not (
                "rung_down" in names):
            findings.append("rung_down_flag_mismatch")
        # Severity: closed event severities, except
        # new_finding whose gated severity rides the watch
        # receipt; without it any severity at or above the
        # other events is consistent, never below them.
        fixed = [
            _AWDAW_EVENT_SEVERITY[name] for name in names
            if name in _AWDAW_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            findings.append("severity_outside_vocabulary")
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                findings.append("severity_mismatch")
        elif fixed and AUDIT_SEVERITIES.index(severity) > \
                min(AUDIT_SEVERITIES.index(name)
                    for name in fixed):
            findings.append("severity_below_events")
        if reason == "below_min_severity" and \
                severity in AUDIT_SEVERITIES and \
                spec.get("min_severity") in AUDIT_SEVERITIES \
                and AUDIT_SEVERITIES.index(severity) <= \
                AUDIT_SEVERITIES.index(
                    spec["min_severity"]):
            findings.append("suppressed_above_min_severity")
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) or \
                not re.fullmatch(r"[0-9a-f]{64}", watch_hash):
            findings.append("watch_hash_invalid")
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            findings.append("dedupe_key_mismatch")
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        findings.append("attempts_missing")
        attempts = []
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        findings.append("attempts_on_unattempted_status")
    if status in ("acked", "partial", "dead_letter",
                  "failed") and not attempts:
        findings.append("attempted_status_without_attempts")
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    per_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            findings.append("attempt_row_invalid")
            break
        if row.get("prev_attempt_hash") != chain:
            findings.append("attempt_chain_mismatch")
            break
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            findings.append("attempt_hash_mismatch")
            break
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            findings.append(
                "attempt_outcome_outside_vocabulary")
            break
        idx = row.get("target_index")
        if isinstance(idx, bool) or not isinstance(idx, int) \
                or not 0 <= idx < len(targets):
            findings.append("attempt_target_out_of_range")
            break
        if row.get("channel") != targets[idx].get("channel") \
                or row.get("target_hash") != \
                targets[idx].get("target_hash"):
            findings.append("attempt_target_mismatch")
            break
        if row.get("fixture") is not receipt.get("fixture"):
            findings.append("attempt_fixture_mismatch")
            break
        if not isinstance(row.get("retryable"), bool):
            findings.append("attempt_retryable_not_bool")
            break
        ack_hash = row.get("ack_ref_hash")
        if ack_hash is not None and (
                not isinstance(ack_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    ack_hash)):
            findings.append("ack_ref_hash_invalid")
            break
        per_target.setdefault(idx, []).append(row)
        chain = row["attempt_hash"]
    if attempts and receipt.get("attempt_chain_hash") != chain:
        findings.append("attempt_chain_hash_mismatch")
    for idx, rows in per_target.items():
        if len(rows) > max_attempts or [r.get("attempt")
                                        for r in rows] != \
                list(range(1, len(rows) + 1)):
            findings.append("attempt_sequence_invalid")
            break
        if any(r.get("outcome") in ("acked", "partial")
               for r in rows[:-1]):
            findings.append("attempt_after_terminal_outcome")
            break
    if status in ("acked", "partial", "dead_letter",
                  "failed"):
        derived = []
        for idx in range(len(targets)):
            rows = per_target.get(idx) or []
            if not rows:
                findings.append("target_without_attempts")
                derived.append("failed")
                continue
            last = rows[-1]["outcome"]
            derived.append(
                "dead_letter" if last in ("failed", "nacked")
                else last)
        expected_rows = [
            {"target_index": idx,
             "channel": targets[idx].get("channel"),
             "status": derived[idx]}
            for idx in range(len(targets))]
        if receipt.get("target_statuses") != expected_rows:
            findings.append("target_statuses_mismatch")
        if all(s == "acked" for s in derived):
            expected_status = "acked"
        elif any(s in ("acked", "partial") for s in derived):
            expected_status = "partial"
        elif derived and all(
                s == "dead_letter" for s in derived):
            expected_status = "dead_letter"
        else:
            expected_status = "failed"
        if status != expected_status:
            findings.append("status_inconsistent_with_attempts")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get(_AWDAWD_WATCH_KEY), dict):
            watch = watch[_AWDAWD_WATCH_KEY]
        checked = _awdaw_watch_verify(watch)
        if checked.get("ok") is False:
            return checked
        if not checked.get("valid"):
            findings.append("watch_receipt_unverified")
        else:
            watch, _ = _audit_unwrap(
                watch, "audit_watch_delivery_audit_watch_"
                       "delivery_audit_watch_receipt")
            if watch.get(_AWDAWD_WATCH_HASH_KEY) != \
                    receipt.get("watch_hash"):
                findings.append("watch_hash_mismatch")
            if reason != "watch_receipt_unverifiable" and \
                    _awdawd_classify(watch) != classification:
                findings.append("classification_mismatch")
    return {"ok": True,
            "action": _AWDAWD_VERIFY_ACTION,
            "valid": not findings, "findings": findings,
            "status": status,
            _AWDAWD_HASH_KEY: receipt.get(_AWDAWD_HASH_KEY),
            "watch_hash": receipt.get("watch_hash"),
            "fixture": receipt.get("fixture"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery-audit-watch "
                     "delivery-audit-watch delivery receipt "
                     "re-derived; ack != fixed, fixture "
                     "!= live, unkeyed sha256 is "
                     "consistency not authenticity, "
                     "deployment requires a host receipt "
                     "this organ cannot issue"}


# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit-watch delivery
# audit-watch delivery audit (successor slice, stacked on
# PR #267): read-only audit over a caller-owned sequence of
# audit-watch delivery-audit-watch delivery-audit-watch
# delivery receipts. Delivery, spec-seal and attempt hash
# chains are recomputed; expected envelopes are re-derived
# from the sealed spec + classification (and, when the
# audit-watch delivery-audit-watch delivery-audit-watch
# receipt rides along and hash-verifies, from that watch
# receipt's re-derived classification; raw target refs never
# ride a receipt, so envelopes bind sealed target hashes
# only). Ack/nack/partial/dead-letter completeness is
# checked against the seam status algebra, dedupe/cooldown
# violations are findings with the standing fixture_as_live
# forged claim exempt (it alarms every poll, so suppressing
# one is itself critical), fixture-as-live and ack-as-fixed
# are critical, forged deployed/published is critical,
# secret/path input refuses with no echo, findings are a
# closed vocabulary, and the audit receipt is hash-bound
# with a verify action that re-derives it (re-auditing when
# receipts ride along). Unkeyed sha256 hashes prove
# consistency, never authenticity: a rehashed forgery is
# caught only where re-derivation disagrees, and no hash
# here is a signature. No sender is called, no socket is
# opened, nothing is sent, fixed, deployed or published by
# auditing a delivery.
# Internal helpers abbreviate the slice prefix to keep
# lines bounded; action/kind/receipt names stay full.
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT = (  # noqa: E501
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery-audit-"
    "watch-delivery-audit/1")
MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS = 50  # noqa: E501
AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {  # noqa: E501
    # Critical: claims this organ can never make true.
    "deployed_claim_forged": "critical",
    "published_claim_forged": "critical",
    "publish_status_claim_forged": "critical",
    "live_claim_forged": "critical",
    "fixture_as_live": "critical",
    "ack_as_fixed_claim": "critical",
    "forged_claim_suppressed": "critical",
    "forged_authority_claim": "critical",
    # High: hash-chain / completeness / dedupe breaks.
    "receipt_kind_mismatch": "high",
    "receipt_shape_invalid": "high",
    "delivery_hash_mismatch": "high",
    "spec_seal_mismatch": "high",
    "spec_shape_invalid": "high",
    "channel_outside_allowlist": "high",
    "status_outside_vocabulary": "high",
    "reason_outside_vocabulary": "high",
    "reason_status_inconsistent": "high",
    "attempts_missing": "high",
    "attempt_row_invalid": "high",
    "attempt_hash_mismatch": "high",
    "attempt_chain_mismatch": "high",
    "attempt_chain_hash_mismatch": "high",
    "attempt_outcome_outside_vocabulary": "high",
    "attempt_sequence_gap": "high",
    "attempt_after_terminal": "high",
    "retry_missing": "high",
    "retry_bound_exceeded": "high",
    "attempts_on_unattempted_status": "high",
    "attempted_status_without_attempts": "high",
    "status_inconsistent": "high",
    "target_status_inconsistent": "high",
    "target_missing_attempts": "high",
    "dead_letter_without_exhaustion": "high",
    "envelope_mismatch": "high",
    "dedupe_key_mismatch": "high",
    "classification_mismatch": "high",
    "event_outside_vocabulary": "high",
    "events_out_of_precedence": "high",
    "primary_event_mismatch": "high",
    "alert_mismatch": "high",
    "severity_mismatch": "high",
    "forged_exempt_mismatch": "high",
    "watch_binding_mismatch": "high",
    "watch_receipt_unverifiable": "high",
    "severity_gate_violation": "high",
    "suppressed_without_cause": "high",
    "dedupe_cooldown_violation": "high",
    "prior_chain_break": "high",
    "duplicate_delivery_receipt": "high",
    "fixture_flag_mismatch": "high",
    "authorized_flag_inconsistent": "high",
    # Medium/low: drift that does not forge a claim.
    "unknown_field_present": "medium",
    "spec_changed_unmarked": "medium",
    "delivery_now_regression": "medium",
    "retry_delays_mismatch": "medium",
    "carried_prior_mismatch": "medium",
    "ack_ref_hash_shape_invalid": "low",
}


# Short internal aliases; receipt/action names stay full.
_AWDAWD_AUDIT_FINDING_SEVERITY = (
    AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY)  # noqa: E501
_AWDAWD_AUDIT_MAX_RECEIPTS = (
    MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS)  # noqa: E501


def _awdawd_audit_unwrap_list(
        raw: Any) -> tuple[Any, Any]:
    """Resolve the delivery-audit-watch delivery-
    audit-watch delivery receipts input to a list of
    receipt dicts. Accepts a list, a single receipt, a
    deliver result wrapper, or JSON text of any of
    those. Returns (receipts, error)."""
    raw, problem = _audit_unwrap(
        raw, "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_receipts")
    if problem:
        return None, _bad(problem)
    if raw in (None, ""):
        return [], None
    if isinstance(raw, dict) and isinstance(
            raw.get("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_receipt"), dict):
        raw = [raw["delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_receipt"]]
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return None, _bad(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts must "
            "be an audit-watch delivery-audit-watch "
            "delivery-audit-watch delivery receipt, a "
            "list of them, or their JSON (POST-only)")
    if len(raw) > \
            MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS:  # noqa: E501
        return None, _bad(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts "
            "exceeds "
            f"{MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS}"  # noqa: E501
            " receipts; audit refused named, never "
            "truncated")
    receipts = []
    for row in raw:
        if isinstance(row, dict) and isinstance(
                row.get("delivery_audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_receipt"), dict):
            row = row[
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_receipt"]
        row, problem = _audit_unwrap(
            row, "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_receipts")
        if problem:
            return None, _bad(problem)
        receipts.append(row)
    return receipts, None


def _awdawd_audit_expected_envelopes(
        receipt: dict, classification: Any = None) -> list:
    """Re-derive the expected envelope for every attempt
    row from the sealed spec + classification (the
    hash-verified watch receipt's re-derived classification
    when one rides along, else the receipt's own). Raw
    target_ref is never in a receipt, so the expected
    envelope binds the sealed target_hash instead; the
    envelope hash therefore commits to everything the audit
    can recompute and nothing it must not echo."""
    spec = receipt.get("spec") or {}
    targets = spec.get("targets") or []
    if not isinstance(classification, dict):
        classification = receipt.get("classification") or {}
    envelopes = []
    for row in receipt.get("attempts") or []:
        if not isinstance(row, dict):
            continue
        idx = row.get("target_index")
        sealed = (targets[idx] if isinstance(idx, int)
                  and not isinstance(idx, bool)
                  and 0 <= idx < len(targets)
                  and isinstance(targets[idx], dict)
                  else {})
        core = {
            "kind": "world-gallery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-audit-"
                    "watch-delivery-envelope/1",
            "channel": sealed.get("channel"),
            "target_hash": sealed.get("target_hash"),
            "label": spec.get("label"),
            "fixture": spec.get("fixture"),
            "watch_hash": receipt.get("watch_hash"),
            "primary_event": classification.get(
                "primary_event"),
            "events": classification.get("events"),
            "severity": classification.get("severity"),
            "alert": classification.get("alert"),
            "fixture_as_live": classification.get(
                "fixture_as_live"),
            "verdict": classification.get("verdict"),
            "dead_letter_count": classification.get(
                "dead_letter_count"),
            "ack_rate": classification.get("ack_rate"),
            "digest": classification.get("digest"),
            "attempt": row.get("attempt"),
            "target_index": idx,
            "dedupe_key": receipt.get("dedupe_key"),
            "deployed": False, "published": False,
            "ack_is_not_fixed": True,
        }
        envelopes.append({**core,
                          "envelope_hash": _hash(core)})
    return envelopes


def _awdawd_audit_one(
        receipt: Any, index: int, add) -> dict:
    """Audit one audit-watch delivery-audit-watch
    delivery receipt; returns a
    summary row. ``add(code, detail, index)`` records
    closed findings."""
    summary = {"index": index, "status": None,
               "delivery_hash": None, "attempts": 0,
               "expected_envelopes": []}
    if not isinstance(receipt, dict):
        add("receipt_shape_invalid",
            "audit-watch delivery-audit-watch delivery-"
            "audit-watch delivery receipt is not an "
            "object", index)
        return summary
    summary["status"] = receipt.get("status")
    summary["delivery_hash"] = receipt.get(
        "delivery_audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_hash")
    unknown = sorted(
        set(receipt)
        - _AWDAWD_FIELDS)
    if unknown:
        add("unknown_field_present",
            "delivery receipt carries unknown field(s): "
            + ", ".join(unknown), index)
    if receipt.get("kind") != \
            _AWDAWD_FORMAT:
        add("receipt_kind_mismatch",
            "kind is not "
            f"{_AWDAWD_FORMAT}",
            index)
    # Forged-claim criticals first: no hash recomputation
    # can launder a deployed/published/live/fixed claim,
    # and an unkeyed hash is consistency, not a signature.
    if receipt.get("deployed") is not False:
        add("deployed_claim_forged",
            "receipt claims deployed; this organ never "
            "deploys and an ack is not a host receipt",
            index)
    if receipt.get("published") is not False:
        add("published_claim_forged",
            "receipt claims published; this organ never "
            "publishes and an ack is not a host receipt",
            index)
    if receipt.get("publish_status") != "not_published":
        add("publish_status_claim_forged",
            "publish_status is not not_published", index)
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed"):
        if receipt.get(claim):
            add("forged_authority_claim",
                "receipt claims signed/authenticated/live-"
                "proven authority; unkeyed sha256 is "
                "consistency, never authenticity", index)
            break
    spec = receipt.get("spec")
    if not isinstance(spec, dict):
        add("spec_shape_invalid",
            "sealed delivery spec missing or not an "
            "object", index)
        spec = {}
    fixture = spec.get("fixture")
    if receipt.get("fixture") is not fixture:
        add("fixture_flag_mismatch",
            "receipt fixture flag does not match the "
            "sealed spec fixture flag", index)
    if receipt.get("live") is not False:
        if fixture is True or receipt.get("fixture") \
                is True:
            add("fixture_as_live",
                "fixture delivery claimed live; a fixture "
                "sender ack is never live delivery", index)
        add("live_claim_forged",
            "receipt claims live; this organ cannot "
            "verify live delivery and never claims it",
            index)
    if fixture is True and receipt.get("reason") not in (
            None, "fixture_sender_ack_not_live",
            "attempted_via_injected_sender",
            "not_authorized", "no_sender_injected",
            "below_min_severity", "dedupe_cooldown",
            "watch_receipt_unverifiable"):
        add("fixture_as_live",
            "fixture receipt reason claims a non-fixture "
            "delivery outcome", index)
    # Ack-as-fixed: any fixed/resolved claim riding the
    # receipt (or an envelope asserting ack_is_not_fixed
    # False) is critical; an ack is the sender's claim
    # that a message landed, never that a finding is fixed.
    def _fixed_scan(obj: Any) -> bool:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in _DELIVERY_FIXED_KEYS \
                        and value is True:
                    return True
                if key == "ack_is_not_fixed" \
                        and value is False:
                    return True
                if _fixed_scan(value):
                    return True
        elif isinstance(obj, list):
            return any(_fixed_scan(row) for row in obj)
        return False
    if _fixed_scan(receipt):
        add("ack_as_fixed_claim",
            "receipt claims the finding is fixed/"
            "resolved by delivery; ack != fixed", index)
    # Hash-chain recomputation: delivery hash, spec seal.
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_hash"):
        add("delivery_hash_mismatch",
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_hash does not "
            "recompute from the receipt core", index)
    sealed = {k: v for k, v in spec.items()
              if k != "spec_hash"}
    if spec.get("spec_hash") != _hash(sealed):
        add("spec_seal_mismatch",
            "spec_hash does not recompute from the "
            "sealed spec", index)
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets \
            or len(targets) > MAX_DELIVERY_TARGETS:
        add("spec_shape_invalid",
            "sealed spec targets must be a list of "
            f"1..{MAX_DELIVERY_TARGETS}", index)
        targets = targets if isinstance(targets, list) \
            else []
    for row in targets:
        if not isinstance(row, dict) \
                or row.get("channel") not in \
                GALLERY_WATCH_DELIVERY_CHANNELS:
            add("channel_outside_allowlist",
                "sealed target channel is outside the "
                "allowlist "
                f"{GALLERY_WATCH_DELIVERY_CHANNELS}", index)
            break
        digest = row.get("target_hash")
        if not isinstance(digest, str) or not re.fullmatch(
                "[0-9a-f]{64}", digest):
            add("spec_shape_invalid",
                "sealed target_hash is not a sha256 hex "
                "digest; raw target refs must never ride a "
                "receipt", index)
            break
    max_attempts = spec.get("max_attempts")
    if isinstance(max_attempts, bool) \
            or not isinstance(max_attempts, int) \
            or not 1 <= max_attempts \
            <= MAX_DELIVERY_ATTEMPTS:
        add("spec_shape_invalid",
            "sealed max_attempts outside "
            f"1..{MAX_DELIVERY_ATTEMPTS}", index)
        max_attempts = MAX_DELIVERY_ATTEMPTS
    if spec.get("retry_delays_s") != list(
            _DELIVERY_RETRY_DELAYS_S[:max_attempts]):
        add("retry_delays_mismatch",
            "sealed retry_delays_s does not re-derive "
            "from max_attempts", index)
    cooldown = spec.get("cooldown_seconds")
    if isinstance(cooldown, bool) \
            or not isinstance(cooldown, int) \
            or not 0 <= cooldown \
            <= MAX_DELIVERY_COOLDOWN_S:
        add("spec_shape_invalid",
            "sealed cooldown_seconds outside "
            f"0..{MAX_DELIVERY_COOLDOWN_S}", index)
    if spec.get("min_severity") not in AUDIT_SEVERITIES:
        add("spec_shape_invalid",
            "sealed min_severity outside the severity "
            "vocabulary", index)
    status = receipt.get("status")
    if status not in GALLERY_WATCH_DELIVERY_STATUSES:
        add("status_outside_vocabulary",
            "status outside the closed delivery status "
            "vocabulary", index)
    reason = receipt.get("reason")
    if reason not in \
            _AWDAWD_REASONS:
        add("reason_outside_vocabulary",
            "reason outside the closed delivery reason "
            "vocabulary", index)
    elif status not in \
            _AWDAWD_REASONS[reason]:
        add("reason_status_inconsistent",
            "status does not re-derive from the closed "
            "reason/status algebra", index)
    # Classification: closed events under fixed precedence,
    # alert/severity/forged-exempt re-derived.
    classification = receipt.get("classification")
    if reason == "watch_receipt_unverifiable":
        if classification is not None:
            add("classification_mismatch",
                "unverifiable-watch rung_down carries a "
                "classification it could not have derived", index)
        if receipt.get("dedupe_key") is not None:
            add("dedupe_key_mismatch",
                "unverifiable-watch rung_down carries a "
                "dedupe_key it could not have derived",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                False:
            add("forged_exempt_mismatch",
                "unverifiable-watch rung_down claims the "
                "forged dedupe exemption", index)
        classification = {}
    elif not isinstance(classification, dict):
        add("classification_mismatch",
            "classification missing on a receipt whose "
            "watch verified", index)
        classification = {}
    else:
        names = classification.get("events")
        if not isinstance(names, list) or not names \
                or any(name not in
                       _AWDAW_EVENTS
                       for name in names):
            add("event_outside_vocabulary",
                "classification events outside the closed "
                "audit-watch delivery-audit-watch delivery-"
                "audit-watch event vocabulary",
                index)
            names = [name for name in names
                     if name in
                     _AWDAW_EVENTS] \
                if isinstance(names, list) else []
        ordered = sorted(
            names,
            key=lambda name:
            _AWDAW_PRECEDENCE.index(name))
        if names != ordered \
                or len(set(names)) != len(names):
            add("events_out_of_precedence",
                "classification events are not in fixed "
                "primary precedence order, or repeat",
                index)
        if classification.get("primary_event") != (
                names[0] if names else None):
            add("primary_event_mismatch",
                "primary_event is not the first event under "
                "fixed precedence", index)
        alert = any(name in (
            "fixture_as_live", "dead_letter_growth",
            "new_finding", "ack_rate_drop", "rung_down")
            for name in names)
        if classification.get("alert") is not alert:
            add("alert_mismatch",
                "alert does not re-derive from the "
                "classification events", index)
        fixture_claim = "fixture_as_live" in names
        if classification.get("fixture_as_live") is not \
                fixture_claim or classification.get(
                "forged_claim") is not fixture_claim:
            add("classification_mismatch",
                "fixture_as_live/forged_claim flags do not "
                "match the classification events",
                index)
        if receipt.get("forged_dedupe_exempt") is not \
                fixture_claim:
            add("forged_exempt_mismatch",
                "forged_dedupe_exempt does not match the "
                "standing fixture_as_live forged claim",
                index)
        if classification.get("rung_down") is not (
                "rung_down" in names):
            add("classification_mismatch",
                "rung_down flag does not match the "
                "classification events", index)
        fixed = [_AWDAW_EVENT_SEVERITY[name]
                 for name in names
                 if name in
                 _AWDAW_EVENT_SEVERITY]
        severity = classification.get("severity")
        if severity not in AUDIT_SEVERITIES:
            add("severity_mismatch",
                "classification severity outside the "
                "vocabulary", index)
        elif "new_finding" not in names:
            expected = AUDIT_SEVERITIES[min(
                AUDIT_SEVERITIES.index(name)
                for name in fixed)] if fixed else "info"
            if severity != expected:
                add("severity_mismatch",
                    "classification severity does not re-derive "
                    "from the event severities",
                    index)
        elif fixed and AUDIT_SEVERITIES.index(severity) \
                > min(AUDIT_SEVERITIES.index(name)
                      for name in fixed):
            add("severity_mismatch",
                "classification severity is below the fixed "
                "event severities", index)
        watch_hash = receipt.get("watch_hash")
        if not isinstance(watch_hash, str) \
                or not re.fullmatch("[0-9a-f]{64}",
                                    watch_hash):
            add("watch_binding_mismatch",
                "watch_hash is not a sha256 hex digest "
                "binding the audit-watch delivery-audit-"
                "watch delivery-audit-watch receipt", index)
        elif receipt.get("dedupe_key") != _hash({
                "watch_hash": watch_hash,
                "spec_hash": spec.get("spec_hash")}):
            add("dedupe_key_mismatch",
                "dedupe_key does not re-derive from watch_"
                "hash + spec_hash", index)
    # Attempts: hash chain, sequence, terminal algebra.
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list):
        add("attempts_missing",
            "attempts is not a list", index)
        attempts = []
    summary["attempts"] = len(attempts)
    if status in ("planned", "suppressed", "rung_down") \
            and attempts:
        add("attempts_on_unattempted_status",
            f"status {status} carries attempt rows; the "
            "sender was never called on that path", index)
    if status in ("acked", "partial", "dead_letter",
                  "failed", "nacked", "attempted") \
            and not attempts:
        add("attempted_status_without_attempts",
            f"status {status} carries no attempt rows; "
            "ack/nack completeness cannot be shown",
            index)
    chain = _hash({
        "dedupe_key": receipt.get("dedupe_key"),
        "prior": receipt.get("prior_delivery_hash")})
    by_target: dict[int, list] = {}
    for row in attempts:
        if not isinstance(row, dict):
            add("attempt_row_invalid",
                "attempt row is not an object", index)
            continue
        extra = sorted(set(row) - _DELIVERY_ATTEMPT_FIELDS)
        if extra:
            add("unknown_field_present",
                "attempt row carries unknown field(s): "
                + ", ".join(extra), index)
        if row.get("prev_attempt_hash") != chain:
            add("attempt_chain_mismatch",
                "attempt prev_attempt_hash breaks the hash "
                "chain", index)
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        if _hash(row_core) != row.get("attempt_hash"):
            add("attempt_hash_mismatch",
                "attempt_hash does not recompute from the "
                "attempt row core", index)
        chain = row.get("attempt_hash")
        if row.get("outcome") not in (
                "acked", "partial", "nacked", "failed"):
            add("attempt_outcome_outside_vocabulary",
                "attempt outcome outside acked/partial/"
                "nacked/failed", index)
        if not isinstance(row.get("retryable"), bool):
            add("attempt_row_invalid",
                "attempt retryable is not a strict boolean", index)
        ack_ref_hash = row.get("ack_ref_hash")
        if ack_ref_hash is not None and not (
                isinstance(ack_ref_hash, str)
                and re.fullmatch("[0-9a-f]{64}",
                                 ack_ref_hash)):
            add("ack_ref_hash_shape_invalid",
                "ack_ref_hash is not a sha256 hex digest; "
                "raw ack refs must never ride a receipt", index)
        idx = row.get("target_index")
        if isinstance(idx, bool) \
                or not isinstance(idx, int) \
                or not 0 <= idx < max(len(targets), 1):
            add("attempt_row_invalid",
                "attempt target_index outside the sealed "
                "targets", index)
            continue
        sealed_target = targets[idx] \
            if idx < len(targets) \
            and isinstance(targets[idx], dict) else {}
        if row.get("channel") != sealed_target.get(
                "channel") or row.get("target_hash") != \
                sealed_target.get("target_hash") \
                or row.get("fixture") is not fixture:
            add("envelope_mismatch",
                "attempt row does not match the expected "
                "envelope re-derived from the sealed spec "
                "(channel/target_hash/fixture)",
                index)
        by_target.setdefault(idx, []).append(row)
    if attempts and receipt.get(
            "attempt_chain_hash") != chain:
        add("attempt_chain_hash_mismatch",
            "attempt_chain_hash does not recompute to "
            "the final attempt hash", index)
    summary["expected_envelopes"] = \
        _awdawd_audit_expected_envelopes(
            receipt)
    # Per-target completeness: sequence, retry, terminal.
    derived_target_status: dict[int, str] = {}
    for idx in range(len(targets)):
        rows = by_target.get(idx) or []
        if status in ("acked", "partial", "dead_letter",
                      "failed") and not rows:
            add("target_missing_attempts",
                f"sealed target {idx} has no attempt "
                "rows on an attempted receipt", index)
            continue
        if not rows:
            continue
        numbers = [row.get("attempt") for row in rows]
        if numbers != list(range(1, len(rows) + 1)):
            add("attempt_sequence_gap",
                f"target {idx} attempt numbers are not "
                "1..n in order", index)
        if len(rows) > max_attempts:
            add("retry_bound_exceeded",
                f"target {idx} attempts exceed the "
                "sealed max_attempts bound", index)
        for pos, row in enumerate(rows):
            last = pos == len(rows) - 1
            outcome = row.get("outcome")
            if outcome in ("acked", "partial") \
                    and not last:
                add("attempt_after_terminal",
                    f"target {idx} attempted again "
                    "after a terminal ack/partial", index)
            if outcome in ("nacked", "failed"):
                if row.get("retryable") is True \
                        and len(rows) < max_attempts \
                        and last:
                    add("retry_missing",
                        f"target {idx} ended on a "
                        f"retryable {outcome} before the "
                        "sealed attempt bound with no retry row", index)
                if row.get("retryable") is False \
                        and not last:
                    add("attempt_after_terminal",
                        f"target {idx} attempted again "
                        "after a non-retryable nack/fail",
                        index)
        final = rows[-1]
        target_status = final.get("outcome")
        if target_status in ("failed", "nacked"):
            exhausted = len(rows) >= max_attempts
            if final.get("retryable") is False \
                    or exhausted:
                target_status = "dead_letter"
            else:
                add("dead_letter_without_exhaustion",
                    f"target {idx} ends "
                    f"{final.get("outcome")} retryable "
                    "and unexhausted; neither dead-letter nor "
                    "complete", index)
        derived_target_status[idx] = target_status
    # Overall status algebra, exactly as the seam derives.
    if attempts and derived_target_status:
        statuses = [derived_target_status[idx]
                    for idx in sorted(
                        derived_target_status)]
        if all(s == "acked" for s in statuses):
            derived = "acked"
        elif any(s in ("acked", "partial")
                 for s in statuses):
            derived = "partial"
        elif all(s == "dead_letter" for s in statuses):
            derived = "dead_letter"
        else:
            derived = "failed"
        if status != derived:
            add("status_inconsistent",
                f"status {status!r} does not re-derive "
                f"from per-target outcomes "
                f"({derived!r}); ack/nack/partial/"
                "dead-letter completeness fails", index)
        recorded = receipt.get("target_statuses")
        expected_rows = [
            {"target_index": idx,
             "channel": (targets[idx].get("channel")
                         if idx < len(targets)
                         and isinstance(targets[idx],
                                        dict)
                         else None),
             "status": derived_target_status[idx]}
            for idx in sorted(derived_target_status)]
        if recorded != expected_rows:
            add("target_status_inconsistent",
                "target_statuses do not re-derive from "
                "attempt rows", index)
        if status == "dead_letter" and any(
                s != "dead_letter" for s in statuses):
            add("dead_letter_without_exhaustion",
                "dead_letter claimed while a target is not "
                "dead-lettered", index)
    # Reason / authorize / gate consistency.
    authorized = receipt.get("authorized")
    if not isinstance(authorized, bool):
        add("authorized_flag_inconsistent",
            "authorized is not a strict boolean", index)
    if status == "planned" and (
            authorized is not False
            or reason != "not_authorized"):
        add("authorized_flag_inconsistent",
            "planned receipt was authorized or carries a "
            "non-planned reason", index)
    if attempts and authorized is not True:
        add("authorized_flag_inconsistent",
            "attempt rows exist without strict "
            "authorization", index)
    if reason in ("attempted_via_injected_sender",
                  "fixture_sender_ack_not_live",
                  "no_sender_injected") and \
            authorized is not True:
        add("authorized_flag_inconsistent",
            "attempted/no-sender receipt without strict "
            "authorization", index)
    if reason == "fixture_sender_ack_not_live" and \
            receipt.get("fixture") is not True:
        add("fixture_flag_mismatch",
            "fixture_sender_ack_not_live reason on a non-"
            "fixture receipt", index)
    if isinstance(classification, dict) \
            and classification:
        severity = classification.get("severity")
        min_severity = spec.get("min_severity")
        if severity in AUDIT_SEVERITIES \
                and min_severity in AUDIT_SEVERITIES:
            below = AUDIT_SEVERITIES.index(severity) > \
                AUDIT_SEVERITIES.index(min_severity)
            if below and status not in (
                    "suppressed", "rung_down"):
                add("severity_gate_violation",
                    "delivery proceeded below the sealed min_"
                    "severity gate", index)
            if status == "suppressed" and reason == \
                    "below_min_severity" and not below:
                add("suppressed_without_cause",
                    "suppressed below_min_severity while "
                    "classification severity passes the sealed "
                    "gate", index)
        if classification.get("forged_claim") is True \
                and status == "suppressed" \
                and reason == "dedupe_cooldown":
            add("forged_claim_suppressed",
                "standing fixture_as_live forged claim "
                "suppressed by dedupe/cooldown; forged "
                "claims are exempt and alarm every poll", index)
    if status == "suppressed" and reason not in (
            "below_min_severity", "dedupe_cooldown"):
        add("suppressed_without_cause",
            "suppressed receipt names no suppression "
            "cause", index)
    return summary


def _awdawd_audit(
        delivery_receipts: Any, prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Read-only audit over a caller-owned sequence of
    audit-watch delivery-audit-watch delivery-audit-watch delivery
    receipts. Pure read: no sender
    called, nothing sent/fixed/deployed/published. An
    empty sequence is a named rung_down, never clean."""
    receipts, problem = \
        _awdawd_audit_unwrap_list(
            delivery_receipts)
    if problem:
        return problem
    if not receipts:
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_audit_watch_"
                          "delivery_audit_watch_delivery_audit_watch_"
                          "delivery_audit",
                "valid": False, "status": "rung_down",
                "verdict": "rung_down",
                "findings": [{
                    "code": "delivery_audit_watch_delivery_audit_watch_"
                            "delivery_audit_watch_delivery_receipts_"
                            "missing",
                    "severity": "info",
                    "detail": "no audit-watch delivery-audit-watch "
                              "delivery-audit-watch delivery receipts "
                              "supplied; nothing audited, nothing claimed"}],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read audit-watch delivery-audit-watch "
                         "delivery-audit-watch delivery audit with no "
                         "receipts: rung_down named, nothing sent, "
                         "fixed, deployed or published"}
    # Secret/path refusal, no echo, before any finding can
    # quote caller text back.
    for label, obj in (
            ("delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_receipts",
             receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; audit-watch delivery-audit-watch "
                "delivery-audit-watch delivery audit refuses "
                "and never echoes it")
    anchor = None
    if prior_delivery not in (None, ""):
        anchor, problem = \
            _awdawd_prior(
                prior_delivery)
        if problem:
            return problem
    watch = None
    watch_checked = None
    watch_classification = None
    if watch_receipt not in (None, ""):
        watch = watch_receipt
        if isinstance(watch, dict) and isinstance(
                watch.get("delivery_audit_watch_delivery_audit_watch_"
                          "delivery_audit_watch_receipt"), dict):
            watch = watch["delivery_audit_watch_delivery_audit_watch_"
                          "delivery_audit_watch_receipt"]
        watch, problem = _audit_unwrap(
            watch, "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt")
        if problem:
            return _bad(problem)
        watch_checked = \
            _awdaw_watch_verify(
                watch)
        if isinstance(watch, dict) \
                and watch_checked.get("valid"):
            watch_classification = \
                _awdawd_classify(watch)
    findings: list[dict[str, Any]] = []

    def add(code: str, detail: str, index: int) -> None:
        findings.append({
            "code": code,
            "severity":
                _AWDAWD_AUDIT_FINDING_SEVERITY[code],
            "receipt_index": index, "detail": detail})

    summaries = []
    seen_hashes: dict[Any, int] = {}
    previous = anchor
    for index, receipt in enumerate(receipts):
        summary = \
            _awdawd_audit_one(
                receipt, index, add)
        if watch_classification is not None \
                and isinstance(receipt, dict):
            # Expected envelopes re-derived from the
            # hash-verified watch receipt + sealed spec.
            summary["expected_envelopes"] = \
                _awdawd_audit_expected_envelopes(
                    receipt, watch_classification)
        summaries.append(summary)
        if not isinstance(receipt, dict):
            previous = None
            continue
        delivery_hash = receipt.get(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_hash")
        if delivery_hash in seen_hashes:
            add("duplicate_delivery_receipt",
                "same delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_hash "
                "appears twice in the audited sequence", index)
        seen_hashes[delivery_hash] = index
        # Prior chain: each receipt binds its predecessor.
        if previous is not None and receipt.get(
                "prior_delivery_hash") != previous.get(
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_hash"):
            add("prior_chain_break",
                "prior_delivery_hash does not bind the "
                "preceding receipt in the sequence",
                index)
        if previous is not None:
            prev_spec = (previous.get("spec") or {}).get(
                "spec_hash")
            cur_spec = (receipt.get("spec") or {}).get(
                "spec_hash")
            if receipt.get("prior_delivery_hash") == \
                    previous.get(
                        "delivery_audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_hash") and \
                    receipt.get("spec_changed") is not \
                    bool(prev_spec != cur_spec):
                add("spec_changed_unmarked",
                    "spec_changed does not match the sealed spec "
                    "hash movement from the prior receipt", index)
            prev_now = previous.get("delivery_now")
            cur_now = receipt.get("delivery_now")
            if isinstance(prev_now, int) \
                    and isinstance(cur_now, int) \
                    and cur_now < prev_now:
                add("delivery_now_regression",
                    "delivery_now moves backwards across the "
                    "sequence", index)
            # Dedupe/cooldown across the sequence: a
            # repeat of the same dedupe_key inside
            # cooldown must have been suppressed, unless
            # the standing fixture_as_live claim is
            # forged (exempt: alarms every poll).
            classification = receipt.get(
                "classification") or {}
            forged = classification.get(
                "forged_claim") is True
            same_dedupe = receipt.get("dedupe_key") \
                is not None and receipt.get(
                    "dedupe_key") == previous.get(
                    "dedupe_key")
            cooldown = (receipt.get("spec") or {}).get(
                "cooldown_seconds")
            within = (
                cur_now is None or prev_now is None
                or not isinstance(cooldown, int)
                or cur_now - prev_now < cooldown)
            if same_dedupe and within and not forged \
                    and previous.get("status") in (
                        "acked", "partial", "planned",
                        "attempted") \
                    and receipt.get("status") not in (
                        "suppressed", "rung_down"):
                add("dedupe_cooldown_violation",
                    "same dedupe_key delivered again inside the "
                    "sealed cooldown without suppression (the "
                    "fixture_as_live forged claim is exempt; "
                    "this one is not forged)", index)
            if receipt.get("status") == "suppressed" \
                    and receipt.get("reason") == \
                    "dedupe_cooldown" and not (
                        same_dedupe and within):
                add("suppressed_without_cause",
                    "suppressed dedupe_cooldown but the prior "
                    "receipt does not establish the same dedupe_"
                    "key inside cooldown", index)
        if receipt.get("status") == "rung_down":
            carried = receipt.get(
                "carried_prior_delivery_hash")
            if carried is not None and carried != \
                    receipt.get("prior_delivery_hash"):
                add("carried_prior_mismatch",
                    "rung_down carried prior hash does not match "
                    "prior_delivery_hash",
                    index)
        # Watch cross-binding + expected classification
        # re-derived from the hash-verified watch receipt.
        if watch is not None:
            if not watch_checked.get("valid"):
                if receipt.get("status") != "rung_down":
                    add("watch_receipt_unverifiable",
                        "supplied audit-watch delivery-audit-watch "
                        "delivery-audit-watch receipt fails hash "
                        "verification yet delivery was not rung_down",
                        index)
            else:
                if receipt.get("watch_hash") != \
                        watch.get(
                            "delivery_audit_watch_delivery_audit_watch_"
                            "delivery_audit_watch_hash"):
                    add("watch_binding_mismatch",
                        "receipt watch_hash does not bind the "
                        "supplied audit-watch delivery-audit-watch "
                        "delivery-audit-watch receipt", index)
                if receipt.get("reason") != \
                        "watch_receipt_unverifiable" \
                        and receipt.get(
                            "classification") != \
                        watch_classification:
                    add("classification_mismatch",
                        "classification does not re-derive from the "
                        "supplied hash-verified watch receipt",
                        index)
        previous = receipt
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in findings:
        counts[row["severity"]] += 1
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    valid = verdict in ("clean", "warnings")
    status_counts: dict[str, int] = {}
    for row in summaries:
        key = str(row.get("status"))
        status_counts[key] = status_counts.get(key, 0) + 1
    digest = (
        f"gallery delivery audit-watch delivery "
        f"audit-watch delivery audit-watch "
        f"delivery audit [{verdict}] "
        f"receipts={len(receipts)} "
        f"statuses={",".join(sorted(status_counts))} "
        f"findings critical={counts["critical"]} "
        f"high={counts["high"]} "
        f"medium={counts["medium"]} "
        f"low={counts["low"]} info={counts["info"]}; "
        "ack!=fixed fixture!=live deployed=false "
        "published=false")
    core = {
        "kind":
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT,  # noqa: E501
        "receipts_checked": len(receipts),
        "delivery_hashes": [
            row.get("delivery_hash") for row in summaries],
        "status_counts": status_counts,
        "attempts_checked": sum(
            row.get("attempts") or 0 for row in summaries),
        "expected_envelopes": [
            {"receipt_index": row["index"],
             "envelope_hashes": [
                 env["envelope_hash"]
                 for env in row["expected_envelopes"]]}
            for row in summaries],
        "anchor_delivery_hash": (
            anchor.get(
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_hash")
            if anchor else None),
        "watch_hash": (
            watch.get("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_hash")
            if isinstance(watch, dict) else None),
        "findings": findings,
        "severity_counts": counts,
        "verdict": verdict, "valid": valid,
        "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "read-only recomputation over caller-owned "
                 "audit-watch delivery-audit-watch delivery-"
                 "audit-watch delivery receipts: hash chains, "
                 "expected envelopes from the sealed spec and "
                 "hash-verified watch classification, ack/"
                 "nack/partial/dead-letter completeness, "
                 "dedupe/cooldown with the fixture_as_live "
                 "forged claim exempt; unkeyed sha256 is "
                 "consistency not authenticity; no sender "
                 "called, ack != fixed, fixture != live, "
                 "nothing deployed/published",
    }
    receipt = {**core,
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_hash":
                   _hash(core)}
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit",
            "valid": valid, "verdict": verdict,
            "findings": findings,
            "severity_counts": counts,
            "receipts_checked": len(receipts),
            "status_counts": status_counts,
            "attempts_checked": core["attempts_checked"],
            "expected_envelopes":
                core["expected_envelopes"],
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt":
                receipt,
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_hash":
                receipt[
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_hash"],
            "digest": digest,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _awdawd_audit_verify(
        delivery_audit_receipt: Any,
        delivery_receipts: Any = None,
        prior_delivery: Any = None,
        watch_receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit-watch delivery-audit-watch
    delivery-audit receipt:
    hash, closed finding vocabulary/severities, verdict/
    count consistency, forged-claim fields False. When
    the audited receipts ride along, re-run the audit and
    compare hashes. Pure read; a missing receipt is a
    named rung_down."""
    if delivery_audit_receipt in (None, ""):
        return {"ok": True,
                "action": "gallery_audit_watch_delivery_audit_watch_"
                          "delivery_audit_watch_delivery_audit_watch_"
                          "delivery_audit_verify",
                "valid": False, "status": "rung_down",
                "findings": [
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_receipt_"
                    "missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no audit receipt: "
                         "rung_down named, nothing claimed, sent, "
                         "fixed, deployed or published"}
    receipt = delivery_audit_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get("delivery_audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit_receipt"), dict):
        delivery_receipts = delivery_receipts or \
            receipt.get(
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_receipts")
        receipt = receipt[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt"]
    receipt, problem = _audit_unwrap(
        receipt,
        "delivery_audit_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_receipt")
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) \
            or receipt.get("kind") != \
            GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT:  # noqa: E501
        return _bad(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt "
            "must be a "
            f"{GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT}"  # noqa: E501
            " from action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit (POST-only)")
    for label, obj in (
            ("delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_receipt",
             receipt),
            ("delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_receipts",
             delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_receipt",
             watch_receipt)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, label)
        if field:
            return _bad(
                f"{field} carries a secret or "
                "filesystem path; verify refuses and never "
                "echoes it")
    findings: list[str] = []
    core = {k: v for k, v in receipt.items()
            if k != "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_hash"}
    if _hash(core) != receipt.get(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_hash"):
        findings.append(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_hash_"
            "mismatch")
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for row in receipt.get("findings") or []:
        if not isinstance(row, dict) or row.get("code") \
                not in \
                _AWDAWD_AUDIT_FINDING_SEVERITY:
            findings.append("finding_outside_vocabulary")
            break
        if row.get("severity") != \
                _AWDAWD_AUDIT_FINDING_SEVERITY[row["code"]]:
            findings.append("finding_severity_mismatch")
            break
        counts[row["severity"]] += 1
    if receipt.get("severity_counts") != counts:
        findings.append("severity_counts_mismatch")
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if receipt.get("verdict") != verdict:
        findings.append("verdict_mismatch")
    if receipt.get("valid") is not (
            verdict in ("clean", "warnings")):
        findings.append("valid_flag_mismatch")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if delivery_receipts not in (None, ""):
        rerun = \
            _awdawd_audit(
                delivery_receipts, prior_delivery,
                watch_receipt)
        if rerun.get("ok") is False:
            return rerun
        if rerun.get(
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_hash") != receipt.get(
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_hash"):
            findings.append("reaudit_hash_mismatch")
    return {"ok": True,
            "action": "gallery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_verify",
            "valid": not findings, "findings": findings,
            "verdict": receipt.get("verdict"),
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_hash":
                receipt.get(
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_hash"),
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "audit-watch delivery-audit-watch delivery-"
                     "audit-watch delivery audit receipt re-"
                     "derived; unkeyed sha256 is consistency not "
                     "authenticity; ack != fixed, fixture != "
                     "live, deployment requires a host receipt "
                     "this organ cannot issue"}


# ------------------------------------------------------------------
# Gallery delivery audit-watch delivery audit-watch delivery
# audit-watch delivery audit watch (successor slice, stacked on
# PR #277): the sealed-threshold watch over the PR #277
# read-only delivery audit. A current audit receipt is
# hash-verified (or fresh delivery receipts are re-audited
# through the PR #277 audit), the caller's previous audit /
# audit-watch receipt is hash-verified before any diff (a
# tampered previous refuses named, never diffs), and the
# movement between the two comparable snapshots is classified
# into the closed events baseline / no_change / new_finding /
# finding_resolved / dead_letter_growth / ack_rate_drop /
# fixture_as_live / recovered / rung_down under sealed
# thresholds (label, ack-rate floor/drop, dead-letter growth,
# gated finding severities; a spec change is named, never
# silent). Receipt-only: no scheduler, persistence or sender;
# nothing is sent, fixed, deployed or published. An
# underivable or hash-inconsistent current audit is rung_down
# with the last comparable snapshot carried, never clean.
# Ack is not fixed, a fixture is never live, secret/path
# input refuses with no echo, deployed/published always
# False, and the verify action re-derives the watch receipt
# pure-read (re-watching when previous/current ride along).
# Unkeyed sha256 is consistency, never authenticity.
# Internal helpers abbreviate the slice prefix to keep lines
# bounded; action/kind/receipt names stay full.
# ------------------------------------------------------------------

GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT = (  # noqa: E501
    "world-gallery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch-delivery-audit-"
    "watch-delivery-audit-watch/1")
AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = (  # noqa: E501
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down")
_AWDAWDAW_EVENTS = (
    AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS)  # noqa: E501
_AWDAWDAW_FORMAT = (
    GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_FORMAT)  # noqa: E501
_AWDAWDAW_AUDIT_FORMAT = (
    GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FORMAT)  # noqa: E501
_AWDAWDAW_FINDING_SEVERITY = _AWDAWD_AUDIT_FINDING_SEVERITY
_AWDAWDAW_MAX_RECEIPTS = _AWDAWD_AUDIT_MAX_RECEIPTS
_AWDAWDAW_AUDIT_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_receipt")
_AWDAWDAW_AUDIT_HASH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_hash")
_AWDAWDAW_WATCH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_receipt")
_AWDAWDAW_WATCH_HASH_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_hash")
_AWDAWDAW_PREVIOUS_KEY = (
    "previous_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_receipt")
_AWDAWDAW_WATCH_PARAM_KEY = (
    "audit_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_"
    "audit_watch_receipt")
_AWDAWDAW_RECEIPTS_KEY = (
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_receipts")
_AWDAWDAW_CROSS_WATCH_KEY = (
    "audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_receipt")
_AWDAWDAW_THRESHOLD_PREFIX = (
    "audit_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_"
    "audit_watch_")
_AWDAWDAW_WATCH_ACTION = (
    "gallery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch")
_AWDAWDAW_VERIFY_ACTION = (
    "gallery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_verify")
_AWDAWDAW_PRECEDENCE = (
    "fixture_as_live", "dead_letter_growth", "new_finding",
    "ack_rate_drop", "rung_down", "recovered",
    "finding_resolved", "baseline", "no_change")
_AWDAWDAW_EVENT_SEVERITY = {
    "fixture_as_live": "critical",
    "dead_letter_growth": "high", "rung_down": "high",
    "ack_rate_drop": "medium", "baseline": "low",
    "finding_resolved": "low", "recovered": "low",
    "no_change": "info"}
_AWDAWDAW_MAX_LABEL = 80
_AWDAWDAW_MAX_DEAD_GROWTH = _AWDAWDAW_MAX_RECEIPTS
_AWDAWDAW_MAX_FINDING_COUNT = _AWDAWDAW_MAX_RECEIPTS * 64
_AWDAWDAW_TERMINAL = (
    "acked", "partial", "dead_letter", "failed", "nacked")
_AWDAWDAW_SNAPSHOT_FIELDS = {
    _AWDAWDAW_AUDIT_HASH_KEY, "verdict", "valid",
    "receipts_checked", "attempts_checked", "status_counts",
    "findings_by_code", "severity_counts", "findings_total",
    "dead_letter_count", "acked_count", "ack_rate",
    "fixture_as_live"}
_AWDAWDAW_FIELDS = {
    "kind", "spec", "spec_changed", "previous_hash",
    "previous_spec_hash", "previous_snapshot",
    "previous_rung_down", "snapshot",
    "current_" + _AWDAWDAW_AUDIT_KEY, "rung_down",
    "rung_reason", "events", "event_names", "primary_event",
    "alert", "severity", "valid", "digest", "live",
    "deployed", "published", "publish_status", "proof",
    _AWDAWDAW_WATCH_HASH_KEY}


def _awdawdaw_rate(name: str, value: Any, default: float):
    """Sealed ack-rate threshold: a real number 0..1.
    Booleans are not numbers; refused, never clamped."""
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) \
            or not math.isfinite(float(value)) \
            or not 0 <= float(value) <= 1:
        return None, _bad(
            f"{name} must be a number 0..1; booleans are "
            "not numbers, refused never clamped")
    return float(value), None


def _awdawdaw_spec(label: Any, ack_floor: Any,
                   ack_drop: Any, dead_growth: Any,
                   severities: Any):
    """Validate + seal the watch thresholds. Returns
    (sealed_spec, error). The seal binds every threshold, so
    changing one after the fact breaks the spec hash."""
    prefix = _AWDAWDAW_THRESHOLD_PREFIX
    if label is None:
        label = ""
    if not isinstance(label, str) or len(label.strip()) > \
            _AWDAWDAW_MAX_LABEL:
        return None, _bad(
            f"{prefix}label must be a string "
            f"<= {_AWDAWDAW_MAX_LABEL} chars")
    if _delivery_audit_secret_field(
            label, prefix + "label") or re.search(
            r"(?i)\b(?:token|password|passwd|secret|"
            r"api[_-]?key|credential)\b", label):
        return None, _bad(
            f"{prefix}label carries a secret or "
            "filesystem path; refused and never echoed")
    floor, problem = _awdawdaw_rate(
        prefix + "ack_rate_floor", ack_floor, 0.0)
    if problem:
        return None, problem
    drop, problem = _awdawdaw_rate(
        prefix + "ack_rate_drop", ack_drop, 0.2)
    if problem:
        return None, problem
    if dead_growth is None:
        dead_growth = 1
    if isinstance(dead_growth, bool) or not isinstance(
            dead_growth, int) or not 1 <= dead_growth <= \
            _AWDAWDAW_MAX_DEAD_GROWTH:
        return None, _bad(
            f"{prefix}dead_letter_growth must be an "
            f"integer 1..{_AWDAWDAW_MAX_DEAD_GROWTH} "
            "(refused, never clamped)")
    if severities in (None, ""):
        chosen = ["critical", "high"]
    elif isinstance(severities, str):
        chosen = [part.strip() for part in
                  severities.split(",") if part.strip()]
    elif isinstance(severities, (list, tuple)):
        chosen = list(severities)
    else:
        chosen = []
    if not chosen or len(set(chosen)) != len(chosen) or any(
            sev not in AUDIT_SEVERITIES for sev in chosen):
        return None, _bad(
            f"{prefix}finding_severities must be a "
            "duplicate-free subset of "
            f"{list(AUDIT_SEVERITIES)}")
    spec = {
        "label": label.strip(),
        "ack_rate_floor": floor,
        "ack_rate_drop": drop,
        "dead_letter_growth": dead_growth,
        "finding_severities": [
            sev for sev in AUDIT_SEVERITIES if sev in chosen],
    }
    spec["spec_hash"] = _hash(spec)
    return spec, None


def _awdawdaw_snapshot(receipt: dict) -> dict:
    """Comparable snapshot of one delivery-audit receipt:
    counts and rates only, no caller free text. ack_rate is
    acked over terminal attempted receipts (acked, partial,
    dead_letter, failed, nacked); planned/suppressed/
    rung_down receipts never inflate or deflate it, and an
    empty denominator is None (unknown), never 0 or 1."""
    by_code: dict[str, int] = {}
    for row in receipt.get("findings") or []:
        if isinstance(row, dict) and row.get("code") in \
                _AWDAWDAW_FINDING_SEVERITY:
            by_code[row["code"]] = \
                by_code.get(row["code"], 0) + 1
    status_counts = dict(receipt.get("status_counts") or {})
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in _AWDAWDAW_TERMINAL)
    return {
        _AWDAWDAW_AUDIT_HASH_KEY:
            receipt.get(_AWDAWDAW_AUDIT_HASH_KEY),
        "verdict": receipt.get("verdict"),
        "valid": receipt.get("valid"),
        "receipts_checked": receipt.get("receipts_checked"),
        "attempts_checked": receipt.get("attempts_checked"),
        "status_counts": status_counts,
        "findings_by_code": by_code,
        "severity_counts":
            dict(receipt.get("severity_counts") or {}),
        "findings_total": sum(by_code.values()),
        "dead_letter_count":
            status_counts.get("dead_letter", 0),
        "acked_count": acked,
        "ack_rate": (round(acked / terminal, 6)
                     if terminal else None),
        "fixture_as_live": by_code.get(
            "fixture_as_live", 0) > 0,
    }


def _awdawdaw_snapshot_valid(snap: Any) -> bool:
    """Snapshot consistency against the closed finding
    vocabulary: counts, verdict, rates all re-derive."""
    if not isinstance(snap, dict) or set(snap) != \
            _AWDAWDAW_SNAPSHOT_FIELDS:
        return False
    by_code = snap.get("findings_by_code")
    status_counts = snap.get("status_counts")
    if not isinstance(by_code, dict) or not isinstance(
            status_counts, dict):
        return False
    counts = {sev: 0 for sev in AUDIT_SEVERITIES}
    for code, num in by_code.items():
        if code not in _AWDAWDAW_FINDING_SEVERITY \
                or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= \
                _AWDAWDAW_MAX_FINDING_COUNT:
            return False
        counts[_AWDAWDAW_FINDING_SEVERITY[code]] += num
    if snap.get("severity_counts") != counts or snap.get(
            "findings_total") != sum(counts.values()):
        return False
    if counts["critical"]:
        verdict = "critical"
    elif counts["high"]:
        verdict = "failed"
    elif counts["medium"] or counts["low"]:
        verdict = "warnings"
    else:
        verdict = "clean"
    if snap.get("verdict") != verdict or snap.get(
            "valid") is not (verdict in ("clean", "warnings")):
        return False
    for status, num in status_counts.items():
        if status not in GALLERY_WATCH_DELIVERY_STATUSES \
                + ("None",) or isinstance(num, bool) \
                or not isinstance(num, int) \
                or not 0 < num <= _AWDAWDAW_MAX_RECEIPTS:
            return False
    if snap.get("receipts_checked") != sum(
            status_counts.values()) or not 0 < snap.get(
            "receipts_checked", 0) \
            <= _AWDAWDAW_MAX_RECEIPTS:
        return False
    attempts = snap.get("attempts_checked")
    if isinstance(attempts, bool) or not isinstance(
            attempts, int) or not 0 <= attempts <= \
            _AWDAWDAW_MAX_RECEIPTS * \
            MAX_DELIVERY_TARGETS * MAX_DELIVERY_ATTEMPTS:
        return False
    acked = status_counts.get("acked", 0)
    terminal = sum(status_counts.get(status, 0)
                   for status in _AWDAWDAW_TERMINAL)
    if snap.get("dead_letter_count") != status_counts.get(
            "dead_letter", 0) or snap.get(
            "acked_count") != acked:
        return False
    rate = round(acked / terminal, 6) if terminal else None
    if snap.get("ack_rate") != rate:
        return False
    if snap.get("fixture_as_live") is not (
            by_code.get("fixture_as_live", 0) > 0):
        return False
    digest = snap.get(_AWDAWDAW_AUDIT_HASH_KEY)
    return isinstance(digest, str) and re.fullmatch(
        r"[0-9a-f]{64}", digest) is not None


def _awdawdaw_previous(previous: Any):
    """Resolve + hash-verify the caller's previous receipt.
    Accepts a delivery-audit receipt or a previous
    audit-watch receipt (chaining: its carried snapshot is
    the baseline). Returns (previous_or_None, error). A
    tampered previous refuses named, never diffs."""
    if previous in (None, ""):
        return None, None
    if isinstance(previous, dict):
        for key in (_AWDAWDAW_WATCH_KEY,
                    _AWDAWDAW_AUDIT_KEY):
            if isinstance(previous.get(key), dict):
                previous = previous[key]
                break
    previous, problem = _audit_unwrap(
        previous, _AWDAWDAW_PREVIOUS_KEY)
    if problem:
        return None, _bad(problem)
    if isinstance(previous, dict) and previous.get(
            "kind") == _AWDAWDAW_FORMAT:
        checked = _awdawdaw_verify(previous)
        if checked.get("ok") is False:
            return None, checked
        if not checked.get("valid"):
            return None, _bad(
                "previous audit-watch receipt failed hash "
                "verification ("
                + ",".join(checked.get("findings") or [])
                + "); watch refuses to diff against an "
                "unverified receipt -- re-watch to "
                "re-baseline")
        return {"snapshot": previous.get("snapshot"),
                "previous_hash": previous.get(
                    _AWDAWDAW_WATCH_HASH_KEY),
                "spec_hash": (previous.get("spec") or {}).get(
                    "spec_hash"),
                "rung_down": previous.get(
                    "rung_down") is True}, None
    if not isinstance(previous, dict) or previous.get(
            "kind") != _AWDAWDAW_AUDIT_FORMAT:
        return None, _bad(
            f"{_AWDAWDAW_PREVIOUS_KEY} must be a "
            f"{_AWDAWDAW_AUDIT_FORMAT} receipt from "
            "action=gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit "
            "(or a previous audit-watch receipt to "
            "chain), POST-only")
    checked = _awdawd_audit_verify(previous)
    if checked.get("ok") is False:
        return None, checked
    if not checked.get("valid"):
        return None, _bad(
            f"{_AWDAWDAW_PREVIOUS_KEY} failed hash "
            "verification ("
            + ",".join(checked.get("findings") or [])
            + "); watch refuses to diff against an "
            "unverified receipt -- re-audit to re-baseline")
    snap = _awdawdaw_snapshot(previous)
    if not _awdawdaw_snapshot_valid(snap):
        return None, _bad(
            f"{_AWDAWDAW_PREVIOUS_KEY} snapshot is "
            "inconsistent with the closed finding "
            "vocabulary; watch refuses to diff against it")
    return {"snapshot": snap,
            "previous_hash": previous.get(
                _AWDAWDAW_AUDIT_HASH_KEY),
            "spec_hash": None, "rung_down": False}, None


def _awdawdaw_events(spec: dict, prev: Any, snap: Any,
                     rung_reason: Any) -> list:
    """Closed event list for one poll, in fixed primary
    precedence. Pure re-derivation from spec + snapshots,
    so verify recomputes it exactly."""
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        row = {"event": name,
               "severity":
                   _AWDAWDAW_EVENT_SEVERITY.get(
                       name, "info")}
        row.update(detail)
        events.append(row)

    if rung_reason is not None or snap is None:
        emit("rung_down",
             reason=rung_reason or "no_current_audit",
             comparison_claimed=False,
             carried_snapshot=bool(
                 prev and prev.get("snapshot") is not None),
             note="current delivery audit underivable or "
                  "unverifiable; comparison not claimed, "
                  "last comparable snapshot carried, "
                  "nothing claimed clean")
        return events
    if snap["fixture_as_live"]:
        emit("fixture_as_live",
             count=snap["findings_by_code"][
                 "fixture_as_live"],
             note="fixture delivery claimed live; fixture "
                  "is never live delivery")
    if prev is None or prev.get("snapshot") is None:
        if prev is not None and prev.get("rung_down") \
                and snap["verdict"] == "clean" \
                and not snap["fixture_as_live"]:
            emit("recovered",
                 note="previous poll rung-down, delivery "
                      "audit clean again; no baseline was "
                      "carried")
        else:
            emit("baseline", verdict=snap["verdict"],
                 findings_total=snap["findings_total"],
                 note="first comparable poll; caller owns "
                      "this receipt as previous state")
        return sorted(
            events,
            key=lambda row: _AWDAWDAW_PRECEDENCE.index(
                row["event"]))
    before = prev["snapshot"]
    gated = set(spec["finding_severities"])
    new_codes, resolved_codes, below = [], [], []
    for code in sorted(set(before["findings_by_code"])
                       | set(snap["findings_by_code"])):
        was = before["findings_by_code"].get(code, 0)
        now = snap["findings_by_code"].get(code, 0)
        if now > was:
            row = {"code": code,
                   "severity":
                       _AWDAWDAW_FINDING_SEVERITY[code],
                   "was": was, "now": now}
            (new_codes if row["severity"] in gated
             else below).append(row)
        elif now < was:
            resolved_codes.append(
                {"code": code,
                 "severity":
                     _AWDAWDAW_FINDING_SEVERITY[code],
                 "was": was, "now": now})
    if new_codes:
        severity = AUDIT_SEVERITIES[min(
            AUDIT_SEVERITIES.index(row["severity"])
            for row in new_codes)]
        events.append({
            "event": "new_finding", "severity": severity,
            "findings": new_codes,
            "below_severity": below})
    if resolved_codes:
        emit("finding_resolved", findings=resolved_codes,
             note="finding count fell; ack alone never "
                  "resolves a finding")
    dead_was = before["dead_letter_count"]
    dead_now = snap["dead_letter_count"]
    if dead_now - dead_was >= spec["dead_letter_growth"]:
        emit("dead_letter_growth", was=dead_was,
             now=dead_now, growth=dead_now - dead_was,
             threshold=spec["dead_letter_growth"])
    rate_was, rate_now = before["ack_rate"], snap["ack_rate"]
    triggers = []
    if rate_was is not None and rate_now is not None \
            and rate_was > rate_now \
            and rate_was - rate_now >= spec["ack_rate_drop"]:
        triggers.append("drop")
    if rate_now is not None and spec["ack_rate_floor"] > 0 \
            and rate_now < spec["ack_rate_floor"]:
        triggers.append("floor")
    if triggers:
        emit("ack_rate_drop", was=rate_was, now=rate_now,
             triggers=triggers,
             floor=spec["ack_rate_floor"],
             drop_threshold=spec["ack_rate_drop"],
             note="ack rate fell; ack is acknowledgement, "
                  "never a fix")
    if snap["verdict"] == "clean" \
            and not snap["fixture_as_live"] and (
                prev.get("rung_down")
                or before["verdict"] in (
                    "critical", "failed", "warnings")):
        emit("recovered",
             note="delivery audit verdict clean again and "
                  "fixture claim cleared")
    if not events:
        emit("no_change", verdict=snap["verdict"],
             findings_total=snap["findings_total"],
             below_severity_new=below,
             ack_rate_unknown=rate_now is None
             or rate_was is None,
             note="no gated change at or above the sealed "
                  "thresholds; below-threshold deltas "
                  "named")
    return sorted(
        events,
        key=lambda row: _AWDAWDAW_PRECEDENCE.index(
            row["event"]))


def _awdawdaw_digest(primary: str, names: list, prev: Any,
                     snap: Any, label: str) -> str:
    before = (prev or {}).get("snapshot") or {}
    return (
        "gallery delivery audit-watch delivery "
        "audit-watch delivery audit-watch delivery "
        "audit watch "
        f"[{primary}] events={','.join(names)} "
        f"verdict {before.get('verdict') or 'none'}->"
        f"{(snap or {}).get('verdict') or 'rung_down'} "
        f"label={_audit_escape(label)}; "
        "ack!=fixed fixture!=live deployed=false "
        "published=false")


def _awdawdaw_watch(previous: Any = None,
                    current_audit: Any = None,
                    delivery_receipts: Any = None,
                    prior_delivery: Any = None,
                    cross_watch: Any = None,
                    label: Any = None,
                    ack_rate_floor: Any = None,
                    ack_rate_drop: Any = None,
                    dead_letter_growth: Any = None,
                    finding_severities: Any = None
                    ) -> dict[str, Any]:
    """One delivery-audit poll vs caller-owned previous
    state. Receipt-only: no scheduler, persistence or
    sender; nothing sent, fixed, deployed or published."""
    for name, obj in (
            (_AWDAWDAW_PREVIOUS_KEY, previous),
            (_AWDAWDAW_AUDIT_KEY, current_audit),
            (_AWDAWDAW_RECEIPTS_KEY, delivery_receipts),
            ("prior_delivery", prior_delivery),
            (_AWDAWDAW_CROSS_WATCH_KEY, cross_watch)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; delivery audit watch refuses and "
                "never echoes it")
    if current_audit not in (None, "") and \
            delivery_receipts not in (None, ""):
        return _bad(
            "delivery audit watch takes a current "
            f"{_AWDAWDAW_AUDIT_KEY} or fresh "
            f"{_AWDAWDAW_RECEIPTS_KEY} to re-audit, not "
            "both (refused, never silently ignored)")
    if current_audit not in (None, "") and (
            prior_delivery not in (None, "")
            or cross_watch not in (None, "")):
        return _bad(
            f"prior_delivery/{_AWDAWDAW_CROSS_WATCH_KEY} "
            f"only apply to a fresh {_AWDAWDAW_RECEIPTS_KEY} "
            f"re-audit, not a supplied {_AWDAWDAW_AUDIT_KEY} "
            "(refused, never silently ignored)")
    spec, problem = _awdawdaw_spec(
        label, ack_rate_floor, ack_rate_drop,
        dead_letter_growth, finding_severities)
    if problem:
        return problem
    prev, problem = _awdawdaw_previous(previous)
    if problem:
        return problem
    current = None
    snap = None
    rung_reason = None
    if current_audit not in (None, ""):
        current = current_audit
        if isinstance(current, dict) and isinstance(
                current.get(_AWDAWDAW_AUDIT_KEY), dict):
            current = current[_AWDAWDAW_AUDIT_KEY]
        current, unwrap_problem = _audit_unwrap(
            current, _AWDAWDAW_AUDIT_KEY)
        if unwrap_problem or not isinstance(current, dict) \
                or current.get("kind") != \
                _AWDAWDAW_AUDIT_FORMAT:
            current = None
            rung_reason = "current_audit_kind_mismatch"
        else:
            checked = _awdawd_audit_verify(current)
            if checked.get("ok") is False:
                current = None
                rung_reason = "current_audit_underivable"
            elif not checked.get("valid"):
                current = None
                rung_reason = \
                    "current_audit_hash_inconsistent"
    elif delivery_receipts not in (None, ""):
        audited = _awdawd_audit(
            delivery_receipts, prior_delivery, cross_watch)
        if audited.get("ok") is False:
            return audited
        if audited.get("verdict") == "rung_down":
            rung_reason = (
                "no_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_receipts_supplied")
        else:
            current = audited[_AWDAWDAW_AUDIT_KEY]
    else:
        rung_reason = "no_current_audit_supplied"
    if current is not None:
        snap = _awdawdaw_snapshot(current)
        if not _awdawdaw_snapshot_valid(snap):
            current = None
            snap = None
            rung_reason = "current_audit_snapshot_inconsistent"
    events = _awdawdaw_events(spec, prev, snap, rung_reason)
    names = [row["event"] for row in events]
    primary = names[0]
    carried = snap if snap is not None else (
        prev.get("snapshot") if prev else None)
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec["spec_hash"])
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)]
    valid = rung_reason is None and bool(
        snap and snap["valid"])
    digest = _awdawdaw_digest(
        primary, names, prev, snap, spec["label"])
    core = {
        "kind": _AWDAWDAW_FORMAT,
        "spec": spec, "spec_changed": spec_changed,
        "previous_hash": (prev["previous_hash"]
                          if prev else None),
        "previous_spec_hash": (prev["spec_hash"]
                               if prev else None),
        "previous_snapshot": (prev.get("snapshot")
                              if prev else None),
        "previous_rung_down": bool(
            prev and prev.get("rung_down")),
        "snapshot": carried,
        "current_" + _AWDAWDAW_AUDIT_KEY: current,
        "rung_down": rung_reason is not None,
        "rung_reason": rung_reason,
        "events": events, "event_names": names,
        "primary_event": primary,
        "alert": alert, "severity": severity,
        "valid": valid, "digest": digest,
        "live": False,
        "deployed": False, "published": False,
        "publish_status": "not_published",
        "proof": "caller-owned receipt-only delivery "
                 "audit watch: previous receipt "
                 "hash-verified before diff, thresholds "
                 "sealed, current audit hash-verified or "
                 "re-audited from fresh delivery "
                 "receipts, no server state, no sender "
                 "called; ack != fixed, fixture != live, "
                 "nothing deployed/published; unkeyed "
                 "sha256 is consistency not authenticity",
    }
    receipt = {**core, _AWDAWDAW_WATCH_HASH_KEY: _hash(core)}
    new_findings = next(
        (row.get("findings") for row in events
         if row["event"] == "new_finding"), [])
    resolved = next(
        (row.get("findings") for row in events
         if row["event"] == "finding_resolved"), [])
    return {"ok": True,
            "action": _AWDAWDAW_WATCH_ACTION,
            "status": ("rung_down" if rung_reason
                       else "watching"),
            "valid": valid, "alert": alert,
            "severity": severity,
            "events": events, "event_names": names,
            "primary_event": primary,
            "new_findings": new_findings,
            "resolved_findings": resolved,
            "spec": spec, "spec_changed": spec_changed,
            "snapshot": carried,
            "previous_snapshot": core["previous_snapshot"],
            "previous_hash": core["previous_hash"],
            "current_" + _AWDAWDAW_AUDIT_KEY: current,
            _AWDAWDAW_WATCH_KEY: receipt,
            _AWDAWDAW_WATCH_HASH_KEY:
                receipt[_AWDAWDAW_WATCH_HASH_KEY],
            "digest": digest, "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": core["proof"]}


def _awdawdaw_verify(watch_receipt: Any,
                     previous: Any = None,
                     current_audit: Any = None,
                     delivery_receipts: Any = None,
                     prior_delivery: Any = None,
                     cross_watch: Any = None,
                     label: Any = None,
                     ack_rate_floor: Any = None,
                     ack_rate_drop: Any = None,
                     dead_letter_growth: Any = None,
                     finding_severities: Any = None
                     ) -> dict[str, Any]:
    """Re-derive an audit-watch receipt: hash, spec seal,
    snapshot consistency, embedded current audit, event
    list recomputed from the bound snapshots + sealed
    thresholds, forged claims refused as findings. When
    previous/current inputs ride along, re-run the whole
    watch and compare hashes. Pure read; a missing receipt
    is a named rung_down."""
    if watch_receipt in (None, ""):
        return {"ok": True,
                "action": _AWDAWDAW_VERIFY_ACTION,
                "valid": False, "status": "rung_down",
                "findings": [
                    _AWDAWDAW_WATCH_KEY + "_missing"],
                "live": False,
                "deployed": False, "published": False,
                "publish_status": "not_published",
                "proof": "pure-read verify with no "
                         "audit-watch receipt: rung_down "
                         "named, nothing claimed, sent, "
                         "fixed, deployed or published"}
    receipt = watch_receipt
    if isinstance(receipt, dict) and isinstance(
            receipt.get(_AWDAWDAW_WATCH_KEY), dict):
        previous = previous or receipt.get(
            _AWDAWDAW_PREVIOUS_KEY)
        current_audit = current_audit or receipt.get(
            _AWDAWDAW_AUDIT_KEY)
        delivery_receipts = delivery_receipts or \
            receipt.get(_AWDAWDAW_RECEIPTS_KEY)
        receipt = receipt[_AWDAWDAW_WATCH_KEY]
    receipt, problem = _audit_unwrap(
        receipt, _AWDAWDAW_WATCH_KEY)
    if problem:
        return _bad(problem)
    if not isinstance(receipt, dict) or receipt.get(
            "kind") != _AWDAWDAW_FORMAT:
        return _bad(
            f"{_AWDAWDAW_WATCH_PARAM_KEY} must be a "
            f"{_AWDAWDAW_FORMAT} from "
            f"action={_AWDAWDAW_WATCH_ACTION} (POST-only)")
    for name, obj in (
            (_AWDAWDAW_WATCH_KEY, receipt),
            (_AWDAWDAW_PREVIOUS_KEY, previous),
            (_AWDAWDAW_AUDIT_KEY, current_audit),
            (_AWDAWDAW_RECEIPTS_KEY, delivery_receipts),
            ("prior_delivery", prior_delivery),
            (_AWDAWDAW_CROSS_WATCH_KEY, cross_watch)):
        if obj in (None, ""):
            continue
        field = _delivery_audit_secret_field(obj, name)
        if field:
            return _bad(
                f"{field} carries a secret or filesystem "
                "path; verify refuses and never echoes it")
    thresholds = (label, ack_rate_floor, ack_rate_drop,
                  dead_letter_growth, finding_severities)
    rerun_inputs = (previous, current_audit,
                    delivery_receipts)
    if any(value is not None for value in thresholds) \
            and all(value in (None, "")
                    for value in rerun_inputs):
        return _bad(
            "delivery audit watch thresholds only apply "
            "to verify with previous/current rerun inputs "
            "(refused, never silently ignored)")
    findings: list[str] = []
    if set(receipt) - _AWDAWDAW_FIELDS:
        findings.append("unknown_field_present")
    for claim in ("signed", "authenticated", "signature",
                  "live_delivery_proven",
                  "authority_granted",
                  "external_send_claimed", "fixed",
                  "ack_fixed", "remediated"):
        if receipt.get(claim):
            findings.append("forged_authority_claim")
            break
    core = {k: v for k, v in receipt.items()
            if k != _AWDAWDAW_WATCH_HASH_KEY}
    if _hash(core) != receipt.get(_AWDAWDAW_WATCH_HASH_KEY):
        findings.append(
            _AWDAWDAW_WATCH_HASH_KEY + "_mismatch")
    spec = receipt.get("spec") or {}
    resealed, problem = _awdawdaw_spec(
        spec.get("label"), spec.get("ack_rate_floor"),
        spec.get("ack_rate_drop"),
        spec.get("dead_letter_growth"),
        spec.get("finding_severities"))
    if problem or resealed != spec:
        findings.append("spec_seal_mismatch")
        spec = resealed or {
            "label": "", "ack_rate_floor": 0.0,
            "ack_rate_drop": 0.2, "dead_letter_growth": 1,
            "finding_severities": ["critical", "high"],
            "spec_hash": None}
    snap = receipt.get("snapshot")
    if snap is not None and not \
            _awdawdaw_snapshot_valid(snap):
        findings.append("snapshot_inconsistent")
    prev_snap = receipt.get("previous_snapshot")
    if prev_snap is not None and not \
            _awdawdaw_snapshot_valid(prev_snap):
        findings.append("previous_snapshot_inconsistent")
    current = receipt.get("current_" + _AWDAWDAW_AUDIT_KEY)
    if receipt.get("rung_down") is True:
        if current is not None:
            findings.append("rung_down_current_present")
        if snap != prev_snap:
            findings.append("carried_snapshot_mismatch")
        if not receipt.get("rung_reason"):
            findings.append("rung_reason_missing")
    elif receipt.get("rung_down") is False:
        if receipt.get("rung_reason") is not None:
            findings.append("rung_reason_unexpected")
        if not isinstance(current, dict):
            findings.append("current_audit_receipt_missing")
        else:
            checked = _awdawd_audit_verify(current)
            if checked.get("ok") is False or not checked.get(
                    "valid"):
                findings.append(
                    "current_audit_receipt_unverified")
            elif _awdawdaw_snapshot(current) != snap:
                findings.append("snapshot_mismatch")
    else:
        findings.append("rung_down_flag_invalid")
    prev = None
    if receipt.get("previous_hash") is not None:
        prev = {"snapshot": prev_snap,
                "previous_hash": receipt["previous_hash"],
                "spec_hash": receipt.get(
                    "previous_spec_hash"),
                "rung_down": receipt.get(
                    "previous_rung_down") is True}
    elif prev_snap is not None or receipt.get(
            "previous_rung_down"):
        findings.append("baseline_previous_mismatch")
    spec_changed = bool(
        prev is not None and prev.get("spec_hash")
        and prev["spec_hash"] != spec.get("spec_hash"))
    if receipt.get("spec_changed") is not spec_changed:
        findings.append("spec_changed_mismatch")
    current_snap = None if receipt.get("rung_down") else snap
    events = _awdawdaw_events(
        spec, prev, current_snap,
        receipt.get("rung_reason")
        if receipt.get("rung_down") else None)
    names = [row["event"] for row in events]
    if receipt.get("events") != events:
        findings.append("events_mismatch")
    if receipt.get("event_names") != names:
        findings.append("event_names_mismatch")
    primary = names[0] if names else None
    if receipt.get("primary_event") != primary:
        findings.append("primary_event_mismatch")
    alert = any(name in (
        "fixture_as_live", "dead_letter_growth",
        "new_finding", "ack_rate_drop", "rung_down")
        for name in names)
    if receipt.get("alert") is not alert:
        findings.append("alert_mismatch")
    severity = AUDIT_SEVERITIES[min(
        AUDIT_SEVERITIES.index(row["severity"])
        for row in events)] if events else "info"
    if receipt.get("severity") != severity:
        findings.append("severity_mismatch")
    valid = receipt.get("rung_down") is False and bool(
        snap and isinstance(snap, dict)
        and snap.get("valid"))
    if receipt.get("valid") is not valid:
        findings.append("valid_flag_mismatch")
    if receipt.get("live") is not False:
        findings.append("live_claim_forged")
    if receipt.get("deployed") is not False:
        findings.append("deployed_claim_forged")
    if receipt.get("published") is not False:
        findings.append("published_claim_forged")
    if receipt.get("publish_status") != "not_published":
        findings.append("publish_status_claim_forged")
    digest = _awdawdaw_digest(
        str(primary), names, prev, current_snap,
        str(spec.get("label") or ""))
    if receipt.get("digest") != digest:
        findings.append("digest_mismatch")
    rewatch_hash = None
    if any(value not in (None, "")
           for value in rerun_inputs):
        again = _awdawdaw_watch(
            previous, current_audit=current_audit,
            delivery_receipts=delivery_receipts,
            prior_delivery=prior_delivery,
            cross_watch=cross_watch,
            label=(label if label is not None
                   else spec.get("label")),
            ack_rate_floor=(ack_rate_floor
                            if ack_rate_floor is not None
                            else spec.get("ack_rate_floor")),
            ack_rate_drop=(ack_rate_drop
                           if ack_rate_drop is not None
                           else spec.get("ack_rate_drop")),
            dead_letter_growth=(
                dead_letter_growth
                if dead_letter_growth is not None
                else spec.get("dead_letter_growth")),
            finding_severities=(
                finding_severities
                if finding_severities is not None
                else spec.get("finding_severities")))
        if again.get("ok") is False:
            return again
        rewatch_hash = again[_AWDAWDAW_WATCH_HASH_KEY]
        if rewatch_hash != receipt.get(
                _AWDAWDAW_WATCH_HASH_KEY):
            findings.append("rewatch_hash_mismatch")
    return {"ok": True,
            "action": _AWDAWDAW_VERIFY_ACTION,
            "valid": not findings, "findings": findings,
            "event_names": receipt.get("event_names"),
            "primary_event": receipt.get("primary_event"),
            _AWDAWDAW_WATCH_HASH_KEY: receipt.get(
                _AWDAWDAW_WATCH_HASH_KEY),
            "rewatch_hash": rewatch_hash,
            "live": False,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": "delivery audit watch receipt "
                     "re-derived from bound snapshots + "
                     "sealed thresholds; ack != fixed, "
                     "fixture != live, deployment "
                     "requires a host receipt this organ "
                     "cannot issue; unkeyed sha256 is "
                     "consistency not authenticity"}


# ------------------------------------------------------------------

def _run_gallery(animate_one, formats, *, poster_index,
                 thumbnail_width, thumbnail_height, title,
                 fps, pixel_width, pixel_height):
    """Export every requested format from one frame chain.

    ``animate_one(fmt)`` runs the existing animate path for
    that container; chain hashes must agree across formats or
    the gallery refuses rather than binding unlike animations.
    """
    entries: list[dict[str, Any]] = []
    total_bytes = 0
    chain_hash = None
    scene_hash = None
    world_id = None
    frame_count = None
    png_out = None
    for fmt in formats:
        out = animate_one(fmt)
        if out.get("ok"):
            if chain_hash is None:
                chain_hash = out.get("chain_hash")
                frame_count = out.get("frame_count")
                receipt = out.get("receipt") or {}
                scene_hash = receipt.get("scene_hash")
                world_id = out.get("world_id")
            elif out.get("chain_hash") != chain_hash:
                return _bad(
                    "gallery formats disagree on frame chain "
                    f"hash ({fmt} chain differs); refusing to "
                    "bind unlike animations in one manifest")
            if fmt == "png_sequence":
                png_out = out
        entry = _gallery_entry(fmt, out)
        if entry["exported"]:
            size = int(entry.get("bytes") or 0)
            if total_bytes + size > MAX_GALLERY_BYTES:
                entry = {
                    "format": fmt, "status": "refused",
                    "exported": False,
                    "error_kind": "gallery_byte_budget",
                    "error": (
                        f"gallery byte budget "
                        f"{MAX_GALLERY_BYTES} would be exceeded "
                        f"by {fmt} ({size} bytes after "
                        f"{total_bytes}); entry withheld, "
                        "never truncated -- request fewer "
                        "formats or smaller dimensions"),
                    "bytes": size, "sha256": entry.get("sha256")}
            else:
                total_bytes += size
        entries.append(entry)
    if chain_hash is None:
        return _bad(
            "no gallery format exported; every requested "
            "format was refused (see per-format provision/"
            "budget reasons by exporting singly) -- no empty "
            "gallery manifest is issued")
    if png_out is None:
        png_out = animate_one("png_sequence")
        if png_out.get("ok") is False:
            return png_out
        if png_out.get("chain_hash") != chain_hash:
            return _bad("poster frame chain differs from "
                        "gallery chain; refusing")
    frames = (png_out.get("export") or {}).get("frames") or []
    if not frames:
        return _bad("poster frame unavailable: png_sequence "
                    "export carried no frames")
    index = frame_count // 2 if poster_index == -1 \
        else poster_index
    if not 0 <= index < len(frames):
        return _bad(
            f"poster_index must be 0..{len(frames) - 1} "
            f"(or -1 for the middle frame), got {poster_index}")
    frame = frames[index]
    poster_blob = base64.b64decode(frame["data_base64"])
    if hashlib.sha256(poster_blob).hexdigest() \
            != frame["sha256"]:
        return _bad("poster frame hash mismatch; refusing")
    poster = {"index": index, "media_type": "image/png",
              "encoding": "base64",
              "data_base64": frame["data_base64"],
              "bytes": frame["bytes"],
              "sha256": frame["sha256"],
              "width": frame["width"],
              "height": frame["height"],
              "frame_hash": frame.get("frame_hash"),
              "chain_hash": frame.get("chain_hash"),
              "raster_sha256": frame.get("raster_sha256")}
    if thumbnail_width > poster["width"] \
            or thumbnail_height > poster["height"]:
        return _bad(
            f"thumbnail {thumbnail_width}x{thumbnail_height} "
            f"would upscale the {poster['width']}x"
            f"{poster['height']} poster; thumbnails only "
            "downscale (refused, never clamped)")
    thumbnail = _thumbnail_png(poster_blob, thumbnail_width,
                               thumbnail_height)
    if thumbnail is None:
        return _bad("thumbnail derivation failed: poster PNG "
                    "is not a filter-0 RGB24 PNG this organ "
                    "encoded")
    exported = [e["format"] for e in entries if e["exported"]]
    unavailable = [e["format"] for e in entries
                   if not e["exported"]]
    manifest: dict[str, Any] = {
        "kind": "world-export-gallery/1",
        "scene_hash": scene_hash, "world_id": world_id,
        "chain_hash": chain_hash,
        "frame_count": frame_count, "fps": fps,
        "dimensions": [pixel_width, pixel_height],
        "entries": entries,
        "exported_formats": exported,
        "unavailable_formats": unavailable,
        "total_export_bytes": total_bytes,
        "gallery_byte_budget": MAX_GALLERY_BYTES,
        "poster": poster, "thumbnail": thumbnail,
        "proof": "local-deterministic-simulation; every "
                 "exported container hash-bound to one frame "
                 "chain, unavailable formats named with "
                 "their provision/budget reason",
    }
    manifest["manifest_hash"] = _hash(_manifest_core(manifest))
    packet = _publish_packet(manifest, title)
    return {"ok": True, "action": "gallery",
            "gallery_manifest": manifest,
            "manifest_hash": manifest["manifest_hash"],
            "entries": entries,
            "exported_formats": exported,
            "unavailable_formats": unavailable,
            "poster": poster, "thumbnail": thumbnail,
            "publish_packet": packet,
            "packet_hash": packet["packet_hash"],
            "chain_hash": chain_hash,
            "frame_count": frame_count, "fps": fps,
            "dimensions": [pixel_width, pixel_height],
            "total_export_bytes": total_bytes,
            "deployed": False, "published": False,
            "publish_status": "not_published",
            "proof": manifest["proof"]}


def parse_ask(text: str) -> dict[str, Any]:
    if not isinstance(text, str):
        return _bad("ask text must be a string")
    t = " ".join(text.strip().split())
    if not t:
        return _bad("ask text must not be empty")
    if len(t) > MAX_ASK_CHARS:
        return _bad(f"ask text exceeds {MAX_ASK_CHARS} chars")
    low = t.lower()
    if low in ("describe world kernel", "world kernel contracts",
               "what can world render do"):
        return {"action": "describe"}
    if (low.startswith(("watch ", "monitor ",
                        "verify watch", "verify monitor"))
            or re.search(r"\bwatch gallery\b", low)) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery audit watch "
                      r"delivery audit watch "
                      r"delivery audit\b", low):
        # Watching audit-watch delivery-audit-watch
        # delivery-audit-watch delivery audits names the
        # action; previous/current receipts + thresholds
        # ride POST-only and nothing is sent by plain
        # words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_verify"}
        return {"action":
                "gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch"}
    if re.search(r"\baudit\b", low) and \
            re.search(r"\bdelivery\b", low) and \
            re.search(r"\bwatch\b", low) and \
            re.search(r"\breceipts\b", low) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery audit watch "
                      r"delivery audit watch delivery\b",
                      low):
        # Auditing audit-watch delivery-audit-watch
        # delivery-audit-watch delivery receipts names
        # the action; receipts/watch ride POST-only and
        # no sender is called by plain words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_verify"}
        return {"action":
                "gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit"}
    if re.search(r"\baudit\b", low) and \
            re.search(r"\bdelivery\b", low) and \
            re.search(r"\bwatch\b", low) and \
            re.search(r"\breceipts\b", low) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery audit watch delivery\b",
                      low):
        # Auditing audit-watch delivery-audit-watch
        # delivery receipts names the action;
        # receipts/watch ride POST-only and no sender
        # is called by plain words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit"}
    if (low.startswith(("watch ", "monitor ",
                        "verify watch", "verify monitor"))
            or re.search(r"\bwatch gallery\b", low)) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery audit watch "
                      r"delivery audit\b", low):
        # Watching audit-watch delivery-audit-watch
        # delivery audits names the action;
        # previous/current receipts + thresholds ride
        # POST-only and nothing is sent by plain words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_"
                    "watch_verify"}
        return {"action":
                "gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch"}
    if (low.startswith(("watch ", "monitor ",
                        "verify watch", "verify monitor"))
            or re.search(r"\bwatch gallery\b", low)) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery audit\b", low):
        # Watching audit-watch delivery audits names the
        # action; previous/current receipts + thresholds
        # ride POST-only and nothing is sent by plain
        # words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch"}
    if re.search(r"\baudit\b", low) and \
            re.search(r"\bdelivery\b", low) and \
            re.search(r"\bwatch\b", low) and \
            re.search(r"\breceipts\b", low) and \
            re.search(r"\bdelivery audit watch "
                      r"delivery\b", low):
        # Auditing audit-watch delivery receipts names the
        # action; receipts/watch ride POST-only and no
        # sender is called by plain words.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit"}
    if re.search(r"\bdelivery audit watch "
                 r"delivery audit watch "
                 r"delivery audit watch\b", low) and (
            re.search(r"\bdeliver(?:s|ing)?\b", low)
            or (re.search(r"\bverify\b", low)
                and re.search(
                    r"\bwatch delivery\b", low))):
        # Delivering the audit-watch delivery-audit-watch
        # delivery-audit-watch receipt names the action;
        # watch receipt/spec ride POST-only and no sender
        # is injected by plain words, so this plans only
        # and publishes nothing.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_verify"}
        return {"action":
                "gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_deliver"}
    if re.search(r"\bdelivery audit watch "
                 r"delivery audit watch\b", low) and (
            re.search(r"\bdeliver(?:s|ing)?\b", low)
            or (re.search(r"\bverify\b", low)
                and re.search(
                    r"\bwatch delivery\b", low))):
        # Delivering the audit-watch delivery-audit-watch
        # receipt names the action; watch receipt/spec
        # ride POST-only and no sender is injected by
        # plain words, so this plans only and publishes
        # nothing.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_verify"}
        return {"action":
                "gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_deliver"}
    if re.search(r"\bdelivery\b", low) and \
            re.search(r"\baudit\b", low) and \
            re.search(r"\bwatch\b", low) and (
            re.search(r"\bdeliver(?:s|ing)?\b", low)
            or (re.search(r"\bverify\b", low)
                and re.search(
                    r"\bwatch delivery\b", low))):
        # Delivering the delivery-audit-watch receipt names
        # the action; watch receipt/spec ride POST-only and
        # no sender is injected by plain words, so this
        # plans only and publishes nothing.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit_"
                "watch_deliver"}
    watch_match = re.search(r"\b(?:watch|monitor)\b", low)
    audit_match = re.search(r"\baudit\b", low)
    if watch_match and audit_match and \
            watch_match.start() < audit_match.start() and \
            re.search(r"\bdelivery\b", low):
        # Audit-watch over delivery audits names the action;
        # previous/current receipts + thresholds ride
        # POST-only and nothing is sent by plain words.
        if re.search(r"\bverify\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit_watch"}
    if (re.search(r"\baudit\b.*\bdeliver\w*\b", low)
            or re.search(r"\bdeliver\w*\s+audit\b", low)) \
            and (re.search(r"\bwatch\b", low)
                 or re.search(r"\bgallery\b", low)
                 or re.search(r"\breceipts?\b", low)):
        # Delivery audit names the action; receipts ride
        # POST-only and no sender is called by plain words.
        if re.search(r"\bverify\b", low) and re.search(
                r"\baudit\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_audit_"
                    "verify"}
        return {"action":
                "gallery_audit_watch_delivery_audit"}
    if re.search(r"\bdeliver\b", low) and (
            re.search(r"\bwatch\b", low)
            or re.search(r"\bgallery\b", low)
            or re.search(r"\baudit\b", low)):
        # Delivery names the action; watch receipt/spec ride
        # POST-only and no sender is injected by plain words,
        # so this plans only and publishes nothing.
        if re.search(r"\b(verify|recompute)\b", low):
            return {"action":
                    "gallery_audit_watch_delivery_verify"}
        return {"action": "gallery_audit_watch_deliver"}
    if re.search(r"\b(?:watch|monitor)\b", low) and (
            re.search(r"\baudit\b", low)
            or re.search(r"\bgallery\b", low)
            or re.search(r"\bpublish\b", low)
            or re.search(r"\bpacket\b", low)):
        # Watch diffs against the caller's previous receipt;
        # plain words name the action, payloads ride POST.
        return {"action": "gallery_audit_watch"}
    if re.search(r"\baudit\b", low) and (
            re.search(r"\bgallery\b", low)
            or re.search(r"\bpublish\b", low)
            or re.search(r"\bpacket\b", low)):
        # Audit is over a packet+manifest the caller holds;
        # plain words name the action, payloads ride POST.
        return {"action": "gallery_audit"}
    if re.search(r"\bgallery\b", low) or re.search(
            r"\bpublish packet\b", low):
        frames_match = re.search(r"\b(\d+)\s+frames?\b", low)
        fps_match = re.search(r"\b(\d+)\s*fps\b", low)
        stride_match = re.search(r"\bstride\s+(\d+)\b", low)
        dims_match = re.search(r"\b(\d+)\s*x\s*(\d+)\b", low)
        if dims_match and (len(dims_match.group(1)) > 7
                           or len(dims_match.group(2)) > 7):
            return _bad(
                f"pixel_width must be "
                f"{MIN_EXPORT_PIXELS_DIM}..{MAX_EXPORT_WIDTH} "
                f"and pixel_height "
                f"{MIN_EXPORT_PIXELS_DIM}..{MAX_EXPORT_HEIGHT}")
        pixel_dims = ({"pixel_width": int(dims_match.group(1)),
                       "pixel_height": int(dims_match.group(2))}
                      if dims_match else
                      {"pixel_width": 160,
                       "pixel_height": 120})
        common = {**pixel_dims,
                  "frame_count": int(frames_match.group(1))
                  if frames_match else 12,
                  "stride": int(stride_match.group(1))
                  if stride_match else 5,
                  "fps": int(fps_match.group(1))
                  if fps_match else 12, "steps": 0}
        if re.search(r"\bliving world\b", low):
            slug = ""
            match = re.search(
                r"\bworld\s+(?:called\s+)?"
                r"([a-z0-9][a-z0-9_-]{0,63})", low)
            if match and not match.group(1).isdigit() \
                    and match.group(1) not in (
                    "as", "seed", "for", "snapshot", "frames",
                    "frame", "map", "in", "on", "stride",
                    "gallery"):
                slug = match.group(1)
            return {"action": "gallery", **common,
                    "living": True, "world": slug}
        parsed_preset = None
        for pattern, name in (
                (r"bouncing|balls?", "bouncing"),
                (r"solar|orbit|planets?", "orbit"),
                (r"skyline|city|cities", "skyline"),
                (r"rain", "rain"), (r"pendulum", "pendulum"),
                (r"garden|flowers?", "garden")):
            if re.search(rf"\b(?:{pattern})\b", low):
                parsed_preset = name
                break
        if parsed_preset is None:
            return _bad("gallery needs a preset or living "
                        "world: 'export bouncing balls "
                        "gallery' or 'publish packet for "
                        "bouncing balls'")
        seed_match = re.search(r"\bseed\s+(-?\d+)\b", low)
        if seed_match and len(seed_match.group(1).lstrip("-")) > 10:
            return _bad("seed must be a 32-bit integer")
        return {"action": "gallery", "preset": parsed_preset,
                "seed": int(seed_match.group(1))
                if seed_match else 0, **common}
    if re.search(r"\banimat\w*\b", low) or re.search(
            r"\bexport\b", low) or re.search(
            r"\b(?:gif|mp4|webm|avi|wav)\b", low) or re.search(
            r"\bpng sequence\b", low) or re.search(
            r"\bas video\b", low) or re.search(
            r"\b(?:sound|audio|mux|soundtrack)\b", low):
        wants_sound = bool(re.search(
            r"\b(?:sound|audio|mux|soundtrack)\b", low))
        animation_format = (
            "webm" if re.search(r"\bwebm\b", low) else
            "mp4" if re.search(r"\bmp4\b", low) else
            "avi" if (re.search(r"\bavi\b", low)
                      or re.search(r"\bmux\b", low)
                      or (wants_sound
                          and not re.search(r"\bgif\b", low)
                          and not re.search(r"\bpng\b", low)
                          and not re.search(r"\bwav\b", low)))
            else "wav" if re.search(
                r"\b(?:wav|soundtrack)\b", low) else
            "gif" if re.search(r"\bgif\b", low) else
            "png_sequence" if re.search(
                r"\b(?:png|video)\b", low) else
            "ascii_filmstrip" if re.search(r"\bascii\b", low) else
            "json_manifest" if re.search(r"\bmanifest\b", low) else
            "animated_svg")
        audio_flag: dict[str, Any] = {"audio": True} if (
            wants_sound or animation_format in (
                "avi", "wav", "webm", "mp4")
        ) else {}
        rate_match = re.search(r"\b(\d+)\s*hz\b", low)
        if rate_match:
            if len(rate_match.group(1)) > 6:
                return _bad(
                    "audio_sample_rate must be one of "
                    f"{AUDIO_SAMPLE_RATES}")
            audio_flag["audio_sample_rate"] = int(
                rate_match.group(1))
        dims_match = re.search(r"\b(\d+)\s*x\s*(\d+)\b", low)
        pixel_dims: dict[str, int] = (
            {"pixel_width": 128, "pixel_height": 96}
            if animation_format == "avi" else
            {"pixel_width": 160, "pixel_height": 120}
            if animation_format in ("webm", "mp4") else {})
        if dims_match:
            if len(dims_match.group(1)) > 7 or len(
                    dims_match.group(2)) > 7:
                return _bad(
                    f"pixel_width must be "
                    f"{MIN_EXPORT_PIXELS_DIM}..{MAX_EXPORT_WIDTH} "
                    f"and pixel_height "
                    f"{MIN_EXPORT_PIXELS_DIM}..{MAX_EXPORT_HEIGHT}")
            pixel_dims = {
                "pixel_width": int(dims_match.group(1)),
                "pixel_height": int(dims_match.group(2))}
        frames_match = re.search(r"\b(\d+)\s+frames?\b", low)
        fps_match = re.search(r"\b(\d+)\s*fps\b", low)
        stride_match = re.search(r"\bstride\s+(\d+)\b", low)
        common = {
            "action": "animate",
            "animation_format": animation_format,
            **pixel_dims, **audio_flag,
            "frame_count": int(frames_match.group(1))
            if frames_match else 24,
            "stride": int(stride_match.group(1))
            if stride_match else 5,
            "fps": int(fps_match.group(1)) if fps_match else 12,
            "steps": 0}
        if re.search(r"\bliving world\b", low):
            slug = ""
            match = re.search(
                r"\bworld\s+(?:called\s+)?"
                r"([a-z0-9][a-z0-9_-]{0,63})", low)
            if match and not match.group(1).isdigit() \
                    and match.group(1) not in (
                    "as", "seed", "for", "snapshot", "frames",
                    "frame", "map", "in", "on", "stride"):
                slug = match.group(1)
            return {**common, "living": True, "world": slug}
        parsed_preset = None
        for pattern, name in (
                (r"bouncing|balls?", "bouncing"),
                (r"solar|orbit|planets?", "orbit"),
                (r"skyline|city|cities", "skyline"),
                (r"rain", "rain"), (r"pendulum", "pendulum"),
                (r"garden|flowers?", "garden")):
            if re.search(rf"\b(?:{pattern})\b", low):
                parsed_preset = name
                break
        if parsed_preset is None:
            return _bad("animate/export needs a preset or living "
                        "world: 'animate bouncing balls 24 "
                        "frames', 'animate my living world 24 "
                        "frames', or 'export bouncing balls as "
                        "gif'")
        seed_match = re.search(r"\bseed\s+(-?\d+)\b", low)
        if seed_match and len(seed_match.group(1).lstrip("-")) > 10:
            return _bad("seed must be a 32-bit integer")
        return {**common, "preset": parsed_preset,
                "seed": int(seed_match.group(1))
                if seed_match else 0}
    if re.search(r"\bliving world\b", low) or (
            re.search(r"\bbridge\b", low)
            and re.search(r"\bsnapshot\b", low)):
        fmt = "ascii" if re.search(r"\bmap\b", low) else "svg"
        for candidate in FORMATS:
            if re.search(rf"\bas {candidate}\b", low):
                fmt = candidate
        slug = ""
        match = re.search(
            r"\bworld\s+(?:called\s+)?"
            r"([a-z0-9][a-z0-9_-]{0,63})", low)
        if match and not match.group(1).isdigit() \
                and match.group(1) not in (
                "as", "seed", "for", "snapshot", "frames", "map",
                "in", "on"):
            slug = match.group(1)
        return {"action": "frames" if re.search(r"\bframes\b", low)
                else "bridge", "format": fmt, "world": slug,
                "steps": 0}
    preset = None
    for pattern, name in (
            (r"bouncing|balls?", "bouncing"),
            (r"solar|orbit|planets?", "orbit"),
            (r"skyline|city|cities", "skyline"),
            (r"rain", "rain"), (r"pendulum", "pendulum"),
            (r"garden|flowers?", "garden")):
        if re.search(rf"\b(?:{pattern})\b", low):
            preset = name
            break
    if preset is None:
        return _bad("could not parse plain words; name a world: "
                    "bouncing balls, solar system, city skyline, "
                    "rain, pendulum, garden, or 'render my living "
                    "world as ascii' — optionally 'seed N', "
                    "'for N steps', 'as ascii|svg|json'")
    seed_match = re.search(r"\bseed\s+(-?\d+)\b", low)
    if seed_match and len(seed_match.group(1).lstrip("-")) > 10:
        return _bad("seed must be a 32-bit integer")
    steps_match = re.search(r"\b(\d+)\s+steps?\b", low)
    if steps_match and len(steps_match.group(1)) > 7:
        return _bad(f"steps must be 0..{MAX_STEPS}")
    fmt = "svg"
    for candidate in FORMATS:
        if re.search(rf"\bas\s+{candidate}\b", low):
            fmt = candidate
    action = "simulate" if re.search(r"\bsimulate\b", low) else "render"
    return {"action": action, "preset": preset,
            "seed": int(seed_match.group(1)) if seed_match else 0,
            "steps": int(steps_match.group(1)) if steps_match else 120,
            "format": fmt}


def _receipt(scene: dict[str, Any], state: dict[str, Any],
             fmt: str) -> dict[str, Any]:
    return {
        "engine": ENGINE_VERSION,
        "scene": scene["name"], "seed": scene["seed"],
        "scene_hash": scene["scene_hash"],
        "frame_hash": _hash({"scene": scene["scene_hash"],
                             "steps": state["steps"],
                             "entities": state["entities"]}),
        "steps": state["steps"], "dt": state["dt"],
        "sim_time": state["sim_time"], "contacts": state["contacts"],
        "entities": len(state["entities"]),
        "work_pairs": _work_pairs(scene, state["steps"]),
        "work_budget": MAX_WORK_PAIRS,
        "lights": len(scene["lights"]), "format": fmt,
        "proof": "local-deterministic-simulation",
        "provenance": {"organ": "world_render",
                       "deterministic": True,
                       "replay": "same scene+seed+steps -> same "
                                 "frame_hash"},
    }


def world_render(action: str = "describe", scene: Any = None,
                 preset: str = "", seed: int = 0,
                 steps: int | None = None,
                 format: str = "svg", text: str = "",
                 expected_frame_hash: str = "",
                 cols: int = 72, rows: int = 24,
                 snapshot: Any = None, snapshots: Any = None,
                 world: str = "",
                 expected_chain_hash: str = "",
                 animation_format: str = "animated_svg",
                 frame_count: int | None = None,
                 stride: int | None = None,
                 fps: int | None = None, loop: bool = True,
                 living: bool = False,
                 pixel_width: int | None = None,
                 pixel_height: int | None = None,
                 audio: bool | None = None,
                 audio_sample_rate: int | None = None,
                 gallery_formats: Any = None,
                 poster_index: int | None = None,
                 thumbnail_width: int | None = None,
                 thumbnail_height: int | None = None,
                 publish_title: str | None = None,
                 publish_packet: Any = None,
                 gallery_manifest: Any = None,
                 audit_receipt: Any = None,
                 previous_audit_receipt: Any = None,
                 watch_receipt: Any = None,
                 delivery_spec: Any = None,
                 delivery_authorize: Any = None,
                 prior_delivery: Any = None,
                 delivery_now: Any = None,
                 delivery_sender: Any = None,
                 delivery_receipt: Any = None,
                 delivery_receipts: Any = None,
                 delivery_audit_receipt: Any = None,
                 previous_delivery_audit_receipt: Any = None,
                 delivery_audit_watch_receipt: Any = None,
                 delivery_audit_watch_label: Any = None,
                 delivery_audit_watch_ack_rate_floor:
                     Any = None,
                 delivery_audit_watch_ack_rate_drop:
                     Any = None,
                 delivery_audit_watch_dead_letter_growth:
                     Any = None,
                 delivery_audit_watch_finding_severities:
                     Any = None,
                 delivery_audit_watch_delivery_receipt:
                     Any = None,
                 delivery_audit_watch_delivery_receipts:
                     Any = None,
                 delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 previous_delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_receipt:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_label:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_finding_severities:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_receipt:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_receipts:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 previous_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                     Any = None,
        audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                     Any = None,
        audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                     Any = None,
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                     Any = None,
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts:
                     Any = None,
                 delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                     Any = None,
                 audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                     Any = None
                 ) -> dict[str, Any]:
    # steps=None (or -1 from tool/HTTP surfaces) means the action
    # default: 120 for scene actions, 0 for bridge/frames/animate
    # so a snapshot renders at its own tick state.
    # frame_count/stride/fps=None means "not passed": animate
    # resolves its defaults (24/5/12) only where they apply, so a
    # parameter that cannot apply is refused named instead of
    # silently ignored. `living` is the plain-words marker that a
    # living-world animate was asked for even with no slug yet.
    raw_steps = steps
    if steps is None or steps == -1:
        steps = 0 if action in BRIDGE_ACTIONS + (
            "animate", "gallery", "gallery_verify",
            "gallery_audit", "gallery_audit_verify",
            "gallery_audit_watch",
            "gallery_audit_watch_verify",
            "gallery_audit_watch_deliver",
            "gallery_audit_watch_delivery_verify",
            "gallery_audit_watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify") \
            else 120
    if action == "ask":
        parsed = parse_ask(text)
        if parsed.get("ok") is False:
            return parsed
        extra = {key: value for key, value in (
            ("snapshot", snapshot), ("snapshots", snapshots),
            ("expected_chain_hash", expected_chain_hash),
            ("frame_count", frame_count), ("stride", stride),
            ("fps", fps), ("pixel_width", pixel_width),
            ("pixel_height", pixel_height),
            ("audio", audio),
            ("audio_sample_rate", audio_sample_rate),
            ("gallery_formats", gallery_formats),
            ("poster_index", poster_index),
            ("thumbnail_width", thumbnail_width),
            ("thumbnail_height", thumbnail_height),
            ("publish_title", publish_title),
            ("publish_packet", publish_packet),
            ("gallery_manifest", gallery_manifest),
            ("audit_receipt", audit_receipt),
            ("previous_audit_receipt",
             previous_audit_receipt),
            ("watch_receipt", watch_receipt),
            ("delivery_spec", delivery_spec),
            ("delivery_authorize", delivery_authorize),
            ("prior_delivery", prior_delivery),
            ("delivery_now", delivery_now),
            ("delivery_receipt", delivery_receipt),
            ("delivery_receipts", delivery_receipts),
            ("delivery_audit_receipt",
             delivery_audit_receipt),
            ("previous_delivery_audit_receipt",
             previous_delivery_audit_receipt),
            ("delivery_audit_watch_receipt",
             delivery_audit_watch_receipt),
            ("delivery_audit_watch_label",
             delivery_audit_watch_label),
            ("delivery_audit_watch_ack_rate_floor",
             delivery_audit_watch_ack_rate_floor),
            ("delivery_audit_watch_ack_rate_drop",
             delivery_audit_watch_ack_rate_drop),
            ("delivery_audit_watch_dead_letter_growth",
             delivery_audit_watch_dead_letter_growth),
            ("delivery_audit_watch_finding_severities",
             delivery_audit_watch_finding_severities),
            ("delivery_audit_watch_delivery_receipt",
             delivery_audit_watch_delivery_receipt),
            ("delivery_audit_watch_delivery_receipts",
             delivery_audit_watch_delivery_receipts),
            ("delivery_audit_watch_delivery_audit_"
             "receipt",
             delivery_audit_watch_delivery_audit_receipt),
            ("previous_delivery_audit_watch_delivery_"
             "audit_receipt",
             previous_delivery_audit_watch_delivery_audit_receipt),
            ("delivery_audit_watch_delivery_audit_"
             "watch_receipt",
             delivery_audit_watch_delivery_audit_watch_receipt),
            ("delivery_audit_watch_delivery_audit_"
             "watch_label",
             delivery_audit_watch_delivery_audit_watch_label),
            ("delivery_audit_watch_delivery_audit_"
             "watch_ack_rate_floor",
             delivery_audit_watch_delivery_audit_watch_ack_rate_floor),
            ("delivery_audit_watch_delivery_audit_"
             "watch_ack_rate_drop",
             delivery_audit_watch_delivery_audit_watch_ack_rate_drop),
            ("delivery_audit_watch_delivery_audit_"
             "watch_dead_letter_growth",
             delivery_audit_watch_delivery_audit_watch_dead_letter_growth),
            ("delivery_audit_watch_delivery_audit_"
             "watch_finding_severities",
             delivery_audit_watch_delivery_audit_watch_finding_severities),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_receipt",
             delivery_audit_watch_delivery_audit_watch_delivery_receipt),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_receipts",
             delivery_audit_watch_delivery_audit_watch_delivery_receipts),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_receipt",
             delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt),
            ("previous_audit_watch_delivery_audit_"
             "watch_delivery_audit_receipt",
             previous_audit_watch_delivery_audit_watch_delivery_audit_receipt),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_receipt",
             audit_watch_delivery_audit_watch_delivery_audit_watch_receipt),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_label",
             audit_watch_delivery_audit_watch_delivery_audit_watch_label),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_ack_rate_floor",
             audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_ack_rate_drop",
             audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_dead_letter_growth",
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth),
            ("audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_finding_severities",
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "receipt",
             delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "receipts",
             delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts),
            ("delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_receipt",
             delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt),
            ("previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",
             previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth),
            ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities",
             audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities))
            if value is not None and value != ""}
        return world_render(**{**parsed, **extra,
                               "cols": cols, "rows": rows})
    if action not in ACTIONS:
        return _bad(f"action must be one of {ACTIONS}, got {action!r}")
    if action == "describe":
        return {"ok": True, "engine": ENGINE_VERSION,
                "actions": list(ACTIONS), "presets": list(PRESETS),
                "formats": list(FORMATS), "shapes": list(SHAPES),
                "light_kinds": list(LIGHT_KINDS),
                "caps": {"entities": MAX_ENTITIES,
                         "lights": MAX_LIGHTS, "steps": MAX_STEPS,
                         "scene_chars": MAX_SCENE_CHARS,
                         "work_pairs": MAX_WORK_PAIRS,
                         "ask_chars": MAX_ASK_CHARS,
                         "snapshot_chars": MAX_SNAPSHOT_CHARS,
                         "frames": MAX_FRAMES,
                         "living_entities": MAX_LIVING_ENTITIES,
                         "living_events": MAX_LIVING_EVENTS,
                         "bridge_work_pair_steps":
                             MAX_BRIDGE_WORK,
                         "animation_frames": MAX_ANIMATION_FRAMES,
                         "animation_work": MAX_ANIMATION_WORK,
                         "animation_pair_checks":
                             MAX_ANIMATION_PAIR_CHECKS,
                         "animation_candidate_checks":
                             MAX_ANIMATION_CANDIDATE_WORK,
                         "animation_bytes": MAX_ANIMATION_BYTES,
                         "export_width": MAX_EXPORT_WIDTH,
                         "export_height": MAX_EXPORT_HEIGHT,
                         "export_total_pixels":
                             MAX_EXPORT_TOTAL_PIXELS,
                         "raster_work": MAX_RASTER_WORK,
                         "audio_sample_rates":
                             list(AUDIO_SAMPLE_RATES),
                         "audio_samples": MAX_AUDIO_SAMPLES,
                         "audio_events": MAX_AUDIO_EVENTS,
                         "audio_work": MAX_AUDIO_WORK,
                         "encode_input_bytes":
                             MAX_ENCODE_INPUT_BYTES,
                         "encode_timeout_s":
                             MAX_ENCODE_TIMEOUT_S,
                         "probe_timeout_s": PROBE_TIMEOUT_S,
                         "gallery_bytes": MAX_GALLERY_BYTES,
                         "gallery_formats":
                             list(GALLERY_FORMATS),
                         "audit_chars": MAX_AUDIT_CHARS,
                         "audit_severities":
                             list(AUDIT_SEVERITIES),
                         "audit_finding_codes": sorted(
                             AUDIT_FINDING_SEVERITY),
                         "audit_watch_events": list(
                             AUDIT_WATCH_EVENTS),
                         "audit_watch_delivery_channels":
                             list(
                                 GALLERY_WATCH_DELIVERY_CHANNELS),
                         "audit_watch_delivery_statuses":
                             list(
                                 GALLERY_WATCH_DELIVERY_STATUSES),
                         "delivery_targets":
                             MAX_DELIVERY_TARGETS,
                         "delivery_attempts":
                             MAX_DELIVERY_ATTEMPTS,
                         "delivery_cooldown_s":
                             MAX_DELIVERY_COOLDOWN_S,
                         "delivery_audit_receipts":
                             MAX_DELIVERY_AUDIT_RECEIPTS,
                         "delivery_audit_finding_codes":
                             sorted(
                                 DELIVERY_AUDIT_FINDING_SEVERITY),
                         "delivery_audit_watch_events":
                             list(
                                 DELIVERY_AUDIT_WATCH_EVENTS),
                         "delivery_audit_watch_label":
                             MAX_DELIVERY_AUDIT_WATCH_LABEL,
                         "delivery_audit_watch_dead_"
                         "letter_growth":
                             MAX_DELIVERY_AUDIT_WATCH_DEAD_GROWTH,
                         "delivery_audit_watch_delivery_"
                         "channels": list(
                             GALLERY_WATCH_DELIVERY_CHANNELS),
                         "delivery_audit_watch_delivery_"
                         "statuses": list(
                             GALLERY_WATCH_DELIVERY_STATUSES),
                         "delivery_audit_watch_delivery_"
                         "audit_receipts":
                             MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS,
                         "delivery_audit_watch_delivery_"
                         "audit_finding_codes": sorted(
                             DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_events": list(
                             DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_label":
                         MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_LABEL,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_dead_letter_growth":
                    MAX_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DEAD_GROWTH,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_channels":
                             list(
                                 GALLERY_WATCH_DELIVERY_CHANNELS),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_statuses":
                             list(
                                 GALLERY_WATCH_DELIVERY_STATUSES),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "receipts":
                             _DAWDA_MAX_RECEIPTS,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "finding_codes": sorted(
                             _DAWDA_FINDING_SEVERITY),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_events": list(
                             _AWDAW_EVENTS),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_label":
                             _AWDAW_MAX_LABEL,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_dead_letter_growth":
                             _AWDAW_MAX_DEAD_GROWTH,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_channels": list(
                             GALLERY_WATCH_DELIVERY_CHANNELS),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_statuses": list(
                             GALLERY_WATCH_DELIVERY_STATUSES),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_audit_"
                         "max_receipts":
                             _AWDAWD_AUDIT_MAX_RECEIPTS,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_audit_"
                         "finding_codes": sorted(
                             _AWDAWD_AUDIT_FINDING_SEVERITY),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_audit_"
                         "watch_events": list(
                             _AWDAWDAW_EVENTS),
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_audit_"
                         "watch_label":
                             _AWDAWDAW_MAX_LABEL,
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_audit_"
                         "watch_dead_letter_growth":
                             _AWDAWDAW_MAX_DEAD_GROWTH,
                         "verify_timeout_s": VERIFY_TIMEOUT_S},
                "animation_formats": list(ANIMATION_FORMATS),
                "mp4": _provision_contract("mp4"),
                "webm": _provision_contract("webm"),
                "living_world_module":
                    _living_world_module()[1],
                "contracts": {
                    "scene": "name, seed, bounds, gravity, drag, "
                             "time.dt, entities, lights, camera, "
                             "orbit_well{x,y,mu}, "
                             "pendulum_anchor{x,y} (validated, "
                             "inside scene_hash; unknown fields "
                             "refuse named)",
                    "entity": "id, kind, transform, velocity, body, "
                              "material",
                    "physics": "fixed-dt semi-implicit Euler, impulse "
                               "collisions circle/box, restitution, "
                               "friction, drag, bounds, sleep",
                    "render": "json frame | ascii raster | svg, "
                              "camera projection, z-sort, diffuse "
                              "ambient+directional+point per-channel "
                              "color shading",
                    "bridge": "living_world status/snapshot payload "
                              "(or world id when that organ is in "
                              "tree) -> scene: entities bodies/"
                              "materials/glyphs, resources pillars, "
                              "climate/season lights/background/"
                              "rain, journal annotations+markers; "
                              "deterministic seed+id layout",
                    "frames": "successive snapshots, one world, "
                              "strictly advancing ticks, hash-"
                              "chained frame receipts, chain replay "
                              "verification; aggregate entity-pair-"
                              "step work budget refused named",
                    "animate": "scene/preset, one living "
                               "snapshot/world (converted scene "
                               "simulated forward), or successive "
                               "snapshots (tick sequence) -> "
                               "animated_svg | ascii_filmstrip | "
                               "json_manifest | gif (GIF89a "
                               "base64, LZW, NETSCAPE loop, fps "
                               "delays) | png_sequence (video "
                               "manifest of PNG frames) | avi "
                               "(RIFF mux DIB+PCM) | wav "
                               "(soundtrack), preset "
                               "laws applied and hashed, "
                               "incremental simulation, "
                               "per-frame+chain hashes, entity-step "
                               "+ pair-check + candidate-generation "
                               "+ pixel/raster/byte budgets "
                               "refused named, inapplicable "
                               "named; webm/mp4 encode only "
                               "through a probed ffmpeg "
                               "provision (VP9/Opus, H.264/AAC; "
                               "ffprobe+decode verified) or "
                               "refuse provision_required naming "
                               "the missing binary/codec, never "
                               "faked",
                    "audio": "procedural soundtrack from the "
                             "same states (ambient pad, "
                             "motion tone, contact thumps, "
                             "entity plucks, stereo pan): "
                             "wav = real WAV, avi = real "
                             "RIFF AVI muxing DIB frames + "
                             "PCM audio interleaved with "
                             "idx1, audio=True on gif/"
                             "png_sequence attaches WAV + "
                             "sync manifest binding audio "
                             "hash to frame chain; sample/"
                             "event/work/byte budgets refused "
                             "named",
                    "gallery": "one frame chain exported as "
                               "gif|webm|mp4|avi|png_sequence "
                               "(wav optional) into a "
                               "hash-bound manifest with "
                               "poster frame + downscaled "
                               "thumbnail PNG; unavailable "
                               "formats named provision_"
                               "required/refused per entry, "
                               "never renamed containers, "
                               "total gallery byte budget "
                               "refused per entry",
                    "publish_packet": "hash-bound packet over "
                                      "the gallery manifest/"
                                      "poster/thumbnail/entry "
                                      "hashes for a host to "
                                      "act on; deployed="
                                      "published=False always "
                                      "from this organ, "
                                      "gallery_verify "
                                      "re-checks hashes and "
                                      "never certifies host "
                                      "deployment",
                    "gallery_audit": "read-only publish "
                                     "audit over packet+"
                                     "manifest: payload hash/"
                                     "bytes, container magic, "
                                     "media type, dimensions/"
                                     "duration/frame-count/"
                                     "fps/chain recomputed; "
                                     "provision_required "
                                     "never claimed encoded, "
                                     "exported webm/mp4 need "
                                     "encoder receipt; "
                                     "poster/thumbnail bound "
                                     "to frame hashes, "
                                     "thumbnail re-derived; "
                                     "unavailable formats "
                                     "named with reasons; "
                                     "forged deployed/"
                                     "published critical in "
                                     "closed finding "
                                     "vocabulary; secret/path "
                                     "echo refused; escaped "
                                     "digest + hash-bound "
                                     "audit receipt, "
                                     "gallery_audit_verify "
                                     "recomputes it (re-audit "
                                     "with packet+manifest); "
                                     "deployed/published "
                                     "always False",
                    "gallery_audit_watch": "caller-owned "
                                     "receipt-only diff of "
                                     "a fresh gallery_audit "
                                     "against the caller's "
                                     "previous audit/watch "
                                     "receipt (hash-verified "
                                     "before diffing, "
                                     "tampered previous "
                                     "refused named; no "
                                     "server state): closed "
                                     "events baseline/"
                                     "no_change/new_finding/"
                                     "finding_resolved/"
                                     "provision_drift/"
                                     "forged_publish_"
                                     "attempt/recovered, "
                                     "hash-bound watch "
                                     "receipt, "
                                     "gallery_audit_watch_"
                                     "verify re-derives it "
                                     "(re-watch with "
                                     "previous+packet+"
                                     "manifest); deployed/"
                                     "published always "
                                     "False",
                    "gallery_audit_watch_delivery":
                        "delivery seam over a "
                        "hash-verified watch receipt: "
                        "allowlisted channels webhook/"
                        "email/chat/log/pager, sealed "
                        "spec (label<=80, severity gate, "
                        "bounded retry, cooldown), "
                        "strict-bool authorize, caller-"
                        "owned prior-delivery dedupe/"
                        "cooldown (forged claims exempt, "
                        "alarm every poll), provision_"
                        "regression direction named, "
                        "rung_down when unverifiable or "
                        "no sender injected, hash-chained "
                        "ack/nack attempt receipts, "
                        "partial/dead-letter named; "
                        "injected sender only, no "
                        "built-in send, tool/endpoint "
                        "plans only; ack != fixed, "
                        "fixture != live, deployed/"
                        "published always False; "
                        "delivery POST-only, verify "
                        "GET pure-read",
                    "gallery_audit_watch_delivery_audit":
                        "read-only delivery audit over a "
                        "caller-owned sequence of delivery "
                        "receipts (optional prior anchor + "
                        "watch cross-binding): delivery/"
                        "spec/attempt hash-chain "
                        "recomputation, expected envelopes "
                        "re-derived from sealed spec + "
                        "classification (target hashes "
                        "only), ack/nack/partial/"
                        "dead-letter completeness against "
                        "the seam status algebra, dedupe/"
                        "cooldown violations with forged "
                        "claims exempt (suppressing one is "
                        "critical), fixture-as-live and "
                        "ack-as-fixed critical, forged "
                        "deployed/published critical, "
                        "secret/path refusal no echo, "
                        "closed findings, hash-bound audit "
                        "receipt + verify (re-audit with "
                        "receipts); no sender called, "
                        "nothing sent/fixed/deployed/"
                        "published; audit POST-only, GET "
                        "pure-read rung_down",
                    "gallery_audit_watch_delivery_audit_"
                    "watch":
                        "caller-owned receipt-only diff "
                        "of a current delivery audit "
                        "(hash-verified receipt or fresh "
                        "receipts re-audited) against the "
                        "caller's previous delivery-audit/"
                        "audit-watch receipt (hash-"
                        "verified before diffing, tampered "
                        "previous refused named; no server "
                        "state) under sealed thresholds "
                        "(label<=80, ack-rate floor/drop, "
                        "dead-letter growth, gated "
                        "finding severities; spec change "
                        "named): closed events baseline/"
                        "no_change/new_finding/finding_"
                        "resolved/dead_letter_growth/"
                        "ack_rate_drop/fixture_as_live/"
                        "recovered/rung_down, hash-bound "
                        "watch receipt + verify (re-watch "
                        "with previous+current); "
                        "underivable current is rung_down "
                        "carrying the last snapshot, "
                        "never clean; ack != fixed, "
                        "fixture != live, deployed/"
                        "published always False; watch "
                        "POST-only, GET pure-read "
                        "rung_down",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery":
                        "delivery seam over a hash-"
                        "verified delivery-audit-watch "
                        "receipt (tampered watch is "
                        "rung_down, prior carried): "
                        "allowlisted channels webhook/"
                        "email/chat/log/pager with "
                        "masked targets hashed in "
                        "receipts, sealed spec "
                        "min_severity/max_attempts/"
                        "cooldown, strict-bool "
                        "authorize, caller-owned "
                        "dedupe/cooldown with the "
                        "standing fixture_as_live "
                        "forged claim exempt, hash-"
                        "chained ack/nack/partial/"
                        "dead-letter attempt receipts; "
                        "injected sender only, no "
                        "built-in send, tool/endpoint "
                        "plans only named; ack != "
                        "fixed, fixture != live, "
                        "secret/path refusal no echo, "
                        "deployed/published always "
                        "False; delivery POST-only, "
                        "verify GET pure-read",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit":
                        "read-only delivery audit over "
                        "a caller-owned sequence of "
                        "audit-watch delivery receipts "
                        "(optional prior anchor + watch "
                        "cross-binding): delivery/spec/"
                        "attempt hash-chain "
                        "recomputation, expected "
                        "envelopes re-derived from the "
                        "sealed spec and hash-verified "
                        "watch classification (target "
                        "hashes only), ack/nack/partial/"
                        "dead-letter completeness "
                        "against the seam status "
                        "algebra, dedupe/cooldown "
                        "violations with the standing "
                        "fixture_as_live forged claim "
                        "exempt (suppressing one is "
                        "critical), fixture-as-live and "
                        "ack-as-fixed critical, forged "
                        "deployed/published critical, "
                        "secret/path refusal no echo, "
                        "closed findings, hash-bound "
                        "audit receipt + verify "
                        "(re-audit with receipts); "
                        "unkeyed sha256 is consistency "
                        "not authenticity; no sender "
                        "called, nothing sent/fixed/"
                        "deployed/published; audit "
                        "POST-only, GET pure-read "
                        "rung_down",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch":
                        "caller-owned receipt-only diff "
                        "of a current audit-watch "
                        "delivery audit (hash-verified "
                        "receipt or fresh receipts "
                        "re-audited) against the "
                        "caller's previous audit/"
                        "audit-watch receipt (hash-"
                        "verified before diffing, "
                        "tampered previous refused "
                        "named; no server state) under "
                        "sealed thresholds "
                        "(label<=80, ack-rate "
                        "floor/drop, dead-letter "
                        "growth, gated finding "
                        "severities; spec change "
                        "named): closed events "
                        "baseline/no_change/new_"
                        "finding/finding_resolved/"
                        "dead_letter_growth/ack_rate_"
                        "drop/fixture_as_live/"
                        "recovered/rung_down, "
                        "hash-bound watch receipt + "
                        "verify (re-watch with "
                        "previous+current); "
                        "underivable current is "
                        "rung_down carrying the last "
                        "snapshot, never clean; ack "
                        "!= fixed, fixture != live, "
                        "deployed/published always "
                        "False; watch POST-only, GET "
                        "pure-read rung_down",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery":
                        "delivery seam over a hash-"
                        "verified audit-watch "
                        "delivery-audit-watch receipt "
                        "(tampered watch is rung_down, "
                        "prior carried): allowlisted "
                        "channels webhook/email/chat/"
                        "log/pager with masked targets "
                        "hashed in receipts, sealed "
                        "spec min_severity/max_"
                        "attempts/cooldown, strict-"
                        "bool authorize, caller-owned "
                        "dedupe/cooldown with the "
                        "standing fixture_as_live "
                        "forged claim exempt, hash-"
                        "chained ack/nack/partial/"
                        "dead-letter attempt receipts; "
                        "injected sender only, no "
                        "built-in send, tool/endpoint "
                        "plans only named; ack != "
                        "fixed, fixture != live, "
                        "secret/path refusal no echo, "
                        "deployed/published always "
                        "False; unkeyed sha256 is "
                        "consistency not authenticity; "
                        "delivery POST-only, verify "
                        "GET pure-read",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit":
                        "read-only delivery audit over "
                        "a caller-owned sequence of "
                        "audit-watch delivery-audit-"
                        "watch delivery receipts "
                        "(optional prior anchor + watch "
                        "cross-binding): delivery/spec/"
                        "attempt hash-chain "
                        "recomputation, expected "
                        "envelopes re-derived from the "
                        "sealed spec and hash-verified "
                        "watch classification (target "
                        "hashes only), ack/nack/partial/"
                        "dead-letter completeness "
                        "against the seam status "
                        "algebra, dedupe/cooldown "
                        "violations with the standing "
                        "fixture_as_live forged claim "
                        "exempt (suppressing one is "
                        "critical), fixture-as-live and "
                        "ack-as-fixed critical, forged "
                        "deployed/published critical, "
                        "secret/path refusal no echo, "
                        "closed findings, hash-bound "
                        "audit receipt + verify "
                        "(re-audit with receipts); "
                        "unkeyed sha256 is consistency "
                        "not authenticity; no sender "
                        "called, nothing sent/fixed/"
                        "deployed/published; audit "
                        "POST-only, GET pure-read "
                        "rung_down",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch":
                        "caller-owned receipt-only diff "
                        "of a current audit-watch "
                        "delivery-audit-watch delivery "
                        "audit (hash-verified receipt "
                        "or fresh receipts re-audited) "
                        "against the caller's previous "
                        "audit/audit-watch receipt "
                        "(hash-verified before "
                        "diffing, tampered previous "
                        "refused named; no server "
                        "state) under sealed "
                        "thresholds (label<=80, "
                        "ack-rate floor/drop, "
                        "dead-letter growth, gated "
                        "finding severities; spec "
                        "change named): closed events "
                        "baseline/no_change/new_"
                        "finding/finding_resolved/"
                        "dead_letter_growth/ack_rate_"
                        "drop/fixture_as_live/"
                        "recovered/rung_down, "
                        "hash-bound watch receipt + "
                        "verify (re-watch with "
                        "previous+current); "
                        "underivable current is "
                        "rung_down carrying the last "
                        "snapshot, never clean; ack "
                        "!= fixed, fixture != live, "
                        "deployed/published always "
                        "False; watch POST-only, GET "
                        "pure-read rung_down",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery":
                        "delivery seam over a hash-"
                        "verified audit-watch delivery-"
                        "audit-watch delivery-audit-watch "
                        "receipt (tampered watch is "
                        "rung_down, sender not called, "
                        "prior carried): allowlisted "
                        "channels webhook/email/chat/"
                        "log/pager with masked targets "
                        "hashed in receipts, sealed "
                        "spec min_severity/max_"
                        "attempts/cooldown, strict-"
                        "bool authorize, caller-owned "
                        "dedupe/cooldown with the "
                        "standing fixture_as_live "
                        "forged claim exempt, hash-"
                        "chained ack/nack/partial/"
                        "dead-letter attempt receipts; "
                        "injected sender only, no "
                        "built-in send, tool/endpoint "
                        "plans only named; ack != "
                        "fixed, fixture != live, "
                        "secret/path refusal no echo, "
                        "deployed/published always "
                        "False; unkeyed sha256 is "
                        "consistency not authenticity; "
                        "delivery POST-only, verify "
                        "GET pure-read",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit":
                        "read-only delivery audit over "
                        "caller-owned audit-watch "
                        "delivery-audit-watch delivery-"
                        "audit-watch delivery receipts "
                        "(optional prior anchor + watch "
                        "cross-binding): delivery/spec/"
                        "attempt hash-chain "
                        "recomputation, expected "
                        "envelopes re-derived from the "
                        "sealed spec and hash-verified "
                        "watch classification, ack/"
                        "nack/partial/dead-letter "
                        "completeness, dedupe/cooldown "
                        "fixture_as_live forged-exempt, "
                        "fixture-as-live/ack-as-fixed "
                        "critical, forged deployed/"
                        "published critical, secret/path "
                        "refusal no echo, closed "
                        "findings, hash receipt; verify "
                        "re-derives (re-audit with "
                        "receipts); unkeyed sha256 is "
                        "consistency not authenticity; "
                        "no sender called; audit "
                        "POST-only, verify GET "
                        "pure-read; deployed/published "
                        "always False",
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch":
                        "sealed-threshold watch over "
                        "the delivery audit: current "
                        "audit hash-verified or fresh "
                        "delivery receipts re-audited, "
                        "previous audit/audit-watch "
                        "receipt hash-verified before "
                        "diff (tampered previous "
                        "refused named), closed events "
                        "baseline/no_change/new_finding/"
                        "finding_resolved/"
                        "dead_letter_growth/"
                        "ack_rate_drop/fixture_as_live/"
                        "recovered/rung_down, "
                        "receipt-only, hash receipt; "
                        "verify re-derives (re-watch "
                        "with previous+current); "
                        "unkeyed sha256 is consistency "
                        "not authenticity; no sender "
                        "called; watch POST-only with "
                        "payloads, verify GET "
                        "pure-read; ack != fixed, "
                        "fixture != live, deployed/"
                        "published always False",
                    "provision": "webm (libvpx-vp9+libopus) "
                                 "and mp4 (libx264+aac) probe "
                                 "ffmpeg/ffprobe version + "
                                 "encoder capability at export, "
                                 "encode raster+PCM via bounded "
                                 "subprocess (argv allowlist, no "
                                 "shell, timeout/input/output "
                                 "caps, temp cleanup), verify "
                                 "streams/dimensions/duration "
                                 "with ffprobe plus full decode, "
                                 "and bind export/frame/chain/"
                                 "audio hashes + encoder receipt "
                                 "in the mux manifest; missing "
                                 "provision refuses named with "
                                 "install hint + avi/gif/wav "
                                 "alternatives",
                },
                "proof": "local-deterministic-simulation"}
    if isinstance(seed, bool) or not isinstance(seed, int) \
            or not -2**31 <= seed < 2**31:
        return _bad("seed must be a 32-bit integer")
    if isinstance(steps, bool) or not isinstance(steps, int) \
            or not 0 <= steps <= MAX_STEPS:
        return _bad(f"steps must be 0..{MAX_STEPS}, got {steps!r}")
    if format not in FORMATS:
        return _bad(f"format must be one of {FORMATS}, got {format!r}")
    for label, value, lo, hi in (("cols", cols, 16, 200),
                                 ("rows", rows, 6, 80)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or not lo <= value <= hi:
            return _bad(f"{label} must be {lo}..{hi}, got {value!r}")
    if action not in ("animate", "gallery") and (
            frame_count is not None or stride is not None
            or fps is not None or pixel_width is not None
            or pixel_height is not None or audio is not None
            or audio_sample_rate is not None):
        return _bad("frame_count/stride/fps/pixel_width/"
                    "pixel_height/audio/audio_sample_rate "
                    "only apply to action=animate/gallery, not "
                    f"action={action!r} (refused, never "
                    "silently ignored)")
    if action != "gallery" and (
            gallery_formats not in (None, "")
            or poster_index is not None
            or thumbnail_width is not None
            or thumbnail_height is not None
            or publish_title not in (None, "")):
        return _bad("gallery_formats/poster_index/"
                    "thumbnail_width/thumbnail_height/"
                    "publish_title only apply to "
                    f"action=gallery, not action={action!r} "
                    "(refused, never silently ignored)")
    if action not in ("gallery_verify", "gallery_audit",
                      "gallery_audit_verify",
                      "gallery_audit_watch",
                      "gallery_audit_watch_verify") and (
            publish_packet not in (None, "")
            or gallery_manifest not in (None, "")):
        return _bad("publish_packet/gallery_manifest only "
                    "apply to action=gallery_verify/"
                    "gallery_audit/gallery_audit_verify/"
                    "gallery_audit_watch/"
                    "gallery_audit_watch_verify, not "
                    f"action={action!r} (refused, never "
                    "silently ignored)")
    if action != "gallery_audit_verify" and audit_receipt \
            not in (None, ""):
        return _bad("audit_receipt only applies to "
                    "action=gallery_audit_verify, not "
                    f"action={action!r} (refused, never "
                    "silently ignored)")
    if action not in ("gallery_audit_watch",
                      "gallery_audit_watch_verify") and \
            previous_audit_receipt not in (None, ""):
        return _bad("previous_audit_receipt only applies "
                    "to action=gallery_audit_watch/"
                    "gallery_audit_watch_verify, not "
                    f"action={action!r} (refused, never "
                    "silently ignored)")
    if action not in ("gallery_audit_watch_verify",
                      "gallery_audit_watch_deliver",
                      "gallery_audit_watch_delivery_audit",
                      "gallery_audit_watch_delivery_audit_"
                      "verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_verify") and \
            watch_receipt not in (None, ""):
        return _bad("watch_receipt only applies to "
                    "action=gallery_audit_watch_verify/"
                    "gallery_audit_watch_deliver/"
                    "gallery_audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_audit_"
                    "verify/gallery_audit_watch_delivery_"
                    "audit_watch/gallery_audit_watch_"
                    "delivery_audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver") and (
            delivery_spec not in (None, "")
            or delivery_authorize is not None
            or delivery_now is not None
            or delivery_sender is not None):
        return _bad("delivery_spec/delivery_authorize/"
                    "delivery_now/delivery_sender only "
                    "apply to "
                    "action=gallery_audit_watch_deliver/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_deliver/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_deliver/gallery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_deliver, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in ("gallery_audit_watch_deliver",
                      "gallery_audit_watch_delivery_audit",
                      "gallery_audit_watch_delivery_audit_"
                      "verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_deliver",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "deliver",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_deliver",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_verify",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch",
                      "gallery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_verify") and \
            prior_delivery not in (None, ""):
        return _bad("prior_delivery only applies to "
                    "action=gallery_audit_watch_deliver/"
                    "gallery_audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_audit_"
                    "verify/gallery_audit_watch_delivery_"
                    "audit_watch/gallery_audit_watch_"
                    "delivery_audit_watch_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_deliver/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action != "gallery_audit_watch_delivery_verify" \
            and delivery_receipt not in (None, ""):
        return _bad("delivery_receipt only applies to "
                    "action=gallery_audit_watch_delivery_"
                    f"verify, not action={action!r} "
                    "(refused, never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "verify") \
            and delivery_receipts not in (None, ""):
        return _bad("delivery_receipts only applies to "
                    "action=gallery_audit_watch_delivery_"
                    "audit/gallery_audit_watch_delivery_"
                    "audit_verify/gallery_audit_watch_"
                    "delivery_audit_watch/gallery_audit_"
                    "watch_delivery_audit_watch_verify, "
                    f"not action={action!r} "
                    "(refused, never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "verify") \
            and delivery_audit_receipt not in (None, ""):
        return _bad("delivery_audit_receipt only applies "
                    "to action=gallery_audit_watch_"
                    "delivery_audit_verify/gallery_audit_"
                    "watch_delivery_audit_watch/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "verify, not "
                    f"action={action!r} (refused, never "
                    "silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "verify") and (
            previous_delivery_audit_receipt
            not in (None, "")
            or delivery_audit_watch_label
            not in (None, "")
            or delivery_audit_watch_ack_rate_floor
            is not None
            or delivery_audit_watch_ack_rate_drop
            is not None
            or delivery_audit_watch_dead_letter_growth
            is not None
            or delivery_audit_watch_finding_severities
            not in (None, "")):
        return _bad("previous_delivery_audit_receipt/"
                    "delivery_audit_watch thresholds only "
                    "apply to action=gallery_audit_watch_"
                    "delivery_audit_watch/gallery_audit_"
                    "watch_delivery_audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify") and \
            delivery_audit_watch_receipt not in (None, ""):
        return _bad("delivery_audit_watch_receipt only "
                    "applies to action=gallery_audit_"
                    "watch_delivery_audit_watch_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_deliver/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit/gallery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "audit_verify/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_"
                    "watch/gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action != \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_verify" and \
            delivery_audit_watch_delivery_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "receipt only applies to "
                    "action=gallery_audit_watch_delivery_"
                    "audit_watch_delivery_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify") and \
            delivery_audit_watch_delivery_receipts \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "receipts only applies to "
                    "action=gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify") and \
            delivery_audit_watch_delivery_audit_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_receipt only applies to "
                    "action=gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_verify/"
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify") and (
            previous_delivery_audit_watch_delivery_audit_receipt
            not in (None, "")
            or delivery_audit_watch_delivery_audit_watch_label
            not in (None, "")
            or delivery_audit_watch_delivery_audit_watch_ack_rate_floor
            is not None
            or delivery_audit_watch_delivery_audit_watch_ack_rate_drop
            is not None
            or delivery_audit_watch_delivery_audit_watch_dead_letter_growth
            is not None
            or delivery_audit_watch_delivery_audit_watch_finding_severities
            not in (None, "")):
        return _bad("previous_delivery_audit_watch_"
                    "delivery_audit_receipt/"
                    "delivery_audit_watch_delivery_"
                    "audit_watch thresholds only apply "
                    "to action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify") and \
            delivery_audit_watch_delivery_audit_watch_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_receipt only applies "
                    "to action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_verify/gallery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_deliver/"
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action != \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_verify" and \
            delivery_audit_watch_delivery_audit_watch_delivery_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipt only "
                    "applies to action=gallery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify") and \
            delivery_audit_watch_delivery_audit_watch_delivery_receipts \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipts only "
                    "applies to action=gallery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify") and \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt only applies to "
                    "action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "verify/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify") and (
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt
            not in (None, "")
            or audit_watch_delivery_audit_watch_delivery_audit_watch_label
            not in (None, "")
            or audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
            is not None
            or audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
            is not None
            or \
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth
            is not None
            or \
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities
            not in (None, "")):
        return _bad("previous_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt/audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch thresholds only apply to "
                    "action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify") and \
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
            not in (None, ""):
        return _bad("audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt only applies to "
                    "action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_verify/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_deliver/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_verify/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify") and \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_receipts only applies to "
                    "action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit/"
                    "gallery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify") and \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_receipt only "
                    "applies to action=gallery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_verify/gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch/gallery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action != \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_verify" and \
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt \
            not in (None, ""):
        return _bad("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_receipt only applies to "
                    "action=gallery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_verify, "
                    f"not action={action!r} (refused, "
                    "never silently ignored)")
    if action not in (
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch",
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify") and (
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt
            not in (None, "")
            or audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label
            not in (None, "")
            or audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
            is not None
            or audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
            is not None
            or audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth
            is not None
            or audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities
            not in (None, "")):
        return _bad(
            "previous audit-watch delivery audit "
            "receipt / delivery audit watch thresholds "
            "only apply to action=gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch/gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_verify, "
            f"not action={action!r} (refused, "
            "never silently ignored)")
    if action != \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_verify" and \
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt \
            not in (None, ""):
        return _bad(
            "audit-watch delivery audit watch receipt "
            "only applies to action=gallery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify, "
            f"not action={action!r} (refused, "
            "never silently ignored)")
    if action == "gallery_verify":
        return _gallery_verify(publish_packet, gallery_manifest)
    if action == "gallery_audit":
        return _gallery_audit(publish_packet, gallery_manifest)
    if action == "gallery_audit_verify":
        return _gallery_audit_verify(
            audit_receipt, publish_packet, gallery_manifest)
    if action == "gallery_audit_watch":
        return _gallery_audit_watch(
            previous_audit_receipt, publish_packet,
            gallery_manifest)
    if action == "gallery_audit_watch_verify":
        return _gallery_audit_watch_verify(
            watch_receipt, previous_audit_receipt,
            publish_packet, gallery_manifest)
    if action == "gallery_audit_watch_deliver":
        return _gallery_audit_watch_deliver(
            watch_receipt, delivery_spec,
            False if delivery_authorize is None
            else delivery_authorize,
            prior_delivery, delivery_now, delivery_sender)
    if action == "gallery_audit_watch_delivery_verify":
        return _gallery_audit_watch_delivery_verify(
            delivery_receipt)
    if action == "gallery_audit_watch_delivery_audit":
        return _gallery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_verify":
        return _gallery_audit_watch_delivery_audit_verify(
            delivery_audit_receipt, delivery_receipts,
            prior_delivery, watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch":
        return _gallery_audit_watch_delivery_audit_watch(
            previous_delivery_audit_receipt,
            delivery_audit_receipt, delivery_receipts,
            prior_delivery, watch_receipt,
            delivery_audit_watch_label,
            delivery_audit_watch_ack_rate_floor,
            delivery_audit_watch_ack_rate_drop,
            delivery_audit_watch_dead_letter_growth,
            delivery_audit_watch_finding_severities)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "verify":
        return _gallery_audit_watch_delivery_audit_watch_verify(
            delivery_audit_watch_receipt,
            previous_delivery_audit_receipt,
            delivery_audit_receipt, delivery_receipts,
            prior_delivery, watch_receipt,
            delivery_audit_watch_label,
            delivery_audit_watch_ack_rate_floor,
            delivery_audit_watch_ack_rate_drop,
            delivery_audit_watch_dead_letter_growth,
            delivery_audit_watch_finding_severities)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "deliver":
        return _delivery_audit_watch_deliver(
            delivery_audit_watch_receipt, delivery_spec,
            False if delivery_authorize is None
            else delivery_authorize,
            prior_delivery, delivery_now, delivery_sender)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_verify":
        return _delivery_audit_watch_delivery_verify(
            delivery_audit_watch_delivery_receipt,
            delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit":
        return _gallery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_verify":
        return _gallery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch":
        return _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            previous_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_receipt,
            delivery_audit_watch_delivery_audit_watch_label,
            delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
            delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
            delivery_audit_watch_delivery_audit_watch_finding_severities)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_verify":
        return (
        _gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            delivery_audit_watch_delivery_audit_watch_receipt,
            previous_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_receipts,
            prior_delivery, delivery_audit_watch_receipt,
            delivery_audit_watch_delivery_audit_watch_label,
            delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
            delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
            delivery_audit_watch_delivery_audit_watch_finding_severities))
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_deliver":
        return _audit_watch_delivery_audit_watch_deliver(
            delivery_audit_watch_delivery_audit_watch_receipt,
            delivery_spec,
            False if delivery_authorize is None
            else delivery_authorize,
            prior_delivery, delivery_now, delivery_sender)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_verify":
        return (
            _audit_watch_delivery_audit_watch_delivery_verify(
                delivery_audit_watch_delivery_audit_watch_delivery_receipt,
                delivery_audit_watch_delivery_audit_watch_receipt))
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit":
        return _audit_watch_delivery_audit_watch_delivery_audit(
            delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            delivery_audit_watch_delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_verify":
        return (
            _audit_watch_delivery_audit_watch_delivery_audit_verify(
                delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
                delivery_audit_watch_delivery_audit_watch_delivery_receipts,
                prior_delivery,
                delivery_audit_watch_delivery_audit_watch_receipt))
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch":
        return _audit_watch_delivery_audit_watch_delivery_audit_watch(
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            delivery_audit_watch_delivery_audit_watch_receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_label,
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_verify":
        return (
        _audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            delivery_audit_watch_delivery_audit_watch_receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_label,
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities))
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_deliver":
        return _awdawd_deliver(
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
            delivery_spec,
            False if delivery_authorize is None
            else delivery_authorize,
            prior_delivery, delivery_now, delivery_sender)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_verify":
        return _awdawd_delivery_verify(
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit":
        return _awdawd_audit(
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_verify":
        return _awdawd_audit_verify(
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch":
        return _awdawdaw_watch(
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities)
    if action == \
            "gallery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_verify":
        return _awdawdaw_verify(
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts,
            prior_delivery,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities)
    if action in ("animate", "gallery"):
        if action == "gallery" and animation_format \
                != "animated_svg":
            return _bad(
                "animation_format does not apply to gallery; "
                "gallery_formats selects the containers "
                "(refused, never silently ignored)")
        if action == "animate" \
                and animation_format not in ANIMATION_FORMATS:
            return _bad(
                f"animation_format must be one of "
                f"{ANIMATION_FORMATS}, got {animation_format!r}")
        pixel_w = 320 if pixel_width is None else pixel_width
        pixel_h = 240 if pixel_height is None else pixel_height
        for label, value, lo, hi in (
                ("pixel_width", pixel_w,
                 MIN_EXPORT_PIXELS_DIM, MAX_EXPORT_WIDTH),
                ("pixel_height", pixel_h,
                 MIN_EXPORT_PIXELS_DIM, MAX_EXPORT_HEIGHT)):
            if isinstance(value, bool) or not isinstance(
                    value, int) or not lo <= value <= hi:
                return _bad(f"{label} must be {lo}..{hi}, "
                            f"got {value!r}")
        if action == "animate" and animation_format not in \
                BINARY_ANIMATION_FORMATS and (
                pixel_width is not None
                or pixel_height is not None):
            return _bad(
                "pixel_width/pixel_height only apply to "
                "gif/png_sequence/avi/wav/webm/mp4 animate, not "
                f"animation_format={animation_format!r} "
                "(refused, never silently ignored)")
        if audio is not None and not isinstance(audio, bool):
            return _bad("audio must be a boolean")
        if audio_sample_rate is not None and (
                isinstance(audio_sample_rate, bool)
                or audio_sample_rate not in AUDIO_SAMPLE_RATES):
            return _bad(
                f"audio_sample_rate must be one of "
                f"{AUDIO_SAMPLE_RATES}, got "
                f"{audio_sample_rate!r}")
        if action == "animate" and audio \
                and animation_format not in \
                AUDIO_ANIMATION_FORMATS:
            return _bad(
                "audio mux requires animation_format in "
                f"{AUDIO_ANIMATION_FORMATS} (avi/webm/mp4 mux "
                "sound into the container; gif/png_sequence "
                "attach the WAV + sync manifest), got "
                f"{animation_format!r}")
        formats: list[str] = []
        poster_value = -1 if poster_index is None \
            else poster_index
        thumb_w = 80 if thumbnail_width is None \
            else thumbnail_width
        thumb_h = 60 if thumbnail_height is None \
            else thumbnail_height
        title_value = "" if publish_title is None \
            else publish_title
        if action == "gallery":
            formats, problem = _gallery_formats(gallery_formats)
            if problem:
                return _bad(problem)
            for label, value, lo, hi in (
                    ("poster_index", poster_value, -1,
                     MAX_ANIMATION_FRAMES - 1),
                    ("thumbnail_width", thumb_w, 16,
                     MAX_EXPORT_WIDTH),
                    ("thumbnail_height", thumb_h, 16,
                     MAX_EXPORT_HEIGHT)):
                if isinstance(value, bool) \
                        or not isinstance(value, int) \
                        or not lo <= value <= hi:
                    return _bad(
                        f"{label} must be {lo}..{hi}, "
                        f"got {value!r}")
            if not isinstance(title_value, str) \
                    or len(title_value) > 200:
                return _bad("publish_title must be a string "
                            "<= 200 chars")
        audio_value = bool(audio)
        rate_value = 22050 if audio_sample_rate is None \
            else audio_sample_rate
        if audio_sample_rate is not None and not (
                audio_value
                or (action == "animate" and animation_format in (
                    "avi", "wav", "webm", "mp4"))
                or (action == "gallery" and any(
                    fmt in ("avi", "wav", "webm", "mp4")
                    for fmt in formats))):
            return _bad(
                "audio_sample_rate only applies when audio "
                "is synthesized (audio=True or "
                "animation_format/gallery_formats avi/wav/webm/"
                "mp4), not "
                f"action={action!r} "
                "without audio (refused, never silently "
                "ignored)")
        if raw_steps not in (None, -1, 0):
            return _bad(
                f"steps={raw_steps!r} does not apply to "
                f"{action}; "
                "stride is the physics steps between frames "
                "(refused, never silently ignored)")
        if expected_frame_hash:
            return _bad("expected_frame_hash does not apply to "
                        f"{action}; replay an animation with "
                        "expected_chain_hash")
        if not isinstance(loop, bool):
            return _bad("loop must be a boolean")
        fps_value = 12 if fps is None else fps
        if isinstance(fps_value, bool) or not isinstance(
                fps_value, int) or not 1 <= fps_value <= 60:
            return _bad(f"fps must be 1..60, got {fps_value!r}")
        world_slug = world.strip() if isinstance(world, str) else ""
        if world and not isinstance(world, str):
            return _bad(f"world must be a slug string, "
                        f"got {world!r}")
        sources = [name for name, present in (
            ("snapshots", snapshots is not None),
            ("snapshot", snapshot is not None),
            ("world", bool(world_slug) or living),
            ("scene", scene is not None),
            ("preset", bool(preset))) if present]
        if len(sources) > 1:
            return _bad(
                f"{action} takes exactly one source, got "
                f"{sources}; pass snapshots, snapshot, world, "
                "scene, or preset alone (nothing is silently "
                "ignored)")
        if snapshots is not None:
            if frame_count is not None or stride is not None:
                return _bad(
                    "frame_count/stride do not apply to "
                    f"snapshots {action}: the frame count is "
                    "len(snapshots) and each frame is its own "
                    "tick (refused, never silently ignored)")
            if action == "gallery":
                out = _run_gallery(
                    lambda fmt: _animate_snapshots(
                        snapshots, animation_format=fmt,
                        fps=fps_value, loop=loop, cols=cols,
                        rows=rows, pixel_width=pixel_w,
                        pixel_height=pixel_h,
                        audio=audio_value,
                        audio_sample_rate=rate_value),
                    formats, poster_index=poster_value,
                    thumbnail_width=thumb_w,
                    thumbnail_height=thumb_h,
                    title=title_value, fps=fps_value,
                    pixel_width=pixel_w,
                    pixel_height=pixel_h)
            else:
                out = _animate_snapshots(
                    snapshots,
                    animation_format=animation_format,
                    fps=fps_value, loop=loop, cols=cols,
                    rows=rows, pixel_width=pixel_w,
                    pixel_height=pixel_h, audio=audio_value,
                    audio_sample_rate=rate_value)
        elif snapshot is not None or world_slug or living:
            frame_value = 24 if frame_count is None else frame_count
            stride_value = 5 if stride is None else stride
            for label, value, lo, hi in (
                    ("frame_count", frame_value, 1,
                     MAX_ANIMATION_FRAMES),
                    ("stride", stride_value, 1, MAX_STEPS)):
                if isinstance(value, bool) or not isinstance(
                        value, int) or not lo <= value <= hi:
                    return _bad(f"{label} must be {lo}..{hi}, "
                                f"got {value!r}")
            source = "payload"
            payload = snapshot
            if payload is None:
                fetched = _fetch_living_payload(world_slug)
                if fetched.get("ok") is False:
                    return fetched
                payload = fetched["payload"]
                source = fetched["source"]
            checked_snap = normalize_living_snapshot(payload)
            if checked_snap.get("ok") is False:
                return checked_snap
            snap = checked_snap["snapshot"]
            converted = living_snapshot_to_scene(snap)
            valid = validate_scene(converted["scene"])
            if valid.get("ok") is False:
                return _bad("converted scene refused by kernel: "
                            f"{valid['error']}")
            def _one_snapshot(fmt: str) -> dict[str, Any]:
                one = _animate_scene(
                    valid["scene"], from_preset=False,
                    animation_format=fmt,
                    frame_count=frame_value,
                    stride=stride_value, fps=fps_value,
                    loop=loop, cols=cols, rows=rows,
                    pixel_width=pixel_w, pixel_height=pixel_h,
                    audio=audio_value,
                    audio_sample_rate=rate_value,
                    chain_context={
                        "source": "living_world",
                        "world_id": snap["id"],
                        "tick": snap["tick"],
                        "snapshot_hash":
                            snap["snapshot_hash"]})
                if one.get("ok"):
                    one["world_id"] = snap["id"]
                return one
            if action == "gallery":
                out = _run_gallery(
                    _one_snapshot, formats,
                    poster_index=poster_value,
                    thumbnail_width=thumb_w,
                    thumbnail_height=thumb_h,
                    title=title_value, fps=fps_value,
                    pixel_width=pixel_w,
                    pixel_height=pixel_h)
            else:
                out = _one_snapshot(animation_format)
            if out.get("ok"):
                _, module_status = _living_world_module()
                out["source"] = source
                out["world_id"] = snap["id"]
                out["annotations"] = converted["annotations"]
                out["bridge_receipt"] = {
                    "world_id": snap["id"],
                    "world_name": snap["name"],
                    "world_seed": snap["seed"],
                    "tick": snap["tick"],
                    "season": snap["season"],
                    "snapshot_hash": snap["snapshot_hash"],
                    "scene_hash": valid["scene"]["scene_hash"],
                    "source": source,
                    "living_world_module": module_status,
                    "mapping": converted["mapping"],
                    "annotations": len(converted["annotations"]),
                    "note": "single living snapshot converted "
                            "to a scene and simulated forward "
                            "stride steps per frame; successive "
                            "tick history is snapshots animate, "
                            "never invented here",
                    "proof": "local-deterministic-simulation",
                }
                if isinstance(out.get("receipt"), dict):
                    out["receipt"]["living_world"] = {
                        "world_id": snap["id"],
                        "tick": snap["tick"],
                        "snapshot_hash": snap["snapshot_hash"],
                        "source": source}
        else:
            frame_value = 24 if frame_count is None else frame_count
            stride_value = 5 if stride is None else stride
            for label, value, lo, hi in (
                    ("frame_count", frame_value, 1,
                     MAX_ANIMATION_FRAMES),
                    ("stride", stride_value, 1, MAX_STEPS)):
                if isinstance(value, bool) or not isinstance(
                        value, int) or not lo <= value <= hi:
                    return _bad(f"{label} must be {lo}..{hi}, "
                                f"got {value!r}")
            raw_scene = scene
            if preset:
                if preset not in PRESETS:
                    return _bad(f"preset must be one of {PRESETS}")
                raw_scene = build_preset(preset, seed)
            if raw_scene is None:
                return _bad("animate requires scene, preset, "
                            "snapshot, snapshots, or world")
            checked = validate_scene(raw_scene)
            if checked.get("ok") is False:
                return checked
            if action == "gallery":
                out = _run_gallery(
                    lambda fmt: _animate_scene(
                        checked["scene"], from_preset=bool(preset),
                        animation_format=fmt,
                        frame_count=frame_value,
                        stride=stride_value, fps=fps_value,
                        loop=loop, cols=cols, rows=rows,
                        pixel_width=pixel_w,
                        pixel_height=pixel_h,
                        audio=audio_value,
                        audio_sample_rate=rate_value),
                    formats, poster_index=poster_value,
                    thumbnail_width=thumb_w,
                    thumbnail_height=thumb_h,
                    title=title_value, fps=fps_value,
                    pixel_width=pixel_w,
                    pixel_height=pixel_h)
            else:
                out = _animate_scene(
                    checked["scene"], from_preset=bool(preset),
                    animation_format=animation_format,
                    frame_count=frame_value, stride=stride_value,
                    fps=fps_value, loop=loop, cols=cols, rows=rows,
                    pixel_width=pixel_w, pixel_height=pixel_h,
                    audio=audio_value,
                    audio_sample_rate=rate_value)
        if out.get("ok") and expected_chain_hash:
            out["chain_match"] = \
                expected_chain_hash == out["chain_hash"]
            out["expected_chain_hash"] = expected_chain_hash
        return out
    if action in BRIDGE_ACTIONS:
        if scene is not None or preset:
            return _bad("bridge/frames take snapshot(s) or world, "
                        "not scene/preset")
        if action == "frames":
            if snapshots is None:
                return _bad("frames requires snapshots: successive "
                            "living_world payloads in tick order "
                            "(JSON list); a single snapshot bridges "
                            "with action=bridge")
            out = _bridge_frames(snapshots, format, steps, cols,
                                 rows)
            if out.get("ok") and expected_chain_hash:
                out["chain_match"] = \
                    expected_chain_hash == out["chain_hash"]
                out["expected_chain_hash"] = expected_chain_hash
            return out
        source = "payload"
        payload = snapshot
        if payload is None:
            if not isinstance(world, str):
                return _bad("world must be a living world slug")
            fetched = _fetch_living_payload(world.strip())
            if fetched.get("ok") is False:
                return fetched
            payload, source = fetched["payload"], fetched["source"]
        out = _bridge_one(payload, format, steps, cols, rows,
                          source)
        if out.get("ok") and expected_frame_hash:
            out["replay_match"] = expected_frame_hash == \
                out["bridge_receipt"]["frame_hash"]
            out["expected_frame_hash"] = expected_frame_hash
        return out
    raw_scene: Any = scene
    if preset:
        if preset not in PRESETS:
            return _bad(f"preset must be one of {PRESETS}")
        if scene is not None:
            return _bad("pass preset or scene, not both")
        raw_scene = build_preset(preset, seed)
    if raw_scene is None:
        return _bad("scene or preset is required for this action")
    checked = validate_scene(raw_scene)
    if checked.get("ok") is False:
        return checked
    norm = checked["scene"]
    if action == "validate":
        return {"ok": True, "scene_hash": norm["scene_hash"],
                "name": norm["name"], "seed": norm["seed"],
                "entities": len(norm["entities"]),
                "lights": len(norm["lights"]),
                "laws": sorted(key for key in
                               ("orbit_well", "pendulum_anchor")
                               if key in norm),
                "bounds": norm["bounds"], "camera": norm["camera"],
                "proof": "local-deterministic-simulation"}
    work = _work_pairs(norm, steps)
    if work > MAX_WORK_PAIRS:
        return _bad(f"work budget exceeded: {work:,} dynamic "
                    f"collision pair-steps > {MAX_WORK_PAIRS:,} "
                    f"(entities x steps); reduce entities or steps")
    state = _simulate_with_laws(norm, steps)
    receipt = _receipt(norm, state, format)
    out: dict[str, Any] = {"ok": True, "receipt": receipt}
    if action == "simulate":
        out["state"] = state
    elif action == "render":
        out["render"] = render_frame(norm, state, format, cols, rows)
        out["format"] = format
    elif action == "replay":
        if not expected_frame_hash:
            return _bad("replay requires expected_frame_hash")
        out["replay_match"] = \
            expected_frame_hash == receipt["frame_hash"]
        out["expected_frame_hash"] = expected_frame_hash
    return out


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "world_render",
        description=(
            "World-rendering kernel: deterministic entity/component "
            "scenes with fixed-timestep physics (gravity, impulse "
            "collisions, restitution, friction), material/light/"
            "camera contracts, and JSON/ASCII/SVG renders with "
            "hash receipts and replay. Plain words: 'render a "
            "bouncing ball scene', 'make a solar system seed 7', "
            "'render a city skyline at night as ascii', 'simulate "
            "rain for 120 steps', 'render my living world as "
            "ascii', 'bridge living world snapshot', "
            "'animate bouncing balls 24 frames'. Bridge/frames "
            "convert living_world snapshot/status payloads (or a "
            "world id when that organ is in tree) into kernel "
            "scenes with annotations and hash-chained frame "
            "receipts. Animate exports animated SVG/ascii "
            "filmstrip/JSON manifest/GIF89a (base64)/PNG "
            "frame-sequence video manifest/AVI (real RIFF "
            "mux: DIB frames + procedural PCM soundtrack "
            "interleaved, idx1)/WAV soundtrack synthesized "
            "from the same states (ambient/motion/contact/"
            "pluck), audio=True attaches WAV+sync manifest "
            "to gif/png_sequence, under frames/fps/pixel/"
            "byte/work/sample/encode-time budgets; webm/mp4 "
            "encode only through a probed ffmpeg provision "
            "(VP9/Opus, H.264/AAC, bounded subprocess, "
            "ffprobe+decode verified, encoder receipt bound "
            "to frame/chain/audio hashes) or refuse "
            "provision_required naming the missing "
            "binary/codec, never faked. Plain words: "
            "'export bouncing balls as gif', 'export "
            "bouncing balls as avi', 'export bouncing balls "
            "with sound', 'export bouncing balls as webm', "
            "'export bouncing balls as mp4', 'export "
            "bouncing balls gallery', 'publish packet for "
            "bouncing balls'. Gallery exports one frame "
            "chain as gif/webm/mp4/avi/png_sequence into a "
            "hash-bound manifest with poster+thumbnail, "
            "unavailable formats named per entry; publish "
            "packet binds the hashes for a host, "
            "deployed/published always False from this "
            "organ. gallery_audit read-only publish audit "
            "recomputes payload/container/dimension/"
            "duration/chain, provision honesty, poster/"
            "thumbnail binding, unavailable naming; forged "
            "deployed/published critical, closed finding "
            "vocabulary, secret/path echo refused, escaped "
            "digest, hash receipt; gallery_audit_verify "
            "recomputes the receipt. gallery_audit_watch "
            "diffs a fresh audit against the caller's "
            "previous audit/watch receipt (hash-verified, "
            "caller-owned receipt-only, no server state) "
            "into closed events baseline/no_change/"
            "new_finding/finding_resolved/provision_drift/"
            "forged_publish_attempt/recovered with a "
            "hash-bound watch receipt "
            "gallery_audit_watch_verify re-derives. "
            "gallery_audit_watch_deliver is the delivery "
            "seam over a hash-verified watch receipt: "
            "allowlisted channels, sealed spec, strict-bool "
            "authorize, caller-owned dedupe/cooldown (forged "
            "claims exempt), hash-chained ack/nack receipts, "
            "bounded retry, partial/dead-letter named, "
            "rung_down unverifiable/no-sender; injected "
            "sender only, no built-in send, this surface "
            "plans only; ack != fixed, fixture != live, "
            "deployed/published always False; "
            "gallery_audit_watch_delivery_verify re-derives "
            "pure-read. gallery_audit_watch_delivery_audit "
            "read-only delivery audit over caller-owned "
            "delivery receipts: hash-chain recomputation, "
            "expected envelopes re-derived, ack/nack/"
            "partial/dead-letter completeness, dedupe/"
            "cooldown forged-exempt, fixture-as-live/"
            "ack-as-fixed critical, forged deployed/"
            "published critical, secret/path refusal no "
            "echo, closed findings, hash receipt + verify; "
            "no sender called. "
            "gallery_audit_watch_delivery_audit_watch diffs "
            "a current delivery audit against the caller's "
            "previous delivery-audit/audit-watch receipt "
            "(hash-verified, receipt-only) under sealed "
            "thresholds (ack-rate floor/drop, dead-letter "
            "growth, gated severities) into closed events "
            "baseline/no_change/new_finding/finding_"
            "resolved/dead_letter_growth/ack_rate_drop/"
            "fixture_as_live/recovered/rung_down with a "
            "hash-bound watch receipt + verify; ack != "
            "fixed, fixture != live, deployed/published "
            "always False. "
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver is the delivery seam over a hash-"
            "verified delivery-audit-watch receipt: "
            "allowlisted channels, masked hashed targets, "
            "sealed spec, strict-bool authorize, caller-"
            "owned dedupe/cooldown (fixture_as_live "
            "forged claim exempt), hash-chained ack/nack/"
            "partial/dead-letter receipts, tampered watch "
            "rung_down; injected sender only, no built-in "
            "send, this surface plans only; ack != fixed, "
            "fixture != live, deployed/published always "
            "False; verify re-derives pure-read. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit read-only delivery audit "
            "over caller-owned audit-watch delivery "
            "receipts: hash-chain recomputation, "
            "expected envelopes re-derived from the "
            "sealed spec and hash-verified watch "
            "classification, ack/nack/partial/"
            "dead-letter completeness, dedupe/cooldown "
            "fixture_as_live forged-exempt, "
            "fixture-as-live/ack-as-fixed critical, "
            "forged deployed/published critical, "
            "secret/path refusal no echo, closed "
            "findings, hash receipt + verify; unkeyed "
            "sha256 is consistency not authenticity; "
            "no sender called. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch diffs a current "
            "audit-watch delivery audit against the "
            "caller's previous audit/audit-watch "
            "receipt (hash-verified, receipt-only) "
            "under sealed thresholds (ack-rate "
            "floor/drop, dead-letter growth, gated "
            "severities) into closed events "
            "baseline/no_change/new_finding/finding_"
            "resolved/dead_letter_growth/ack_rate_"
            "drop/fixture_as_live/recovered/rung_down "
            "with a hash-bound watch receipt + verify; "
            "ack != fixed, fixture != live, deployed/"
            "published always False. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver is the "
            "delivery seam over a hash-verified "
            "audit-watch delivery-audit-watch receipt: "
            "allowlisted channels, masked hashed "
            "targets, sealed spec, strict-bool "
            "authorize, caller-owned dedupe/cooldown "
            "(fixture_as_live forged claim exempt), "
            "hash-chained ack/nack/partial/dead-letter "
            "receipts, tampered watch rung_down; "
            "injected sender only, no built-in send, "
            "this surface plans only; ack != fixed, "
            "fixture != live, deployed/published "
            "always False; verify re-derives pure-read; "
            "unkeyed sha256 is consistency not "
            "authenticity. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit "
            "read-only delivery audit over caller-owned "
            "audit-watch delivery-audit-watch delivery "
            "receipts: hash-chain recomputation, "
            "expected envelopes re-derived from sealed "
            "spec + hash-verified watch classification, "
            "ack/nack/partial/dead-letter completeness, "
            "dedupe/cooldown fixture_as_live "
            "forged-exempt, fixture-as-live/ack-as-fixed "
            "critical, forged deployed/published "
            "critical, secret/path refusal no echo, "
            "closed findings, hash receipt; verify "
            "re-derives (re-audit with receipts); no "
            "sender called. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch diffs a current audit-watch "
            "delivery-audit-watch delivery audit "
            "against the caller's previous audit/"
            "audit-watch receipt (hash-verified, "
            "receipt-only) under sealed thresholds "
            "(ack-rate floor/drop, dead-letter "
            "growth, gated severities) into closed "
            "events baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down with a hash-bound watch "
            "receipt + verify; ack != fixed, fixture "
            "!= live, deployed/published always "
            "False. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver is the delivery seam over "
            "a hash-verified audit-watch delivery-"
            "audit-watch delivery-audit-watch "
            "receipt: allowlisted channels, masked "
            "hashed targets, sealed spec, strict-bool "
            "authorize, caller-owned dedupe/cooldown "
            "(fixture_as_live forged claim exempt), "
            "hash-chained ack/nack/partial/dead-letter "
            "receipts, tampered watch rung_down "
            "sender not called; injected sender "
            "only, no built-in send, this surface "
            "plans only; ack != fixed, fixture != "
            "live, deployed/published always False; "
            "verify re-derives pure-read; unkeyed "
            "sha256 is consistency not authenticity. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit read-only delivery "
            "audit over caller-owned audit-watch "
            "delivery-audit-watch delivery-audit-watch "
            "delivery receipts: hash-chain "
            "recomputation, expected envelopes "
            "re-derived from sealed spec + "
            "hash-verified watch classification, "
            "ack/nack/partial/dead-letter "
            "completeness, dedupe/cooldown "
            "fixture_as_live forged-exempt, "
            "fixture-as-live/ack-as-fixed critical, "
            "forged deployed/published critical, "
            "secret/path refusal no echo, closed "
            "findings, hash receipt; verify "
            "re-derives (re-audit with receipts); "
            "unkeyed sha256 is consistency not "
            "authenticity; no sender called. "
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch diffs a "
            "current delivery audit against the "
            "caller's previous audit/audit-watch "
            "receipt (hash-verified, receipt-only) "
            "under sealed thresholds (ack-rate "
            "floor/drop, dead-letter growth, gated "
            "severities) into closed events "
            "baseline/no_change/new_finding/finding_"
            "resolved/dead_letter_growth/ack_rate_"
            "drop/fixture_as_live/recovered/rung_down "
            "with a hash-bound watch receipt + verify; "
            "ack != fixed, fixture != live, deployed/"
            "published always False. "
            "Plain "
            "words: 'audit publish packet', 'watch "
            "publish packet audit', 'deliver gallery "
            "audit watch', 'audit gallery delivery "
            "receipts', 'watch gallery delivery audit', "
            "'deliver gallery delivery audit watch', "
            "'audit gallery delivery audit watch "
            "delivery receipts', 'watch gallery "
            "delivery audit watch delivery audit', "
            "'deliver gallery delivery audit watch "
            "delivery audit watch', 'audit gallery "
            "delivery audit watch delivery audit watch "
            "delivery receipts', 'watch gallery "
            "delivery audit watch delivery audit "
            "watch delivery audit', 'deliver gallery "
            "delivery audit watch delivery audit "
            "watch delivery audit watch', 'audit "
            "gallery delivery audit watch delivery "
            "audit watch delivery audit watch "
            "delivery receipts', 'watch gallery "
            "delivery audit watch delivery audit "
            "watch delivery audit watch delivery "
            "audit'. "
            "Actions: describe|validate|simulate|"
            "render|replay|ask|bridge|frames|animate|"
            "gallery|gallery_verify|gallery_audit|"
            "gallery_audit_verify|gallery_audit_watch|"
            "gallery_audit_watch_verify|"
            "gallery_audit_watch_deliver|"
            "gallery_audit_watch_delivery_verify|"
            "gallery_audit_watch_delivery_audit|"
            "gallery_audit_watch_delivery_audit_verify|"
            "gallery_audit_watch_delivery_audit_watch|"
            "gallery_audit_watch_delivery_audit_watch_"
            "verify|gallery_audit_watch_delivery_audit_"
            "watch_deliver|gallery_audit_watch_delivery_"
            "audit_watch_delivery_verify|gallery_audit_"
            "watch_delivery_audit_watch_delivery_audit|"
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify|gallery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch|gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify|gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver|gallery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_verify|gallery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit|gallery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify|gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch|gallery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "verify|gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "deliver|gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_verify|gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit|gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify|"
            "gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch|gallery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify. "
            "Local "
            "deterministic simulation, never observation."),
        capability=Capability.MEDIA,
        action_capabilities={
            "describe": Capability.MEM_READ,
            "validate": Capability.MEDIA,
            "simulate": Capability.MEDIA,
            "render": Capability.MEDIA,
            "replay": Capability.MEDIA,
            "ask": Capability.MEDIA,
            "bridge": Capability.MEDIA,
            "frames": Capability.MEDIA,
            "animate": Capability.MEDIA,
            "gallery": Capability.MEDIA,
            "gallery_verify": Capability.MEM_READ,
            "gallery_audit": Capability.MEM_READ,
            "gallery_audit_verify": Capability.MEM_READ,
            "gallery_audit_watch": Capability.MEM_READ,
            "gallery_audit_watch_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_deliver":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "verify": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_verify": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "verify": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver": Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch":
                Capability.MEM_READ,
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_verify":
                Capability.MEM_READ,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["world.scene", "world.seed", "render.format",
                       "living_world.snapshot",
                       "living_world.snapshots"],
            "outputs": ["world.frame", "render.svg", "render.ascii",
                        "world.receipt", "world.annotations",
                        "world.chain_receipt",
                        "render.animated_svg",
                        "render.ascii_filmstrip",
                        "render.animation_manifest",
                        "render.gif", "render.png_sequence",
                        "render.video_manifest", "render.avi",
                        "render.wav", "render.audio",
                        "render.mux_manifest", "render.webm",
                        "render.mp4",
                        "render.encoder_receipt",
                        "render.gallery_manifest",
                        "render.poster",
                        "render.thumbnail",
                        "render.publish_packet",
                        "render.gallery_audit_receipt",
                        "render.gallery_audit_watch_"
                        "receipt",
                        "render.gallery_audit_watch_"
                        "delivery_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_receipt",
                        "render.gallery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — describe|validate|simulate|render|"
                      "replay|ask|bridge|frames|animate|gallery|"
                      "gallery_verify|gallery_audit|"
                      "gallery_audit_verify|"
                      "gallery_audit_watch|"
                      "gallery_audit_watch_verify|"
                      "gallery_audit_watch_deliver|"
                      "gallery_audit_watch_delivery_"
                      "verify|gallery_audit_watch_"
                      "delivery_audit|gallery_audit_"
                      "watch_delivery_audit_verify|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch|gallery_audit_watch_"
                      "delivery_audit_watch_verify|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch_deliver|gallery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_verify|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_verify|gallery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_verify|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_deliver|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_verify|gallery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_verify|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch|gallery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_verify|gallery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_deliver|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_verify|gallery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit|gallery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_verify|"
                      "gallery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch|gallery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_"
                      "delivery_audit_watch_verify",
            "scene": "str — scene JSON (entities/lights/camera/"
                     "bounds/gravity/time)",
            "preset": "str — bouncing|orbit|skyline|rain|pendulum|"
                      "garden",
            "seed": "int — procedural seed",
            "steps": "int — fixed-dt steps 0..1000 (-1 = action "
                     "default: 120 scene, 0 bridge/frames)",
            "format": "str — json|ascii|svg",
            "text": "str — plain words for ask",
            "expected_frame_hash": "str — replay check hash",
            "cols": "int — ascii columns 16..200",
            "rows": "int — ascii rows 6..80",
            "snapshot": "str — living_world status/snapshot JSON "
                        "for bridge",
            "snapshots": "str — JSON list of successive living_"
                         "world payloads for frames",
            "world": "str — living world slug (bridge by id when "
                     "the organ is in tree)",
            "expected_chain_hash": "str — frames/animate chain "
                                   "replay check hash",
            "animation_format": "str — animated_svg|"
                                "ascii_filmstrip|json_manifest|"
                                "gif|png_sequence|avi|wav|webm|"
                                "mp4 (webm/mp4 via probed ffmpeg "
                                "provision, else "
                                "provision_required)",
            "audio": "bool — attach procedural WAV "
                     "soundtrack + sync manifest "
                     "(gif/png_sequence; implied by "
                     "avi/wav/webm/mp4)",
            "audio_sample_rate": "int — 8000|11025|16000|"
                                 "22050|44100|48000 "
                                 "(0 = default 22050)",
            "frame_count": "int — animation frames 1..64 "
                           "(0 = default 24; animate/gallery only)",
            "stride": "int — physics steps between frames "
                      "(0 = default 5; animate/gallery only)",
            "fps": "int — animation frames per second 1..60 "
                   "(0 = default 12; animate/gallery only)",
            "loop": "bool — loop animated SVG/GIF",
            "pixel_width": "int — gif/png/avi width 16..640 "
                           "(0 = default 320; animate/gallery only)",
            "pixel_height": "int — gif/png/avi height "
                            "16..480 (0 = default 240; "
                            "animate/gallery only)",
            "gallery_formats": "str — comma list gif|webm|"
                               "mp4|avi|png_sequence|wav "
                               "subset (gallery; empty = "
                               "all five containers, "
                               "unavailable named per entry)",
            "poster_index": "int — poster frame index, -1 = "
                            "middle frame, -2 = not passed "
                            "(gallery)",
            "thumbnail_width": "int — thumbnail PNG width "
                               "(0 = default 80; downscale "
                               "only, gallery)",
            "thumbnail_height": "int — thumbnail PNG height "
                                "(0 = default 60; downscale "
                                "only, gallery)",
            "publish_title": "str — publish packet title "
                             "(gallery)",
            "publish_packet": "str — packet JSON to "
                              "re-verify (gallery_verify); "
                              "valid never means deployed/"
                              "published",
            "gallery_manifest": "str — manifest JSON to "
                                "cross-check against the "
                                "packet (gallery_verify/"
                                "gallery_audit)",
            "audit_receipt": "str — audit receipt JSON to "
                             "recompute (gallery_audit_"
                             "verify); valid never means "
                             "deployed/published",
            "previous_audit_receipt": "str — previous "
                             "audit/watch receipt JSON "
                             "to diff against "
                             "(gallery_audit_watch; "
                             "hash-verified, caller-"
                             "owned, empty = baseline)",
            "watch_receipt": "str — watch receipt JSON to "
                             "re-derive (gallery_audit_"
                             "watch_verify) or deliver "
                             "(gallery_audit_watch_"
                             "deliver, hash-verified); "
                             "valid never means deployed/"
                             "published",
            "delivery_spec": "str — sealed delivery spec "
                             "JSON (allowlisted channel/"
                             "targets, label, min_severity, "
                             "max_attempts, cooldown; "
                             "gallery_audit_watch_deliver/"
                             "gallery_audit_watch_delivery_"
                             "audit_watch_deliver/gallery_"
                             "audit_watch_delivery_audit_"
                             "watch_delivery_audit_watch_"
                             "deliver)",
            "delivery_authorize": "bool — strict authorize "
                                  "for delivery; truthy "
                                  "refuses, no sender is "
                                  "injected on this surface "
                                  "so delivery plans only",
            "prior_delivery": "str — caller-owned prior "
                              "delivery receipt JSON for "
                              "dedupe/cooldown",
            "delivery_now": "int — caller-owned epoch for "
                            "cooldown (0 = not passed)",
            "delivery_receipt": "str — delivery receipt "
                                "JSON to re-derive "
                                "(gallery_audit_watch_"
                                "delivery_verify); ack "
                                "never means fixed/live",
            "delivery_receipts": "str — JSON delivery "
                                 "receipt or list (<=50) "
                                 "to audit (gallery_audit_"
                                 "watch_delivery_audit); "
                                 "read-only, no sender",
            "delivery_audit_receipt": "str — delivery "
                                      "audit receipt JSON "
                                      "to re-derive "
                                      "(gallery_audit_watch_"
                                      "delivery_audit_"
                                      "verify) or current "
                                      "audit to watch "
                                      "(gallery_audit_watch_"
                                      "delivery_audit_watch)",
            "previous_delivery_audit_receipt":
                "str — previous delivery-audit/"
                "audit-watch receipt JSON to diff "
                "against (gallery_audit_watch_delivery_"
                "audit_watch; hash-verified, caller-"
                "owned, empty = baseline)",
            "delivery_audit_watch_receipt":
                "str — delivery audit-watch receipt "
                "JSON to re-derive (gallery_audit_"
                "watch_delivery_audit_watch_verify) "
                "or deliver (gallery_audit_watch_"
                "delivery_audit_watch_deliver, hash-"
                "verified); valid never means "
                "deployed/published",
            "delivery_audit_watch_delivery_receipt":
                "str — audit-watch delivery receipt "
                "JSON to re-derive (gallery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "verify); ack never means fixed/live",
            "delivery_audit_watch_delivery_receipts":
                "str — JSON audit-watch delivery "
                "receipt or list (<=50) to audit "
                "(gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit); read-only, "
                "no sender",
            "delivery_audit_watch_delivery_audit_"
            "receipt":
                "str — audit-watch delivery audit "
                "receipt JSON to re-derive "
                "(gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_verify); valid "
                "never means fixed/live/deployed",
            "delivery_audit_watch_label":
                "str — sealed watch label <=80 "
                "(delivery audit watch)",
            "delivery_audit_watch_ack_rate_floor":
                "float — sealed ack-rate floor 0..1 "
                "(-1 = default 0; delivery audit watch)",
            "delivery_audit_watch_ack_rate_drop":
                "float — sealed ack-rate drop 0..1 "
                "(-1 = default 0.2; delivery audit "
                "watch)",
            "delivery_audit_watch_dead_letter_growth":
                "int — sealed dead-letter growth "
                "threshold 1..50 (0 = default 1; "
                "delivery audit watch)",
            "delivery_audit_watch_finding_severities":
                "str — comma list of gated finding "
                "severities (empty = critical,high; "
                "delivery audit watch)",
            "previous_delivery_audit_watch_delivery_"
            "audit_receipt":
                "str — previous audit-watch delivery "
                "audit/audit-watch receipt JSON to "
                "diff against (gallery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch; hash-verified, caller-owned, "
                "empty = baseline)",
            "delivery_audit_watch_delivery_audit_"
            "watch_receipt":
                "str — audit-watch delivery audit "
                "watch receipt JSON to re-derive "
                "(gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_verify) "
                "or deliver (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_deliver, hash-verified); "
                "valid never means deployed/published",
            "delivery_audit_watch_delivery_audit_"
            "watch_label":
                "str — sealed watch label <=80 "
                "(audit-watch delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_ack_rate_floor":
                "float — sealed ack-rate floor 0..1 "
                "(-1 = default 0; audit-watch "
                "delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_ack_rate_drop":
                "float — sealed ack-rate drop 0..1 "
                "(-1 = default 0.2; audit-watch "
                "delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_dead_letter_growth":
                "int — sealed dead-letter growth "
                "threshold 1..50 (0 = default 1; "
                "audit-watch delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_finding_severities":
                "str — comma list of gated finding "
                "severities (empty = critical,high; "
                "audit-watch delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt":
                "str — audit-watch delivery-audit-"
                "watch delivery receipt JSON to "
                "re-derive (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_verify); ack "
                "never means fixed/live",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipts":
                "str — JSON audit-watch delivery-"
                "audit-watch delivery receipt or "
                "list (<=50) to audit (gallery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit); read-only, no sender",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt":
                "str — audit-watch delivery-audit-"
                "watch delivery audit receipt JSON "
                "to re-derive (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "verify) or current audit to watch "
                "(gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch); valid never "
                "means fixed/live/deployed",
            "previous_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt":
                "str — previous audit-watch "
                "delivery-audit-watch delivery "
                "audit/audit-watch receipt JSON to "
                "diff against (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch; "
                "hash-verified, caller-owned, "
                "empty = baseline)",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt":
                "str — audit-watch delivery-audit-"
                "watch delivery audit watch receipt "
                "JSON to re-derive (gallery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_verify), deliver "
                "(gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver, "
                "hash-verified) or cross-bind a "
                "delivery audit (gallery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit); valid never "
                "means deployed/published",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_label":
                "str — sealed watch label <=80 "
                "(audit-watch delivery-audit-watch "
                "delivery audit watch)",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_ack_rate_floor":
                "float — sealed ack-rate floor 0..1 "
                "(-1 = default 0; audit-watch "
                "delivery-audit-watch delivery "
                "audit watch)",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_ack_rate_drop":
                "float — sealed ack-rate drop 0..1 "
                "(-1 = default 0.2; audit-watch "
                "delivery-audit-watch delivery "
                "audit watch)",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_dead_letter_growth":
                "int — sealed dead-letter growth "
                "threshold 1..50 (0 = default 1; "
                "audit-watch delivery-audit-watch "
                "delivery audit watch)",
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_finding_severities":
                "str — comma list of gated finding "
                "severities (empty = critical,high; "
                "audit-watch delivery-audit-watch "
                "delivery audit watch)",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt":
                "str — audit-watch delivery-audit-"
                "watch delivery-audit-watch delivery "
                "receipt JSON to re-derive (gallery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_verify); ack "
                "never means fixed/live",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipts":
                "str — JSON list of audit-watch "
                "delivery-audit-watch delivery-"
                "audit-watch delivery receipts to "
                "audit (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit); ack "
                "never means fixed/live",
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_receipt":
                "str — delivery audit receipt JSON "
                "to re-derive (gallery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "verify) or current audit to watch "
                "(gallery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch); valid never "
                "means fixed/live/deployed",
            "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":
                "str — previous delivery audit / "
                "audit-watch receipt JSON to diff "
                "against (delivery audit watch; "
                "hash-verified, caller-owned, "
                "empty = baseline)",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":
                "str — delivery audit watch "
                "receipt JSON to re-derive "
                "(delivery audit watch verify); "
                "valid never means "
                "deployed/published",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label":
                "str — sealed watch label <=80 "
                "(delivery audit watch)",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor":
                "float — sealed ack-rate floor 0..1 "
                "(-1 = default 0; delivery audit "
                "watch)",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop":
                "float — sealed ack-rate drop 0..1 "
                "(-1 = default 0.2; delivery audit "
                "watch)",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth":
                "int — sealed dead-letter growth "
                "threshold 1..50 (0 = default 1; "
                "delivery audit watch)",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities":
                "str — comma list of gated finding "
                "severities (empty = critical,high; "
                "delivery audit watch)",
        },
        examples=["render a bouncing ball scene",
                  "make a solar system seed 7",
                  "render a city skyline at night as ascii",
                  "render my living world as ascii",
                  "bridge living world snapshot",
                  "animate bouncing balls 24 frames",
                  "animate my living world 24 frames",
                  "export bouncing balls as gif",
                  "export bouncing balls as avi",
                  "export bouncing balls with sound",
                  "export bouncing balls as webm",
                  "export bouncing balls as mp4",
                  "export bouncing balls gallery",
                  "publish packet for bouncing balls",
                  "audit publish packet",
                  "watch publish packet audit",
                  "deliver gallery audit watch",
                  "audit gallery delivery receipts",
                  "watch gallery delivery audit",
                  "deliver gallery delivery audit watch",
                  "audit gallery delivery audit watch "
                  "delivery receipts",
                  "watch gallery delivery audit watch "
                  "delivery audit",
                  "deliver gallery delivery audit "
                  "watch delivery audit watch",
                  "audit gallery delivery audit "
                  "watch delivery audit watch "
                  "delivery receipts",
                  "watch gallery delivery audit "
                  "watch delivery audit watch "
                  "delivery audit",
                  "deliver gallery delivery audit "
                  "watch delivery audit watch "
                  "delivery audit watch",
                  "audit gallery delivery audit "
                  "watch delivery audit watch "
                  "delivery audit watch delivery "
                  "receipts",
                  "watch gallery delivery audit "
                  "watch delivery audit watch "
                  "delivery audit watch delivery "
                  "audit"],
    )
    def world_render_tool(
            action: str = "describe", scene: str = "",
            preset: str = "", seed: int = 0, steps: int = -1,
            format: str = "svg", text: str = "",
            expected_frame_hash: str = "",
            cols: int = 72, rows: int = 24,
            snapshot: str = "", snapshots: str = "",
            world: str = "",
            expected_chain_hash: str = "",
            animation_format: str = "animated_svg",
            frame_count: int = 0, stride: int = 0,
            fps: int = 0, loop: bool = True,
            pixel_width: int = 0,
            pixel_height: int = 0, audio: bool = False,
            audio_sample_rate: int = 0,
            gallery_formats: str = "",
            poster_index: int = -2,
            thumbnail_width: int = 0,
            thumbnail_height: int = 0,
            publish_title: str = "",
            publish_packet: str = "",
            gallery_manifest: str = "",
            audit_receipt: str = "",
            previous_audit_receipt: str = "",
            watch_receipt: str = "",
            delivery_spec: str = "",
            delivery_authorize: bool = False,
            prior_delivery: str = "",
            delivery_now: int = 0,
            delivery_receipt: str = "",
            delivery_receipts: str = "",
            delivery_audit_receipt: str = "",
            previous_delivery_audit_receipt: str = "",
            delivery_audit_watch_receipt: str = "",
            delivery_audit_watch_label: str = "",
            delivery_audit_watch_ack_rate_floor:
                float = -1.0,
            delivery_audit_watch_ack_rate_drop:
                float = -1.0,
            delivery_audit_watch_dead_letter_growth:
                int = 0,
            delivery_audit_watch_finding_severities:
                str = "",
            delivery_audit_watch_delivery_receipt:
                str = "",
            delivery_audit_watch_delivery_receipts:
                str = "",
            delivery_audit_watch_delivery_audit_receipt:
                str = "",
            previous_delivery_audit_watch_delivery_audit_receipt:
                str = "",
            delivery_audit_watch_delivery_audit_watch_receipt:
                str = "",
            delivery_audit_watch_delivery_audit_watch_label:
                str = "",
            delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                float = -1.0,
            delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                float = -1.0,
            delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                int = 0,
            delivery_audit_watch_delivery_audit_watch_finding_severities:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_receipt:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                str = "",
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                float = -1.0,
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                float = -1.0,
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                int = 0,
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts:
                str = "",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                str = "",
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label:
                str = "",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor:
                float = -1.0,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop:
                float = -1.0,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth:
                int = 0,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities:
                str = ""
            ) -> dict[str, Any]:
        return world_render(
            action=action, scene=scene or None, preset=preset,
            seed=seed, steps=steps, format=format, text=text,
            expected_frame_hash=expected_frame_hash,
            cols=cols, rows=rows, snapshot=snapshot or None,
            snapshots=snapshots or None, world=world,
            expected_chain_hash=expected_chain_hash,
            animation_format=animation_format,
            frame_count=frame_count or None,
            stride=stride or None, fps=fps or None,
            loop=loop, pixel_width=pixel_width or None,
            pixel_height=pixel_height or None,
            audio=True if audio else None,
            audio_sample_rate=audio_sample_rate or None,
            gallery_formats=gallery_formats or None,
            poster_index=(poster_index
                          if poster_index != -2 else None),
            thumbnail_width=thumbnail_width or None,
            thumbnail_height=thumbnail_height or None,
            publish_title=publish_title or None,
            publish_packet=publish_packet or None,
            gallery_manifest=gallery_manifest or None,
            audit_receipt=audit_receipt or None,
            previous_audit_receipt=(
                previous_audit_receipt or None),
            watch_receipt=watch_receipt or None,
            delivery_spec=delivery_spec or None,
            delivery_authorize=(
                delivery_authorize
                if action in (
                    "gallery_audit_watch_deliver",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_deliver",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_deliver",
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_deliver")
                else None),
            prior_delivery=prior_delivery or None,
            delivery_now=delivery_now or None,
            delivery_receipt=delivery_receipt or None,
            delivery_receipts=delivery_receipts or None,
            delivery_audit_receipt=(
                delivery_audit_receipt or None),
            previous_delivery_audit_receipt=(
                previous_delivery_audit_receipt or None),
            delivery_audit_watch_receipt=(
                delivery_audit_watch_receipt or None),
            delivery_audit_watch_label=(
                delivery_audit_watch_label or None),
            delivery_audit_watch_ack_rate_floor=(
                delivery_audit_watch_ack_rate_floor
                if delivery_audit_watch_ack_rate_floor
                != -1.0 else None),
            delivery_audit_watch_ack_rate_drop=(
                delivery_audit_watch_ack_rate_drop
                if delivery_audit_watch_ack_rate_drop
                != -1.0 else None),
            delivery_audit_watch_dead_letter_growth=(
                delivery_audit_watch_dead_letter_growth
                or None),
            delivery_audit_watch_finding_severities=(
                delivery_audit_watch_finding_severities
                or None),
            delivery_audit_watch_delivery_receipt=(
                delivery_audit_watch_delivery_receipt
                or None),
            delivery_audit_watch_delivery_receipts=(
                delivery_audit_watch_delivery_receipts
                or None),
            delivery_audit_watch_delivery_audit_receipt=(
                delivery_audit_watch_delivery_audit_receipt
                or None),
            previous_delivery_audit_watch_delivery_audit_receipt=(
                previous_delivery_audit_watch_delivery_audit_receipt
                or None),
            delivery_audit_watch_delivery_audit_watch_receipt=(
                delivery_audit_watch_delivery_audit_watch_receipt
                or None),
            delivery_audit_watch_delivery_audit_watch_label=(
                delivery_audit_watch_delivery_audit_watch_label
                or None),
            delivery_audit_watch_delivery_audit_watch_ack_rate_floor=(
                delivery_audit_watch_delivery_audit_watch_ack_rate_floor
                if delivery_audit_watch_delivery_audit_watch_ack_rate_floor
                != -1.0 else None),
            delivery_audit_watch_delivery_audit_watch_ack_rate_drop=(
                delivery_audit_watch_delivery_audit_watch_ack_rate_drop
                if delivery_audit_watch_delivery_audit_watch_ack_rate_drop
                != -1.0 else None),
            delivery_audit_watch_delivery_audit_watch_dead_letter_growth=(
                delivery_audit_watch_delivery_audit_watch_dead_letter_growth
                or None),
            delivery_audit_watch_delivery_audit_watch_finding_severities=(
                delivery_audit_watch_delivery_audit_watch_finding_severities
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_receipt=(
                delivery_audit_watch_delivery_audit_watch_delivery_receipt
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=(
                delivery_audit_watch_delivery_audit_watch_delivery_receipts
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=(
                delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt
                or None),
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt=(
                previous_audit_watch_delivery_audit_watch_delivery_audit_receipt
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_receipt
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_label
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor=(
        audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
        if audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
                != -1.0 else None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
        if audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
                != -1.0 else None),
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth=(
        audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth
                or None),
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=(
        audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt=(
                delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=(
                delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts
                or None),
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=(
                delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt
                or None),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=(
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
                if audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor
                != -1.0 else None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
                if audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop
                != -1.0 else None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth
                or None),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities=(
                audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities
                or None))
