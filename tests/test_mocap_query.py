"""Wave 211: mocap parity composition."""
from __future__ import annotations

import contextlib
import copy
import json
import struct
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.mocap.bvh import (
    Joint,
    Skeleton,
    SkeletonFrame,
    parse_bvh,
    skeleton_to_dict,
    write_bvh,
)
from nomorals.media.mocap.errors import MocapError
from nomorals.media.mocap.state import MocapStateStore
from nomorals.media.rig import peek_session, reset_sessions
from nomorals.tools import mocap as mocap_tool
from nomorals.tools.mocap import (
    MOCAP_QUERY_ACTIONS,
    format_mocap_query,
    mocap_is_write,
    mocap_query,
    mocap_sync,
    register,
)


@pytest.fixture(autouse=True)
def _clean():
    store = mocap_tool._STORE
    saved = (copy.deepcopy(store._engines),
             copy.deepcopy(store._channels),
             copy.deepcopy(store._subscribers))
    reset_sessions()
    yield
    from nomorals.media.mocap.ingest import drop_session as drop_ingest
    from nomorals.media.mocap.ingest import list_sessions as ingest_list
    from nomorals.media.mocap.mvn import list_sessions as mvn_list
    from nomorals.media.mocap.mvn import stop_session as stop_mvn
    for entry in ingest_list():
        with contextlib.suppress(Exception):
            drop_ingest(entry["name"])
    for entry in mvn_list():
        with contextlib.suppress(Exception):
            stop_mvn(entry["name"])
    reset_sessions()
    store._engines, store._channels, store._subscribers = saved


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _skeleton():
    child = Joint(name="Head", offset=(0.0, 0.5, 0.0),
                  channels=("Zrotation", "Xrotation",
                            "Yrotation"))
    root = Joint(name="Hips", offset=(0.0, 1.0, 0.0),
                 channels=("Xposition", "Yposition",
                           "Zposition", "Zrotation",
                           "Xrotation", "Yrotation"),
                 children=[child])
    return Skeleton(root=root, frame_time=1.0 / 30.0)


def _frames(n=3):
    return [SkeletonFrame(values={
        "Hips": (0.0, 1.0, 0.0, float(i), 0.0, 0.0),
        "Head": (0.0, float(i * 2), 0.0)}) for i in range(n)]


def _write_bvh(tmp_path):
    path = tmp_path / "take.bvh"
    path.write_text(write_bvh(_skeleton(), _frames()),
                    encoding="utf-8")
    return path


