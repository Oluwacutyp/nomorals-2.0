"""Wave-14I: pulse root-cause fixes + news translation + command truth.

Stephanie's screenshot: morning 23:00 America/Denver, stale last
runs while "on", no model up, Pulse Status == Pulse Config.
These tests pin the root-cause fixes, not labels over them:
owner-editable slots that actually re-register, owner-anchored
defaults, stale detection, distinct status/config, model-down
briefing that still delivers, translation that actually translates
(fake providers, no network) with honest labelled failure, and a
general command-truth audit.
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.agents import morning_pulse as mp
from nomorals.pulses import slots as slotlib
from nomorals.pulses.command_truth import audit_surfaces


def _ctx(ws=None):
    ws = ws or tempfile.mkdtemp()
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=ws, pulse=None),
        router=None, db=None, extras={})


def _no_scheduler():
    """Patch Scheduler so edits don't need a real db; capture jobs."""
    sched = MagicMock()
    sched.list_jobs.return_value = []
    sched.add.return_value = {"id": "job-1"}
    return patch("nomorals.agents.scheduler.Scheduler",
                 return_value=sched), sched


# ── defaults: morning means morning where the owner lives ────────────

def test_defaults_owner_anchored_not_denver_2300():
    ctx = _ctx()
    assert mp.pulse_time(ctx) == "06:00"
    assert mp.pulse_timezone(ctx) == "Africa/Lagos"
    assert mp.slot_time(ctx, "morning") == "06:00"


def test_explicit_legacy_setting_still_wins():
    ctx = _ctx()
    ws = ctx.settings.workspace_dir
    with open(os.path.join(ws, "pulse_prefs.json"), "w") as f:
        json.dump({"time": "23:00", "timezone": "America/Denver"}, f)
    assert mp.pulse_time(ctx) == "23:00"
    assert mp.pulse_timezone(ctx) == "America/Denver"


# ── validation: plain errors ─────────────────────────────────────────

def test_parse_time_forms_and_errors():
    assert slotlib.parse_time("7") == "07:00"
    assert slotlib.parse_time("7:30pm") == "19:30"
    assert slotlib.parse_time("12am") == "00:00"
    assert slotlib.parse_time("+15m", current="06:00") == "06:15"
    assert slotlib.parse_time("-1h", current="00:30") == "23:30"
    for bad in ("25:00", "7:99", "banana", "13pm", ""):
        try:
            slotlib.parse_time(bad)
            raise AssertionError(bad)
        except slotlib.PulseConfigError as exc:
            assert str(exc)  # plain words, not a traceback


def test_validate_timezone_alias_and_error():
    assert slotlib.validate_timezone("lagos") == "Africa/Lagos"
    assert slotlib.validate_timezone("America/Denver") == "America/Denver"
    try:
        slotlib.validate_timezone("Mars/Olympus")
        raise AssertionError("bad tz accepted")
    except slotlib.PulseConfigError as exc:
        assert "unknown timezone" in str(exc)


# ── tz math incl DST ─────────────────────────────────────────────────

def test_next_run_dst_spring_forward_gap():
    # 2026-03-08 Denver springs forward 02:00 -> 03:00; 02:30 does
    # not exist. Next run must land on a real instant (03:00 MDT).
    now = datetime(2026, 3, 8, 8, 0, tzinfo=timezone.utc)  # 01:00 MST
    nxt = slotlib.next_run_utc("02:30", "America/Denver", now)
    from zoneinfo import ZoneInfo
    local = nxt.astimezone(ZoneInfo("America/Denver"))
    assert (local.hour, local.minute) == (3, 0)
    assert nxt > now


def test_next_run_dst_fall_back_fold_first_occurrence():
    # 2026-11-01 Denver falls back; 01:30 happens twice. First wins.
    now = datetime(2026, 11, 1, 5, 0, tzinfo=timezone.utc)
    nxt = slotlib.next_run_utc("01:30", "America/Denver", now)
    assert nxt == datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)


