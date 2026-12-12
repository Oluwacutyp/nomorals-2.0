"""Dynamic content-correlated buttons on every output — registry guard.

Owner order 2026-12-06 09:23 MST: the 2026-12-04 dynamic-buttons rule
(game end-cards earn their own strip — a loss earns Browse skills, a
title unlock earns Equip, never a static strip) extended to EVERY
output. Every output carries its OWN inline buttons derived from what
the message shows — the natural next actions for that content — or an
explicit no-buttons reason recorded in
``~/workspace/devon-dynamic-buttons-verify/BUTTONS_MAP.md``.

Shape: the same registry-guard shape as ``tests/test_status_format.py``.
``BUTTONS_REGISTRY`` names every swept surface; the tests drive the
shared builders (``personal_buttons_for`` / ``adaptive_buttons_for`` /
``buttons_for_text`` / ``hub.keyboard_for_screen``) with
representative text + origin and assert the strip — or assert all
three builders return None for a recorded no-buttons surface. Every
asserted payload must resolve through ``parse_control`` (a button
that reaches no handler is a dead button) and fit the 47-byte
callback budget.

Failing-first: on pristine 381ba6aa the new-kind tests fail — those
surfaces ship no correlated buttons today.
"""

from __future__ import annotations

import inspect

from nomorals.social.chat import adaptive_buttons
from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
from nomorals.social.chat.control import parse_control
from nomorals.social.chat.tgbot_buttons import (
    buttons_for_text,
    personal_buttons_for,
)

# ── helpers ──────────────────────────────────────────────────────────


def _flat(kb):
    """All callback payloads in a keyboard, flat."""
    return [data for row in (kb or []) for _label, data in row]


def _assert_routable(payloads):
    """Every payload parses to a real command and fits the budget."""
    assert payloads, "expected a non-empty strip"
    for data in payloads:
        assert len(data.encode("utf-8")) <= 47, f"over budget: {data!r}"
        cmd = parse_control("/" + data)
        assert cmd is not None, f"dead button — no handler: {data!r}"
        # parse_control answers arg-count violations with kind="error":
        # a button that only earns the usage text is a dead button too.
        assert cmd.kind != "error", f"button fails arg check: {data!r} ({cmd.arg})"


def _personal(kind_origin: str, text: str = ""):
    return personal_buttons_for(text, kind_origin)


def _assert_no_buttons(kind_origin: str, text: str):
    """A recorded no-buttons surface: all three builders stay silent."""
    assert _personal(kind_origin, text) is None, kind_origin
    assert buttons_for_text(text) is None, kind_origin
    assert adaptive_buttons_for(text=text) is None, kind_origin


# ── the registry ─────────────────────────────────────────────────────
# kind -> expected payloads from personal_buttons_for with the
# representative origin/text below (STATIC_KINDS), or a dynamic case
# in the test classes. NO_BUTTONS kinds assert silence everywhere.

STATIC_KINDS: dict[str, list[str]] = {
    # phase-2 framed surfaces
    "camwall": ["camwall list", "camwall status", "camwall served"],
    "env": ["env list", "env status"],
    "recall": ["memories"],
    "memories": ["recall"],
    "forget": ["memories"],
    "plan": ["plan list", "plan status"],
    "robot": ["robot list", "robot status"],
    "workspace": ["workspace up", "workspace down"],
    "goals": ["goals briefing", "goals review", "goals focus"],
    "grill-me": ["grill-me plans", "grill-me commitments", "grill-me runs"],
    "mocap": ["mocap status", "mocap rig list"],
    "smarthome": ["smarthome discover", "smarthome list",
                  "smarthome subscriptions"],
    "swarm": ["swarm board"],
    "evolve": ["evolve list", "evolve audit"],
    "proxy": ["proxy list", "proxy test", "proxy refresh"],
    "macro": ["macro list"],
    "data": ["data list", "data mine"],
    "osint": ["osint graph clusters", "osint graph stats"],
    "wisdom": ["wisdom traditions", "wisdom seeds", "wisdom timeline"],
    "anime": ["genres", "anischedule", "topanime"],
    "genres": ["anischedule", "topanime"],
    "fonts": ["fonts categories"],
    "glog": ["glog deleted"],
    "novel": ["novel sources"],
    "tempmail": ["checkmail", "tempmail forget"],
    "checkmail": ["checkmail"],
    "checksms": ["checksms"],
    "vnumber": ["checksms"],
    "research": ["research burna boy", "remember burna boy", "list"],
    "video": ["video platforms", "video brief list"],
    # phase-1 (verify they still hold)
    "providers": ["status", "list"],
    "model": ["providers", "list"],
    "power": ["power off", "power status"],
    "task": ["task list", "list"],
    "mission": ["mission status", "mission list"],
    "book": ["book list", "book status"],
    # impossible reader finish: bare /impossible earns the reader's
    # acts (digest/library) alongside queue/examples; verb replies
    # derive their own strips (test_impossible_reader_finish).
    "impossible": ["impossible digest", "impossible library",
                   "impossible queue", "impossible examples"],
    "search": ["search burna boy", "searchdeep burna boy",
               "remember burna boy", "list"],
}

