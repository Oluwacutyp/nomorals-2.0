"""Wave 21 C: work-kind declarations, next departments.

impossible / social (non-chat) / mesh / media_edit / browser /
missions / music_sources / characters / workspace declared ~nothing
at wave-20 audit (workspace's one ``cpu`` was a docstring literal).
This wave declares pool physics where homogeneous, honest unknown
where the door is generic/arbitrary or closure-bound, per-job
``work_kind=`` doors on the generic submit APIs, truth labels on
affinity-bound lanes (browser Playwright, Telegram pairing loop),
and a picklable entrypoint door for media renders. Pins: blocking
closures are refused (never a lane thread), cpu through a door
submits the picklable fn itself, affinity lanes refuse cpu
fake-routing, and ffmpeg's thread physics is io-wait (the child
burns the CPU).
"""
from __future__ import annotations

import pytest

from nomorals.core.lanes import (
    audit_work_kind_declarations, classify_work, declared_work_kind,
)


def _square(n):
    return n * n


def _entry(value):
    return {"output": str(value * value)}


# -- hot callable / entrypoint declarations ------------------------------

def test_media_entrypoints_declare_physics():
    from nomorals.media_edit.department import _dept_workload
    from nomorals.media_edit.jobs import _ffmpeg_entry
    from nomorals.media_edit.videos import run_ffmpeg

    # ffmpeg: thread waits on pipes, child burns CPU -> io.
    assert declared_work_kind(run_ffmpeg) == "io"
    assert declared_work_kind(_ffmpeg_entry) == "io"
    # Pure in-process CPU work, module-level picklable -> cpu.
    assert declared_work_kind(_dept_workload) == "cpu"
    assert classify_work(_dept_workload)["off_lane"] is True


# -- generic pipeline doors ----------------------------------------------

def test_impossible_pipeline_door():
    from nomorals.impossible.department import ImpossiblePipeline

    with ImpossiblePipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._lanes.work_kind == "unknown"
        assert pipe.submit(lambda: "io-ok", key="a",
                           work_kind="io").result(timeout=10) == "io-ok"
        # cpu submits the picklable fn itself, not a wrapper.
        fut = pipe._lanes.submit(_square, 9, work_kind="cpu")
        assert fut.result(timeout=30) == 81
        refused = pipe.submit(lambda: "wedge", key="b",
                              work_kind="blocking")
        with pytest.raises(TypeError):
            refused.result(timeout=10)
        with pytest.raises(ValueError):
            pipe.submit(lambda: None, work_kind="quantum")
        rows = pipe.map_many([1, 2, 3], lambda i: {"ok": True, "v": i},
                             work_kind="io")
        assert [r["v"] for r in rows] == [1, 2, 3]


def test_music_pipeline_door():
    from nomorals.music_sources.department import MusicSourcesPipeline

    with MusicSourcesPipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._lanes.work_kind == "unknown"
        assert pipe.submit(lambda: "io-ok", key="a",
                           work_kind="io").result(timeout=10) == "io-ok"
        refused = pipe.submit(lambda: "wedge", key="b",
                              work_kind="blocking")
        with pytest.raises(TypeError):
            refused.result(timeout=10)


def test_missions_pipeline_door():
    from nomorals.missions.department import MissionPipeline

    with MissionPipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._lanes.work_kind == "unknown"
        assert pipe.submit(lambda: "io-ok", mission_id="m1",
                           work_kind="io").result(timeout=10) == "io-ok"
        # cpu: fn itself crosses; grading rides the done callback.
        assert pipe.submit(_square, 7, mission_id="m2",
                           work_kind="cpu").result(timeout=30) == 49
        refused = pipe.submit(lambda: "wedge", mission_id="m3",
                              work_kind="blocking")
        with pytest.raises(TypeError):
            refused.result(timeout=10)
        rows = pipe.run_many([
            {"fn": _square, "args": (3,), "mission_id": "m4",
             "work_kind": "cpu"}])
        assert rows == [{"ok": True, "result": 9}]


def test_characters_pipeline_door():
    from nomorals.characters.department import CharactersPipeline

    with CharactersPipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._executor.work_kind == "unknown"
        assert pipe.submit(lambda: "io-ok", character_key="c1",
                           work_kind="io",
                           record=False).result(timeout=10) == "io-ok"
        assert pipe.submit(_square, 5, character_key="c2",
                           work_kind="cpu",
                           record=False).result(timeout=30) == 25
        refused = pipe.submit(lambda: "wedge", character_key="c3",
                              work_kind="blocking", record=False)
        with pytest.raises(TypeError):
            refused.result(timeout=10)