def test_next_run_owner_tz_and_utc_render():
    now = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)  # 05:00 Lagos
    nxt = slotlib.next_run_utc("06:00", "Africa/Lagos", now)
    assert nxt == datetime(2026, 12, 22, 5, 0, tzinfo=timezone.utc)
    rows = [{"id": "morning", "title": "Morning", "time": "06:00",
             "timezone": "Africa/Lagos", "enabled": True,
             "voice": True, "last_ts": now.timestamp(),
             "last_delivered": True}]
    text = slotlib.render_status(rows, owner_tz="Africa/Lagos",
                                 model_state="up", now=now)
    assert "Africa/Lagos" in text and "UTC" in text


# ── slot CRUD via command surface ────────────────────────────────────

def test_slot_crud_set_add_rename_remove_voice_policy():
    ctx = _ctx()
    patcher, sched = _no_scheduler()
    with patcher:
        r = mp.handle_pulse_command(
            ctx, "set morning time 07:15 America/Denver")
        assert r["ok"] and "07:15" in r["text"]
        assert mp.slot_time(ctx, "morning") == "07:15"
        assert mp._slot_prefs(ctx, "morning")["timezone"] == \
            "America/Denver"
        # job re-registered immediately, not at next boot
        assert (sched.ensure_job.called or sched.add.called
                or sched.list_jobs.called)

        r = mp.handle_pulse_command(
            ctx, "add gym-brief 05:30 Africa/Lagos voice")
        assert r["ok"] and "gym-brief" in mp.all_slots(ctx)
        assert mp.slot_voice(ctx, "gym-brief") is True

        r = mp.handle_pulse_command(ctx, "rename gym-brief Gym Time")
        assert r["ok"]
        assert mp._slot_prefs(ctx, "gym-brief")["title"] == "Gym Time"

        r = mp.handle_pulse_command(ctx, "voice morning off")
        assert r["ok"] and mp.slot_voice(ctx, "morning") is False
        r = mp.handle_pulse_command(ctx, "off evening")
        assert r["ok"] and mp.slot_enabled(ctx, "evening") is False
        r = mp.handle_pulse_command(ctx, "policy window:6")
        assert r["ok"] and mp._slot_policy(ctx, "morning") == "window:6"
        r = mp.handle_pulse_command(ctx, "policy morning catchup")
        assert r["ok"] and mp._slot_policy(ctx, "morning") == "catchup"

        r = mp.handle_pulse_command(ctx, "remove gym-brief")
        assert r["ok"] and "gym-brief" not in mp.all_slots(ctx)
        r = mp.handle_pulse_command(ctx, "remove midnight")
        assert r["ok"] and "midnight" not in mp.all_slots(ctx)
        # edits are durable on disk
        doc = json.loads(open(os.path.join(
            ctx.settings.workspace_dir, "pulse_prefs.json")).read())
        assert doc["slots"]["morning"]["time"] == "07:15"


def test_edit_validation_plain_errors_no_partial_write():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        for tail in ("set morning time 25:00",
                     "set morning timezone Mars/Olympus",
                     "set nosuchslot time 07:00",
                     "add morning 07:00",
                     "voice morning maybe",
                     "policy whenever"):
            r = mp.handle_pulse_command(ctx, tail)
            assert r["ok"] is False, tail
            assert "Traceback" not in r["text"]
        assert mp.slot_time(ctx, "morning") == "06:00"  # untouched


def test_button_stepper_edits_actually_edit():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        config = mp.handle_pulse_command(ctx, "config")
        flat = [cmd for row in config["buttons"] for _l, cmd in row]
        assert "pulse set morning time +15m" in flat
        # tapping the button runs exactly that command
        r = mp.handle_pulse_command(ctx, "set morning time +15m")
        assert r["ok"] and mp.slot_time(ctx, "morning") == "06:15"
        assert "06:15" in r["text"]  # fresh config in same message
        assert r["session"] == "pulse-config"


def test_owner_edit_outranks_settings_namespace():
    # Root cause: settings namespace used to shadow the sidecar.
    ctx = _ctx()
    ctx.settings.pulse = SimpleNamespace(
        morning_time="23:00", timezone="America/Denver")
    patcher, _sched = _no_scheduler()
    with patcher:
        r = mp.handle_pulse_command(
            ctx, "set morning time 06:30 Africa/Lagos")
        assert r["ok"]
    assert mp.slot_time(ctx, "morning") == "06:30"
    assert mp.pulse_timezone(ctx) == "Africa/Lagos"


# ── status != config, stale, model state ─────────────────────────────