# Recorded no-buttons surfaces (BUTTONS_MAP.md): kind -> representative
# text that must earn silence from every builder.
NO_BUTTONS: dict[str, str] = {
    "cipher": "🔒 sealed blob: U2FsdGVkX1+abc123 (keep the passphrase — "
              "only it opens this)",
    "qr": "🔳 QR for hello — scan it with your phone camera",
    "tz": "🕐 2026-12-06 09:23 MST = 16:23 UTC",
    "think": "🧠 verdict: the plan holds — plan, subgoals, actions, "
             "observations, critiques, verdict",
    "look": "👁️ the screenshot shows a login form — email field, "
            "password field, sign-in button",
    "gstatus": "✅ group status posted as you",
    "code": "✅ code done in 1 iteration(s), 2s — main.py\nrun output:\nhello",
    "py": ">>> 1 + 1\n2",
    "devon": "🤖 Devon investigated the question and digested the findings",
}

# Game settle texts: the abandoned static strip was Rematch +
# Leaderboard ONLY. A settle must carry more than that (Profile /
# Analysis), and a combat loss must earn Browse skills + Shop gear.
SETTLE_WIN = (
    "🏁 trivia — final\n"
    "you won! 120 points and coins credited\n"
    "unlocked the title “Gladiator”\n"
)
SETTLE_LOSS = (
    "🏁 duel — final\n"
    "The House wins\n"
    "points credited · wagers settled in the purse\n"
)


class TestStaticKindStrips:
    def test_every_registered_kind_earns_its_strip(self):
        for kind, expected in STATIC_KINDS.items():
            origin = f"/{kind}"
            if kind == "research":
                origin = "/research burna boy"
            elif kind == "search":
                origin = "/search burna boy"
            kb = _personal(origin)
            assert kb is not None, f"{kind}: no keyboard"
            assert _flat(kb) == expected, f"{kind}: {_flat(kb)!r}"
            _assert_routable(_flat(kb))

    def test_status_card_strip_still_holds(self):
        # Phase 1: Power status / Providers always; All errors only
        # when the card shows the failures block.
        healthy = "📊 status — all systems nominal"
        kb = _personal("/status", healthy)
        assert kb is not None
        flat = _flat(kb)
        assert "power status" in flat
        assert "providers" in flat
        assert "status errors" not in flat
        failing = "📊 status — partner failures (3) in the last hour"
        kb = _personal("/status", failing)
        assert kb is not None
        assert "status errors" in _flat(kb)
        _assert_routable(_flat(kb))

    def test_status_errors_paging_still_holds(self):
        text = ("failures (page 2 of 3)\n"
                "← prev: /status errors 1\n"
                "next → /status errors 3\n")
        kb = _personal("/status errors", text)
        assert kb is not None
        flat = _flat(kb)
        assert "status errors 1" in flat
        assert "status errors 3" in flat
        assert "status" in flat

    def test_glog_deleted_view_walks_back_to_the_log(self):
        kb = _personal("/glog deleted")
        assert kb is not None
        assert _flat(kb) == ["glog"]
        _assert_routable(_flat(kb))

    def test_wisdom_read_paging_still_holds(self):
        text = ("📖 the tao te ching — chapter 1\n"
                "← prev: /wisdom read tao 1 1\n"
                "next → /wisdom read tao 1 3\n")
        kb = _personal("/wisdom read tao 1 2", text)
        assert kb is not None
        flat = _flat(kb)
        assert "wisdom read tao 1 1" in flat
        assert "wisdom read tao 1 3" in flat
        _assert_routable(flat)


