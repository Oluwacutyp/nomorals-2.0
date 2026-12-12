"""Legacy + Impossible + Learn standalone round (feat/legacy-hygiene).

Census #24: the three packages were PARTIAL — chat-only or chat+CLI
with no brain tool, no due-reminder job, no dead-man's watch, and
hard-coded caps. This file pins the wired state:

- ``learn`` / ``impossible`` / ``legacy`` brain tools (same shared
  controls as chat and CLI), plus the ``__learn_due_tick__`` and
  ``__legacy_watch_tick__`` scheduler tools — 889 tools total.
- ``/learn quiz`` actually runs (seed question bank), flashcards due
  reminders fire, the legacy watch nudges once per overdue episode
  and never contacts the executor or releases the sealed body.
- Caps are env-configurable with unlimited as 0 (genetics /
  flashcards / impossible shelving).

Tool-function tests use a capturing fake registry (fast, no full
builtins); one module-scoped full registry proves the registration
wiring and the re-measured count.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.registry_census import (
    CONTROL_COMMAND_CENSUS, PUBLIC_COMMAND_CENSUS, TOOL_CENSUS)

from nomorals.legacy.control import DEFAULT_WATCH_DAYS
from nomorals.legacy.will import WillStore


# ── harnesses ─────────────────────────────────────────────────────────


class _FakeRegistry:
    """Minimal registry: captures register() calls, no builtins."""

    def __init__(self, context):
        self.context = context
        self.tools: dict[str, object] = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


class _FakeVault:
    """Test double for the accounts vault: toy XOR cipher, TEST ONLY."""

    _PURPOSE = "legacy-will"

    def encrypt_blob(self, plaintext, *, purpose):
        assert purpose == self._PURPOSE, purpose
        body = "".join(chr(ord(c) ^ 0x5A) for c in plaintext)
        return f"fake:{purpose}:{body}"

    def decrypt_blob(self, blob, *, purpose):
        assert purpose == self._PURPOSE, purpose
        prefix = f"fake:{purpose}:"
        assert blob.startswith(prefix), blob
        return "".join(chr(ord(c) ^ 0x5A) for c in blob[len(prefix):])


class _FakeNotifier:
    def __init__(self):
        self.published: list[tuple[str, str, str]] = []

    def publish(self, kind, title, body):
        self.published.append((kind, title, body))
        return True


class _FakeScheduler:
    """list_jobs/add/remove subset the ensure_*_job helpers use."""

    def __init__(self):
        self.jobs: list[dict] = []

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, routine=False):
        job = {"name": name, "spec": spec, "kind": kind,
               "payload": payload, "routine": routine,
               "id": f"job-{len(self.jobs)}"}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.jobs = [j for j in self.jobs if j.get("id") != job_id]


def _ctx(tmp_path, **extra):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)), **extra)


def _legacy_tool(tmp_path, monkeypatch):
    """The real ``legacy`` tool function over a throwaway home."""
    from nomorals.tools.legacy import register

    monkeypatch.setattr(
        "nomorals.accounts.vault.open_vault",
        lambda *a, **k: _FakeVault())
    reg = _FakeRegistry(_ctx(tmp_path, db=None))
    register(reg)
    return reg.tools["legacy"]


# ── learn brain tool ──────────────────────────────────────────────────


def test_learn_tool_quiz_bank_and_full_exam_flow():
    """Quiz start was honestly unavailable (no bank); now it runs."""
    from nomorals.tools.learn import register

    reg = _FakeRegistry(SimpleNamespace())
    register(reg)
    learn = reg.tools["learn"]
    bank = learn(command="quiz bank")["text"]
    assert "Total: 24 questions." in bank
    assert "JAMB Mathematics: 6 questions" in bank
    started = learn(command="quiz start JAMB Mathematics")["text"]
    assert "mock — 6 questions" in started
    assert "3x" in started  # first seed question renders
    answered = learn(command="quiz answer 1 7")["text"]
    assert answered.startswith("Q1: correct")
    assert "5 left" in answered
    status = learn(command="quiz status")["text"]
    assert "1/6 answered" in status
    finished = learn(command="quiz finish")["text"]
    assert finished  # report text, non-empty
    assert "no mock exam running" in learn(command="quiz status")["text"]
    # Uncovered paper stays honest — nothing fabricated.
    assert "no bank questions for JAMB Physics yet" in learn(
        command="quiz start JAMB Physics")["text"]


def test_learn_tool_tutor_start_status_stop():
    from nomorals.tools.learn import register

    reg = _FakeRegistry(SimpleNamespace())
    register(reg)
    learn = reg.tools["learn"]
    assert "no tutoring session running" in learn(
        command="tutor status")["text"]
    started = learn(command="tutor guide me fractions")["text"]
    assert "fractions" in started
    assert "no tutoring session running" not in learn(
        command="tutor status")["text"]
    assert "session ended" in learn(command="tutor stop")["text"]
    assert "no tutoring session running" in learn(
        command="tutor status")["text"]


def test_learn_tool_flashcards_stats_shape():
    """Stats renders from the real (home) notebook; shape is pinned."""
    from nomorals.tools.learn import register

    reg = _FakeRegistry(SimpleNamespace())
    register(reg)
    out = reg.tools["learn"](command="flashcards stats")["text"]
    assert out.startswith("📊 flashcards — total ")


# ── impossible brain tool + CLI graph ─────────────────────────────────


def test_impossible_tool_queue_charter_lattice_help():
    from nomorals.tools.impossible import register

    reg = _FakeRegistry(SimpleNamespace(db=None))
    register(reg)
    imp = reg.tools["impossible"]
    # HEAD's reader tool (action/query shape) supersedes the branch
    # command= shape; same control underneath.
    queue = imp(action="queue")
    assert queue["ok"] and queue["queue"] == []
    assert imp(action="sources")["sources"]


def test_impossible_cli_degrades_without_db(capsys):
    """CLI builds the graph only when a db exists — no db, no crash."""
    from nomorals.cmdline.commands.impossible import _cmd_impossible

    args = SimpleNamespace(task=["queue"])
    assert _cmd_impossible(args, SimpleNamespace(db=None)) == 0
    assert "Queue is empty — nothing open." in capsys.readouterr().out


def test_legacy_in_parser_overview_and_completion():
    """The new CLI verb is wired through parser, overview, completion.

    The cmdline sweep pins that every parser command is dispatched,
    collected for completion, and listed in the overview — a command
    added to dispatch.py alone fails all three (caught 2026-12-12).
    """
    from nomorals.cmdline import _COMMANDS, _cli_overview, _parser
    from nomorals.cmdline.commands.completion import _collect
    from nomorals.cmdline.commands.meta import _cli_subparsers

    assert "legacy" in _COMMANDS
    sub = _cli_subparsers()
    assert "legacy" in sub.choices
    assert "legacy" in _collect()["commands"]
    assert "legacy" in _cli_overview()
    assert "legacy" in _parser().format_help()


def test_impossible_cli_graph_failure_degrades(capsys):
    """A db that cannot build a graph still runs the verbs."""
    from nomorals.cmdline.commands.impossible import _cmd_impossible

    class _BadDb:
        pass

    args = SimpleNamespace(task=["queue"])
    assert _cmd_impossible(args, SimpleNamespace(db=_BadDb())) == 0
    assert "Queue is empty — nothing open." in capsys.readouterr().out


# ── legacy brain tool + CLI + watch ───────────────────────────────────


def test_legacy_tool_create_show_checkin_watch(tmp_path, monkeypatch):
    legacy = _legacy_tool(tmp_path, monkeypatch)
    assert "no will yet" in legacy(command="show")["text"]
    created = legacy(command="create Owner | Exec")["text"]
    assert created.startswith("recorded: ")
    shown = legacy(command="show")["text"]
    assert "Owner" in shown and "Exec" in shown
    # No watch set yet: show carries no watch lines (the bare
    # `watch` verb is the discoverable path for that state).
    assert "watch:" not in shown
    assert "no watch set" in legacy(command="watch")["text"]
    assert legacy(command="checkin")["text"].startswith("checked in — ")
    shown = legacy(command="show")["text"]
    assert f"silence window {DEFAULT_WATCH_DAYS} days" in shown
    assert f"last check-in {date.today().isoformat()}" in shown
    assert "watch armed — 7 days" in legacy(command="watch 7")["text"]
    assert "7 days" in legacy(command="watch")["text"]
    assert "watch off" in legacy(command="watch off")["text"]
    assert "usage" in legacy(command="watch banana")["text"]


def test_legacy_tool_seal_reveal_with_fake_vault(tmp_path, monkeypatch):
    legacy = _legacy_tool(tmp_path, monkeypatch)
    legacy(command="create Owner | Exec")
    assert "sealed —" in legacy(command="seal my final wishes")["text"]
    shown = legacy(command="show")["text"]
    assert "SEALED" in shown and "my final wishes" not in shown
    assert legacy(command="reveal")["text"] == "my final wishes"


def test_legacy_cli_create_show_checkin(tmp_path, capsys):
    from nomorals.cmdline.commands.legacy import _cmd_legacy

    ctx = _ctx(tmp_path, db=None)

    def run(*words):
        assert _cmd_legacy(SimpleNamespace(task=list(words)), ctx) == 0
        return capsys.readouterr().out

    assert "no will yet" in run("show")
    assert run("create", "Owner", "|", "Exec").startswith("recorded: ")
    assert "Owner" in run("show")
    assert run("checkin").startswith("checked in — ")
    assert _cmd_legacy(SimpleNamespace(task=[]), ctx) == 2  # usage


def test_legacy_watch_tick_nudges_once_per_episode(tmp_path):
    from nomorals.legacy.jobs import run_legacy_watch_tick_once

    home = Path(tmp_path)
    store = WillStore(str(home / "data" / "legacy.json"))
    notifier = _FakeNotifier()
    # No will: silent, ok.
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out == {"ok": True, "silent_days": 0, "notified": False,
                   "error": ""}
    assert notifier.published == []

    from nomorals.legacy.control import legacy_control

    legacy_control("create Owner | Exec", store=store,
                   vault_factory=lambda: _FakeVault())
    # Armed, 40 days silent, 30-day window: one nudge, then quiet.
    store.put_watch({"days": 30, "enabled": True,
                     "last_checkin": (date.today()
                                      - timedelta(days=40)).isoformat()})
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out["notified"] is True and out["silent_days"] == 40
    assert len(notifier.published) == 1
    kind, title, body = notifier.published[0]
    assert kind == "legacy_watch"
    assert "Exec" in body
    assert "not been contacted" in body.lower()
    assert "sealed body stays sealed" in body
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out["notified"] is False  # same episode: no second nudge
    assert len(notifier.published) == 1
    # A fresh check-in resets the episode; silence again re-arms it.
    legacy_control("checkin", store=store,
                   vault_factory=lambda: _FakeVault())
    store.put_watch({**store.watch,
                     "last_checkin": (date.today()
                                      - timedelta(days=40)).isoformat(),
                     "nudged_for": None})
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out["notified"] is True
    assert len(notifier.published) == 2


def test_legacy_watch_tick_quiet_when_recent_or_off(tmp_path):
    from nomorals.legacy.jobs import run_legacy_watch_tick_once
    from nomorals.legacy.control import legacy_control

    store = WillStore(str(Path(tmp_path) / "data" / "legacy.json"))
    legacy_control("create Owner | Exec", store=store,
                   vault_factory=lambda: _FakeVault())
    notifier = _FakeNotifier()
    legacy_control("checkin", store=store,
                   vault_factory=lambda: _FakeVault())
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out["notified"] is False and out["silent_days"] == 0
    assert notifier.published == []
    legacy_control("watch off", store=store,
                   vault_factory=lambda: _FakeVault())
    store.put_watch({**store.watch,
                     "last_checkin": (date.today()
                                      - timedelta(days=90)).isoformat()})
    out = run_legacy_watch_tick_once(store=store, notifier=notifier)
    assert out["notified"] is False  # watch off: 90 days silent, no nudge


def test_legacy_watch_job_idempotent():
    from nomorals.legacy.jobs import (
        LEGACY_WATCH_JOB, LEGACY_WATCH_SPEC, ensure_legacy_watch_job)

    sched = _FakeScheduler()
    first = ensure_legacy_watch_job(sched)
    assert first is not None and first["name"] == LEGACY_WATCH_JOB
    assert first["spec"] == LEGACY_WATCH_SPEC
    assert first["payload"]["tool"] == "__legacy_watch_tick__"
    assert ensure_legacy_watch_job(sched) is first
    assert len(sched.jobs) == 1
    assert ensure_legacy_watch_job(None) is None


# ── learn due tick ────────────────────────────────────────────────────


def test_learn_due_tick_notifies_only_when_due():
    from nomorals.learn.flashcards import MistakeNotebook
    from nomorals.learn.jobs import run_learn_due_tick_once

    nb = MistakeNotebook()
    notifier = _FakeNotifier()
    out = run_learn_due_tick_once(notifier=notifier, notebook=nb)
    assert out == {"ok": True, "due": 0, "total": 0, "notified": False,
                   "error": ""}
    assert notifier.published == []
    nb.record("What is 2+2?", "5", "4", why="addition slip")
    out = run_learn_due_tick_once(notifier=notifier, notebook=nb)
    assert out["due"] == 1 and out["total"] == 1
    assert out["notified"] is True
    assert len(notifier.published) == 1
    assert notifier.published[0][0] == "learn_due"
    assert "1 flashcard(s) due" in notifier.published[0][2]


def test_learn_due_job_idempotent():
    from nomorals.learn.jobs import (
        LEARN_DUE_JOB, LEARN_DUE_SPEC, ensure_learn_due_job)

    sched = _FakeScheduler()
    first = ensure_learn_due_job(sched)
    assert first is not None and first["name"] == LEARN_DUE_JOB
    assert first["spec"] == LEARN_DUE_SPEC
    assert first["payload"]["tool"] == "__learn_due_tick__"
    assert ensure_learn_due_job(sched) is first
    assert len(sched.jobs) == 1


# ── caps: env-configurable, 0 = unlimited ─────────────────────────────


def test_caps_genetics(monkeypatch):
    from nomorals.learn.genetics import max_gametes

    monkeypatch.delenv("NM_LEARN_MAX_GAMETES", raising=False)
    assert max_gametes() == 4096
    monkeypatch.setenv("NM_LEARN_MAX_GAMETES", "0")
    assert max_gametes() == math.inf
    monkeypatch.setenv("NM_LEARN_MAX_GAMETES", "4")
    assert max_gametes() == 4


def test_caps_flashcards(monkeypatch):
    from nomorals.learn.flashcards import FSRS, max_interval_days

    monkeypatch.delenv("NM_LEARN_MAX_INTERVAL_DAYS", raising=False)
    assert max_interval_days() == 36500.0
    assert FSRS().next_interval(10 ** 9) == 36500.0  # clamped
    monkeypatch.setenv("NM_LEARN_MAX_INTERVAL_DAYS", "0")
    assert max_interval_days() == math.inf
    assert FSRS().next_interval(10 ** 9) > 36500.0  # unclamped
    monkeypatch.setenv("NM_LEARN_MAX_INTERVAL_DAYS", "7")
    assert FSRS().next_interval(10 ** 9) == 7.0


def test_caps_impossible_shelve_and_abstract(monkeypatch):
    from nomorals.impossible.library import (
        abstract_cap, max_shelve_per_call, shelve_digestion)

    class _Node:
        def __init__(self, ident):
            self.id = ident

    class _Graph:
        def __init__(self):
            self.facts: list[dict] = []

        def upsert_node(self, label, type=None, properties=None):
            node = _Node(f"{type}:{label}")
            if type == "fact":
                self.facts.append(properties or {})
            return node

        def link(self, *a):
            return True

    def _digest(n):
        return {"results": {"x": [
            {"status": "found", "source": "s", "title": f"hit{i}",
             "abstract": "a" * 600, "url": "", "doi": "",
             "year": "2024"} for i in range(n)]}}

    monkeypatch.delenv("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", raising=False)
    monkeypatch.delenv("NM_IMPOSSIBLE_ABSTRACT_CAP", raising=False)
    assert max_shelve_per_call() == 40
    assert abstract_cap() == 500
    graph = _Graph()
    out = shelve_digestion(graph, claim_id="c1", problem="p",
                           digest_result=_digest(50))
    assert out["shelved"] == 40  # default cap bites
    assert len(graph.facts[0]["abstract"]) == 500
    monkeypatch.setenv("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", "0")
    monkeypatch.setenv("NM_IMPOSSIBLE_ABSTRACT_CAP", "0")
    assert max_shelve_per_call() == math.inf
    assert abstract_cap() == math.inf
    graph = _Graph()
    out = shelve_digestion(graph, claim_id="c1", problem="p",
                           digest_result=_digest(50))
    assert out["shelved"] == 50  # unlimited
    assert len(graph.facts[0]["abstract"]) == 600


# ── registration wiring + re-measured count ───────────────────────────


@pytest.fixture(scope="module")
def _full_registry():
    from types import SimpleNamespace

    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry(SimpleNamespace(), default_grant_mode="all")
    registry.register_builtins()
    return registry


def test_new_tools_registered(_full_registry):
    for name in ("learn", "impossible", "legacy",
                 "__learn_due_tick__", "__legacy_watch_tick__"):
        assert name in _full_registry._tools, name


def test_tool_count_remeasured_889(_full_registry):
    # 889: re-measured 2026-12-12 on feat/legacy-hygiene (was 884 on
    # origin/main 4f0beb8) — +3 brain tools (learn/impossible/legacy)
    # +2 tick tools (__learn_due_tick__/__legacy_watch_tick__).
    assert len(_full_registry._tools) == TOOL_CENSUS


def test_command_counts_unchanged():
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS, PUBLIC_COMMANDS)

    assert len(PUBLIC_COMMANDS) == PUBLIC_COMMAND_CENSUS
    assert len(CONTROL_COMMANDS) == CONTROL_COMMAND_CENSUS
