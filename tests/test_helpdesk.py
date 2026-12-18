"""Help bot + onboarding: search, NL, unknown, packs, ledger.

Covers nomorals/social/chat/helpdesk.py, the control.py help
surface (arity, groups, details), the brain help/tools_list
tools, CLI parity helpers, and the getting-started pack.
"""

from __future__ import annotations

import argparse
import json

import pytest

from nomorals.social.chat import control, helpdesk, packs


# ── search fixtures ─────────────────────────────────────────────

FIXTURES = [
    ("save a song to my list", {"mylist", "save"}),
    ("remind me tomorrow", {"schedule", "task"}),
    ("download a video", {"download", "video"}),
    ("ban someone", {"ban"}),
    ("make a sticker", {"sticker"}),
    ("remove background from photo", {"removebg"}),
]


@pytest.mark.parametrize("query,acceptable", FIXTURES)
def test_fixture_queries_top1(query, acceptable):
    hits = helpdesk.search_commands(query, limit=5)
    assert hits, query
    assert hits[0].doc.kind in acceptable, (
        query, [h.doc.kind for h in hits])


def test_accuracy_probe_report():
    report = helpdesk.accuracy_probe()
    assert report["total"] == len(helpdesk.ACCURACY_FIXTURES)
    # Floor, not a snapshot: regressions must be visible.
    assert report["top1_rate"] >= 0.9, report["rows"]
    assert report["top5_rate"] == 1.0, report["rows"]


def test_how_framing_is_stripped():
    assert helpdesk.preprocess_query(
        "how do i save a song?") == "save a song"
    assert helpdesk.preprocess_query(
        "can you download a video") == "download a video"
    assert helpdesk.is_how_question("how do i ban someone?")
    assert not helpdesk.is_how_question("ban someone please")
    assert not helpdesk.is_how_question("/ban @x")


def test_answer_how_structured_copyable():
    answer = helpdesk.answer_how("how do i save a song to my list")
    assert answer["ok"]
    assert answer["best"]["kind"] in {"mylist", "save"}
    assert "`/save`" in answer["text"] or "`/mylist" in answer["text"]
    assert answer["confidence"] > 0.5


def test_search_unlimited_and_empty():
    assert helpdesk.search_commands("") == []
    assert helpdesk.search_commands("how do i") == []
    hits = helpdesk.search_commands("song", limit=None)
    assert len(hits) > 8  # no hard cap when caller asks


def test_docs_rebuild_after_registry_patch():
    """The doc cache must not outlive a patched registry.

    The tour test (test_chat_jobs.TourCancelTest) patches
    control.CONTROL_COMMANDS to 20 fake kinds while _tour_all
    probes them; a search during the patch builds the docs from
    the stub, and the cache used to keep those 20 fake docs for
    the rest of the process — every later helpdesk search saw
    nothing (16 failures when test_helpdesk ran after
    test_chat_jobs). The docs rebuild whenever the source
    tables change, so the full catalog is searchable again the
    moment the patch is gone.
    """
    from unittest import mock

    from nomorals.social.chat import control

    assert helpdesk.search_commands("song", limit=None)
    small = {f"cmd{i}": (0, 0) for i in range(20)}
    with mock.patch.object(control, "CONTROL_COMMANDS", small):
        assert len(helpdesk.command_docs()) == 20
        assert helpdesk.search_commands("song", limit=None) == []
    assert len(helpdesk.command_docs()) > 100
    assert helpdesk.search_commands("song", limit=None)


# ── public safety ───────────────────────────────────────────────

def test_public_only_never_leaks_owner_commands():
    for query in ("remind me tomorrow", "save a song", "status",
                  "power mode", "quit", "schedule a job",
                  "delete everything", "ban someone"):
        hits = helpdesk.search_commands(
            query, public_only=True, limit=None)
        for hit in hits:
            assert hit.doc.kind in control.PUBLIC_COMMANDS or \
                hit.doc.kind in control.GAME_COMMANDS, (
                    query, hit.doc.kind)
            assert hit.doc.public


def test_public_suggest_and_unknown_filtered():
    for doc in helpdesk.suggest_for("ban", public_only=True,
                                    limit=None):
        assert doc.public
    for hit in helpdesk.suggest_unknown("statsu", public_only=True):
        assert hit.doc.public
    # Owner-only exact page is not served on the public surface.
    page = control.detailed_help("status", public_only=True)
    assert "public commands only" in page


def test_whatsapp_platform_filter():
    hits = helpdesk.search_commands(
        "mute someone", platform="whatsapp", limit=None)
    assert "mute" not in [h.doc.kind for h in hits]
    assert "mute" in [h.doc.kind for h in helpdesk.search_commands(
        "mute someone", limit=None)]