class TestDynamicStrips:
    def test_wisdom_ask_answer_earns_nothing(self):
        # An ask answer is the content; a new question needs new
        # words. Pinned by test_wisdom_read_buttons — a wrong-origin
        # reply never inherits another view's strip.
        assert _personal("/wisdom ask foo",
                         "page 1/3\nnext → /wisdom read gth 2") is None

    def test_keys_set_buttons_for_the_missing_services_only(self):
        from nomorals.accounts.provisioning import lookup_key_services

        services = lookup_key_services()
        missing = services[:2]
        lines = ["lookup keys — which rungs have one:"]
        for svc in services:
            state = ("not set" if svc in missing
                     else "live (x set)")
            lines.append(f"  {svc.display}: {state}")
        kb = _personal("/keys", "\n".join(lines))
        assert kb is not None
        flat = _flat(kb)
        for svc in missing:
            assert f"keys set {svc.id}" in flat, flat
        assert len(flat) == len(missing)
        _assert_routable(flat)

    def test_keys_all_live_earns_nothing(self):
        from nomorals.accounts.provisioning import lookup_key_services

        lines = ["lookup keys — which rungs have one:"]
        for svc in lookup_key_services():
            lines.append(f"  {svc.display}: live (x set)")
        assert _personal("/keys", "\n".join(lines)) is None

    def test_keys_no_services_listed_earns_nothing(self):
        assert _personal("/keys", "lookup keys — which rungs have one:") is None

    def test_voice_catalogue_earns_use_buttons_for_the_listed_voices(self):
        text = ("voices:\n"
                "  ● Ava [xtts] (profile: warm) [this chat]\n"
                "  ○ Brian [xtts]\n")
        kb = _personal("/voice", text)
        assert kb is not None
        flat = _flat(kb)
        assert "voice use Ava" in flat
        assert "voice use Brian" in flat
        _assert_routable(flat)

    def test_voice_use_confirmation_earns_the_list_back(self):
        kb = _personal("/voice use Ava",
                       "🎙️ this chat now speaks as 'Ava'")
        assert kb is not None
        assert _flat(kb) == ["voice list"]
        _assert_routable(_flat(kb))

    def test_py_error_earns_a_rerun_and_a_clean_run_earns_nothing(self):
        err = ("Traceback (most recent call last):\n"
               "  File \"<sandbox>\", line 1\n"
               "NameError: name 'x' is not defined")
        kb = _personal("/py x + 1", err)
        assert kb is not None
        assert _flat(kb) == ["py x + 1"]
        _assert_routable(_flat(kb))
        assert _personal("/py 1 + 1", ">>> 1 + 1\n2") is None

    def test_emoji_search_earns_make_and_sticker_on_the_words(self):
        kb = _personal("/emoji heart", "❤️ red heart — …")
        assert kb is not None
        flat = _flat(kb)
        assert "emoji make heart" in flat
        assert "emoji sticker heart" in flat
        _assert_routable(flat)

    def test_music_compose_earns_the_full_song_on_the_topic(self):
        kb = _personal("/music a song about rain",
                       "🎵 a song about rain — composed")
        assert kb is not None
        flat = _flat(kb)
        assert "music full a song about rain" in flat
        assert "music styles" in flat
        assert "music voices" in flat
        _assert_routable(flat)

    def test_vision_sibling_verbs_ride_the_same_target(self):
        kb = _personal("/vision describe /tmp/pic.png",
                       "🖼️ a photo of a cat")
        assert kb is not None
        flat = _flat(kb)
        assert "vision read-text /tmp/pic.png" in flat
        assert "vision document /tmp/pic.png" in flat
        _assert_routable(flat)

    def test_video_watch_and_brief_cross_link_on_the_same_target(self):
        kb = _personal("/video watch /tmp/v.mp4", "📺 watched /tmp/v.mp4")
        assert kb is not None
        assert "video brief /tmp/v.mp4" in _flat(kb)
        _assert_routable(_flat(kb))
        kb = _personal("/video brief /tmp/v.mp4", "📄 brief of /tmp/v.mp4")
        assert kb is not None
        assert "video watch /tmp/v.mp4" in _flat(kb)
        _assert_routable(_flat(kb))

    def test_searchhist_reruns_the_latest_run(self):
        text = ("recent research (2):\n"
                "  12-06 09:00  quick  burna boy new album\n"
                "  12-05 08:00  quick  gold price today\n")
        kb = _personal("/searchhist", text)
        assert kb is not None
        flat = _flat(kb)
        assert "search burna boy new album" in flat
        assert "searchdeep burna boy new album" in flat
        _assert_routable(flat)
        assert _personal("/searchhist", "no research runs yet.") is None

    def test_workflow_run_and_show_cross_link_on_the_id(self):
        kb = _personal("/workflow run wf1", "▶ wf1 running")
        assert kb is not None
        assert "workflow status wf1" in _flat(kb)
        _assert_routable(_flat(kb))
        kb = _personal("/workflow show wf1", "📜 wf1 — the script")
        assert kb is not None
        assert "workflow run wf1" in _flat(kb)
        _assert_routable(_flat(kb))

    def test_macro_run_earns_run_again_plus_the_list(self):
        kb = _personal("/macro morning", "▶ morning: done (3s)")
        assert kb is not None
        flat = _flat(kb)
        assert "macro morning" in flat
        assert "macro list" in flat
        _assert_routable(flat)

    def test_mock_project_list_earns_a_show_button_per_project(self):
        text = "mock projects:\n· dinner-chat\n· standup"
        kb = _personal("/mock project list", text)
        assert kb is not None
        flat = _flat(kb)
        assert "mock project show dinner-chat" in flat
        assert "mock project show standup" in flat
        _assert_routable(flat)

    def test_stale_command_notice_earns_send_again(self):
        text = ("that command arrived while I was away, so I didn't "
                "run it — send it again and I'll pick it up.")
        kb = _personal("/status", text)
        assert kb is not None
        assert _flat(kb) == ["status"]
        _assert_routable(_flat(kb))


