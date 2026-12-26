"""RuntimeMocapMixin: PartnerRuntime command group (mocap + rig)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)


class RuntimeMocapMixin:
    """RuntimeMocapMixin for :class:`PartnerRuntime`."""

    # ── mocap + rig: /mocap ─────────────────────────────────────────────
    def _control_mocap(self, tail: str, chat_key: str,
                       message: Any = None) -> str:
        """Motion capture and the VTuber rig, live from any chat.

        /mocap status                             store channels + engines
        /mocap channels                           channels, paged plain words
        /mocap engines                            router engines
        /mocap subscribers                        who is watching
        /mocap home                               where Devon's files live
        /mocap actions                            every mocap action
        /mocap rig list                           loaded rig sessions
        /mocap rig load [name]                    load a rig (default rig)
        /mocap rig status [name]                  a session's rig + remap
        /mocap rig pose [name] [frame JSON]       drive one frame
        /mocap rig render [name]                  render the pose (PNG)
        /mocap rig drive <bvh> [text]             drive a take, render it
        /mocap rig export <bvh> [text]            drive a take, BVH back out
        /mocap ingest start [live|fixture] [name] start polling a source
        /mocap ingest stop [name]                 stop + drop a session
        /mocap ingest status [name]               frames/points/drops
        /mocap ingest tick [name] [n]             poll n frames by hand
        /mocap ingest publish [live|fixture]      one frame, no session
        /mocap mvn listen [name] [host] [port]    listen for MVN datagrams
        /mocap mvn send [name] [host] [port]      send one store frame
        /mocap mvn replay <pcap> [name]           replay a capture to a host
        /mocap mvn stop [name]                    stop an MVN session
        /mocap mvn status [name]                  MVN sessions
        /mocap mvn decode <pcap>                  decode a capture, no UDP
        /mocap mvn names                          the MVN segment tables
        /mocap kinect record <out.mkv> [frames N] [tag KEY=VALUE ...]
                                                  record a live Kinect
        /mocap kinect playback <file.mkv> [op] [count N]
                                                  read a recording back
        /mocap kinect status                      probe the Kinect SDKs
        """
        from ...media.mocap.bvh import SkeletonFrame
        from ...media.mocap.errors import MocapError
        from ...media.rig import (
            FaceInput,
            get_session,
            list_sessions,
            load_session,
            load_take_bvh,
        )
        from ...media.rig.errors import RigError
        from ...tools.mocap import _STORE

        parts = (tail or "").split()
        if not parts:
            return self._control_mocap_help()
        verb0 = parts[0].lower()
        if verb0 in ("channels", "engines", "subscribers",
                     "home", "actions"):
            from ...tools.mocap import mocap_query
            result = mocap_query(verb0, limit=100)
            return result.get("reply") or "mocap: done"
        if verb0 == "status":
            from ...tools.mocap import mocap_query
            result = mocap_query("status")
            return result.get("reply") or "mocap: done"
        if parts[0] == "ingest":
            return self._control_mocap_ingest(parts[1:])
        if parts[0] == "mvn":
            return self._control_mocap_mvn(parts[1:], chat_key)
        if parts[0] == "kinect":
            return self._control_mocap_kinect(parts[1:], chat_key)
        if parts[0] != "rig":
            return self._control_mocap_help()
        verb = parts[1] if len(parts) > 1 else ""
        name = "default"
        rest = parts[2:]
        if verb in ("load", "status", "pose", "render") and rest \
                and not rest[0].startswith("{"):
            name = rest[0]
            rest = rest[1:]
        try:
            if verb == "list":
                sessions = list_sessions()
                lines = ["rig sessions:"]
                for entry in sessions:
                    lines.append(
                        f"  {entry['name']}: {entry['rig']} "
                        f"({entry['bones']} bones, "
                        f"remap {entry['remap_dialect']}, "
                        f"{entry['width']}x{entry['height']} "
                        f"@{entry['fps']}fps)")
                return "\n".join(lines)
            if verb == "load":
                session = load_session(name)
                return (f"rig {session.rig.name} loaded as {name} "
                        f"({len(session.rig.bones)} bones, remap "
                        f"{session.remap.dialect})")
            if verb == "status":
                session = get_session(name)
                info = dict({"name": name}, **session.to_dict())
                return json.dumps(info, indent=2)
            session = get_session(name)
            if verb == "pose":
                face = None
                frame = None
                for token in rest:
                    if token.startswith("{"):
                        try:
                            raw = json.loads(token)
                        except ValueError:
                            return "pose frame/face must be JSON"
                        if isinstance(raw, dict) and (
                                "blendshapes" in raw
                                or "viseme" in raw
                                or "text" in raw):
                            laughter = raw.get("laughter") or 0.0
                            if isinstance(laughter, bool) or not \
                                    isinstance(laughter,
                                               (int, float)):
                                return ("pose face laughter must "
                                        "be a number")
                            face = FaceInput(
                                blendshapes=raw.get("blendshapes"),
                                viseme=raw.get("viseme"),
                                text=raw.get("text"),
                                laughter=float(laughter))
                        elif isinstance(raw, dict):
                            values = {}
                            for k, vals in raw.items():
                                if isinstance(vals, (str, bytes)) \
                                        or not isinstance(
                                            vals, (list, tuple)) \
                                        or any(
                                            isinstance(v, bool)
                                            or not isinstance(
                                                v, (int, float))
                                            for v in vals):
                                    return ("pose frame values "
                                            "must be numbers per "
                                            "joint")
                                values[str(k)] = tuple(
                                    float(v) for v in vals)
                            frame = SkeletonFrame(values=values)
                pose = session.drive_frame(frame, face)
                return (f"pose f:{pose.seq} viseme {pose.viseme} "
                        f"mouth={tuple(round(v, 2) for v in pose.mouth)}"
                        + (f" unmapped: {', '.join(pose.unmapped)}"
                           if pose.unmapped else "")
                        + (" STALE" if pose.stale else ""))
            if verb == "render":
                pose = session.drive_frame(None)
                rgb = session.render_frame(pose)
                return (f"pose f:{pose.seq} rendered "
                        f"({len(rgb)} bytes RGB, "
                        f"{session.width}x{session.height}) — "
                        f"use nm mocap rig render --out PATH.png "
                        f"for the file")
            if verb in ("drive", "export"):
                if not rest:
                    return f"/mocap rig {verb} needs a BVH path"
                take = load_take_bvh(rest[0])
                text = " ".join(rest[1:]) or None
                posed = session.drive_take(
                    take["skeleton"], take["frames"], text=text)
                if verb == "export":
                    result = session.export_bvh(
                        posed, f"rig-drive-{name}.bvh", store=_STORE)
                    return (f"exported {result['frames']} frames to "
                            f"{result['path']}")
                return (f"drove {len(posed)} frames "
                        f"(visemes: "
                        f"{', '.join(p.viseme for p in posed[:8])}"
                        f"{'…' if len(posed) > 8 else ''})")
        except RigError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap", exc)
            return f"rig: {exc}"
        except MocapError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap", exc)
            return f"ingest: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap", exc)
            return f"mocap failed: {exc}"
        return self._control_mocap_help()

    def _control_mocap_ingest(self, parts: list[str]) -> str:
        """``/mocap ingest …`` — the polling pipeline from chat.

        Chat takes the simple shape only: a source name and a
        session name. The full option set lives on the ``mocap``
        brain tool and ``nm mocap ingest``. Named refusals (no
        device, no pyzmq, unknown session) come back as plain
        words, never a traceback.
        """
        from ...hardware.kinect import KinectError
        from ...media.mocap.errors import MocapError
        from ...media.mocap.ingest import (
            IngestOptions,
            drop_session,
            get_session,
            list_sessions,
            open_session,
            open_source,
            publish_one_frame,
        )
        from ...tools.mocap import _STORE

        if not parts:
            return self._control_mocap_help()
        verb = parts[0]
        rest = parts[1:]
        try:
            if verb == "status":
                if rest:
                    status = get_session(rest[0]).status()
                    return self._ingest_status_line(status)
                sessions = list_sessions()
                if not sessions:
                    return "no ingest sessions running"
                return "\n".join(
                    self._ingest_status_line(s)
                    for s in sessions)
            if verb == "publish":
                source = rest[0] if rest else "fixture"
                receipt = publish_one_frame(
                    _STORE, source, IngestOptions())
                if receipt.get("frame") is None:
                    return (f"ingest publish dropped: "
                            f"{receipt.get('reason', 'unknown')}")
                return (f"ingest publish: frame {receipt['frame']} "
                        f"{receipt['points']} points "
                        f"({receipt['color']})")
            if verb == "stop":
                name = rest[0] if rest else "default"
                drop_session(name)
                return f"ingest session {name} stopped"
            if verb == "tick":
                name = rest[0] if rest else "default"
                count = int(rest[1]) if len(rest) > 1 else 1
                session = get_session(name)
                receipts = session.run(count)
                done = [r for r in receipts
                        if r.get("frame") is not None]
                return (f"ingest {name}: {len(done)}/{count} frames, "
                        f"{sum(r['points'] for r in done)} points")
            if verb == "start":
                source = rest[0] if rest else "fixture"
                name = rest[1] if len(rest) > 1 else "default"
                options = IngestOptions()
                src = open_source(source, options)
                try:
                    session = open_session(name, src, options,
                                           store=_STORE)
                except Exception:
                    src.close()
                    raise
                status = session.start()
                return (f"ingest session {name} started "
                        f"({source} @ {options.fps}fps, "
                        f"ZeroMQ {options.zmq_endpoint}) — "
                        f"state {status['state']}")
        except MocapError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin"
                "._control_mocap_ingest", exc)
            return f"ingest: {exc}"
        except KinectError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin"
                "._control_mocap_ingest", exc)
            return f"ingest: {exc}"
        except (ValueError, TypeError) as exc:
            return f"ingest: {exc}"
        return self._control_mocap_help()

    @staticmethod
    def _ingest_status_line(status: dict) -> str:
        drops = status["drops"]
        return (f"{status['name']}: {status['state']} "
                f"({status['source']}) frames={status['frames']} "
                f"points={status['points_total']} "
                f"last={status['points_last']} "
                f"drops timeouts={drops['timeouts']} "
                f"conversion={drops['conversion_errors']} "
                f"store={drops['store_errors']} "
                f"zmq={drops['zmq_errors']} "
                f"fps {status['fps_achieved']}/{status['fps_target']}"
                + (f" last error: {status['last_error']}"
                   if status["last_error"] else ""))

    def _control_mocap_help(self) -> str:
        return (
            "/mocap status | channels | engines | subscribers | "
            "home | actions | rig list | rig load [name] | "
            "rig status [name] | rig pose [name] [frame JSON] | "
            "rig render [name] | rig drive <bvh> [text] | "
            "rig export <bvh> [text] | ingest start [live|fixture] "
            "[name] | ingest stop [name] | ingest status [name] | "
            "ingest tick [name] [n] | ingest publish [live|fixture] | mvn listen [name] [host] [port] | mvn send [name] [host] [port] | mvn replay <pcap> [name] | mvn stop [name] | mvn status [name] | mvn decode <pcap> | mvn names | kinect record <out.mkv> [frames N] [tag KEY=VALUE ...] | kinect playback <file.mkv> [op] [count N] | kinect status")

    def _control_mocap_mvn(self, parts: list[str],
                           chat_key: str) -> str:
        """Xsens MVN wire, live from any chat — the same sessions
        the ``mocap`` brain tool and ``nm mocap mvn`` drive."""
        from ...media.mocap.errors import MocapError
        from ...tools.mocap import _mvn_action

        if not parts:
            return self._control_mocap_help()
        verb = parts[0]
        rest = parts[1:]
        name = "default"
        if verb in ("listen", "send", "replay", "stop", "status") \
                and rest:
            name = rest[0]
            rest = rest[1:]
        try:
            if verb == "listen":
                host = rest[0] if rest else "0.0.0.0"
                port = int(rest[1]) if len(rest) > 1 else 9763
                info = _mvn_action("mvn_listen", name,
                                   {"host": host, "port": port}, [])
                return (f"mvn {name} listening on "
                        f"{info['target']}")
            if verb == "send":
                host = rest[0] if rest else "127.0.0.1"
                port = int(rest[1]) if len(rest) > 1 else 9763
                receipt = _mvn_action(
                    "mvn_send", name,
                    {"host": host, "port": port}, [])
                note = (f" unmapped: {', '.join(receipt['unmapped'])}"
                        if receipt["unmapped"] else "")
                return (f"mvn {name} sent sample "
                        f"{receipt['sample']} "
                        f"({receipt['segments']} segments, "
                        f"{receipt['sent']} bytes){note}")
            if verb == "replay":
                if not rest:
                    return "/mocap mvn replay needs a pcap path"
                info = _mvn_action("mvn_replay", name, {}, [rest[0]])
                return (f"mvn {name} replaying {rest[0]} to "
                        f"{info['target']}")
            if verb == "stop":
                _mvn_action("mvn_stop", name, {}, [])
                return f"mvn {name} stopped"
            if verb == "status":
                if name != "default" or rest:
                    info = _mvn_action("mvn_status", name, {}, [])
                    return json.dumps(info, indent=2)
                info = _mvn_action("mvn_status", "", {}, [])
                sessions = info["sessions"]
                if not sessions:
                    return "mvn sessions: none"
                lines = ["mvn sessions:"]
                for entry in sessions:
                    lines.append(
                        f"  {entry['name']}: {entry['kind']} "
                        f"{entry['target']} "
                        f"({entry['counts']})")
                return "\n".join(lines)
            if verb == "decode":
                if not rest:
                    return "/mocap mvn decode needs a pcap path"
                info = _mvn_action("mvn_decode", "", {}, [rest[0]])
                return (f"mvn decode {rest[0]}: "
                        f"{info['pcap_counts']['packets']} packets, "
                        f"{info['frames']} frames, "
                        f"{info['tables']} name tables, "
                        f"{info['dropped']} dropped")
            if verb == "names":
                info = _mvn_action("mvn_names", "", {}, [])
                return (f"mvn wire table: "
                        f"{len(info['wire_2022'])} segments "
                        f"(Pelvis 1 … LeftFifthTip 63); spec table: "
                        f"{len(info['spec_23_segment'])} segments "
                        f"(LeftFoot 23, LeftToe 24, no ID 22)")
        except MocapError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_mvn",
                exc)
            return f"mvn: {exc}"
        except (OSError, ValueError) as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_mvn",
                exc)
            return f"mvn: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_mvn",
                exc)
            return f"mocap failed: {exc}"
        return self._control_mocap_help()

    def _control_mocap_kinect(self, parts: list[str],
                              chat_key: str) -> str:
        """Kinect record/playback, live from any chat — the same
        sessions the ``mocap`` brain tool and ``nm mocap kinect``
        drive."""
        from ...hardware.kinect.errors import KinectError
        from ...tools.mocap import _kinect_action

        if not parts:
            return self._control_mocap_help()
        verb = parts[0]
        rest = parts[1:]

        def _kv(tokens: list[str]) -> dict[str, str]:
            values: dict[str, str] = {}
            for token in tokens:
                if "=" not in token:
                    raise ValueError(
                        f"expected KEY=VALUE, got {token!r}")
                key, value = token.split("=", 1)
                values[key.strip()] = value
            return values

        try:
            if verb == "record":
                if not rest:
                    return "/mocap kinect record needs an .mkv path"
                out = rest[0]
                kv = _kv(rest[1:])
                tags: dict[str, str] = {}
                for token in rest[1:]:
                    if token.startswith("tag="):
                        if "=" not in token[4:]:
                            return ("kinect record tag needs "
                                    "tag=KEY=VALUE")
                        key, value = token[4:].split("=", 1)
                        tags[key.strip()] = value
                params = {"frames": int(kv.get("frames") or 30),
                          "device_index": int(kv.get("device") or 0),
                          "timeout_ms": int(kv.get("timeout") or 1000),
                          "imu": kv.get("imu", "on").lower() != "off",
                          "tags": tags,
                          "color_format": kv.get("color-format",
                                                 "MJPG"),
                          "color_resolution": kv.get(
                              "color-resolution", "720P"),
                          "depth_mode": kv.get(
                              "depth-mode", "WFOV_2X2BINNED"),
                          "camera_fps": kv.get("camera-fps", "30")}
                summary = _kinect_action("kinect_record", "", params,
                                         [], out)
                return (f"recorded {summary['frames_written']} "
                        f"frames ({summary['imu_samples']} IMU) to "
                        f"{summary['path']}")
            if verb == "playback":
                if not rest:
                    return "/mocap kinect playback needs an .mkv path"
                path = rest[0]
                tokens = rest[1:]
                op = "info"
                if tokens and "=" not in tokens[0]:
                    op = tokens[0]
                    tokens = tokens[1:]
                kv = _kv(tokens)
                params = {"op": op,
                          "count": int(kv.get("count") or 5),
                          "direction": kv.get("direction", "next"),
                          "origin": kv.get("origin", "begin"),
                          "name": kv.get("name", ""),
                          "track": kv.get("track", "")}
                if "seek" in kv:
                    params["seek_usec"] = int(kv["seek"])
                result = _kinect_action("kinect_playback", "", params,
                                        [path], "")
                if op == "info":
                    return json.dumps(result, indent=2)
                if op == "tracks":
                    lines = [f"tracks in {path} "
                             f"({result['track_count']}):"]
                    for entry in result["tracks"]:
                        line = f"  {entry['name']}"
                        if entry.get("builtin"):
                            line += " (builtin)"
                        if entry.get("video_settings"):
                            vs = entry["video_settings"]
                            line += (f" {vs['width']}x{vs['height']} "
                                     f"@{vs['framerate']}fps")
                        lines.append(line)
                    return "\n".join(lines)
                if op == "read":
                    lines = [f"read {result['captures_returned']} "
                             f"captures from {path}"
                             + (" (EOF)" if result["eof"] else "")]
                    for capture in result["captures"]:
                        depth = capture["depth"]
                        color = capture["color"]
                        stamp = (depth["device_timestamp_usec"]
                                 if depth else None)
                        bits = [f"@{stamp}us"]
                        if color:
                            bits.append(f"color {color['width']}x"
                                        f"{color['height']}")
                        if depth:
                            bits.append(f"depth {depth['width']}x"
                                        f"{depth['height']}")
                        lines.append("  " + " ".join(bits))
                    return "\n".join(lines)
                if op == "imu":
                    lines = [f"read {result['samples_returned']} "
                             f"IMU samples from {path}"
                             + (" (EOF)" if result["eof"] else "")]
                    for sample in result["samples"]:
                        lines.append(
                            f"  @{sample['device_timestamp_usec']}us "
                            f"acc={sample['acc']} "
                            f"gyro={sample['gyro']}")
                    return "\n".join(lines)
                if op == "data":
                    lines = [f"read {result['blocks_returned']} "
                             f"blocks from {result['track']} in "
                             f"{path}"
                             + (" (EOF)" if result["eof"] else "")]
                    for block in result["blocks"]:
                        lines.append(
                            f"  @{block['device_timestamp_usec']}us "
                            f"{block['size_bytes']} bytes "
                            f"sha256:{block['sha256'][:12]}")
                    return "\n".join(lines)
                if op == "tag":
                    return (f"{result['name']}: "
                            f"{result['value'] or '(not set)'}")
                if op == "attachment":
                    if result.get("value") is None:
                        return (f"attachment {result['name']}: "
                                "(not present)")
                    return (f"attachment {result['name']}: "
                            f"{result['size_bytes']} bytes, "
                            f"sha256:{result['sha256'][:12]}")
                return json.dumps(result, indent=2)
            if verb == "status":
                from ...hardware.kinect import probe
                report = probe()
                return report.summary()
        except KinectError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_kinect",
                exc)
            return f"kinect: {exc}"
        except (OSError, ValueError) as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_kinect",
                exc)
            return f"kinect: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_mocap_kinect",
                exc)
            return f"mocap failed: {exc}"
        return self._control_mocap_help()

    # ── cloudcam: /cloudcam ───────────────────────────────────────────
    def _control_cloudcam(self, tail: str, chat_key: str,
                          message: Any = None) -> str:
        """Streamed point clouds, live from any chat.

        /cloudcam start [name] [source]    open a stream
        /cloudcam stop [name]               stop the poller
        /cloudcam status [name]             one session's state
        /cloudcam list                      loaded sessions
        /cloudcam tick [name]               stage the latest frame
        /cloudcam export [name]             latest frame as PLY
        /cloudcam render [name]             latest frame as a PNG
        /cloudcam points [name]             latest frame, counted
        /cloudcam bounds [name]             latest frame bounds
        /cloudcam sources                   frame sources
        /cloudcam actions                   every cloudcam action
        /cloudcam drop [name]               stop + forget a session

        Wave 212: every verb delegates to the composed
        cloudcam_query (the brain/CLI/endpoint organ), legacy
        reply shapes kept; list/status still materialise the
        default session, as they always have.
        """
        from ...media.cloudcam import get_session
        from ...tools.cloudcam import cloudcam_query

        parts = (tail or "").split()
        if not parts:
            return self._control_cloudcam_help()
        verb = parts[0].lower()
        rest = parts[1:]
        if verb not in ("start", "stop", "status", "list",
                        "sessions", "tick", "stage", "export",
                        "render", "points", "bounds", "sources",
                        "actions", "home", "latest", "drop"):
            return self._control_cloudcam_help()
        name = "default"
        if verb in ("start", "stop", "status", "tick", "stage",
                    "export", "render", "points", "bounds",
                    "drop") and rest:
            name = rest[0]
            rest = rest[1:]
        try:
            if verb in ("list", "sessions", "status"):
                get_session("default")
            kwargs: dict[str, Any] = {"limit": 100}
            if verb == "start":
                kwargs["source"] = (
                    rest[0] if rest else "idle").strip().lower()
            if verb in ("export", "render"):
                kwargs["output"] = (
                    f"cloudcam-{name}.ply" if verb == "export"
                    else f"cloudcam-{name}.png")
            result = cloudcam_query(
                verb, name=name if verb not in (
                    "list", "sessions", "sources", "actions",
                    "home", "latest") else "", **kwargs)
            if not result.get("ok"):
                error = str(result.get("error")
                            or "cloudcam failed")
                if "staged no frame" in error:
                    return (f"cloudcam {name} has staged no "
                            f"frame yet — start a source and "
                            f"tick first")
                return f"cloudcam: {error}"
            if verb in ("list", "sessions"):
                lines = ["cloudcam sessions:"]
                for entry in result["sessions"]:
                    lines.append(
                        f"  {entry['name']}: {entry['source']} "
                        f"{'running' if entry['running'] else 'stopped'} "
                        f"({entry['ring_frames_received']} frames, "
                        f"{entry['ring_dropped_frames']} dropped, "
                        f"last frame {entry['latest_points']} points)")
                return "\n".join(lines)
            if verb == "status":
                return json.dumps(result["session"], indent=2)
            if verb in ("start", "stop", "tick", "stage",
                        "export", "render", "points", "bounds",
                        "sources", "actions", "home", "latest",
                        "drop"):
                return result.get("reply") or "cloudcam: done"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_cloudcam",
                exc)
            return f"cloudcam failed: {exc}"
        return self._control_cloudcam_help()

    def _control_cloudcam_help(self) -> str:
        return (
            "/cloudcam start [name] [source zmq|store|file|idle] | "
            "stop [name] | status [name] | list | tick [name] | "
            "export [name] | render [name] | points [name] | "
            "bounds [name] | sources | actions | drop [name]")

    # ── facemcap: /facemcap ───────────────────────────────────────
    def _control_facemcap(self, tail: str, chat_key: str,
                          message: Any = None) -> str:
        """ARKit LiveLink CSV facial capture, as face takes.

        /facemcap load <path> [name]   load a take (manifest,
                                        face-take JSON or CSV)
        /facemcap list                  loaded takes
        /facemcap status [name]         one take's state
        /facemcap drive <name> [rig]    drive the whole take
                                        through a rig session
        /facemcap frame <name> [n]      one frame as data
        /facemcap export <name>         the take as a face-take
                                        JSON file
        /facemcap render <name> [n]     one frame as a PNG
        /facemcap attach <name> <show>  attach the take to a show
        /facemcap drop [name]           drop a take
        /facemcap takes|frames|morphs|unmapped|latest|home|actions
                                        paged plain-words reads

        Wave 213: delegates to facemcap_query — the same
        composed organ the brain tool, CLI and endpoint
        drive — legacy chat shapes kept.
        """
        from ...tools.facemcap import facemcap_query

        parts = (tail or "").split()
        if not parts:
            return self._control_facemcap_help()
        verb = parts[0].lower()
        rest = parts[1:]
        if verb not in ("load", "list", "status", "drive",
                        "frame", "export", "render", "attach",
                        "drop", "takes", "take", "frames",
                        "morphs", "unmapped", "latest", "home",
                        "actions"):
            return self._control_facemcap_help()
        name = "default"
        if verb in ("status", "drive", "frame", "export",
                    "render", "attach", "drop", "take",
                    "frames", "morphs", "unmapped") and rest:
            name = rest[0]
            rest = rest[1:]
        try:
            kwargs: dict[str, Any] = {"limit": 100}
            if verb == "load":
                if not rest:
                    return self._control_facemcap_help()
                kwargs["path"] = rest[0]
                if len(rest) > 1:
                    name = rest[1]
            if verb == "drive":
                kwargs["rig"] = rest[0] if rest else "default"
            if verb in ("frame", "render"):
                try:
                    kwargs["index"] = int(rest[0]) if rest else 0
                except ValueError:
                    return ("facemcap: the frame number must "
                            "be a whole number")
            if verb == "export":
                kwargs["output"] = f"facemcap-{name}.json"
            if verb == "render":
                kwargs["rig"] = rest[1] if len(rest) > 1 \
                    else "default"
                kwargs["output"] = (
                    f"facemcap-{name}-{kwargs['index']}.png")
            if verb == "attach":
                if not rest:
                    return self._control_facemcap_help()
                kwargs["show"] = rest[0]
            result = facemcap_query(
                verb, name=name if verb not in (
                    "list", "takes", "latest", "home",
                    "actions") else "", **kwargs)
            if not result.get("ok"):
                error = str(result.get("error")
                            or "facemcap failed")
                if verb == "frame" and "has frames" in error:
                    return (f"facemcap {name} has frames "
                            f"0..{result.get('total', 1) - 1}, "
                            f"got {kwargs['index']}")
                return f"facemcap: {error}"
            if verb in ("list", "takes"):
                lines = ["facemcap takes:"]
                for entry in result["takes"]:
                    if entry.get("damaged"):
                        lines.append(
                            f"  {entry['name']}: damaged")
                        continue
                    lines.append(
                        f"  {entry['name']}: {entry['frames']} "
                        f"frames, {entry['fps']}fps, "
                        f"{entry['duration_s']}s, root "
                        f"{entry['root'] or '(none)'}, "
                        f"{len(entry['morphs'])} morphs"
                        + (f", {len(entry['unmapped'])} unmapped"
                           if entry['unmapped'] else ""))
                return "\n".join(lines)
            if verb == "load":
                row = result["take"]
                return (f"facemcap {row['name']} loaded: "
                        f"{row['frames']} frames, {row['fps']}fps, "
                        f"{row['duration_s']:.2f}s, root "
                        f"{row['root'] or '(none)'}, "
                        f"{len(row['morphs'])} morphs"
                        + (f", {len(row['unmapped'])} unmapped: "
                           f"{', '.join(row['unmapped'])}"
                           if row['unmapped'] else ""))
            if verb in ("status", "take"):
                return json.dumps(result["take"], indent=2)
            if verb == "drive":
                row = result["drive"]
                return (f"facemcap {row['take']} driven through "
                        f"rig {row['rig']}: {row['frames']} "
                        f"frames, {row['fps']}fps")
            if verb == "frame":
                return json.dumps(
                    dict(result["frame"], take=result["name"],
                         index=result["index"],
                         total=result["total"]), indent=2)
            if verb == "export":
                row = result["export"]
                return (f"facemcap {row['take']} exported: "
                        f"{row['frames']} frames to {row['path']}")
            if verb == "render":
                row = result["render"]
                return (f"facemcap {row['take']} frame "
                        f"{row['frame']} rendered to "
                        f"{row['path']}")
            if verb == "attach":
                return (f"facemcap {name} attached to show "
                        f"{kwargs['show']}: "
                        f"{result['attach']['face_take']}")
            if verb == "drop":
                return (f"facemcap {name} dropped"
                        + (f" ({result['frames']} frames)"
                           if result['frames'] else ""))
            return result.get("reply") or "facemcap: done"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_facemcap",
                exc)
            return f"facemcap failed: {exc}"

    def _control_facemcap_help(self) -> str:
        return (
            "/facemcap load <path> [name] | list | status [name] | "
            "drive <name> [rig] | frame <name> [n] | export <name> | "
            "render <name> [n] | attach <name> <show> | drop [name] | "
            "takes | frames [name] | morphs [name] | latest | actions")

    # ── facemesh: /facemesh ───────────────────────────────────────
    def _control_facemesh(self, tail: str, chat_key: str,
                          message: Any = None) -> str:
        """MediaPipe Face Mesh capture, as face takes.

        /facemesh capture <path> [name]  run a video through
                                        Face Mesh, register the
                                        take in the shared registry
        /facemesh landmarks <path> [n]   landmarks + blendshapes
                                        from an image or the first
                                        n frames of a video
        /facemesh status                 mediapipe / model /
                                        ffmpeg availability
        """
        from ...media.facemcap.registry import register_take
        from ...media.facemesh import (
            FaceMeshError,
            capture_image,
            capture_video,
            mediapipe_status,
        )

        parts = (tail or "").split()
        if not parts:
            return self._control_facemesh_help()
        verb = parts[0]
        rest = parts[1:]
        try:
            if verb == "status":
                status = mediapipe_status()
                lines = ["facemesh status:"]
                lines.append(
                    "  mediapipe: "
                    + (f"{status['mediapipe_version']}"
                       if status["mediapipe"] else "not installed"))
                lines.append(
                    "  model: "
                    + (f"{status['model_bytes']} bytes"
                       if status["model_ok"] else "not downloaded"))
                lines.append(
                    "  ffmpeg: "
                    + ("yes" if status["ffmpeg"] else "no"))
                return "\n".join(lines)
            if verb == "capture":
                if not rest:
                    return self._control_facemesh_help()
                name = rest[1] if len(rest) > 1 else "default"
                result = capture_video(rest[0], name=name)
                register_take(name, result.take)
                return (f"facemesh {result.take.name} captured: "
                        f"{result.take.total} frames, "
                        f"{result.take.fps}fps, "
                        f"{result.take.duration_s:.2f}s, "
                        f"{result.frames_read} read, "
                        f"{result.frames_skipped} skipped "
                        "(no face)")
            if verb == "landmarks":
                if not rest:
                    return self._control_facemesh_help()
                path = rest[0]
                suffix = path.rsplit(".", 1)[-1].lower()
                if suffix in ("mp4", "mov", "mkv", "avi", "webm"):
                    n = int(rest[1]) if len(rest) > 1 else 1
                    result = capture_video(path, max_frames=n)
                    frame = result.take.frames[0]
                    return json.dumps({
                        "source": path,
                        "landmarks": result.first_landmarks,
                        "blendshapes": frame.blendshapes,
                        "bones": frame.bones}, indent=2)
                result = capture_image(path)
                frame = result.take.frames[0]
                return json.dumps({
                    "source": path,
                    "landmarks": result.first_landmarks,
                    "blendshapes": frame.blendshapes,
                    "bones": frame.bones}, indent=2)
        except FaceMeshError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_facemesh",
                exc)
            return f"facemesh: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_facemesh",
                exc)
            return f"facemesh failed: {exc}"
        return self._control_facemesh_help()

    def _control_facemesh_help(self) -> str:
        return ("/facemesh capture <path> [name] | "
                "landmarks <path> [n] | status")
    # ── vtuber show: /vtuber ───────────────────────────────────────
    def _control_vtuber(self, tail: str, chat_key: str,
                        message: Any = None) -> str:
        """A scripted character performance on a stage.

        /vtuber character <path.json> [name]  load a character
        /vtuber act <path.vtact.json> [name]   load an act
        /vtuber perform <show> <act> <character>  perform an act
        /vtuber cue <show> <kind> <value> [seconds]  an audience cue
        /vtuber live <show> <receiver>        attach a live MVN
        /vtuber live-detach <show>            detach the live MVN
        /vtuber status [show]                  one show's performance
        /vtuber tick [show]                     one schedule step
        /vtuber stop [show]                     detach the act, stop
        /vtuber list                           characters, acts, shows
        /vtuber drop [show]                     stop and drop a show

        Wave 209: delegates to the composed vtuber_query — the
        same organ and validation the brain tool, CLI and
        /v1/devon/vtuber use; plain-words replies are the
        query formatter's (TG/WA parity).
        """
        from ...tools.vtuber import vtuber_query

        parts = (tail or "").split()
        if not parts:
            return self._control_vtuber_help()
        verb = parts[0]
        rest = parts[1:]
        name = "default"
        if verb in ("status", "tick", "stop", "drop", "live",
                    "live-detach", "cue", "perform") and rest:
            name = rest[0]
            rest = rest[1:]
        try:
            if verb == "character":
                if not rest:
                    return self._control_vtuber_help()
                out = vtuber_query(
                    "load_character", path=rest[0],
                    name=rest[1] if len(rest) > 1 else "")
            elif verb == "act":
                if not rest:
                    return self._control_vtuber_help()
                out = vtuber_query(
                    "load_act", path=rest[0],
                    name=rest[1] if len(rest) > 1 else "")
            elif verb == "list":
                characters = vtuber_query(
                    "characters", limit=1_000_000)
                acts = vtuber_query("acts", limit=1_000_000)
                shows = vtuber_query("shows", limit=1_000_000)
                lines = ["vtuber characters: " + (
                    ", ".join(r["name"] for r in
                              characters["characters"])
                    or "(none)"),
                    "vtuber acts: " + (
                        ", ".join(r["name"] for r in
                                  acts["acts"]) or "(none)"),
                    "shows:"]
                for entry in shows["shows"]:
                    lines.append(
                        f"  {entry['name']}: {entry['state']} "
                        f"(tick {entry['tick']}, "
                        f"{entry['posed']} poses, "
                        f"rig {entry['rig'] or 'none'})")
                return "\n".join(lines)
            elif verb == "perform":
                if len(rest) < 2:
                    return self._control_vtuber_help()
                out = vtuber_query(
                    "perform", name=name, act=rest[0],
                    character=rest[1])
            elif verb == "status":
                out = vtuber_query("status", name=name)
                if out.get("ok"):
                    return json.dumps(out["show"], indent=2)
            elif verb == "tick":
                out = vtuber_query("tick", name=name)
            elif verb == "cue":
                if len(rest) < 2:
                    return self._control_vtuber_help()
                duration = None
                value_parts = list(rest[1:])
                if len(value_parts) > 1:
                    try:
                        duration = float(value_parts[-1])
                        value_parts = value_parts[:-1]
                    except ValueError:
                        duration = None
                out = vtuber_query(
                    "cue", name=name, kind=rest[0],
                    value=" ".join(value_parts),
                    duration_s=duration)
            elif verb == "live":
                if not rest:
                    return self._control_vtuber_help()
                out = vtuber_query(
                    "live", name=name, receiver=rest[0])
            elif verb == "live-detach":
                out = vtuber_query("live_detach", name=name)
            elif verb == "stop":
                out = vtuber_query("stop", name=name)
            elif verb == "drop":
                out = vtuber_query("drop", name=name)
            else:
                return self._control_vtuber_help()
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_vtuber",
                exc)
            return f"vtuber failed: {exc}"
        if not out.get("ok"):
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_vtuber",
                RuntimeError(out.get("error") or "vtuber failed"))
        return out["reply"]

    def _control_vtuber_help(self) -> str:
        return (
            "/vtuber perform <show> <act> <character> | character "
            "<path.json> [name] | act <path.vtact.json> [name] | "
            "cue <show> <kind> <value> [seconds] | live <show> "
            "<receiver> | live-detach <show> | status [show] | "
            "tick [show] | stop [show] | list | drop [show]")

    # ── show: /live ───────────────────────────────────────────────
    def _control_live(self, tail: str, chat_key: str,
                      message: Any = None) -> str:
        """One live run of mocap + rig + cloudcam, through named
        states.

        /live create [name]                load a show
        /live list                         loaded shows
        /live status [name]                one show's state
        /live start [name]                 arm, then go live
        /live pause [name]                 hold the show
        /live resume [name]                resume a paused show
        /live stop [name]                  stop the show
        /live tick [name]                  one schedule step
        /live run [name] [ticks]           run bounded ticks (max 150)
        /live events [name]                the show's journal
        /live export [name]                driven poses as BVH
        /live web [name] <dir> [ticks]      export the show as a hosted demo (static site)
        /live serve <dir> [port]           serve an exported demo
        /live unserve <dir>                stop serving a demo
        /live load-take [name] <path>      load a BVH/JSON take
        /live attach-rig [show] <rig>      attach a rig session
        /live attach-cloudcam [show] <cam> attach a cloudcam session
        /live drop [name]                  stop and drop a show
        /live shows|home|actions|states|phases|demos|latest

        Wave 217: every verb delegates to the composed
        show_query (the brain/CLI/endpoint organ), legacy
        reply shapes kept; reads create nothing.
        """
        from ...media.show.errors import ShowError
        from ...tools.show import show_query

        parts = (tail or "").split()
        if not parts:
            return self._control_live_help()
        verb = parts[0].lower().replace("-", "_")
        rest = parts[1:]
        if verb not in ("create", "list", "shows", "status",
                        "start", "pause", "resume", "stop",
                        "tick", "run", "events", "export",
                        "web", "serve", "unserve", "load_take",
                        "attach_rig", "attach_cloudcam", "drop",
                        "home", "actions", "states", "phases",
                        "demos", "latest"):
            return self._control_live_help()
        name = "default"
        if verb in ("create", "start", "pause", "resume",
                    "stop", "tick", "status", "events",
                    "export", "web", "load_take", "drop",
                    "attach_rig", "attach_cloudcam") and rest:
            name = rest[0]
            rest = rest[1:]
        try:
            if verb in ("list", "shows"):
                result = show_query("shows", limit=1_000_000)
                lines = ["shows:"]
                for entry in result["shows"]:
                    lines.append(
                        f"  {entry['name']}: {entry['state']} "
                        f"(tick {entry['tick']}, "
                        f"{entry['posed']} poses, "
                        f"rig {entry['rig'] or 'none'})")
                return "\n".join(lines)
            if verb in ("home", "actions", "states", "phases",
                        "demos", "latest"):
                return show_query(verb, limit=1_000_000)["reply"]
            if verb == "create":
                result = show_query("create", name=name)
                if not result["ok"]:
                    return f"live: {result['error']}"
                return (f"show {name} created (idle — /live "
                        f"start {name} to go live)")
            if verb == "run":
                # /live run [name] [ticks] — a bare number is
                # ticks for the default show, not a show name.
                ticks = 30
                if rest and rest[0].isdigit():
                    ticks = int(rest[0])
                elif rest:
                    name = rest[0]
                    if len(rest) > 1:
                        if not rest[1].isdigit():
                            return ("/live run [name] [ticks] — "
                                    "ticks is a number")
                        ticks = int(rest[1])
                if ticks > 150:
                    return ("show run is capped at 150 ticks "
                            "in chat — use nm show run for "
                            "longer runs")
                result = show_query("run", name=name,
                                    ticks=ticks)
                if not result["ok"]:
                    return f"live: {result['error']}"
                status = result["show"]
                attached = result["auto_attached"]
                extra = (f" (auto-attached "
                         f"{', '.join(attached)})"
                         if attached else "")
                return (f"show {name} ran {ticks} ticks — "
                        f"{status['state']} (tick "
                        f"{status['tick']}, {status['posed']} "
                        f"poses){extra}")
            if verb in ("serve", "unserve"):
                if not rest:
                    return f"/live {verb} <dir>" + (
                        " [port]" if verb == "serve" else "")
                kwargs: dict[str, Any] = {"output": rest[0]}
                if verb == "serve" and len(rest) > 1:
                    if not rest[1].isdigit():
                        return "/live serve <dir> [port]"
                    kwargs["port"] = int(rest[1])
                result = show_query(verb, **kwargs)
                if not result["ok"]:
                    return f"live: {result['error']}"
                if verb == "serve":
                    return (f"serving {rest[0]} at "
                            f"{result['serve']['url']}")
                return result["reply"]
            kwargs = {"name": name, "limit": 1_000_000}
            if verb == "export":
                kwargs["output"] = f"show-{name}.bvh"
            elif verb == "web":
                if not rest:
                    return "/live web [name] <dir> [ticks]"
                kwargs["output"] = rest[0]
                kwargs["ticks"] = (
                    int(rest[1]) if len(rest) > 1
                    and rest[1].isdigit() else 30)
                kwargs["max_frames"] = 450
            elif verb == "load_take":
                if not rest:
                    return ("/live load-take [name] "
                            "<path.bvh|path.json>")
                kwargs["take"] = rest[0]
            elif verb == "attach_rig":
                if not rest:
                    return "/live attach-rig [show] <rig session>"
                kwargs["rig"] = rest[0]
            elif verb == "attach_cloudcam":
                if not rest:
                    return ("/live attach-cloudcam [show] "
                            "<cloudcam session>")
                kwargs["cloudcam"] = rest[0]
            result = show_query(verb, **kwargs)
            if not result["ok"]:
                return f"live: {result['error']}"
            if verb == "status":
                return json.dumps(result["show"], indent=2)
            if verb == "start":
                attached = result["auto_attached"]
                extra = (f" (auto-attached "
                         f"{', '.join(attached)})"
                         if attached else "")
                return (f"show {name} live{extra} — tick "
                        f"{result['show']['tick']}")
            if verb == "pause":
                return f"show {name} paused"
            if verb == "resume":
                return f"show {name} live again"
            if verb == "stop":
                return f"show {name} stopped"
            if verb == "tick":
                receipt = result["receipt"]
                pose = receipt["pose"]
                return (
                    f"show {name}: tick {receipt['tick']} "
                    f"({receipt['state']})"
                    + (f" — pose f:{pose['seq']} viseme "
                       f"{pose['viseme']}" if pose else "")
                    + (" — holding" if receipt["held"] else ""))
            if verb == "events":
                lines = [f"show {name} events:"]
                for event in result["events"][-10:]:
                    lines.append(
                        f"  t{event['tick']} {event['kind']}")
                return "\n".join(lines)
            if verb == "export":
                return (f"exported "
                        f"{result['export']['frames']} frames "
                        f"to show-{name}.bvh")
            if verb == "web":
                attached = result["auto_attached"]
                extra = (f" (auto-attached "
                         f"{', '.join(attached)})"
                         if attached else "")
                return (f"show {name} as a hosted demo: "
                        f"{result['web']['frames']} frames, "
                        f"{result['web']['duration_s']}s, "
                        f"{rest[0]}/index.html{extra}")
            if verb == "load_take":
                info = result["take"]
                return (f"show {name} take loaded: "
                        f"{info['total']} frames from "
                        f"{info['name']}")
            if verb == "attach_rig":
                return (f"show {name} rig: "
                        f"{result['attach']['rig']}")
            if verb == "attach_cloudcam":
                return (f"show {name} cloudcam: "
                        f"{result['attach']['cloudcam']}")
            if verb == "drop":
                return f"show {name} dropped"
        except ShowError as exc:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_live",
                exc)
            return f"live: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_live",
                exc)
            return f"live failed: {exc}"
        return self._control_live_help()

    def _control_live_help(self) -> str:
        return (
            "/live create [name] | list | status [name] | "
            "start [name] | pause [name] | resume [name] | "
            "stop [name] | tick [name] | run [name] [ticks] | "
            "events [name] | export [name] | "
            "web [name] <dir> [ticks] | serve <dir> [port] | "
            "unserve <dir> | load-take [name] <path> | "
            "attach-rig [show] <rig> | "
            "attach-cloudcam [show] <cam> | drop [name] | "
            "shows | home | actions | states | phases | "
            "demos | latest")

    # ── scene project: /project ────────────────────────────────────
    def _control_project(self, tail: str, chat_key: str,
                         message: Any = None) -> str:
        """Scene projects — one directory tying scenes, takes, rigs
        and assets together. Delegates to the scene-project query
        (wave 219), the same composition the brain tool, CLI and
        endpoint drive; plain words, same on Telegram/WhatsApp.

        /project create <name> [root]        scaffold a project
        /project list                        loaded projects
        /project status [name]               one project's state
        /project open <path>                 open a .dvproject/dir
        /project import-uproject <path> [root] import a UE .uproject
        /project validate [name]             every problem on disk
        /project add-scene <name> <path>     validate + add a scene
        /project add-take <name> <path>      validate + add a take
        /project add-rig <name> <path>       validate + add a rig
        /project add-asset <name> <path>     record a file as asset
        /project remove <kind> <entry> [name] drop an entry
        /project set-default <scene> [name]  name the default scene
        /project open-scene <scene> [name]   load a scene entry
        /project take-path <take> [name]     a take entry's path
        /project export <out> [name]         sealed bundle copy
        /project bind-show [name] [show] [take] show over the take
        /project drop [name]                 forget a loaded project
        """
        from ...tools.scene_project import scene_project_query

        parts = (tail or "").split()
        if not parts:
            return self._control_project_help()
        verb = parts[0]
        rest = parts[1:]
        name = "default"
        if verb in ("status", "validate", "add-scene", "add-take",
                    "add-rig", "add-asset", "bind-show",
                    "drop") and rest:
            name = rest[0]
            rest = rest[1:]

        def run(action: str, **kwargs: Any) -> dict[str, Any]:
            return scene_project_query(action, limit=100000,
                                       **kwargs)

        def failed(out: dict[str, Any]) -> str:
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_project",
                ValueError(out.get("error") or "project failed"))
            return f"project: {out.get('error')}"

        try:
            if verb == "list":
                if rest:
                    return self._control_project_help()
                out = run("projects")
                if not out["ok"]:
                    return failed(out)
                lines = ["projects:"]
                for entry in out["projects"]:
                    lines.append(
                        f"  {entry['name']}: "
                        f"{len(entry['scenes'])} scenes, "
                        f"{len(entry['takes'])} takes, "
                        f"{len(entry['rigs'])} rigs, "
                        f"default {entry['default_scene'] or 'none'}")
                return "\n".join(lines)
            if verb == "create":
                if not rest or len(rest) > 2:
                    return "/project create <name> [root]"
                out = run("create", name=rest[0],
                          root=rest[1] if len(rest) > 1 else None)
                if not out["ok"]:
                    return failed(out)
                return (f"project {rest[0]} created at "
                        f"{out['project']['root_name']}")
            if verb == "open":
                if len(rest) != 1:
                    return "/project open <path>"
                out = run("open", path=rest[0])
                if not out["ok"]:
                    return failed(out)
                proj = out["project"]
                return (f"project {proj['name']} opened "
                        f"({len(proj['scenes'])} scenes, "
                        f"{len(proj['takes'])} takes)")
            if verb == "import-uproject":
                if not rest or len(rest) > 2:
                    return ("/project import-uproject "
                            "<path.uproject> [root]")
                out = run("import_uproject", path=rest[0],
                          root=rest[1] if len(rest) > 1 else None)
                if not out["ok"]:
                    return failed(out)
                receipt = out["import_receipt"]
                unmapped = receipt["unmapped_plugins"]
                return (f"project {out['project']['name']} "
                        f"imported from UE "
                        f"{receipt['source_engine']} "
                        f"(modules: "
                        f"{', '.join(receipt['modules'])}; "
                        f"plugins: "
                        f"{', '.join(receipt['plugins']) or 'none'}"
                        + (f"; unmapped, disabled: "
                           f"{', '.join(unmapped)}" if unmapped
                           else "") + ")")
            if verb == "remove":
                if len(rest) < 2 or len(rest) > 3:
                    return ("/project remove <kind> <entry> [name]")
                proj_name = rest[2] if len(rest) > 2 else "default"
                out = run("remove", name=proj_name, kind=rest[0],
                          entry=rest[1])
                if not out["ok"]:
                    return failed(out)
                receipt = out["receipt"]
                return (f"project {proj_name}: removed "
                        f"{receipt['kind']} {receipt['removed']}")
            if verb not in ("status", "validate", "add-scene",
                            "add-take", "add-rig", "add-asset",
                            "set-default", "open-scene", "take-path",
                            "export", "bind-show", "drop"):
                return self._control_project_help()
            if verb == "status":
                if rest:
                    return self._control_project_help()
                out = run("project", name=name)
                if not out["ok"]:
                    return failed(out)
                return json.dumps(out["project"], indent=2)
            if verb == "validate":
                if rest:
                    return self._control_project_help()
                out = run("validate", name=name)
                if not out["ok"]:
                    return failed(out)
                if out["valid"]:
                    return f"project {name} is whole"
                problems = [r["problem"] for r in out["problems"]]
                return (f"project {name} has {len(problems)} "
                        f"problem(s):\n"
                        + "\n".join(f"  - {p}" for p in problems))
            if verb in ("add-scene", "add-take", "add-rig",
                        "add-asset"):
                if len(rest) != 1:
                    return (f"/project {verb} <name> <path>")
                out = run(verb.replace("-", "_"), name=name,
                          path=rest[0])
                if not out["ok"]:
                    return failed(out)
                receipt = out["receipt"]
                return (f"project {name}: added "
                        f"{receipt['kind']} {receipt['entry']} "
                        f"({receipt['stored']})")
            if verb == "set-default":
                if not rest or len(rest) > 2:
                    return "/project set-default <scene> [name]"
                name = rest[1] if len(rest) > 1 else "default"
                out = run("set_default", name=name, scene=rest[0])
                if not out["ok"]:
                    return failed(out)
                return (f"project {name}: default scene "
                        f"{rest[0]}")
            if verb == "open-scene":
                if not rest or len(rest) > 2:
                    return "/project open-scene <scene> [name]"
                name = rest[1] if len(rest) > 1 else "default"
                out = run("open_scene", name=name, scene=rest[0])
                if not out["ok"]:
                    return failed(out)
                return (f"project {name} scene {rest[0]}: "
                        f"{out['title']!r} — {out['nodes']} "
                        f"nodes, {out['tracks']} tracks")
            if verb == "take-path":
                if not rest or len(rest) > 2:
                    return "/project take-path <take> [name]"
                name = rest[1] if len(rest) > 1 else "default"
                out = run("entry", name=name, kind="takes",
                          entry=rest[0])
                if not out["ok"]:
                    return failed(out)
                from ...media.project import get_project

                return (f"project {name} take {rest[0]}: "
                        f"{get_project(name).take_path(rest[0])}")
            if verb == "export":
                if not rest or len(rest) > 2:
                    return "/project export <out> [name]"
                name = rest[1] if len(rest) > 1 else "default"
                out = run("export", name=name, output=rest[0])
                if not out["ok"]:
                    return failed(out)
                receipt = out["receipt"]
                return (f"project {name} exported to "
                        f"{receipt['bundle_dir']} "
                        f"({receipt['files']} files)")
            if verb == "bind-show":
                if len(rest) > 2:
                    return self._control_project_help()
                show = rest[0] if rest else name
                take = rest[1] if len(rest) > 1 else ""
                out = run("bind_show", name=name, show=show,
                          take=take)
                if not out["ok"]:
                    return failed(out)
                status = out["show"]
                return (f"project {name}: show {show} bound to "
                        f"take {status['project_take']} — "
                        f"default scene "
                        f"{status['project_default_scene'] or 'none'}")
            if verb == "drop":
                if rest:
                    return self._control_project_help()
                out = run("drop", name=name)
                if not out["ok"]:
                    return failed(out)
                return f"project {name} dropped"
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_mocap.RuntimeMocapMixin._control_project",
                exc)
            return f"project failed: {exc}"
        return self._control_project_help()


    def _control_project_help(self) -> str:
        return (
            "/project create <name> [root] | list | status [name] | "
            "open <path> | import-uproject <path.uproject> [root] | "
            "validate [name] | add-scene <name> <path> | add-take "
            "<name> <path> | add-rig <name> <path> | add-asset "
            "<name> <path> | remove <kind> <entry> [name] | "
            "set-default <scene> [name] | open-scene <scene> [name] "
            "| take-path <take> [name] | export <out> [name] | "
            "bind-show [name] [show] [take] | drop [name]")