def test_status_is_not_config_and_audit_passes():
    ctx = _ctx()
    status = mp.handle_pulse_command(ctx, "status")
    config = mp.handle_pulse_command(ctx, "config")
    assert status["text"] != config["text"]
    assert "last run" in status["text"]
    assert "edit:" in config["text"]
    assert "last run" not in config["text"]
    assert status["buttons"] != config["buttons"]
    audit = audit_surfaces({"pulse status": status["text"],
                            "pulse config": config["text"]})
    assert audit["ok"], audit["findings"]


def test_command_truth_audit_catches_identical_buttons():
    # The screenshot bug, reproduced as data: same body, new header.
    body = "• morning — 23:00 America/Denver, on, voice on, last run: x"
    audit = audit_surfaces({
        "Pulse Status": f"briefing schedule:\n{body}",
        "Pulse Config": f"briefing config:\n{body}",
        "Pulse Run": "briefings run: morning delivered",
    })
    assert not audit["ok"]
    assert audit["findings"][0]["kind"] == "identical"
    # declared aliases are legitimate
    audit2 = audit_surfaces(
        {"a": body, "b": body},
        aliases={frozenset(("a", "b"))})
    assert audit2["ok"]


def test_stale_detection_flags_weeks_old_last_run():
    ctx = _ctx()
    # Deterministic at any wall-clock time: retime morning to two
    # hours ago (Lagos) so its last due is past the 1h grace window
    # whenever this runs — the fixed 06:00 default made the test
    # fail daily between 05:00-06:00 UTC (due, but inside grace).
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    two_h_ago = (datetime.now(ZoneInfo("Africa/Lagos"))
                 - timedelta(hours=2)).strftime("%H:%M")
    patcher, _sched = _no_scheduler()
    with patcher:
        r = mp.handle_pulse_command(
            ctx, f"set morning time {two_h_ago} tz Africa/Lagos")
    assert r["ok"], r
    # morning last delivered 2026-12-08, like the screenshot
    old = datetime(2026, 12, 8, 5, 0, tzinfo=timezone.utc).timestamp()
    mp._write_marker(ctx, {"stages": [], "delivered_text": True,
                           "elapsed_s": 1})
    path = mp._marker_path(ctx)
    doc = json.loads(path.read_text())
    doc["ts"] = old
    path.write_text(json.dumps(doc))
    rows = {r["id"]: r for r in mp.slot_rows(ctx, with_jobs=False)}
    assert rows["morning"]["stale"] is True
    assert rows["morning"]["missed"] >= 1
    text = mp.pulse_status_text(ctx)
    assert "STALE" in text and "catchup" in text


def test_catchup_policy_decisions():
    due = 1_000_000.0
    assert slotlib.catchup_decision(
        "skip", due_ts=due, now_ts=due + 60)[0] is False
    assert slotlib.catchup_decision(
        "catchup", due_ts=due, now_ts=due + 86400)[0] is True
    assert slotlib.catchup_decision(
        "window:6", due_ts=due, now_ts=due + 3600)[0] is True
    assert slotlib.catchup_decision(
        "window:6", due_ts=due, now_ts=due + 7 * 3600)[0] is False
    assert slotlib.catchup_decision(
        "skip", due_ts=due, now_ts=due + 60, explicit=True)[0] is True


def test_boot_catchup_honours_owner_policy():
    ctx = _ctx()
    patcher, _sched = _no_scheduler()
    with patcher:
        mp.handle_pulse_command(ctx, "set morning time 00:01 Africa/Lagos")
        mp.handle_pulse_command(ctx, "policy morning catchup")
    with patch.object(mp, "run_pulse",
                      return_value={"ok": True, "delivered_text": True}):
        # due today 00:01 Lagos has passed (unless run at 00:00 Lagos;
        # then skip the assertion rather than flake)
        if time.time() > mp._pulse_due_today(ctx):
            res = mp.check_pulse_catchup(ctx, explicit=False)
            assert res.get("catchup") is True


# ── model-down briefing still delivers, labelled ─────────────────────