# ── control surface ─────────────────────────────────────────────

def test_help_arity_multiword():
    cmd = control.parse_control("/help save a song to my list")
    assert cmd is not None and cmd.kind == "help"
    assert cmd.tail == "save a song to my list"
    assert control.CONTROL_COMMANDS["help"] == (0, None)


def test_detailed_help_search_fallback():
    page = control.detailed_help("save a song to my list")
    assert "/mylist" in page or "/save" in page
    page = control.detailed_help("remind me tomorrow")
    assert "/schedule" in page or "/task" in page


def test_mylist_save_thanks_grouped_with_real_details():
    grouped = [k for _t, kinds in control.LIST_GROUPS for k in kinds]
    for kind in ("mylist", "save", "thanks"):
        assert grouped.count(kind) == 1, kind
    assert set(grouped) == set(control.CONTROL_COMMANDS)
    assert len(grouped) == len(set(grouped))
    for kind in ("mylist", "save"):
        what = control.COMMAND_DETAILS[kind]["what"]
        assert not what.startswith("run /"), kind
        assert "song" in what and "list" in what
        assert control.LIST_ONELINERS[kind].strip()


def test_help_groups_derived_from_list_groups():
    assert [ks for _t, ks in control._HELP_GROUPS] == \
        [list(ks) for _t, ks in control.LIST_GROUPS]
    overview = control.detailed_help("")
    assert "everything else" not in overview


def test_related_refs_all_parse():
    import re
    for kind, detail in control.COMMAND_DETAILS.items():
        for ref in re.findall(r"/([a-z0-9][a-z0-9_-]*)",
                              detail.get("related", "")):
            assert ref in control.CONTROL_COMMANDS, (kind, ref)


def test_suggest_for_related_then_group():
    docs = helpdesk.suggest_for("ban")
    assert docs[0].kind == "unban"  # related graph first
    assert all(d.kind != "ban" for d in docs)
    assert helpdesk.suggest_for("nope-not-a-command") == []


def test_unknown_suggestions():
    assert helpdesk.suggest_unknown("mylst")[0].doc.kind == "mylist"
    assert helpdesk.suggest_unknown("bann")[0].doc.kind == "ban"
    assert helpdesk.suggest_unknown(
        "stiker", public_only=True)[0].doc.kind == "sticker"


def test_search_buttons_match_display_and_home():
    hits = helpdesk.search_commands("make a sticker", limit=3)
    rows = helpdesk.search_button_rows(hits)
    flat = [data for row in rows for _label, data in row]
    assert f"help {hits[0].doc.kind}" in flat
    assert "menu" in flat  # Home
    # Run buttons only for safe arg-free/verb examples.
    for hit in hits:
        run = helpdesk.safe_run_example(hit.doc)
        if run:
            assert "<" not in run and "@" not in run
    ban = helpdesk.doc_for("ban")
    assert helpdesk.safe_run_example(ban) == ""  # @member example


# ── ledger + gaps ───────────────────────────────────────────────

def test_ledger_usage_gaps_first_run(tmp_path):
    path = tmp_path / "helpdesk.json"
    ledger = helpdesk.HelpLedger(path=path)
    ledger.record_use("telegram:1", "play")
    ledger.record_use("telegram:1", "play")
    ledger.record_use("telegram:1", "joke")
    assert ledger.frequent("telegram:1")[0] == ("play", 2)
    assert ledger.recent("telegram:1")[0] == "joke"
    assert ledger.mark_first_run("telegram:1") is True
    assert ledger.mark_first_run("telegram:1") is False
    ledger.record_gap("frobnicate the widget", chat_key="telegram:1")
    ledger.record_gap("frobnicate the widget", chat_key="telegram:2")
    assert ledger.gap_summary()[0] == ("frobnicate the widget", 2)
    # Persists across instances.
    again = helpdesk.HelpLedger(path=path)
    assert again.frequent("telegram:1")[0] == ("play", 2)
    assert "frobnicate" in helpdesk.render_gaps(again)
    assert json.loads(path.read_text())["chats"]


def test_config_modes_env(monkeypatch):
    monkeypatch.setenv("NM_HELP_NL_MODE", "auto")
    monkeypatch.setenv("NM_HELP_NEXT_STEP", "bogus")
    config = helpdesk.help_config()
    assert config["nl_mode"] == "auto"
    assert config["next_step"] == "related"  # invalid → default
    assert config["unknown_mode"] == "suggest"
    assert config["onboarding"] == "guided"