class TestTextPatternStrips:
    def test_novel_follow_text_earns_a_read_button_for_the_slug(self):
        text = ("📖 following “My Vampire System” [freewebnovel] — 120 "
                "chapters. She's reading it now. "
                "/novel read my-vampire-system works meanwhile.")
        kb = buttons_for_text(text)
        assert kb is not None
        assert "novel read my-vampire-system" in _flat(kb)
        _assert_routable(_flat(kb))

    def test_stack_refusal_earns_the_games_button(self):
        text = ("stacks can't include games — send one game command "
                "per message. Nothing ran.")
        kb = buttons_for_text(text)
        assert kb is not None
        assert "game list" in _flat(kb)
        _assert_routable(_flat(kb))

    def test_group_gate_refusal_earns_games_and_help(self):
        text = ("that one's owner-only — I run it in the owner's own "
                "chats. Games and the public list work here: "
                "/game list shows what's on.")
        kb = buttons_for_text(text)
        assert kb is not None
        flat = _flat(kb)
        assert "game list" in flat
        assert "help" in flat
        _assert_routable(flat)

    def test_public_gate_refusal_still_earns_games_and_help(self):
        text = ("that's not something I can do here — this is my public "
                "chat, so I keep it to conversation and games. "
                "try /game list to see what's on, or just talk to me.")
        kb = buttons_for_text(text)
        assert kb is not None
        flat = _flat(kb)
        assert "game list" in flat
        assert "help" in flat