# -- media job manager ----------------------------------------------------

def test_media_job_manager_kinds():
    from nomorals.media_edit.jobs import JobManager

    mgr = JobManager(workers=2)
    # Closure render: blocking_native is a truth label on the
    # dedicated media lane, recorded on the job.
    jid = mgr.submit("video", "closure",
                     lambda progress: {"output": "x.mp4"},
                     work_kind="blocking_native")
    done = mgr.wait(jid, timeout=10)
    assert done["status"] == "done"
    assert done["work_kind"] == "blocking_native"
    # Picklable cpu entrypoint really routes off-lane.
    jid = mgr.submit_entrypoint("image", "cpu-entry", _entry,
                                args=(6,), work_kind="cpu")
    done = mgr.wait(jid, timeout=30)
    assert done["status"] == "done", done
    assert done["result"]["output"] == "36"
    assert done["work_kind"] == "cpu"
    # Blocking closure through the entrypoint door: refused by the
    # router, lands as a failed job, never runs on a lane thread.
    jid = mgr.submit_entrypoint(
        "video", "wedge", lambda: {"output": "never"},
        work_kind="blocking")
    done = mgr.wait(jid, timeout=30)
    assert done["status"] == "failed"
    assert mgr.metrics()["work_kind_counts"]["cpu"] >= 1
    with pytest.raises(ValueError):
        mgr.submit("video", "bad", lambda p: {"output": "x"},
                   work_kind="quantum")


# -- affinity lanes refuse fake-routing -----------------------------------

def test_browser_lane_affinity_truth():
    from nomorals.browser.provision import run_browser_work

    assert run_browser_work(lambda: "ok", label="test") == "ok"
    with pytest.raises(ValueError):
        run_browser_work(lambda: "ok", label="test", work_kind="cpu")
    with pytest.raises(ValueError):
        run_browser_work(lambda: "ok", label="test",
                         work_kind="quantum")


def test_social_pairing_loop_affinity():
    import asyncio

    from nomorals.social.telegram_pairing import _Flow

    flow = _Flow(account_id="a", phone="+10000000000", client=None)
    assert flow.work_kind == "io"

    async def _answer():
        return 42

    coro = _answer()
    with pytest.raises(ValueError):
        flow.submit(coro, work_kind="cpu")
    coro.close()


# -- workspace vcpu door ---------------------------------------------------

def test_vcpu_work_kind_door():
    from nomorals.workspace.vcpu import VirtualCPU

    core = VirtualCPU(0, name="test-core")
    try:
        assert core.submit(lambda: "io-ok",
                           work_kind="io").result(timeout=10) == "io-ok"
        assert core.submit(_square, 11,
                           work_kind="cpu").result(timeout=30) == 121
        refused = core.submit(lambda: "wedge", work_kind="blocking")
        with pytest.raises(TypeError):
            refused.result(timeout=10)
        with pytest.raises(ValueError):
            core.submit(lambda: None, work_kind="quantum")
        futs = core.submit_many([
            {"fn": _square, "args": (4,), "work_kind": "cpu"},
            (lambda: "plain",),
        ])
        assert futs[0].result(timeout=30) == 16
        assert futs[1].result(timeout=10) == "plain"
        # Bad kind in a batch queues nothing (validate-all invariant).
        with pytest.raises(ValueError):
            core.submit_many([{"fn": _square, "args": (1,),
                               "work_kind": "quantum"}])
        assert core.stats["work_kind_counts"]["cpu"] >= 1
    finally:
        core.stop()


# -- audit: departments now declare ----------------------------------------

def test_real_departments_declare():
    audit = audit_work_kind_declarations()
    owned = ("impossible", "social", "mesh", "media_edit", "browser",
             "missions", "music_sources", "characters", "workspace")
    for dept in owned:
        bucket = audit["by_top_level"][dept]
        assert bucket["declarations"] >= 1, (dept, bucket)
    # Homogeneous-wait departments route most executor sites.
    for dept in ("music_sources", "browser", "media_edit"):
        bucket = audit["by_top_level"][dept]
        assert bucket[
            "routed_declaration_coverage_of_executor_sites"] >= 0.8, \
            (dept, bucket)
    # Generic-door departments declare honest unknown, not fake io.
    assert audit["by_top_level"]["missions"][
        "declarations_by_kind"].get("unknown", 0) >= 2
