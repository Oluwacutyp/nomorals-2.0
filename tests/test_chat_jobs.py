"""Reply-first long chat verbs (slice 36).

A long verb in a live chat must answer at once (an ack naming the
job) and deliver its result when the background job finishes; the
synchronous behaviour stays available via --sync and for every
internal call (message=None: tour/heal probes, CLI, tests).
"""

from __future__ import annotations

import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.partner.chat_jobs import (
    LONG_CHAT_VERBS,
    ChatJobRunner,
    maybe_async_chat_job,
    strip_sync_flag,
)
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.core.jobs import JobRegistry, shared_registry
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    detailed_help,
    list_catalog,
    parse_control,
)
from nomorals.social.chat.gateway import ChatGateway

OWNER_ID = "5478650254"


class FakeAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[str] = []
        self._handler = None

    def run(self, handler) -> None:
        self._handler = handler

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, **kwargs) -> SendResult:
        self.sent.append(text)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


def _make_runtime(cli_commands=None):
    tmp = tempfile.TemporaryDirectory(prefix="nm-test-chat-jobs-")
    settings = load_settings(overrides={
        "home": tmp.name,
        "partner.platforms": "telegram",
        "partner.owner_chats": OWNER_ID,
        "partner.owner_sender_ids": OWNER_ID,
    })
    context = build_context(settings, with_executor=False, with_tools=False)
    adapter = FakeAdapter("telegram")
    gateway = ChatGateway({"telegram": adapter}, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway,
                             cli_commands=cli_commands)
    return runtime, adapter, tmp


def _owner_msg(text: str) -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=OWNER_ID,
                     kind=ChatKind.DM, peer="owner"),
        incoming=True, text=text, sender="owner", sender_id=OWNER_ID,
        meta={},
    )


CHAT_KEY = f"telegram:{OWNER_ID}"