class TestGameStripNeverRegresses:
    def test_settle_carries_more_than_the_abandoned_static_strip(self):
        kb = buttons_for_text(SETTLE_WIN)
        assert kb is not None
        flat = _flat(kb)
        # The abandoned strip was Rematch + Leaderboard ONLY.
        assert "game profile" in flat
        assert "game analysis from:final" in flat
        assert "game rematch" in flat
        assert "game leaderboard" in flat
        _assert_routable(flat)

    def test_combat_loss_earns_browse_skills_and_shop_gear(self):
        kb = buttons_for_text(SETTLE_LOSS)
        assert kb is not None
        flat = _flat(kb)
        assert "skill school" in flat
        assert "game shop" in flat
        _assert_routable(flat)

    def test_title_unlock_still_earns_view_and_equip(self):
        kb = buttons_for_text(SETTLE_WIN)
        assert kb is not None
        flat = _flat(kb)
        assert "title" in flat
        assert any(d.startswith("title set ") for d in flat)
        _assert_routable(flat)


class TestNoButtonsSurfaces:
    def test_recorded_no_buttons_surfaces_stay_silent(self):
        for kind, text in NO_BUTTONS.items():
            _assert_no_buttons(f"/{kind}", text)


class TestAdaptiveKindsStillHold:
    def test_pulse_search_scheduled_memory_kinds(self):
        init = "init_01M6G69CRTGS55QFCXZTDNTM05"
        kb = adaptive_buttons_for(
            output_kind="pulse", payload={"proposals": [init]})
        assert kb is not None
        assert f"approve {init}" in _flat(kb)
        kb = adaptive_buttons_for(
            output_kind="search", payload={"query": "burna boy"})
        assert kb is not None
        assert "search burna boy" in _flat(kb)
        kb = adaptive_buttons_for(
            output_kind="scheduled",
            payload={"job": "day derivation", "ok": False,
                     "attempt": "run:1.0"})
        assert kb is not None
        assert "schedule run day derivation" in _flat(kb)
        assert adaptive_buttons_for(
            output_kind="scheduled",
            payload={"job": "day derivation", "ok": True,
                     "attempt": "run:1.0"}) is None
        assert adaptive_buttons_for(
            output_kind="memory", payload={}) is not None
        assert adaptive_buttons_for(
            output_kind="music-ask", payload={}) is not None
        assert "pulse" in adaptive_buttons.OUTPUT_KINDS

    def test_play_result_buttons_still_hold(self):
        from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

        kb = RuntimeMediaMixin._play_version_keyboard(
            RuntimeMediaMixin, "0123abcd")
        flat = _flat(kb)
        assert "play ver 0123abcd reverb" in flat
        assert "play lyrics 0123abcd" in flat
        assert "play dl 0123abcd" in flat
        assert "play video 0123abcd" in flat
        _assert_routable(flat)

    def test_novel_chapter_pager_still_holds(self):
        from nomorals.agents.partner.runtime_search import (
            _chapter_actionable,
        )

        msg = _chapter_actionable(
            kind="novel", slug="my-vampire-system",
            title="My Vampire System", chapter=3,
            chapter_title="Chapter 3", text="word " * 1000,
            page=1, total_chapters=120, has_next=True,
            session="novel", edit=False)
        flat = _flat(msg.buttons)
        assert any(d.startswith("novel page ") for d in flat)
        assert "novel read my-vampire-system 4" in flat
        _assert_routable(flat)

    def test_devon_dive_buttons_are_built_by_the_handler(self):
        import textwrap

        from nomorals.agents.partner import runtime_meta

        src = textwrap.dedent(inspect.getsource(
            runtime_meta.RuntimeMetaMixin._control_devon))
        assert 'f"/devon deep {tool} {result.run_id}"' in src
        deep_src = textwrap.dedent(inspect.getsource(
            runtime_meta.RuntimeMetaMixin._control_devon_deep))
        assert "↩ Report" in deep_src
        assert "/devon redigest" in deep_src

    def test_hub_screens_still_hold(self):
        from nomorals.social.chat.hub import keyboard_for_screen

        for screen in ("hub", "proxy", "proxy_result", "proxy_cooldown",
                       "bin", "bin_result", "help"):
            kb = keyboard_for_screen(screen)
            assert kb, screen
            _assert_routable(_flat(kb))
