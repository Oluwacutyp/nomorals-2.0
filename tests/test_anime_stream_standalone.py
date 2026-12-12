"""Census queue #22 standalone tests — anime + characters + shows +
studio + stream + publicface + pulses.

One file, one surface per organ per class: the brain tool, the CLI
command and (where it exists) the chat handler, all over the same
``run_*`` function — never a second dispatch to drift. Network-free:
the anime tool rides the ``FakeTransport`` from
``tests.test_anime_suite``; the stream tool rides a real
``StreamServer`` on port 0 over a real ``Timeline`` file.
"""

from __future__ import annotations

import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from tests.test_anime_suite import FakeTransport

from nomorals.agents.context import build_context
from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.anime.service import resolve_list_cap
from nomorals.characters.store import CharacterStore  # noqa: F401  (dir env, see below)
from nomorals.cmdline.parser import _parser
from nomorals.os.timeline import Timeline
from nomorals.core.config import load_settings
from nomorals.shows.scheduling import (
    max_catchup_episodes,
    parse_schedule,
)
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.base import ChatAdapter, ChatRef, SendResult
from nomorals.storage.db import Database
from nomorals.stream._poll import max_drain_depth, page_limit
from nomorals.stream.server import StreamServer
from nomorals.studio.limits import max_apps, max_manifest_bytes
from nomorals.tools.anime import run_anime
from nomorals.tools.characters import run_characters
from nomorals.tools.publicface import run_publicface
from nomorals.tools.pulses import run_pulses
from nomorals.tools.shows import run_shows
from nomorals.tools.stream import run_stream


def _home_ctx(tmp: str, **settings_over: Any) -> SimpleNamespace:
    """A stub context whose settings point at a temp home."""
    settings = SimpleNamespace(home_path=Path(tmp), **settings_over)
    return SimpleNamespace(settings=settings, db=None, extras={})


def _anime_ctx() -> SimpleNamespace:
    return SimpleNamespace(
        db=Database(":memory:"),
        extras={"anime_transport": FakeTransport()},
        settings=SimpleNamespace(home_path=None),
    )


def _args(argv: list[str]):
    return _parser().parse_args(argv)


class AnimeToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = _anime_ctx()

    def test_title_lookup_names_the_show(self) -> None:
        out = run_anime(self.ctx, action="title", query="frieren")
        self.assertIn("Frieren: Beyond Journey's End", out)
        self.assertIn("`/anime open 2`", out)  # picks are copyable commands

    def test_genres_lists_real_genres(self) -> None:
        out = run_anime(self.ctx, action="genres")
        self.assertIn("Action", out)
        self.assertIn("Fantasy", out)

    def test_top_lists_a_show(self) -> None:
        out = run_anime(self.ctx, action="top")
        self.assertIn("Frieren", out)

    def test_favorites_add_then_list(self) -> None:
        added = run_anime(self.ctx, action="favorites", kind="add",
                          query="frieren")
        self.assertIn("Frieren", added)
        listed = run_anime(self.ctx, action="favorites", kind="list")
        self.assertIn("Frieren", listed)

    def test_unknown_action_says_so(self) -> None:
        out = run_anime(self.ctx, action="explode", query="x")
        self.assertIn("unknown anime action", out)


class ShowsToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-shows-")
        self.ctx = _home_ctx(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_list_episode_rss(self) -> None:
        created = run_shows(self.ctx, action="create", target="Evening Pulse",
                            text="daily 06:00 | devon,ada | bed.mp3")
        self.assertIn("show created:", created)
        show_id = created.split("show created: ")[1].split(" — ")[0]
        listed = run_shows(self.ctx, action="list")
        self.assertIn("Evening Pulse", listed)
        episode = run_shows(self.ctx, action="episode", target=show_id,
                            title="First light",
                            text="script:hello Lagos | voice:devon")
        self.assertIn("episode composed", episode)
        ep_id = episode.split("episode composed: ")[1].split(" — ")[0]
        rss = run_shows(self.ctx, action="rss", target=ep_id)
        self.assertIn("First light", rss)
        self.assertIn("<item>", rss)

    def test_publish_stays_draft_without_approval(self) -> None:
        created = run_shows(self.ctx, action="create", target="Draft Show")
        show_id = created.split("show created: ")[1].split(" — ")[0]
        episode = run_shows(self.ctx, action="episode", target=show_id,
                            title="Draft ep", text="script:hi")
        ep_id = episode.split("episode composed: ")[1].split(" — ")[0]
        refused = run_shows(self.ctx, action="publish", target=ep_id)
        self.assertIn("stays a draft", refused)
        published = run_shows(self.ctx, action="publish", target=ep_id,
                              approve=True)
        self.assertIn("published:", published)
        self.assertIn("/p/show-", published)

    def test_tick_with_no_shows_is_a_calm_zero(self) -> None:
        out = run_shows(self.ctx, action="tick")
        self.assertIn("0 show(s)", out)
        self.assertIn("0 episode(s) composed", out)

    def test_schedule_parses_daily_and_interval(self) -> None:
        daily = parse_schedule("daily 06:00")
        self.assertIsNotNone(daily)
        assert daily is not None
        self.assertEqual((daily.kind, daily.hour, daily.minute),
                         ("daily", 6, 0))
        self.assertEqual(run_shows(self.ctx, action="schedule",
                                   target="daily 06:00"),
                         "schedule understood: daily 06:00.")
        self.assertEqual(run_shows(self.ctx, action="schedule",
                                   target="every 6h"),
                         "schedule understood: every 21600s.")
        self.assertIn("schedule not understood",
                      run_shows(self.ctx, action="schedule",
                                target="whenever"))


class PublicfaceToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-pf-")
        self.ctx = _home_ctx(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _draft(self) -> str:
        out = run_publicface(self.ctx, action="draft", target="notes",
                             title="Hello", text="A clean public note.")
        self.assertIn("draft recorded:", out)
        return out.split("draft recorded: ")[1].split(":")[0]

    def test_draft_approve_unpublish_list(self) -> None:
        page_id = self._draft()
        self.assertIn("Hello", run_publicface(self.ctx, action="list"))
        refused = run_publicface(self.ctx, action="approve", target=page_id)
        self.assertIn("stays a draft", refused)
        published = run_publicface(self.ctx, action="approve",
                                   target=page_id, approve=True)
        self.assertIn("published:", published)
        self.assertIn("/p/", published)
        self.assertIn("Hello", run_publicface(self.ctx, action="public"))
        back = run_publicface(self.ctx, action="unpublish", target=page_id)
        self.assertIn("back to draft", back)
        removed = run_publicface(self.ctx, action="remove", target=page_id)
        self.assertIn("removed draft", removed)

    def test_scan_flags_private_markers(self) -> None:
        clean = run_publicface(self.ctx, action="scan",
                               target="A clean public note.")
        self.assertIn("no private-data markers", clean)
        dirty = run_publicface(self.ctx, action="scan",
                               target="my password is hunter2")
        self.assertIn("private-data markers found", dirty)
        self.assertIn("password", dirty)

    def test_private_content_never_publishes(self) -> None:
        out = run_publicface(self.ctx, action="draft", target="notes",
                             title="Leak", text="my password is hunter2")
        page_id = out.split("draft recorded: ")[1].split(":")[0]
        left = run_publicface(self.ctx, action="approve", target=page_id,
                              approve=True)
        self.assertIn("left as draft", left)


class PulsesToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-pulses-")
        self.ctx = _home_ctx(self.tmp.name,
                             owner_timezone="Africa/Lagos")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_status_names_the_anchor(self) -> None:
        out = run_pulses(self.ctx, action="status")
        self.assertIn("pulses anchored to", out)
        self.assertIn("Africa/Lagos", out)
        self.assertIn("morning", out)

    def test_confirm_and_drift_are_text(self) -> None:
        confirm = run_pulses(self.ctx, action="confirm")
        self.assertIn("morning", confirm.lower())
        drift = run_pulses(self.ctx, action="drift")
        self.assertTrue(drift.strip())

    def test_fire_slot_and_time(self) -> None:
        slot = run_pulses(self.ctx, action="fire", target="morning")
        self.assertIn("morning fires at", slot)
        timed = run_pulses(self.ctx, action="fire", target="06:00")
        self.assertIn("06:00 owner-local fires at", timed)

    def test_adopt_records_durably_or_reports_nothing_to_do(self) -> None:
        out = run_pulses(self.ctx, action="adopt")
        if "adopted the proposed" in out:
            pulses_file = Path(self.tmp.name) / "data" / "pulses.json"
            self.assertTrue(pulses_file.exists(),
                            "adopt must record durably in pulses.json")
            status = run_pulses(self.ctx, action="status")
            self.assertIn("adopted schedule:", status)
            self.assertIn("nm pulse ensure", out)
        else:
            self.assertIn("nothing needs confirming", out)


class StreamToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-stream-")
        self.db_path = Path(self.tmp.name) / "timeline.sqlite"
        self.timeline = Timeline(str(self.db_path))
        now = time.time()
        for topic in ("mission.x", "groups.y"):
            self.timeline.record(SimpleNamespace(
                topic=topic, ts=now, data={"k": "v"},
                event_id=None, source="test"))
        self.server = StreamServer(lambda: Timeline(str(self.db_path)),
                                   host="127.0.0.1", port=0)
        self.server.start(background=True)
        self.ctx = SimpleNamespace(
            db=SimpleNamespace(path=str(self.db_path)),
            settings=SimpleNamespace(home_path=Path(self.tmp.name)),
            extras={})

    def tearDown(self) -> None:
        self.server.stop()
        self.tmp.cleanup()

    def test_status_reports_live_server(self) -> None:
        out = run_stream(self.ctx, action="status", port=self.server.port)
        self.assertIn("up", out)
        self.assertIn(str(self.server.port), out)

    def test_dashboard_answers_three_jobs_and_is_honest_about_costs(self) -> None:
        out = run_stream(self.ctx, action="dashboard",
                         port=self.server.port)
        self.assertIn("sessions", out.lower())
        self.assertIn("groups", out.lower())
        # costs has no source wired to the stream server — the
        # dashboard says so instead of inventing a number.
        self.assertIn("cost", out.lower())

    def test_events_lists_recorded_timeline_events(self) -> None:
        out = run_stream(self.ctx, action="events", n=10)
        self.assertIn("mission.x", out)
        self.assertIn("groups.y", out)

    def test_watch_against_a_down_server_is_an_answer_not_a_crash(self) -> None:
        out = run_stream(self.ctx, action="watch", port=1, n=1)
        self.assertIn("stream watch failed", out)


class CharactersToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-chars-")
        self._old = os.environ.get("NOMORALS_DATA_DIR")
        os.environ["NOMORALS_DATA_DIR"] = self.tmp.name

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def test_list_create_cast(self) -> None:
        ctx = SimpleNamespace()
        self.assertIn("empty", run_characters(ctx, action="list"))
        created = run_characters(ctx, action="create", target="Ada",
                                 text="a warm podcast host who loves "
                                      "Afrobeats and long interviews")
        self.assertIn("Ada", created)
        listed = run_characters(ctx, action="list")
        self.assertIn("Ada", listed)
        cast = run_characters(ctx, action="cast", target="podcast_host")
        self.assertIn("Ada", cast)


class CapsTests(unittest.TestCase):
    def test_anime_list_cap_env(self) -> None:
        self.assertEqual(resolve_list_cap(), 10)
        with mock.patch.dict(os.environ,
                                      {"NM_ANIME_LIST_CAP": "3"}):
            self.assertEqual(resolve_list_cap(), 3)
        with mock.patch.dict(os.environ,
                                      {"NM_ANIME_LIST_CAP": "0"}):
            self.assertIsNone(resolve_list_cap())  # 0 = unlimited

    def test_shows_caps_env(self) -> None:
        self.assertEqual(max_catchup_episodes(), 7)
        with mock.patch.dict(
                os.environ, {"NM_SHOWS_MAX_CATCHUP_EPISODES": "2"}):
            self.assertEqual(max_catchup_episodes(), 2)
        with mock.patch.dict(
                os.environ, {"NM_SHOWS_MAX_CATCHUP_EPISODES": "0"}):
            self.assertIsNone(max_catchup_episodes())

    def test_studio_caps_env(self) -> None:
        self.assertEqual(max_manifest_bytes(), 65536)
        self.assertEqual(max_apps(), 32)
        with mock.patch.dict(os.environ,
                                      {"NM_STUDIO_MAX_APPS": "2"}):
            self.assertEqual(max_apps(), 2)
        with mock.patch.dict(os.environ,
                                      {"NM_STUDIO_MAX_APPS": "0"}):
            self.assertIsNone(max_apps())

    def test_stream_caps_env(self) -> None:
        self.assertEqual(page_limit(), 1000)
        self.assertEqual(max_drain_depth(), 50)
        with mock.patch.dict(os.environ,
                                      {"NM_STREAM_PAGE_LIMIT": "5"}):
            self.assertEqual(page_limit(), 5)
        with mock.patch.dict(
                os.environ, {"NM_STREAM_MAX_DRAIN_DEPTH": "0"}):
            self.assertIsNone(max_drain_depth())

    def test_characters_caps_default_unlimited(self) -> None:
        from nomorals.characters.character import (
            max_memories,
            max_reflections,
        )
        from nomorals.characters.learn import max_journal_entries

        self.assertIsNone(max_memories())
        self.assertIsNone(max_reflections())
        self.assertIsNone(max_journal_entries())
        with mock.patch.dict(
                os.environ, {"NM_CHARACTERS_MAX_MEMORIES": "120"}):
            self.assertEqual(max_memories(), 120)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-cli-")
        self._old = os.environ.get("NOMORALS_DATA_DIR")
        os.environ["NOMORALS_DATA_DIR"] = str(
            Path(self.tmp.name) / "chars")

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def _run(self, argv: list[str], ctx: Any) -> tuple[int, str]:
        from nomorals.cmdline.dispatch import _COMMANDS as COMMANDS

        args = _args(argv)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = COMMANDS[argv[0]].handler(args, ctx)
        return rc, out.getvalue()

    def test_cli_anime_title(self) -> None:
        rc, out = self._run(["anime", "title", "frieren"], _anime_ctx())
        self.assertEqual(rc, 0)
        self.assertIn("Frieren: Beyond Journey's End", out)

    def test_cli_shows_create_and_list(self) -> None:
        ctx = _home_ctx(self.tmp.name)
        rc, out = self._run(["shows", "create", "CLI Show"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("show created:", out)
        rc, out = self._run(["shows", "list"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("CLI Show", out)

    def test_cli_publicface_list_and_pulses_status(self) -> None:
        ctx = _home_ctx(self.tmp.name, owner_timezone="Africa/Lagos")
        rc, out = self._run(["publicface", "list"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("no pages yet", out)
        rc, out = self._run(["pulses", "status"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("pulses anchored to", out)

    def test_cli_characters_create_and_list(self) -> None:
        ctx = SimpleNamespace()
        rc, out = self._run(["characters", "create", "Ada",
                             "a warm podcast host"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("Ada", out)
        rc, out = self._run(["characters", "list"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("Ada", out)

    def test_cli_extensions_list(self) -> None:
        ctx = _home_ctx(self.tmp.name)
        rc, out = self._run(["extensions", "list"], ctx)
        self.assertEqual(rc, 0)
        self.assertIn("studio extensions", out)

    def test_cli_stream_status_down(self) -> None:
        from nomorals.cmdline.commands.stream import _cmd_stream

        ctx = SimpleNamespace(db=None, extras={})
        args = _args(["stream", "status", "--port", "1"])
        self.assertEqual(_cmd_stream(args, ctx), 1)


class RegistryTests(unittest.TestCase):
    def test_new_tools_are_builtin(self) -> None:
        import re

        src = (Path(__file__).resolve().parent.parent
               / "nomorals" / "tools" / "registry.py").read_text()
        for name in ("anime", "shows", "publicface", "pulses", "stream"):
            self.assertRegex(src, rf'"{name}"',
                             f"{name} missing from the builtin tool list")


class _FakeAdapter(ChatAdapter):
    """Minimal chat adapter: records sends, never touches a network."""

    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[str] = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, **kwargs) -> SendResult:
        self.sent.append(text)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class ChatHandlerTests(unittest.TestCase):
    """The chat verbs, driven through a real PartnerRuntime.

    The runtime's tool registry is replaced by a stub whose call()
    dispatches to the real run_* functions — the handler's parsing
    and delegation are what's under test here; the tools themselves
    are covered above.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-test-chat-")
        self._old = os.environ.get("NOMORALS_DATA_DIR")
        os.environ["NOMORALS_DATA_DIR"] = str(
            Path(self.tmp.name) / "chars")
        settings = load_settings(overrides={
            "home": self.tmp.name,
            "partner.platforms": "telegram",
            "partner.owner_chats": "5478650254",
            "partner.owner_sender_ids": "5478650254",
        })
        context = build_context(settings, with_executor=False,
                                with_tools=False)
        home_ctx = SimpleNamespace(
            settings=SimpleNamespace(
                home_path=Path(self.tmp.name),
                owner_timezone="Africa/Lagos"),
            db=context.db, extras={})

        class _Outcome:
            def __init__(self, ok: bool, value: Any = None,
                         error: Any = None) -> None:
                self.ok = ok
                self.value = value
                self.error = error

        def _call(name: str, **kwargs: Any) -> _Outcome:
            try:
                if name == "characters":
                    return _Outcome(True, run_characters(
                        home_ctx, **{k: v for k, v in kwargs.items()
                                     if k in ("action", "target", "text",
                                              "n")}))
                if name == "stream":
                    return _Outcome(True, run_stream(
                        home_ctx, **{k: v for k, v in kwargs.items()
                                     if k in ("action", "target", "host",
                                              "port", "n")}))
                if name == "pulses":
                    return _Outcome(True, run_pulses(
                        home_ctx, **{k: v for k, v in kwargs.items()
                                     if k in ("action", "target", "text")}))
                if name == "shows":
                    return _Outcome(True, run_shows(
                        home_ctx, **{k: v for k, v in kwargs.items()
                                     if k in ("action", "target", "title",
                                              "text", "approve")}))
                return _Outcome(False, error=SimpleNamespace(
                    message=f"no such tool {name}"))
            except Exception as exc:  # noqa: BLE001 - the handler must see the failure, not the test
                return _Outcome(False, error=SimpleNamespace(
                    message=f"{type(exc).__name__}: {exc}"))

        context.tools = SimpleNamespace(call=_call)
        gateway = ChatGateway({"telegram": _FakeAdapter("telegram")},
                              db=context.db)
        self.runtime = PartnerRuntime(context, gateway=gateway)

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def test_characters_list(self) -> None:
        out = self.runtime._control_characters("list")
        self.assertIn("empty", out)

    def test_characters_create_then_list(self) -> None:
        created = self.runtime._control_characters(
            "create Ada a warm podcast host")
        self.assertIn("Ada", created)
        self.assertIn("Ada", self.runtime._control_characters("list"))

    def test_characters_unknown_verb_is_usage(self) -> None:
        out = self.runtime._control_characters("explode")
        self.assertIn("usage:", out)

    def test_stream_status_down_is_an_answer(self) -> None:
        out = self.runtime._control_stream("status")
        self.assertIn("down", out)

    def test_pulse_anchor_verbs(self) -> None:
        out = self.runtime._control_pulse("anchor")
        self.assertIn("pulses anchored to", out)
        self.assertIn("Africa/Lagos", out)

    def test_show_tick(self) -> None:
        out = self.runtime._control_show("tick")
        self.assertIn("0 show(s)", out)


if __name__ == "__main__":
    unittest.main()