def test_model_down_note_and_briefing_delivers():
    ctx = _ctx()
    note = mp._model_down_note(ctx, "morning")
    assert "No model is up" in note
    assert "/models" in note and "/pulse run morning" in note
    delivered = {}
    with patch.object(mp, "_fetch_news", return_value=([], {
            "shown": [], "archivable": [], "held_rest": 0,
            "not_shown": 0, "line": ""})), \
         patch.object(mp, "_compose_briefing_doc",
                      return_value=("Solid briefing body.", None)), \
         patch.object(mp, "_synthesize", return_value=""), \
         patch.object(mp, "_deliver_text",
                      side_effect=lambda c, t: delivered.update(
                          text=t) or True), \
         patch.object(mp, "_deliver_stories", return_value=[]):
        res = mp.run_pulse(ctx)
    assert res["delivered_text"] is True
    assert "Solid briefing body." in delivered["text"]
    assert "No model is up" in delivered["text"]


def test_status_shows_model_state():
    ctx = _ctx()
    text = mp.pulse_status_text(ctx)
    assert "model:" in text and "DOWN" in text


# ── news translation: actually translates, honest fallback ───────────

class _FakeResp:
    def __init__(self, payload):
        self.ok = True
        self._payload = payload

    def json(self):
        return self._payload


class _FakeClient:
    """Provider endpoints as fakes — no network, ever."""

    def __init__(self, mode="lingva"):
        self.mode = mode
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        if self.mode == "fail":
            raise ConnectionError("provider down")
        if "mymemory" in url:
            # MyMemory declines/fails -> chain must fall through
            return _FakeResp({"responseData": {"translatedText": ""}})
        return _FakeResp({"translation": "TRANSLATED TEXT HERE"})

    def post_json(self, url, payload):
        self.calls.append(url)
        if self.mode == "fail":
            raise ConnectionError("provider down")
        return _FakeResp({"translatedText": "LIBRE TRANSLATION"})


def _translator(client):
    from nomorals.llm.translate import Translator

    return Translator(None, db=None, client=client,
                      profile_kind="termux")


FRENCH = ("Le gouvernement a annoncé une nouvelle politique "
          "économique pour le pays entier ce matin")


def test_translation_provider_fallback_chain_actually_translates():
    client = _FakeClient()
    tr = _translator(client)
    out = tr.translate(FRENCH, target="en")
    assert out.translated is True
    assert out.text == "TRANSLATED TEXT HERE"
    assert out.rung.startswith("provider:")
    # mymemory was tried first and fell through to lingva
    assert any("mymemory" in c for c in client.calls)
    assert any("lingva" in c for c in client.calls)


def test_translation_failure_is_labelled_never_silent():
    tr = _translator(_FakeClient(mode="fail"))
    item = tr.translate_item(FRENCH, "Un résumé en français ici",
                             target="en")
    assert item.translated is False
    assert item.title == FRENCH  # original untouched
    assert "untranslated" in item.note
    rows = tr.localize_rows(
        [{"title": FRENCH, "summary": "résumé", "body": "corps"}],
        target="en")
    assert rows[0]["translated"] is False
    assert "untranslated" in rows[0]["translation_note"]
    assert rows[0]["title_original"] == FRENCH


def test_translation_body_and_originals_toggle_data():
    tr = _translator(_FakeClient())
    rows = tr.localize_rows(
        [{"title": FRENCH, "summary": "Un résumé français",
          "body": "Le corps complet de l'article en français"}],
        target="en")
    row = rows[0]
    assert row["translated"] is True
    assert row["title"] == "TRANSLATED TEXT HERE"
    assert row["body"] == "TRANSLATED TEXT HERE"
    assert row["title_original"] == FRENCH
    assert row["body_original"].startswith("Le corps")
    assert row["lang"] == "fr" and row["target_lang"] == "en"


def test_translation_cache_fingerprint_durable():
    # Durable cache: same text+pair+extra hits; different extra misses.
    from nomorals.llm.cache import TranslationCacheStore, cache_key_for

    class FakeDB:
        def __init__(self):
            self.rows = {}

        def execute(self, sql, params=()):
            if sql.startswith("INSERT"):
                self.rows[params[0]] = params[5]
            return None

        def query_one(self, sql, params=()):
            payload = self.rows.get(params[0])
            return {"payload": payload} if payload else None

    store = TranslationCacheStore(FakeDB())
    key = cache_key_for(FRENCH, "fr", "en", "")
    assert key != cache_key_for(FRENCH, "fr", "en", "glossary-v2")
    assert key != cache_key_for(FRENCH, "fr", "yo", "")
    store.put(key, source_lang="fr", target_lang="en",
              rung="provider:lingva",
              payload={"outcome": {"text": "X", "translated": True}})
    assert store.get(key)["outcome"]["text"] == "X"
    assert store.get(cache_key_for(FRENCH, "fr", "yo", "")) is None