def _wait_for(predicate, timeout: float = 10.0, step: float = 0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


# ── the long-verb table ─────────────────────────────────────────────

class LongVerbsTableTest(unittest.TestCase):
    def test_tour_bare_long_single_sync(self):
        assert LONG_CHAT_VERBS["tour"]("") is True
        assert LONG_CHAT_VERBS["tour"]("research") is False

    def test_heal_bare_long_single_and_dry_sync(self):
        assert LONG_CHAT_VERBS["heal"]("") is True
        assert LONG_CHAT_VERBS["heal"]("--dry") is True
        assert LONG_CHAT_VERBS["heal"]("research") is False

    def test_models_install_long_readonly_sync(self):
        for tail in ("", "install", "force", "repair", "all",
                     "install whisper"):
            assert LONG_CHAT_VERBS["models"](tail) is True, tail
        for tail in ("status", "plan", "verify", "learners", "update",
                     "help", "purge whisper"):
            assert LONG_CHAT_VERBS["models"](tail) is False, tail

    def test_dj_show_mix_long_trending_desk_sync(self):
        assert LONG_CHAT_VERBS["dj"]("") is True
        assert LONG_CHAT_VERBS["dj"]("uk-drill") is True
        assert LONG_CHAT_VERBS["dj"]("mix afrobeats") is True
        assert LONG_CHAT_VERBS["dj"]("long 30 afrobeats") is True
        assert LONG_CHAT_VERBS["dj"]("trending") is False
        assert LONG_CHAT_VERBS["dj"]("desk fetch x") is False
        assert LONG_CHAT_VERBS["dj"]("live") is False

    def test_sweep_kinds(self):
        assert LONG_CHAT_VERBS["provision"]("hf") is True
        assert LONG_CHAT_VERBS["provision"]("status") is False
        assert LONG_CHAT_VERBS["provision"]("login x y") is False
        assert LONG_CHAT_VERBS["video"]('gen "a cat"') is True
        assert LONG_CHAT_VERBS["video"]("brief /tmp/x.mp4") is True
        assert LONG_CHAT_VERBS["video"]("cats") is False
        assert LONG_CHAT_VERBS["video"]("motion graphics") is False
        assert LONG_CHAT_VERBS["video"]("motion lyric /tmp/a.wav") is True
        assert LONG_CHAT_VERBS["podcast"]("keynote 2026") is True
        assert LONG_CHAT_VERBS["podcast"]("") is False
        assert LONG_CHAT_VERBS["mix"]("render") is True
        assert LONG_CHAT_VERBS["mix"]("new title") is False
        assert LONG_CHAT_VERBS["produce"]("") is True
        assert LONG_CHAT_VERBS["backup"]("run") is True
        assert LONG_CHAT_VERBS["backup"]("status") is False
        assert LONG_CHAT_VERBS["osint"]("campaign x") is True
        assert LONG_CHAT_VERBS["osint"]("example.com") is False

    def test_slice37_sweep_conversions(self):
        # One slow batch call converts; the fast sub-paths stay sync.
        assert LONG_CHAT_VERBS["form"]("analyze /tmp/v.mp4") is True
        assert LONG_CHAT_VERBS["form"]("gait /tmp/v.mp4") is True
        assert LONG_CHAT_VERBS["form"]("movements") is False
        assert LONG_CHAT_VERBS["form"]("apply x") is False
        assert LONG_CHAT_VERBS["film"]("analyze /tmp/v.mp4") is True
        assert LONG_CHAT_VERBS["film"]("games") is False
        assert LONG_CHAT_VERBS["film"]("list") is False
        assert LONG_CHAT_VERBS["audio"]("edit /tmp/a.wav") is True
        assert LONG_CHAT_VERBS["audio"]("fillers /tmp/a.wav") is True
        assert LONG_CHAT_VERBS["audio"]("enhance /tmp/a.wav") is True
        assert LONG_CHAT_VERBS["audio"]("status") is False
        assert LONG_CHAT_VERBS["audio"]("caps") is False
        assert LONG_CHAT_VERBS["overview"]("make deep-dive x") is True
        assert LONG_CHAT_VERBS["overview"]("ask what?") is False
        assert LONG_CHAT_VERBS["overview"]("list") is False
        assert LONG_CHAT_VERBS["research"]("run") is True
        assert LONG_CHAT_VERBS["research"]("run music") is True
        assert LONG_CHAT_VERBS["research"]("status") is False
        assert LONG_CHAT_VERBS["research"]("ask x") is False
        assert LONG_CHAT_VERBS["imggen"]("a cyberpunk city") is True
        assert LONG_CHAT_VERBS["imggen"]("upscale /tmp/a.png") is True
        assert LONG_CHAT_VERBS["imggen"]("") is False
        assert LONG_CHAT_VERBS["imggen"]("checkpoints") is False
        assert LONG_CHAT_VERBS["imggen"]("dashboard x") is False
        assert LONG_CHAT_VERBS["audiobook"]("make book.epub") is True
        assert LONG_CHAT_VERBS["audiobook"]("status") is False
        assert LONG_CHAT_VERBS["trellis"]("/tmp/photo.png") is True
        assert LONG_CHAT_VERBS["trellis"]("") is False
        assert LONG_CHAT_VERBS["unirig"]("/tmp/mesh.glb") is True
        assert LONG_CHAT_VERBS["unirig"]("") is False
        assert LONG_CHAT_VERBS["shorts"]("hero \"a cat\"") is True
        assert LONG_CHAT_VERBS["shorts"]("resume run-1") is True
        assert LONG_CHAT_VERBS["shorts"]('make niche "topic" --now') is True
        assert LONG_CHAT_VERBS["shorts"]('make niche "topic"') is False
        assert LONG_CHAT_VERBS["shorts"]("status") is False
        assert LONG_CHAT_VERBS["shorts"]("niches") is False
        assert LONG_CHAT_VERBS["clip"]("https://example.com/v") is True
        assert LONG_CHAT_VERBS["clip"]("render job1 2") is True
        assert LONG_CHAT_VERBS["clip"]("status") is False
        assert LONG_CHAT_VERBS["clip"]("queue job1") is False
        assert LONG_CHAT_VERBS["clip"]("") is False
        assert LONG_CHAT_VERBS["filmcraft"]("render proj") is True
        assert LONG_CHAT_VERBS["filmcraft"]("create proj") is False
        assert LONG_CHAT_VERBS["filmcraft"]("list") is False
        assert LONG_CHAT_VERBS["effect"]("render comp") is True
        assert LONG_CHAT_VERBS["effect"]("create comp") is False
        assert LONG_CHAT_VERBS["build"]("verify webapp x") is True
        assert LONG_CHAT_VERBS["build"]("scaffold webapp x") is False
        assert LONG_CHAT_VERBS["build"]("kinds") is False
        assert LONG_CHAT_VERBS["evolve"]("audit") is True
        assert LONG_CHAT_VERBS["evolve"]("research x") is True
        assert LONG_CHAT_VERBS["evolve"]("list") is False
        assert LONG_CHAT_VERBS["evolve"]("approve x") is False
        assert LONG_CHAT_VERBS["movie"]("Title: A: hi") is True
        assert LONG_CHAT_VERBS["movie"]("") is False
        assert LONG_CHAT_VERBS["benchmark"]("") is True
        assert LONG_CHAT_VERBS["benchmark"]("reasoning") is True
        assert LONG_CHAT_VERBS["benchmark"]("bogus") is False
        assert LONG_CHAT_VERBS["director"]("shoot prod1") is True
        assert LONG_CHAT_VERBS["director"]("regen prod1 1.1") is True
        assert LONG_CHAT_VERBS["director"]("cover /tmp/s.txt") is True
        assert LONG_CHAT_VERBS["director"]("plan /tmp/s.txt") is True
        assert LONG_CHAT_VERBS["director"]("styles") is False
        assert LONG_CHAT_VERBS["director"]("show") is False

    def test_slice37_learn_train_stay_sync(self):
        # Interactive tutor/quiz turns and local training-plan
        # templating are not single slow batch calls — they stay out
        # of the background registry entirely.
        assert "learn" not in LONG_CHAT_VERBS
        assert "train" not in LONG_CHAT_VERBS


class StripSyncFlagTest(unittest.TestCase):
    def test_strips_flag_and_rebuilds(self):
        cmd = parse_control("/tour --sync")
        new_cmd, new_text, had = strip_sync_flag(cmd, "/tour --sync")
        assert had is True
        assert new_cmd.tail == "" and new_cmd.arg == ""
        assert new_text == "/tour"

    def test_strips_mid_tail(self):
        cmd = parse_control("/models install --sync whisper")
        new_cmd, new_text, had = strip_sync_flag(
            cmd, "/models install --sync whisper")
        assert had is True
        assert new_cmd.tail == "install whisper"
        assert new_cmd.arg == "install"
        assert new_text == "/models install whisper"

    def test_no_flag_unchanged(self):
        cmd = parse_control("/tour research")
        new_cmd, new_text, had = strip_sync_flag(cmd, "/tour research")
        assert had is False
        assert new_cmd is cmd and new_text == "/tour research"


# ── the runner, unit level ──────────────────────────────────────────

class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.registry = JobRegistry()
        self.runner = ChatJobRunner(registry=self.registry)
        self.delivered: list[str] = []

    def _deliver(self, text: str) -> bool:
        self.delivered.append(text)
        return True

    def test_ack_immediate_result_delivered(self):
        # Slice 76: reply-first is a STATE, not a stopwatch. The old
        # form asserted submit() returned within 0.4s, but submit's
        # latency is scheduling-dependent (max 167ms over 300 submits
        # under heavy load in the slice-76 probe, against a 400ms
        # bound) while the 0.5s job leaves only 0.1s of headroom
        # between "returned immediately" and "ran inline". What the
        # test actually pins is that submit returns BEFORE the job
        # runs: the job is still running and nothing was delivered
        # yet at return time. Had submit run the body inline, the job
        # would be done and the result delivered already.
        ack = self.runner.submit(
            kind="tour", label="", text="/tour", chat_key="telegram:1",
            run_sync=lambda: (time.sleep(0.5), "TOUR DONE")[1],
            deliver=self._deliver)
        assert "background" in ack and "job " in ack
        assert "/jobs" in ack and "cancel" in ack
        job_id = ack.split("job ")[1].split(")")[0].strip()
        job = self.registry.poll(job_id)
        assert job is not None and job.status == "running"
        assert self.delivered == []
        delivered = _wait_for(lambda: self.delivered or None, timeout=8)
        assert delivered is not None
        assert "✅ /tour finished" in delivered[0]
        assert "TOUR DONE" in delivered[0]

    def test_failure_delivers_honest_error(self):
        def _boom():
            raise ValueError("kaboom")

        self.runner.submit(
            kind="heal", label="", text="/heal", chat_key="telegram:1",
            run_sync=_boom, deliver=self._deliver)
        delivered = _wait_for(lambda: self.delivered or None, timeout=8)
        assert delivered is not None
        assert "❌ /heal failed" in delivered[0]
        assert "kaboom" in delivered[0]

    def test_duplicate_guard(self):
        slow = lambda: time.sleep(5) or "done"  # noqa: E731
        ack1 = self.runner.submit(
            kind="dj", label="", text="/dj", chat_key="telegram:1",
            run_sync=slow, deliver=self._deliver)
        ack2 = self.runner.submit(
            kind="dj", label="", text="/dj", chat_key="telegram:1",
            run_sync=slow, deliver=self._deliver)
        assert "already running" in ack2
        assert "already running" not in ack1
        jobs = [s for s in self.registry.list()
                if (s.get("labels") or {}).get("kind") == "dj"]
        assert len(jobs) == 1

    def test_cancel_marks_job(self):
        job = self.registry.submit(
            lambda: time.sleep(5), tool="chat:tour",
            labels={"owner": "chat-job", "kind": "tour",
                    "chat": "telegram:1"})
        assert self.registry.cancel(job.id) is True
        assert self.registry.poll(job.id).cancel_requested is True

    def test_no_gateway_keeps_result_for_collect(self):
        self.runner.submit(
            kind="tour", label="", text="/tour", chat_key="telegram:1",
            run_sync=lambda: "KEPT", deliver=None)
        job = _wait_for(
            lambda: next(
                (self.registry.poll(s["id"])
                 for s in self.registry.list()
                 if (s.get("labels") or {}).get("kind") == "tour"
                 and s.get("status") == "done"),
                None),
            timeout=8)
        assert job is not None
        assert job.result == "KEPT"
        record = self.runner.delivery_for(job.id)
        assert record is not None and record["delivered"] is False


# ── the interceptor, through a real runtime ─────────────────────────

class InterceptorTest(unittest.TestCase):
    def setUp(self):
        self.runtime, self.adapter, self.tmp = _make_runtime()
        self.addCleanup(self.tmp.cleanup)

    def _slow_tour(self, tail: str, chat_key: str = "") -> str:
        time.sleep(3)
        return "SLOW TOUR DONE"

    def test_long_verb_replies_immediately_and_delivers(self):
        # Slice 76: reply-first is a STATE, not a stopwatch. The old
        # form asserted the reply arrived within 2.0s, but the reply
        # path runs the brain gate first, whose one-time build (live
        # AST parse of runtime.py plus the first handler
        # classification) costs ~0.8s unloaded and 5–8s under load —
        # the slice-76 probe reproduced "reply blocked 10.5s" under
        # heavy load (8 CPU hogs + 2 parallel pytest runs). What the
        # test actually pins is that the reply does not block on the
        # 3s tour: the ack returns while the job is still running and
        # nothing has been delivered yet. Had the reply blocked on the
        # tour, the job would be done and its result delivered already.
        # (The cold-gate cost itself is warmed at runtime
        # construction now — see brain_dispatch.warm_brain_gate — but
        # the test must not depend on any wall-clock budget.)
        self.runtime._control_tour = self._slow_tour
        reply = self.runtime.handle_control(
            "/tour", CHAT_KEY, message=_owner_msg("/tour"))
        assert "background" in reply and "job " in reply
        job_id = reply.split("job ")[1].split(")")[0].strip()
        job = shared_registry().poll(job_id)
        assert job is not None and job.status == "running"
        assert not [t for t in self.adapter.sent
                    if "SLOW TOUR DONE" in t]
        delivered = _wait_for(
            lambda: [t for t in self.adapter.sent
                     if "SLOW TOUR DONE" in t] or None,
            timeout=10)
        assert delivered is not None, (
            f"result never delivered; sent={self.adapter.sent!r}")
        assert "✅ /tour finished" in delivered[0]

    def test_sync_flag_runs_inline(self):
        self.runtime._control_tour = self._slow_tour
        started = time.monotonic()
        reply = self.runtime.handle_control(
            "/tour --sync", CHAT_KEY, message=_owner_msg("/tour --sync"))
        elapsed = time.monotonic() - started
        assert elapsed >= 2.5, f"--sync returned in {elapsed:.1f}s"
        assert reply == "SLOW TOUR DONE"

    def test_internal_call_stays_sync(self):
        self.runtime._control_tour = self._slow_tour
        reply = self.runtime.handle_control("/tour", CHAT_KEY, message=None)
        assert reply == "SLOW TOUR DONE"

    def test_single_target_tour_stays_sync(self):
        seen = []

        def _tour(tail: str, chat_key: str = "") -> str:
            seen.append(tail)
            return "SINGLE DONE"

        self.runtime._control_tour = _tour
        reply = self.runtime.handle_control(
            "/tour research", CHAT_KEY,
            message=_owner_msg("/tour research"))
        assert reply == "SINGLE DONE"
        assert seen == ["research"]

    def test_maybe_async_returns_none_without_message(self):
        cmd = parse_control("/tour")
        assert maybe_async_chat_job(
            self.runtime, cmd, "/tour", CHAT_KEY, None) is None

    def test_attached_video_watch_stays_sync_url_watch_backgrounds(self):
        # (slice 37) the worker re-enters with message=None, so an
        # attached video would be lost — /video watch with attached
        # media stays synchronous; a URL watch still backgrounds.
        from nomorals.social.chat.base import MediaRef

        attached = _owner_msg("/video watch")
        attached.media = [MediaRef(path="/tmp/attached.mp4",
                                   kind="video")]
        self.runtime._control_video_watch = lambda tail, **k: "WATCHED"
        reply = self.runtime.handle_control(
            "/video watch", CHAT_KEY, message=attached)
        assert reply.startswith("WATCHED")
        assert "background" not in reply
        url = _owner_msg("/video watch https://example.com/v.mp4")
        self.runtime._control_video_watch = lambda tail, **k: (
            time.sleep(2), "SLOW WATCH")[1]
        reply = self.runtime.handle_control(
            "/video watch https://example.com/v.mp4", CHAT_KEY,
            message=url)
        assert "background" in reply and "job " in reply

    def test_jobs_lists_and_cancels(self):
        # A live chat job in the shared registry, via the interceptor.
        self.runtime._control_tour = self._slow_tour
        reply = self.runtime.handle_control(
            "/tour", CHAT_KEY, message=_owner_msg("/tour"))
        job_id = reply.split("job ")[1].split(")")[0].strip()
        listing = self.runtime.handle_control(
            "/jobs", CHAT_KEY, message=_owner_msg("/jobs"))
        assert job_id in listing
        assert "running" in listing
        cancelled = self.runtime.handle_control(
            f"/jobs cancel {job_id}", CHAT_KEY,
            message=_owner_msg(f"/jobs cancel {job_id}"))
        assert "cancellation requested" in cancelled
        detail = self.runtime.handle_control(
            f"/jobs {job_id}", CHAT_KEY,
            message=_owner_msg(f"/jobs {job_id}"))
        assert "stop requested" in detail

    def test_jobs_collect_returns_finished_result(self):
        registry = shared_registry()
        job = registry.submit(
            lambda: "COLLECT ME", tool="chat:tour",
            labels={"owner": "chat-job", "kind": "tour",
                    "chat": CHAT_KEY, "command": "/tour"})
        registry.collect(job.id, timeout=10)
        out = self.runtime.handle_control(
            f"/jobs collect {job.id}", CHAT_KEY,
            message=_owner_msg(f"/jobs collect {job.id}"))
        assert out == "COLLECT ME"

    def test_jobs_unknown_and_foreign_chat(self):
        out = self.runtime.handle_control(
            "/jobs cancel nope-not-a-job", CHAT_KEY,
            message=_owner_msg("/jobs cancel nope-not-a-job"))
        assert "no job" in out
        registry = shared_registry()
        job = registry.submit(
            lambda: time.sleep(30), tool="chat:tour",
            labels={"owner": "chat-job", "kind": "tour",
                    "chat": "telegram:999", "command": "/tour"})
        try:
            out = self.runtime.handle_control(
                f"/jobs cancel {job.id}", CHAT_KEY,
                message=_owner_msg(f"/jobs cancel {job.id}"))
            assert "another chat" in out
        finally:
            registry.cancel(job.id)


# ── registration ────────────────────────────────────────────────────

class JobsRegistrationTest(unittest.TestCase):
    def test_jobs_registered_everywhere(self):
        assert CONTROL_COMMANDS["jobs"] == (0, 2)
        page = COMMAND_DETAILS["jobs"]
        assert page["what"] and page["usage"] and page["example"]
        assert LIST_ONELINERS["jobs"]
        slots = [g for g, ks in LIST_GROUPS if "jobs" in ks]
        assert slots == ["tools & automation"]
        assert "/jobs" in detailed_help("jobs")
        assert "/jobs" in list_catalog()


# ── progress + cancel inside the slow loops ─────────────────────────

class TourCancelTest(unittest.TestCase):
    def test_tour_stops_early_on_cancel(self):
        from nomorals.agents.partner.runtime_meta import RuntimeMetaMixin
        from nomorals.social.chat import control as control_mod

        class FakeRuntime(RuntimeMetaMixin):
            _TOUR_PROBE_TIMEOUT = 0.05

            def handle_control(self, text, chat_key="", message=None):
                time.sleep(0.3)
                return "ok"

        small = {f"cmd{i}": (0, 0) for i in range(20)}
        registry = JobRegistry()
        rt = FakeRuntime()
        with mock.patch.object(control_mod, "CONTROL_COMMANDS", small):
            job = registry.submit(
                lambda: rt._tour_all("test:1"), tool="chat:tour",
                labels={"owner": "chat-job", "kind": "tour",
                        "chat": "test:1"})
            time.sleep(0.4)
            assert registry.cancel(job.id) is True
            done = registry.collect(job.id, timeout=15)
        assert done is not None and done.status == "done"
        assert "cancelled at" in str(done.result)
        assert "partial run" in str(done.result)


class HealCancelTest(unittest.TestCase):
    def test_heal_all_stops_early_on_cancel(self):
        from nomorals.core.self_heal import heal_all

        def _bad(handle_control, kind, chat_key="", **kwargs):
            time.sleep(0.2)
            raise RuntimeError("boom")

        # heal_one is exercised through heal_all; stub it to the
        # fast-failing shape so the test measures the loop, not the
        # diagnosis machinery.
        import nomorals.core.self_heal as sh

        registry = JobRegistry()
        kinds = [f"cmd{i}" for i in range(30)]
        with mock.patch.object(sh, "heal_one", _bad):
            job = registry.submit(
                lambda: heal_all(lambda *a, **k: "ok", kinds,
                                 dry_run=True),
                tool="chat:heal",
                labels={"owner": "chat-job", "kind": "heal",
                        "chat": "test:1"})
            time.sleep(0.5)
            assert registry.cancel(job.id) is True
            done = registry.collect(job.id, timeout=15)
        assert done is not None and done.status == "done"
        summary = done.result
        assert summary.get("cancelled") is True
        assert summary.get("truncated") is True
        assert summary["total"] < len(kinds)


class ModelsProgressWiringTest(unittest.TestCase):
    def test_install_wires_progress_and_cancel_inside_job(self):
        import nomorals.audio.models as models_mod
        import nomorals.tools.models_provision as mp

        seen: dict = {}

        def _fake_provision(names, *, force=False, repair=False,
                            context=None, progress=None, cancel=None):
            seen["progress"] = progress
            seen["cancel"] = cancel
            return {"ok": True, "backends": {}, "learners": [],
                    "verdict": "verdict: OK"}

        registry = JobRegistry()
        with mock.patch.object(mp, "provision_models", _fake_provision), \
                mock.patch.object(mp, "models_report_text",
                                  lambda result: "REPORT"):
            # Outside a job: no progress, no cancel (old behaviour).
            models_mod.control_models("install")
            assert seen["progress"] is None
            assert seen["cancel"] is None
            # Inside a job: both wired.
            job = registry.submit(
                lambda: models_mod.control_models("install"),
                tool="chat:models",
                labels={"owner": "chat-job", "kind": "models",
                        "chat": "test:1"})
            done = registry.collect(job.id, timeout=10)
            assert done is not None and done.status == "done"
            assert done.result == "REPORT"
            assert callable(seen["progress"])
            assert callable(seen["cancel"])
            assert seen["cancel"]() is False

    def test_readonly_models_stays_sync(self):
        # status never touches provision_models, job or not.
        import nomorals.audio.models as models_mod
        import nomorals.tools.models_provision as mp

        with mock.patch.object(
                mp, "full_status_text",
                lambda names: "STATUS OK"), \
                mock.patch.object(mp, "provision_models") as prov:
            assert models_mod.control_models("status") == "STATUS OK"
            prov.assert_not_called()


# ── the shared job hooks (slice 37) ──────────────────────────────────

class JobHooksTest(unittest.TestCase):
    def test_outside_a_job_report_is_noop_cancel_is_false(self):
        from nomorals.core.jobs import job_cancelled, job_hooks

        report, cancelled = job_hooks()
        assert cancelled() is False
        assert job_cancelled() is False
        report("nothing should happen")  # no-op, must not raise

    def test_inside_a_job_cancel_flips_after_request(self):
        from nomorals.core.jobs import JobRegistry, job_cancelled, job_hooks

        registry = JobRegistry()
        seen: dict = {}

        def _probe():
            report, cancelled = job_hooks()
            seen["before"] = cancelled()
            time.sleep(0.6)
            seen["after"] = cancelled()
            seen["job_cancelled"] = job_cancelled()
            report("probe note")

        job = registry.submit(_probe, tool="chat:probe",
                              labels={"owner": "chat-job", "kind": "probe",
                                      "chat": "test:1"})
        # Slice 76: wait for the probe to START and record its
        # pre-cancel observation instead of sleeping a fixed 0.2s.
        # The sleep assumed the worker thread was scheduled within
        # 0.2s of submit; under load it may not be, and a cancel
        # landing before the probe's first cancelled() check makes
        # seen["before"] True and fails the test for no reason.
        # Waiting on the condition itself removes the scheduling
        # assumption entirely; a timeout here means the job never
        # started, which is a real failure, not a flake.
        assert _wait_for(lambda: "before" in seen, timeout=10) is not None, (
            "probe never started")
        assert registry.cancel(job.id) is True
        done = registry.collect(job.id, timeout=10)
        assert done is not None and done.status == "done"
        assert seen["before"] is False
        assert seen["after"] is True
        assert seen["job_cancelled"] is True


# ── /core audit: the CLI command set is injected, not imported ──────
# Slice 114: runtime_meta is L5 and must not import cmdline (L7), so
# the CLI verb names arrive as PartnerRuntime(cli_commands=...),
# injected at boot (scripts/run_chat_bot.py, nm voice). These tests
# pin both sides of the seam through the real /core audit handler: a
# wired runtime classifies the injected set, an unwired one says the
# CLI side is unavailable instead of inventing it.

class CoreAuditCliCommandsInjectionTest(unittest.TestCase):
    def test_audit_without_injected_cli_commands_is_honest(self):
        runtime, _adapter, _tmp = _make_runtime()
        reply = runtime.handle_control(
            "/core audit", CHAT_KEY, message=_owner_msg("/core audit"))
        assert "CLI command set not wired" in reply
        assert "commands: cli" not in reply

    def test_audit_with_injected_cli_commands_classifies_them(self):
        runtime, _adapter, _tmp = _make_runtime(
            cli_commands={"core", "context", "doctor"})
        reply = runtime.handle_control(
            "/core audit", CHAT_KEY, message=_owner_msg("/core audit"))
        assert "CLI command set not wired" not in reply
        assert "commands: cli 3" in reply