def _pcap_bytes(payloads):
    out = bytearray(struct.pack(
        "<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 0))
    for index, payload in enumerate(payloads):
        udp = struct.pack(">HHHH", 9763, 9763,
                          8 + len(payload), 0)
        ip = struct.pack(
            ">BBHHHBBH4s4s", 0x45, 0, 28 + len(payload), 0, 0, 64,
            17, 0, bytes((127, 0, 0, 1)),
            bytes((127, 0, 0, 1)))
        raw = b"\x02\x00\x00\x00" + ip + udp + payload
        out += struct.pack("<IIII", 1700000000 + index, 0,
                           len(raw), len(raw))
        out += raw
    return bytes(out)


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = mocap_query("actions", context=ctx, limit=9)
    assert out["ok"] and out["count"] == 9
    assert out["total"] == len(MOCAP_QUERY_ACTIONS) == 44
    assert out["has_more"]
    assert out["post_only"] == [
        "register", "publish", "claim", "release", "subscribe",
        "poll", "unsubscribe", "bvh_write", "bvh_read",
        "kinect_fixture", "kinect_record", "kinect_playback",
        "save", "load", "rig_load", "rig_pose", "rig_render",
        "rig_drive", "rig_export", "ingest_start", "ingest_stop",
        "ingest_tick", "ingest_publish", "mvn_listen",
        "mvn_send", "mvn_replay", "mvn_stop", "mvn_decode"]
    names = []
    for offset in range(0, 44, 9):
        page = mocap_query("actions", context=ctx, limit=9,
                           offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(MOCAP_QUERY_ACTIONS)
    home = mocap_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    status = mocap_query("status", context=ctx)
    assert status["channels"] == [] or status["channels"]
    for action, key in (("channels", "channels"),
                        ("subscribers", "subscribers"),
                        ("rig_list", "sessions"),
                        ("ingest_status", "sessions"),
                        ("mvn_status", "sessions")):
        out = mocap_query(action, context=ctx)
        assert out["ok"], action
        assert out["count"] == len(out[key])
        assert out["total"] >= out["count"]
    engines = mocap_query("engines", context=ctx, limit=1)
    assert engines["total"] == 2 and engines["count"] == 1
    assert engines["has_more"]
    categories = mocap_query("categories", context=ctx)
    assert {r["name"] for r in categories["categories"]} >= {
        "mocap", "bvh_write", "capture"}
    names_out = mocap_query("mvn_names", context=ctx, limit=10,
                            offset=60)
    assert names_out["total"] == 63
    assert names_out["count"] == 3
    assert names_out["wire_2022"][0]["id"] == 61
    assert {r["name"]: r["id"] for r in
            names_out["spec_23_segment"]}["LeftFoot"] == 23
    missing = mocap_query("read", context=ctx, name="ghost-chan")
    assert missing["error_kind"] == "not_found"
    assert "ghost-chan" not in missing["error"]
    missing = mocap_query("rig_status", context=ctx,
                          name="ghost-rig")
    assert missing["error_kind"] == "not_found"
    assert "ghost-rig" not in missing["error"]
    # Reads created nothing: no rig default, no files.
    assert peek_session("default") is None
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    assert mocap_query(
        "register", context=ctx, name="writer-a",
        params={"produces": ["skeleton"]})["ok"]
    assert mocap_query(
        "publish", context=ctx, name="skeleton",
        value="writer-a", params={"payload": {"take": 1}})["ok"]
    bad = [
        dict(action=42), dict(action="dance-secret"),
        dict(action="channels", limit=True),
        dict(action="channels", limit=1.5),
        dict(action="channels", limit=0),
        dict(action="channels", offset=-1),
        dict(action="status", query=42),
        dict(action="status", path="/tmp/x.json"),
        dict(action="channels", name="skeleton"),
        dict(action="register", name="x",
             params={"produces": "skeleton"}),
        dict(action="register", name="x",
             params={"configured": "false"}),
        dict(action="publish", name="skeleton",
             value="writer-a", params={}),
        dict(action="publish", name="skeleton",
             value="writer-a",
             params={"payload": {"x": 1}, "max_age_s": 0}),
        dict(action="publish", name="skeleton",
             value="writer-a",
             params={"payload": {"x": 1}, "kind": "sideways"}),
        dict(action="read", name="skeleton",
             params={"require_fresh": "false"}),
        dict(action="read", name="skeleton",
             params={"since_seq": -1}),
        dict(action="subscribe", name="sub",
             params={"channels": "skeleton"}),
        dict(action="rig_load", name="r",
             params={"width": 0}),
        dict(action="rig_load", name="r",
             params={"fps": 0}),
        dict(action="rig_load", name="r",
             params={"smooth": "false"}),
        dict(action="rig_pose", name="r",
             params={"frame": {"Hips": "123"}}),
        dict(action="rig_pose", name="r",
             params={"face": {"surprise": 1}}),
        dict(action="ingest_start", name="i",
             params={"fps": 0}),
        dict(action="ingest_start", name="i",
             params={"wide": "false"}),
        dict(action="ingest_start", name="i",
             params={"stride": 0}),
        dict(action="ingest_tick", name="i",
             params={"frames": 0}),
        dict(action="mvn_listen", name="m",
             params={"port": 0}),
        dict(action="mvn_send", name="m",
             params={"avatar_id": 300}),
        dict(action="mvn_replay", name="m", path="/tmp/x.pcap",
             params={"pace_ms": -1}),
        dict(action="kinect_record", output="/tmp/x.mkv",
             params={"imu": "false"}),
        dict(action="kinect_playback", path="/tmp/x.mkv",
             params={"op": "sideways"}),
        dict(action="status", home=42),
        dict(action="status", home="  "),
        dict(action="status", params={"bogus": 1}),
    ]
    for kwargs in bad:
        out = mocap_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] in (
            "bad_input", "refused", "not_found"), kwargs
    # The good publish is intact; no extra engine/session appeared.
    view = mocap_query("read", context=ctx, name="skeleton")
    assert view["payload"] == {"take": 1} and view["seq"] == 1
    assert peek_session("default") is None
    # A damaged store load leaves the live store running.
    damaged = tmp_path / "store.json"
    damaged.write_text("{not json", encoding="utf-8")
    out = mocap_query("load", context=ctx, path=str(damaged))
    assert out["error_kind"] == "refused"
    assert str(damaged) not in out["error"]
    assert mocap_query("read", context=ctx,
                       name="skeleton")["seq"] == 1
    # A duplicate subscribe resets nothing.
    assert mocap_query(
        "subscribe", context=ctx, name="anim",
        params={"channels": ["skeleton"]})["ok"]
    dup = mocap_query(
        "subscribe", context=ctx, name="anim",
        params={"channels": ["skeleton"]})
    assert dup["error_kind"] == "refused"


def test_store_flow_save_load_same_store(tmp_path):
    ctx = _ctx(tmp_path)
    store_before = mocap_tool._STORE
    assert mocap_query("route", context=ctx,
                       value="bvh_write")["name"] == "bvh"
    assert mocap_query(
        "register", context=ctx, name="writer-a")["ok"]
    assert mocap_query(
        "register", context=ctx, name="writer-b")["ok"]
    # Falsy payloads are real payloads.
    for payload in (0, False, "", []):
        out = mocap_query(
            "publish", context=ctx, name="skeleton",
            value="writer-a", params={"payload": payload})
        assert out["ok"], payload
        view = mocap_query("read", context=ctx, name="skeleton")
        assert view["payload"] == payload
    assert mocap_query(
        "publish", context=ctx, name="skeleton",
        value="writer-a",
        params={"payload": {"take": 7}})["seq"] == 5
    refused = mocap_query(
        "publish", context=ctx, name="skeleton",
        value="writer-b", params={"payload": {"take": 8}})
    assert refused["error_kind"] == "refused"
    assert mocap_query("read", context=ctx,
                       name="skeleton")["payload"] == {"take": 7}
    assert mocap_query(
        "subscribe", context=ctx, name="anim",
        params={"channels": ["skeleton", "never-written"],
                "payload": {"seat": 1}})["ok"]
    first = mocap_query("poll", context=ctx, name="anim")
    assert first["ok"]
    assert first["updates"]["never-written"]["empty"] is True
    assert first["subscriber_payload"] == {"seat": 1}
    mocap_query("publish", context=ctx, name="skeleton",
                value="writer-a",
                params={"payload": {"frame": 1},
                        "kind": "delta"})
    second = mocap_query("poll", context=ctx, name="anim")
    changes = second["updates"]["skeleton"]["changes"]
    assert len(changes) == 1
    assert changes[0]["payload"] == {"frame": 1}
    snap = mocap_query("snapshot", context=ctx, limit=1)
    assert snap["total"] == 2 and snap["count"] == 1
    assert mocap_query("release", context=ctx, name="skeleton",
                       value="writer-a")["owner"] is None
    assert mocap_query("claim", context=ctx, name="skeleton",
                       value="writer-b")["owner"] == "writer-b"
    saved = tmp_path / "store.json"
    assert mocap_query("save", context=ctx,
                       output=str(saved))["ok"]
    mocap_query("publish", context=ctx, name="skeleton",
                value="writer-b",
                params={"payload": {"take": 99}})
    loaded = mocap_query("load", context=ctx, path=str(saved))
    assert loaded["ok"]
    # Same store object — every holder sees the restored state.
    assert mocap_tool._STORE is store_before
    view = mocap_query("read", context=ctx, name="skeleton")
    assert view["payload"] == {"take": 7}
    assert mocap_query("unsubscribe", context=ctx,
                       name="anim")["ok"]
    gone = mocap_query("poll", context=ctx, name="anim")
    assert gone["error_kind"] == "not_found"


def test_rig_and_bvh_flow(tmp_path):
    ctx = _ctx(tmp_path)
    take_path = _write_bvh(tmp_path)
    loaded = mocap_query("rig_load", context=ctx, name="stage")
    assert loaded["ok"] and loaded["bones"] == 60
    assert "rig devon-default as stage" in loaded["reply"]
    pose = mocap_query(
        "rig_pose", context=ctx, name="stage",
        params={"frame": {"Hips": [0, 0, 0, 10, 20, 30],
                          "Head": [0, 45, 0]},
                "face": {"viseme": "AA"}})
    assert pose["ok"] and pose["viseme"] == "AA"
    driven = mocap_query("rig_drive", context=ctx, name="stage",
                         path=str(take_path),
                         params={"text": "hello"})
    assert driven["ok"] and driven["frames"] == 3
    out_bvh = tmp_path / "out.bvh"
    exported = mocap_query("rig_export", context=ctx,
                           name="stage", path=str(take_path),
                           output=str(out_bvh))
    assert exported["ok"] and exported["frames"] == 3
    assert out_bvh.is_file()
    read = mocap_query("bvh_read", context=ctx,
                       path=str(out_bvh), limit=2)
    assert read["ok"] and read["frames"] == 3
    assert read["count"] == 2 and read["has_more"]
    # bvh_write from a take JSON.
    take_json = tmp_path / "take.json"
    take_json.write_text(json.dumps({
        "skeleton": skeleton_to_dict(_skeleton()),
        "frames": [{k: list(v) for k, v in f.values.items()}
                   for f in _frames()]}), encoding="utf-8")
    written = tmp_path / "written.bvh"
    out = mocap_query("bvh_write", context=ctx,
                      path=str(take_json), output=str(written))
    assert out["ok"] and out["frames"] == 3
    # Ownership refusal writes no file.
    mocap_query("register", context=ctx, name="squatter")
    assert mocap_query("release", context=ctx, name="bvh",
                       value="bvh")["ok"]
    assert mocap_query("claim", context=ctx, name="bvh",
                       value="squatter")["ok"]
    blocked = tmp_path / "blocked.bvh"
    out = mocap_query("bvh_write", context=ctx,
                      path=str(take_json), output=str(blocked))
    assert out["error_kind"] == "refused"
    assert not blocked.exists()
    out = mocap_query("rig_export", context=ctx, name="stage",
                      path=str(take_path),
                      output=str(blocked))
    assert out["error_kind"] == "refused"
    assert not blocked.exists()
    # Render: PNG when Pillow is present, honest 503-kind else.
    png = tmp_path / "pose.png"
    rendered = mocap_query("rig_render", context=ctx,
                           name="stage", output=str(png))
    try:
        import PIL  # noqa: F401
    except ImportError:
        assert rendered["error_kind"] == "unavailable"
        assert not png.exists()
    else:
        assert rendered["ok"] and png.is_file()
    missing = mocap_query("rig_drive", context=ctx, name="stage",
                          path=str(tmp_path / "nope-secret.bvh"))
    assert missing["error_kind"] == "not_found"
    assert "nope-secret" not in missing["error"]


def test_ingest_mvn_kinect_flow(tmp_path):
    ctx = _ctx(tmp_path)
    status = mocap_query("kinect_status", context=ctx)
    assert status["ok"] and "sdk_present" in status
    published = mocap_query(
        "ingest_publish", context=ctx,
        params={"source": "fixture", "publish_zmq": False,
                "stride": 64})
    assert published["ok"], published
    assert published["frame"] == 1
    assert published["points"] > 0
    channels = mocap_query("channels", context=ctx)
    assert {r["name"] for r in channels["channels"]} >= {
        "depth", "pointcloud"}
    started = mocap_query(
        "ingest_start", context=ctx, name="ing",
        params={"source": "fixture", "publish_zmq": False,
                "stride": 64, "fps": 5})
    assert started["ok"], started
    dup = mocap_query(
        "ingest_start", context=ctx, name="ing",
        params={"source": "fixture", "publish_zmq": False})
    assert dup["error_kind"] == "refused"
    stopped = mocap_query("ingest_stop", context=ctx, name="ing")
    assert stopped["ok"]
    # MVN decode of a synthetic pcap + names paging.
    from nomorals.media.mocap.mvn import MvnHeader, MvnSegmentItem, encode_datagram
    payload = encode_datagram(
        MvnHeader(msg_type="02", sample_counter=1,
                  datagram_counter=0, last=True, item_count=1,
                  time_code_ms=0, avatar_id=0),
        [MvnSegmentItem(segment_id=1,
                        position=(0.0, 0.0, 100.0),
                        quaternion=(1.0, 0.0, 0.0, 0.0))])
    pcap = tmp_path / "cap.pcap"
    pcap.write_bytes(_pcap_bytes([payload]))
    decoded = mocap_query("mvn_decode", context=ctx,
                          path=str(pcap))
    assert decoded["ok"], decoded
    assert decoded["pcap_counts"]["packets"] == 1
    # mvn_send with no skeleton take: refused, no session left.
    sent = mocap_query("mvn_send", context=ctx, name="sender1")
    assert sent["error_kind"] == "not_found"
    sessions = mocap_query("mvn_status", context=ctx)
    assert all(r["name"] != "sender1"
               for r in sessions["sessions"])
    missing = mocap_query(
        "mvn_decode", context=ctx,
        path=str(tmp_path / "nope-secret.pcap"))
    assert missing["error_kind"] == "not_found"
    assert "nope-secret" not in missing["error"]


def test_organ_garbage_types_root_fixed(tmp_path):
    store = MocapStateStore()
    store.register_engine("writer-a")
    store.register_engine("writer-b")
    # Bad max_age leaves no half-written channel.
    with pytest.raises(MocapError):
        store.write("skeleton", "writer-a", {"x": 1},
                    max_age_s="soon")
    assert store.channels() == []
    with pytest.raises(MocapError):
        store.write("skeleton", "writer-a", {"x": 1},
                    max_age_s=0)
    assert store.channels() == []
    # Failed claim creates no channel; bare strings never split.
    store.claim("skeleton", "writer-a")
    with pytest.raises(MocapError):
        store.claim("skeleton", "writer-b")
    with pytest.raises(MocapError):
        store.subscribe("anim", "skeleton")
    assert store.subscribers() == []
    with pytest.raises(MocapError):
        store.register_engine("x", produces="skeleton")
    with pytest.raises(MocapError):
        store.register_engine("x", configured="false")
    # Poll over a never-written channel reports empty.
    store.subscribe("anim", ["skeleton", "empty-chan"],
                    payload={"seat": 1})
    polled = store.poll("anim")
    assert polled["updates"]["empty-chan"]["empty"] is True
    # Reads hand back copies.
    store.write("skeleton", "writer-a", {"take": [1]})
    view = store.read("skeleton")
    view["payload"]["take"].append(99)
    assert store.read("skeleton")["payload"] == {"take": [1]}
    # Save refuses symlinks; load refuses malformed structure.
    target = tmp_path / "store.json"
    store.save(target)
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(MocapError):
        store.save(link)
    bad_doc = tmp_path / "bad.json"
    bad_doc.write_text(json.dumps(
        {"engines": [], "channels": {}, "subscribers": {}}),
        encoding="utf-8")
    with pytest.raises(MocapError):
        MocapStateStore.load(bad_doc)
    # Router bare-string categories / "false" configured.
    from nomorals.media.mocap.router import MocapRouter
    router = MocapRouter()
    with pytest.raises(MocapError):
        router.register("e", "capture")
    with pytest.raises(MocapError):
        router.register("e", ["capture"], configured="false")
    # BVH nan / negative frame time / duplicate joints.
    good = write_bvh(_skeleton(), _frames())
    with pytest.raises(MocapError):
        parse_bvh(good.replace("Frame Time: 0.033333",
                               "Frame Time: -1"))
    with pytest.raises(MocapError):
        parse_bvh(good.replace("0.000000", "nan", 1))
    with pytest.raises(MocapError):
        Skeleton(root=Joint(
            name="Hips", channels=("Zrotation",),
            children=[Joint(name="Hips",
                            channels=("Zrotation",))]))
    # Ingest options garbage.
    from nomorals.media.mocap.ingest import IngestOptions
    for kwargs in ({"fps": 0}, {"fps": "30"}, {"wide": "false"},
                   {"stride": 0}, {"timeout_ms": 0},
                   {"zmq_mode": "sideways"}):
        with pytest.raises(MocapError):
            IngestOptions(**kwargs).validate()
    assert IngestOptions(zmq_send_timeout_ms=0).validate() is None
    # MVN duplicate start binds no second socket.
    from nomorals.media.mocap import mvn as mvn_organ
    made = []

    class _Sock:
        def settimeout(self, _t):
            pass

        def recvfrom(self, _n):
            raise TimeoutError

        def close(self):
            made.append("closed")

    def factory(host, port):
        made.append((host, port))
        return _Sock()

    mvn_organ.start_receiver(
        "dup-test", MocapStateStore(), host="127.0.0.1",
        port=9763, socket_factory=factory)
    try:
        with pytest.raises(MocapError):
            mvn_organ.start_receiver(
                "dup-test", MocapStateStore(), host="127.0.0.1",
                port=9764, socket_factory=factory)
        assert made == [("127.0.0.1", 9763)]
        with pytest.raises(MocapError):
            mvn_organ.start_receiver(
                "other", MocapStateStore(), host="127.0.0.1",
                port=0, socket_factory=factory)
        assert made == [("127.0.0.1", 9763)]
    finally:
        mvn_organ.stop_session("dup-test")
    # Rig list pure read creates no default.
    from nomorals.media.rig import list_sessions
    assert list_sessions(create_default=False) == []
    assert peek_session("default") is None


def test_endpoint_brain_chat_cli_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_mocap(req(
        body={"action": "register", "name": "writer-a"},
        command="POST"))
    assert status == 200 and json.loads(raw)["ok"]
    status, _ctype, raw = svc.h_devon_mocap(req(
        body={"action": "publish", "name": "skeleton",
              "value": "writer-a",
              "params": {"payload": {"take": 3}}},
        command="POST"))
    assert json.loads(raw)["seq"] == 1
    status, _ctype, raw = svc.h_devon_mocap(req(
        {"action": "channels", "limit": "1"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 1
    assert payload["count"] == 1
    status, _ctype, raw = svc.h_devon_mocap(req(
        {"action": "read", "name": "skeleton"}))
    assert json.loads(raw)["payload"] == {"take": 3}
    for query, body, command, code in (
            ({"action": "publish", "name": "skeleton"},
             None, "GET", 400),
            ({"action": "poll", "name": "anim"}, None,
             "GET", 400),
            ({"action": "channels", "params": "{}"}, None,
             "GET", 400),
            ({"action": "channels", "path": "/tmp/x"}, None,
             "GET", 400),
            (None, {"action": "load",
                    "path": "/nope/missing.json"}, "POST", 404),
            (None, {"action": "read", "name": "ghost"},
             "POST", 404),
            (None, {"action": "channels", "limit": True},
             "POST", 400),
            (None, {"action": "publish", "name": "skeleton",
                    "value": "writer-a",
                    "params": {"payload": 1,
                               "max_age_s": 0}}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_mocap(req(query, body=body,
                                  command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/mocap", "devon_mocap") in ROUTES
    assert ("POST", "/v1/devon/mocap", "devon_mocap") in ROUTES
    assert "GET /v1/devon/mocap" in ROUTE_DOCS
    assert "POST /v1/devon/mocap" in ROUTE_DOCS
    assert mocap_is_write("publish")
    assert mocap_is_write("poll")
    assert not mocap_is_write("channels")
    assert not mocap_is_write("catalogue")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path)

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    # Bare-string sources is one path, never char-split.
    take_path = _write_bvh(tmp_path)
    read = tools["mocap"](action="bvh_read",
                          sources=str(take_path))
    assert read["frames"] == 3
    status_out = tools["mocap"](action="status")
    assert "skeleton" in status_out["channels"]
    listed = tools["mocap"](action="rig_list")
    assert listed["sessions"][0]["name"] == "default"
    with pytest.raises(ValueError, match="unknown mocap"):
        tools["mocap"](action="dance")
    with pytest.raises(ValueError, match="max_age_s"):
        tools["mocap"](action="publish", node="skeleton",
                       value="writer-a",
                       params={"payload": 1, "max_age_s": 0})
    bad = mocap_sync(action="publish", node="skeleton",
                     value="ghost-engine",
                     params={"payload": 1})
    assert bad["ok"] is False
    assert bad["kind"] == "unknown_engine"

    from nomorals.agents.partner.runtime_mocap import RuntimeMocapMixin
    mixin = RuntimeMocapMixin()
    assert "skeleton" in mixin._control_mocap("status", "t")
    assert "channel(s)" in mixin._control_mocap("channels", "t")
    assert "mocap actions" in mixin._control_mocap("actions", "t")
    assert "mocap home" in mixin._control_mocap("home", "t")

    from nomorals.cmdline.commands.mocap import _cmd_mocap
    from nomorals.cmdline.parser import _parser
    args = _parser().parse_args(["mocap", "status"])
    assert _cmd_mocap(args, None) == 0
    args = _parser().parse_args(["mocap", "--json", "rig",
                                 "list"])
    assert _cmd_mocap(args, None) == 0
    args = _parser().parse_args(
        ["mocap", "mvn", "names"])
    assert _cmd_mocap(args, None) == 0
    args = _parser().parse_args(
        ["mocap", "mvn", "listen", "--port", "0"])
    assert _cmd_mocap(args, None) == 2
    assert format_mocap_query(
        {"ok": False, "error": "nope"}) == "mocap: nope"