# ── onboarding pack ─────────────────────────────────────────────

def test_getting_started_pack_registered():
    pack = packs.pack_by_id("getting-started")
    assert pack.verbs and pack.entry == "help"
    for step in packs.GETTING_STARTED_STEPS:
        assert step["kind"] in control.CONTROL_COMMANDS
        cmd = control.parse_control(step["example"])
        assert cmd is not None and cmd.kind == step["kind"], step


def test_onboarding_home_guided_and_checklist():
    pack = packs.pack_by_id("getting-started")
    home = packs.build_home(
        pack, session=packs.initial_session(pack.id), facts={})
    assert "0/5" in home.body
    assert "<code>/help make a sticker</code>" in home.body
    labels = [a.label for a in home.actions]
    assert any("Skip" in label for label in labels)
    assert any("Dismiss" in label for label in labels)
    out = packs.apply_verb(pack, "mode", "checklist",
                           session={}, facts={})
    assert out.session["mode"] == "checklist"
    assert out.reply.count("<code>/") >= 5


def test_onboarding_progress_persists_skip_dismiss(tmp_path):
    store = packs.PackStore(path=tmp_path / "packs.json")
    pack = packs.pack_by_id("getting-started")
    scope = "owner:tester"
    # Real command use marks the step done.
    assert packs.note_command_for_onboarding(store, scope, "joke")
    session = store.session(pack.id, scope)
    assert "first-joke" in session["done"]
    # Skip + dismiss via verbs, persisted through the store.
    out = packs.apply_verb(pack, "skip", "first-song",
                           session=session, facts={})
    store.save_session(pack.id, scope, out.session)
    progress = packs.getting_started_progress(
        store.session(pack.id, scope))
    assert progress["skipped"] == ["first-song"]
    out = packs.apply_verb(pack, "dismiss", "",
                           session=out.session, facts={})
    store.save_session(pack.id, scope, out.session)
    # Dismissed: real use no longer advances it.
    assert not packs.note_command_for_onboarding(store, scope, "play")
    home = packs.build_home(
        pack, session=store.session(pack.id, scope), facts={})
    assert "off" in home.body
    # Resume works.
    out = packs.apply_verb(pack, "start", "",
                           session=out.session, facts={})
    assert not out.session["dismissed"]


def test_onboarding_games_track_wired():
    pack = packs.pack_by_id("getting-started")
    out = packs.apply_verb(pack, "games", "", session={}, facts={})
    assert "/math" in out.reply and "/quests" in out.reply
    assert "/quest`" not in out.reply  # dead command never rendered


def test_onboarding_complete():
    pack = packs.pack_by_id("getting-started")
    session = {"mode": "guided",
               "done": [s["id"] for s in packs.GETTING_STARTED_STEPS],
               "skipped": [], "dismissed": False, "started": True}
    home = packs.build_home(pack, session=session, facts={})
    assert "complete" in home.title


# ── brain tools ─────────────────────────────────────────────────

def test_brain_help_and_tools_list_tools():
    from nomorals.tools import helpdesk as tool_helpdesk
    from nomorals.tools.registry import ToolRegistry
    registry = ToolRegistry()
    tool_helpdesk.register(registry)
    assert "help" in registry.names()
    assert "tools_list" in registry.names()
    result = registry.call("help", query="ban someone")
    value = getattr(result, "value", result)
    assert value["best"]["kind"] == "ban"
    assert "`/ban" in value["text"]
    listing = registry.call("tools_list", query="help")
    value = getattr(listing, "value", listing)
    assert any(t["name"] == "help" for t in value["tools"])
    # The ranked listing's promised core tools now exist.
    assert "help" in registry.ranked_listing("anything at all")
    assert "tools_list" in registry.ranked_listing("anything at all")


# ── CLI parity ──────────────────────────────────────────────────

def test_cli_help_and_commands_search(capsys):
    from nomorals.cmdline.commands.meta import _cmd_commands, _cmd_help
    args = argparse.Namespace(
        topic=["save", "a", "song", "to", "my", "list"], json=True)
    assert _cmd_help(args, None) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["kind"] in {"mylist", "save"}

    args = argparse.Namespace(
        filter=["remind", "me", "tomorrow"], json=True)
    assert _cmd_commands(args, None) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["kind"] in {"schedule", "task"}

    # Single-word forms keep their old behaviour.
    args = argparse.Namespace(topic="play", json=False)
    assert _cmd_help(args, None) == 0
    assert "/play" in capsys.readouterr().out
    args = argparse.Namespace(filter="building", json=False)
    assert _cmd_commands(args, None) == 0
    assert "building" in capsys.readouterr().out