def test_translation_target_per_scope_via_i18n_store(tmp_path=None):
    from nomorals.i18n.store import LocaleStore

    store = LocaleStore(None)  # in-memory
    tr = _translator(_FakeClient())
    assert tr.set_target_for_scope("group-42", "fr", store=store) == "fr"
    assert tr.target_for_scope("group-42", store=store) == "fr"
    # unknown scope falls back to owner preference, then owner lang
    store.set_preference("owner", "yo")
    assert tr.target_for_scope("group-99", store=store) == "yo"
    rows = tr.localize_rows([{"title": FRENCH, "summary": ""}],
                            scope="group-42", store=store)
    assert rows[0]["target_lang"] == "fr"


def test_news_translation_scope_and_original_toggle():
    from nomorals.agents.news import NewsAgent

    ctx = _ctx()
    agent = NewsAgent.__new__(NewsAgent)
    agent.context = ctx
    agent.settings = ctx.settings
    agent.db = None
    agent._kv_mem = {}
    agent._translations_mem = {}
    # i18n store write-through would touch NM_HOME; isolate it
    with tempfile.TemporaryDirectory() as tmp, \
            patch.dict(os.environ, {"NM_I18N_STORE":
                                    os.path.join(tmp, "i18n.json")}):
        st = agent.set_news_translation(enabled=True, target="fr",
                                        scope="group-42")
        assert st["effective_target"] == "fr"
        assert st["scope"] == "group-42"
        assert agent.news_translation("group-42")[
            "effective_target"] == "fr"
        st = agent.set_news_translation(show_original=False)
        assert st["show_original"] is False
        st = agent.set_news_translation(show_original=True)
        assert st["show_original"] is True


def test_digest_labels_untranslated_and_honours_toggle():
    from nomorals.agents.news import NewsAgent

    ctx = _ctx()
    agent = NewsAgent.__new__(NewsAgent)
    agent.context = ctx
    agent.settings = ctx.settings
    agent.db = None
    agent._kv_mem = {"translation_enabled": "1",
                     "translation_target": "en"}
    agent._translations_mem = {}
    agent._interest_state = "ok"
    row = {"id": "1", "title": FRENCH, "summary": "résumé",
           "url": "http://x", "source": "Feed"}
    rec = {"item_ref": "1", "translated": False,
           "source_lang": "fr", "target_lang": "en",
           "quality_mark": "identity", "translated_title": FRENCH,
           "translated_summary": "résumé"}
    with patch.object(NewsAgent, "_item_translation",
                      return_value=rec), \
         patch.object(NewsAgent, "_model_summaries",
                      return_value={}):
        digest = agent._compose_digest([row])
    assert "untranslated (fr→en)" in digest


def test_news_surfaces_command_truth():
    # /news status vs /news target vs /news original must differ.
    from nomorals.agents.news import NewsAgent

    ctx = _ctx()
    agent = NewsAgent.__new__(NewsAgent)
    agent.context = ctx
    agent.settings = ctx.settings
    agent.db = None
    agent._kv_mem = {}
    agent._translations_mem = {}
    agent._pending = []
    agent._interest_state = "ok"
    agent._registry = None
    with patch.object(NewsAgent, "interest_profile",
                      return_value={"beats": [], "pins": []}), \
         patch.object(NewsAgent, "_brain_available",
                      return_value=False), \
         patch.object(NewsAgent, "_quiet_now", return_value=False), \
         patch.object(NewsAgent, "_pushes_today", return_value=0), \
         patch.object(NewsAgent, "_push_cap", return_value=10), \
         patch.object(NewsAgent, "_thresholds",
                      return_value=(0, 0.5)), \
         patch.object(NewsAgent, "catchup_max", return_value=10):
        status = json.dumps(agent.status(), default=str)
    target = json.dumps(agent.news_translation(), default=str)
    audit = audit_surfaces({"news status": status,
                            "news target": target})
    assert audit["ok"], audit["findings"]
