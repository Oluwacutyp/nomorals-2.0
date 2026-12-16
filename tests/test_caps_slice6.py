"""Slice 6 hard-cap sweep: every converted knob is env-configurable,
0 = unlimited, and defaults reproduce today's behaviour.

Covers the registry (all knobs visible), every resolver (default /
override / 0), the caps-status view, _ENV_MAP coverage, and
representative enforcement (drops are reported, never silent).
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from nomorals.core.limits import cap_value, caps_status, registered_caps

# ── helpers ──────────────────────────────────────────────────────────

def _check_int_knob(monkeypatch, key, default):
    """Default / env override / 0 = unlimited for one int knob."""
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = 7 if default == 0 else default + 1
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == probe
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def _check_float_knob(monkeypatch, key, default):
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = default + 0.5
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == pytest.approx(probe)
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


# ── registry completeness ────────────────────────────────────────────

def test_registry_covers_every_slice6_knob():
    """Importing the owner modules registers every slice-6 knob."""
    import nomorals.craftlibs.limits  # noqa: F401
    import nomorals.games.limits  # noqa: F401
    import nomorals.hub.server  # noqa: F401
    import nomorals.media.caps  # noqa: F401
    import nomorals.studio.limits  # noqa: F401
    import nomorals.sync.config  # noqa: F401
    from nomorals.media import caps as media_caps

    specs = registered_caps()
    keys = {spec.env_key for spec in specs}
    for key, _what in media_caps._MEDIA_WRITE_CAP_SPECS:
        assert key in keys, key
    for _name, key, _default, _what, _prot in media_caps._MEDIA_CAP_SPECS:
        assert key in keys, key
    for key, _default, _what, *_rest in media_caps._ALREADY_CONVERTED_SPECS:
        assert key in keys, key
    for prefix in ("NM_CRAFTLIBS_", "NM_GAMES_", "NM_STUDIO_"):
        assert any(k.startswith(prefix) for k in keys), prefix
    for key in ("NM_SYNC_PUSH_MAX_BYTES", "NM_SYNC_PULL_LIMIT",
                "NM_HUB_MAX_BODY_BYTES", "NM_HUB_PULL_MAX_LIMIT",
                "NM_HUB_MAX_WAIT_SECONDS"):
        assert key in keys, key
    # Deliberately NOT caps (documented): timeouts/cadences.
    # NM_HUB_RATE_LIMIT used to sit here ("a rate budget, not a
    # cap") until slice 31 registered it: 0 disables the limiter,
    # which is the unlimited end of the knob, and the enforcement
    # site was already 0-guarded.
    for key in ("NM_SYNC_TIMEOUT_S", "NM_SYNC_AUTOSYNC_INTERVAL_S"):
        assert key not in keys, key


def test_every_resolver_is_in_its_population_loop():
    """Guard: every resolver in an area limits module is populated."""
    import nomorals.craftlibs.limits as craft
    import nomorals.games.limits as games
    import nomorals.studio.limits as studio

    for module in (craft, games, studio):
        for name in module.__all__:
            assert callable(getattr(module, name)), name


def test_registered_caps_are_in_env_map():
    """Every registered slice-6 knob has a direct: _ENV_MAP entry."""
    import nomorals.craftlibs.limits  # noqa: F401
    import nomorals.games.limits  # noqa: F401
    import nomorals.hub.server  # noqa: F401
    import nomorals.media.caps  # noqa: F401
    import nomorals.studio.limits  # noqa: F401
    import nomorals.sync.config  # noqa: F401
    from nomorals.core.config import _ENV_MAP

    missing = [spec.env_key for spec in registered_caps()
               if spec.env_key.startswith(("NM_CRAFTLIBS_", "NM_GAMES_",
                                  "NM_STUDIO_", "NM_SYNC_", "NM_HUB_",
                                  "NM_MEDIA_", "NM_DJ_", "NM_PICK_",
                                  "NM_RESOLVER_", "NM_EXPLORE_",
                                  "NM_MATERIAL_", "NM_ANIMATION_",
                                  "NM_FONT_", "NM_TEXTURES_", "NM_CAMWALL_",
                                  "NM_ARTIST_", "NM_AEP_", "NM_DIRECTOR_",
                                  "NM_DOWNLOAD_", "NM_TYPOGRAPHY_"))
               and spec.env_key not in _ENV_MAP]
    assert missing == [], f"registered caps missing from _ENV_MAP: {missing}"


# ── media resolvers (table-driven: the table is the spec) ───────────

def test_media_resolvers(monkeypatch):
    from nomorals.media import caps

    for name, key, default, _what, _protective in caps._MEDIA_CAP_SPECS:
        resolver = getattr(caps, name)
        monkeypatch.delenv(key, raising=False)
        assert resolver() == default, key
        if isinstance(default, float):
            _check_float_knob(monkeypatch, key, default)
            monkeypatch.delenv(key, raising=False)
            assert resolver() == pytest.approx(default), key
        else:
            _check_int_knob(monkeypatch, key, default)
            monkeypatch.delenv(key, raising=False)
            assert resolver() == default, key


def test_media_already_converted_knobs_still_env_driven(monkeypatch):
    """The pre-slice knobs keep their env behaviour (0 = unlimited)."""
    from nomorals.media import caps

    for key, default, _what, *_rest in caps._ALREADY_CONVERTED_SPECS:
        _check_int_knob(monkeypatch, key, default) \
            if isinstance(default, int) \
            else _check_float_knob(monkeypatch, key, default)


# ── craftlibs resolvers ──────────────────────────────────────────────

CRAFTLIBS_KNOBS = [
    ("max_package_bytes", "NM_CRAFTLIBS_MAX_PACKAGE_BYTES", 64 * 1024 * 1024),
    ("max_part_bytes", "NM_CRAFTLIBS_MAX_PART_BYTES", 32 * 1024 * 1024),
    ("max_json_depth", "NM_CRAFTLIBS_MAX_JSON_DEPTH", 100),
    ("max_json_elements", "NM_CRAFTLIBS_MAX_JSON_ELEMENTS", 500_000),
    ("max_spec_bytes", "NM_CRAFTLIBS_MAX_SPEC_BYTES", 32 * 1024),
    ("max_models", "NM_CRAFTLIBS_MAX_MODELS", 16),
    ("max_template_bytes", "NM_CRAFTLIBS_MAX_TEMPLATE_BYTES", 4 * 1024),
    ("max_rendered_bytes", "NM_CRAFTLIBS_MAX_RENDERED_BYTES", 4 * 1024 * 1024),
    ("max_pointer_depth", "NM_CRAFTLIBS_MAX_POINTER_DEPTH", 8),
    ("max_states", "NM_CRAFTLIBS_MAX_STATES", 16),
    ("max_path_bytes", "NM_CRAFTLIBS_MAX_PATH_BYTES", 256),
    ("max_label_chars", "NM_CRAFTLIBS_MAX_LABEL_CHARS", 80),
    ("max_endpoint_bytes", "NM_CRAFTLIBS_MAX_ENDPOINT_BYTES", 2048),
    ("max_key_bytes", "NM_CRAFTLIBS_MAX_KEY_BYTES", 4096),
    ("max_endpoint_len", "NM_CRAFTLIBS_MAX_ENDPOINT_LEN", 2048),
    ("max_prompt_chars", "NM_CRAFTLIBS_MAX_PROMPT_CHARS", 0),
    ("max_id_len", "NM_CRAFTLIBS_MAX_ID_LEN", 128),
    ("max_folders", "NM_CRAFTLIBS_MAX_FOLDERS", 32),
    ("max_dirs_per_kind", "NM_CRAFTLIBS_MAX_DIRS_PER_KIND", 64),
    ("max_inline_bytes", "NM_CRAFTLIBS_MAX_INLINE_BYTES", 32 * 1024 * 1024),
    ("max_text_bytes", "NM_CRAFTLIBS_MAX_TEXT_BYTES", 4 * 1024 * 1024),
    ("max_uri_len", "NM_CRAFTLIBS_MAX_URI_LEN", 4096),
    ("max_catalog_bytes", "NM_CRAFTLIBS_MAX_CATALOG_BYTES", 256 * 1024),
    ("max_params_bytes", "NM_CRAFTLIBS_MAX_PARAMS_BYTES", 64 * 1024),
    ("max_points", "NM_CRAFTLIBS_MAX_POINTS", 32),
    ("max_name_chars", "NM_CRAFTLIBS_MAX_NAME_CHARS", 0),
    ("max_default_bytes", "NM_CRAFTLIBS_MAX_DEFAULT_BYTES", 1024 * 1024),
    ("max_line_bytes", "NM_CRAFTLIBS_MAX_LINE_BYTES", 64 * 1024),
    ("max_store_bytes", "NM_CRAFTLIBS_MAX_STORE_BYTES", 1024 * 1024),
    ("max_custom_tools", "NM_CRAFTLIBS_MAX_CUSTOM_TOOLS", 64),
    ("max_polls", "NM_CRAFTLIBS_MAX_POLLS", 1000),
    ("max_input_bytes", "NM_CRAFTLIBS_MAX_INPUT_BYTES", 512 * 1024 * 1024),
]


@pytest.mark.parametrize("name,key,default", CRAFTLIBS_KNOBS)
def test_craftlibs_resolver(monkeypatch, name, key, default):
    import nomorals.craftlibs.limits as limits

    resolver = getattr(limits, name)
    monkeypatch.delenv(key, raising=False)
    assert resolver() == default, key
    _check_int_knob(monkeypatch, key, default)
    monkeypatch.delenv(key, raising=False)
    assert resolver() == default, key


# ── games resolvers ──────────────────────────────────────────────────

def test_games_resolvers(monkeypatch):
    import nomorals.games.limits as limits

    monkeypatch.delenv("NM_GAMES_NPC_MAX_MEMORIES", raising=False)
    assert limits.max_memories() == 0  # silent-truncation default
    monkeypatch.setenv("NM_GAMES_NPC_MAX_MEMORIES", "50")
    assert limits.max_memories() == 50

    monkeypatch.delenv("NM_GAMES_TRIVIA_BANK_CAP", raising=False)
    assert limits.bank_cap() == 260
    monkeypatch.setenv("NM_GAMES_TRIVIA_BANK_CAP", "3")
    assert limits.bank_cap() == 3
    monkeypatch.setenv("NM_GAMES_TRIVIA_BANK_CAP", "0")
    assert limits.bank_cap() == 0

    monkeypatch.delenv("NM_GAMES_TEACH_UPVOTE_CAP", raising=False)
    assert limits.teach_upvote_cap_from_env() is None
    monkeypatch.setenv("NM_GAMES_TEACH_UPVOTE_CAP", "5")
    assert limits.teach_upvote_cap_from_env() == 5
    monkeypatch.setenv("NM_GAMES_TEACH_UPVOTE_CAP", "0")
    assert limits.teach_upvote_cap_from_env() is None

    monkeypatch.delenv("NM_GAMES_MATH_JOIN_FAIL_LIMIT", raising=False)
    assert limits.join_fail_limit() == 5
    monkeypatch.setenv("NM_GAMES_MATH_JOIN_FAIL_LIMIT", "0")
    assert limits.join_fail_limit() == 0

    monkeypatch.delenv("NM_GAMES_WA_CHUNK_LIMIT", raising=False)
    assert limits.wa_chunk_limit() == 3000
    monkeypatch.setenv("NM_GAMES_WA_CHUNK_LIMIT", "0")
    assert limits.wa_chunk_limit() == 0

    monkeypatch.delenv("NM_GAMES_UPGRADE_MAX", raising=False)
    assert limits.upgrade_max() == 3
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "0")
    assert limits.upgrade_max() == 0

    monkeypatch.delenv("NM_GAMES_RAISE_MAX_AVG_DURATION_S", raising=False)
    assert limits.raise_max_avg_duration_s() == pytest.approx(60.0)
    monkeypatch.setenv("NM_GAMES_RAISE_MAX_AVG_DURATION_S", "0")
    assert limits.raise_max_avg_duration_s() == pytest.approx(0.0)


# ── studio resolvers (int | None; None = unlimited) ─────────────────

STUDIO_KNOBS = [
    ("max_manifest_bytes", "NM_STUDIO_MAX_MANIFEST_BYTES", 64 * 1024),
    ("max_apps", "NM_STUDIO_MAX_APPS", 32),
    ("max_theme_bytes", "NM_STUDIO_MAX_THEME_BYTES", 64 * 1024),
    ("max_override_apps", "NM_STUDIO_MAX_OVERRIDE_APPS", 32),
    ("max_tokens_per_app", "NM_STUDIO_MAX_TOKENS_PER_APP", 64),
    ("max_panel_bytes", "NM_STUDIO_MAX_PANEL_BYTES", 64 * 1024),
    ("max_panel_blocks", "NM_STUDIO_MAX_PANEL_BLOCKS", 32),
    ("max_panel_text_chars", "NM_STUDIO_MAX_PANEL_TEXT_CHARS", 2000),
    ("max_panel_label_chars", "NM_STUDIO_MAX_PANEL_LABEL_CHARS", 64),
    ("max_extension_id_len", "NM_STUDIO_MAX_EXTENSION_ID", 64),
    ("max_app_id_len", "NM_STUDIO_MAX_APP_ID", 32),
    ("max_path_bytes", "NM_STUDIO_MAX_PATH_BYTES", 200),
    ("max_segment_bytes", "NM_STUDIO_MAX_SEGMENT_BYTES", 64),
    ("max_depth", "NM_STUDIO_MAX_DEPTH", 8),
    ("max_state_bytes", "NM_STUDIO_MAX_STATE_BYTES", 4 * 1024 * 1024),
]


@pytest.mark.parametrize("name,key,default", STUDIO_KNOBS)
def test_studio_resolver(monkeypatch, name, key, default):
    import nomorals.studio.limits as limits

    resolver = getattr(limits, name)
    monkeypatch.delenv(key, raising=False)
    assert resolver() == default, key
    monkeypatch.setenv(key, str(default + 1))
    assert resolver() == default + 1, key
    monkeypatch.setenv(key, "0")
    assert resolver() is None, key  # 0 = unlimited
    monkeypatch.setenv(key, "-5")
    assert resolver() is None, key  # negative = unlimited


# ── sync + hub ───────────────────────────────────────────────────────

def test_sync_config_knobs(monkeypatch):
    from nomorals.sync.config import SyncConfig

    cfg = SyncConfig.from_env({})
    assert cfg.push_max_bytes == 512 * 1024
    assert cfg.pull_limit == 500
    cfg = SyncConfig.from_env({"NM_SYNC_PUSH_MAX_BYTES": "100",
                               "NM_SYNC_PULL_LIMIT": "7"})
    assert cfg.push_max_bytes == 100
    assert cfg.pull_limit == 7
    cfg = SyncConfig.from_env({"NM_SYNC_PUSH_MAX_BYTES": "0",
                               "NM_SYNC_PULL_LIMIT": "0"})
    assert cfg.push_max_bytes == 0
    assert cfg.pull_limit == 0


def test_hub_config_knobs(monkeypatch):
    from nomorals.hub.server import hub_config

    monkeypatch.delenv("NM_HUB_MAX_BODY_BYTES", raising=False)
    monkeypatch.delenv("NM_HUB_PULL_MAX_LIMIT", raising=False)
    monkeypatch.delenv("NM_HUB_MAX_WAIT_SECONDS", raising=False)
    cfg = hub_config()
    assert cfg["max_body_bytes"] == 8 * 1024 * 1024
    assert cfg["pull_max_limit"] == 5000
    assert cfg["max_wait_seconds"] == pytest.approx(60.0)
    monkeypatch.setenv("NM_HUB_MAX_BODY_BYTES", "0")
    monkeypatch.setenv("NM_HUB_PULL_MAX_LIMIT", "0")
    cfg = hub_config()
    assert cfg["max_body_bytes"] == 0
    assert cfg["pull_max_limit"] == 0


# ── caps-status view ─────────────────────────────────────────────────

def test_caps_status_view(monkeypatch):
    from nomorals.tools.core_surfaces import caps_data

    monkeypatch.delenv("NM_MEDIA_SVG_MAX_BYTES", raising=False)
    data = caps_data()
    assert data["count"] >= 100
    assert data["unlimited_count"] >= 1
    by_key = {c["env_key"]: c for c in data["caps"]}
    assert "NM_MEDIA_SVG_MAX_BYTES" in by_key
    assert by_key["NM_MEDIA_SVG_MAX_BYTES"]["default"] == 32 * 1024 * 1024
    assert by_key["NM_MEDIA_SVG_MAX_BYTES"]["protective"] is True
    monkeypatch.setenv("NM_MEDIA_SVG_MAX_BYTES", "0")
    data = caps_data()
    by_key = {c["env_key"]: c for c in data["caps"]}
    assert by_key["NM_MEDIA_SVG_MAX_BYTES"]["unlimited"] is True
    assert by_key["NM_MEDIA_SVG_MAX_BYTES"]["current"] == 0


def test_caps_status_counts(monkeypatch):
    status = caps_status()
    assert status["count"] >= 100
    assert status["unlimited_count"] >= 1
    assert status["protective_count"] >= 1


# ── enforcement: drops are reported, never silent ───────────────────

def test_npc_remember_unlimited_by_default_and_reports_drops(
        monkeypatch):
    from nomorals.games.npc import NPCProfile

    monkeypatch.delenv("NM_GAMES_NPC_MAX_MEMORIES", raising=False)
    npc = NPCProfile(id="n1", name="Marlowe", game_id="testgame")
    for i in range(60):
        assert npc.remember(f"memory {i}", salience=i / 100.0) == 0
    assert len(npc.memory) == 60
    monkeypatch.setenv("NM_GAMES_NPC_MAX_MEMORIES", "50")
    npc2 = NPCProfile(id="n2", name="Marlowe", game_id="testgame")
    dropped_total = 0
    for i in range(60):
        dropped_total += npc2.remember(f"memory {i}", salience=i / 100.0)
    assert len(npc2.memory) == 50
    assert dropped_total == 10
    texts = [m["text"] for m in npc2.memory]
    assert "memory 0" not in texts  # lowest salience fell off
    assert "memory 59" in texts


def test_wa_chunks_unlimited_by_default(monkeypatch):
    from nomorals.games.whatsapp_format import wa_chunks

    monkeypatch.delenv("NM_GAMES_WA_CHUNK_LIMIT", raising=False)
    text = "x" * 7000
    chunks = wa_chunks(text)
    assert "".join(chunks).count("x") == 7000
    assert len(chunks) > 1  # default 3000 splits
    monkeypatch.setenv("NM_GAMES_WA_CHUNK_LIMIT", "0")
    single = wa_chunks(text)
    assert len(single) == 1
    assert single[0].count("x") == 7000


def test_codec_refuses_over_cap_and_unlimits_at_zero(monkeypatch):
    import zipfile

    from nomorals.craftlibs.codec import CodecError, read_package

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", b"x" * 100)
    small = buf.getvalue()
    monkeypatch.delenv("NM_CRAFTLIBS_MAX_PACKAGE_BYTES", raising=False)
    assert read_package(small)["a.txt"] == b"x" * 100
    monkeypatch.setenv("NM_CRAFTLIBS_MAX_PACKAGE_BYTES", "10")
    with pytest.raises(CodecError):
        read_package(small)
    monkeypatch.setenv("NM_CRAFTLIBS_MAX_PACKAGE_BYTES", "0")
    assert read_package(small)["a.txt"] == b"x" * 100


def test_clip_prompt_unlimited_by_default(monkeypatch):
    from nomorals.craftlibs.ai.history import clip_prompt

    monkeypatch.delenv("NM_CRAFTLIBS_MAX_PROMPT_CHARS", raising=False)
    assert clip_prompt("x" * 5000) == "x" * 5000
    monkeypatch.setenv("NM_CRAFTLIBS_MAX_PROMPT_CHARS", "10")
    assert clip_prompt("x" * 5000) == "x" * 10


def test_conformance_cap_th_poll_returns(monkeypatch):
    """A job finishing exactly on the cap-th poll returns, not raises."""
    from nomorals.craftlibs.ai.conformance import ConformanceError, run_lifecycle

    class FakeProvider:
        def __init__(self):
            self.polls = 0

        def submit(self, model, request):
            return "job1"

        def poll(self, job_id):
            self.polls += 1
            if self.polls == 1:
                return {"state": {"kind": "running", "percent": 10},
                        "events": ["e1"]}
            return {"state": {"kind": "succeeded"}, "events": []}

    monkeypatch.setenv("NM_CRAFTLIBS_MAX_POLLS", "2")
    done = run_lifecycle(FakeProvider(), "m", {})
    assert done.state.kind == "succeeded"

    monkeypatch.setenv("NM_CRAFTLIBS_MAX_POLLS", "1")
    with pytest.raises(ConformanceError, match="did not finish in 1 polls"):
        run_lifecycle(FakeProvider(), "m", {})

    monkeypatch.setenv("NM_CRAFTLIBS_MAX_POLLS", "0")
    done = run_lifecycle(FakeProvider(), "m", {})
    assert done.state.kind == "succeeded"


def test_svg_parse_cap(monkeypatch):
    from nomorals.media.vector.svg import VectorError, parse_svg

    doc = (b'<svg xmlns="http://www.w3.org/2000/svg" width="10" '
           b'height="10"><rect width="5" height="5"/></svg>')
    monkeypatch.delenv("NM_MEDIA_SVG_MAX_BYTES", raising=False)
    assert parse_svg(doc) is not None
    monkeypatch.setenv("NM_MEDIA_SVG_MAX_BYTES", "10")
    with pytest.raises(VectorError, match="NM_MEDIA_SVG_MAX_BYTES"):
        parse_svg(doc)


def test_design_package_cap(monkeypatch):
    from nomorals.media.design.model import DesignDocument, DesignError

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("document.json", json.dumps(
            {"format": "figcraft", "version": 1,
             "nodes": {}, "pages": [{}]}))
    raw = buf.getvalue()
    monkeypatch.delenv("NM_MEDIA_DESIGN_MAX_PACKAGE_BYTES", raising=False)
    assert DesignDocument.from_bytes(raw) is not None
    monkeypatch.setenv("NM_MEDIA_DESIGN_MAX_PACKAGE_BYTES", "10")
    with pytest.raises(DesignError, match="NM_MEDIA_DESIGN_MAX_PACKAGE_BYTES"):
        DesignDocument.from_bytes(raw)


def test_show_events_cap_reports_drops(monkeypatch):
    from nomorals.media.show.show import Show

    monkeypatch.setenv("NM_MEDIA_SHOW_MAX_EVENTS", "5")
    show = Show("t", store=object())
    for i in range(10):
        show._record("tick", {"i": i})
    assert len(show._events) == 5
    assert show.events_dropped == 5
    assert show.status()["events_dropped"] == 5
    monkeypatch.delenv("NM_MEDIA_SHOW_MAX_EVENTS", raising=False)
    show2 = Show("t2", store=object())
    for i in range(300):
        show2._record("tick", {"i": i})
    assert len(show2._events) == 256
    assert show2.events_dropped == 44


def test_autopost_journal_unlimited_by_default(monkeypatch, tmp_path):
    from nomorals.media.contentops.autopost import AutopostStore

    monkeypatch.delenv("NM_MEDIA_AUTOPOST_MAX_JOURNAL_RUNS", raising=False)
    store = AutopostStore(tmp_path / "ap")
    for i in range(5):
        store.record_run({"project": "p", "i": i})
    assert len(store.runs) == 5
    monkeypatch.setenv("NM_MEDIA_AUTOPOST_MAX_JOURNAL_RUNS", "2")
    store2 = AutopostStore(tmp_path / "ap2")
    for i in range(5):
        store2.record_run({"project": "p", "i": i})
    assert len(store2.runs) == 2
    assert store2.runs[-1]["i"] == 4  # newest kept


def test_timing_samples_unlimited_by_default(monkeypatch, tmp_path):
    from nomorals.media.imggen.timing import RenderTimingStore

    monkeypatch.delenv("NM_MEDIA_TIMING_MAX_SAMPLES", raising=False)
    store = RenderTimingStore(str(tmp_path / "t.json"))
    for _ in range(5):
        store.record(1.5)
    assert len(store.durations()) == 5
    monkeypatch.setenv("NM_MEDIA_TIMING_MAX_SAMPLES", "3")
    store2 = RenderTimingStore(str(tmp_path / "t2.json"))
    for _ in range(5):
        store2.record(1.5)
    assert len(store2.durations()) == 3


def test_trendclip_picks_cap(monkeypatch):
    from nomorals.media.trendclip.brain import validate_picks

    candidates = [{"n": i, "start": i, "end": i + 1} for i in range(5)]
    data = {"picks": [{"n": i, "reason": f"good {i}"} for i in range(5)]}
    monkeypatch.delenv("NM_MEDIA_TRENDCLIP_MAX_PICKS", raising=False)
    assert len(validate_picks(data, candidates)) == 3
    monkeypatch.setenv("NM_MEDIA_TRENDCLIP_MAX_PICKS", "0")
    assert len(validate_picks(data, candidates)) == 5
    monkeypatch.setenv("NM_MEDIA_TRENDCLIP_MAX_PICKS", "1")
    assert len(validate_picks(data, candidates)) == 1


def test_wire_single_packet_at_zero(monkeypatch):
    from nomorals.media.mocap.wire import Point, encode_point_data

    pts = [Point(x=float(i), y=0.0, z=0.0) for i in range(5)]
    monkeypatch.delenv("NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET",
                       raising=False)
    _msg, rest = encode_point_data(pts, True)
    assert rest == []  # default 3000 fits all five
    monkeypatch.setenv("NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET", "2")
    _msg, rest = encode_point_data(pts, True)
    assert len(rest) == 3
    monkeypatch.setenv("NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET", "0")
    _msg, rest = encode_point_data(pts, True)
    assert rest == []  # everything in one packet


def test_trellis_simplify_skipped_at_zero(monkeypatch):
    from nomorals.media.trellis import _runner_source

    monkeypatch.delenv("NM_MEDIA_TRELLIS_SIMPLIFY_LIMIT", raising=False)
    assert "mesh.simplify(16777216)" in _runner_source()
    monkeypatch.setenv("NM_MEDIA_TRELLIS_SIMPLIFY_LIMIT", "0")
    source = _runner_source()
    assert "mesh.simplify(" not in source
    assert "simplify skipped" in source
    monkeypatch.setenv("NM_MEDIA_TRELLIS_SIMPLIFY_LIMIT", "42")
    assert "mesh.simplify(42)" in _runner_source()


def test_download_platform_cap_zero_is_unlimited(monkeypatch):
    from nomorals.media.download_service import DownloadRequest

    req = DownloadRequest(url="https://example.com/v.mp4",
                          size_policy="step_down")
    monkeypatch.delenv("NM_DOWNLOAD_PLATFORM_MAX_MB", raising=False)
    monkeypatch.delenv("NM_DOWNLOAD_MAX_MB", raising=False)
    assert req.cap_bytes() == 50 * 1024 * 1024
    monkeypatch.setenv("NM_DOWNLOAD_PLATFORM_MAX_MB", "0")
    assert req.cap_bytes() is None
    monkeypatch.setenv("NM_DOWNLOAD_PLATFORM_MAX_MB", "100")
    assert req.cap_bytes() == 100 * 1024 * 1024


# ── slice-6 finish: the missed caps ──────────────────────────────────
# The previous agent converted the clusters but left live hard clamps
# behind in download_swarm (worker ceiling), material eval (size
# clamp bypassing its own knob), layout, show web, taste model,
# explore niches, and games telemetry. These tests pin the fixes.

def test_swarm_workers_knob_actually_unlimits(monkeypatch):
    """NM_DOWNLOAD_SWARM_MAX_WORKERS: default 8, override, 0 = no ceiling.

    Before the fix, resolve_workers() hard-clamped to 1..8 and the
    download path did the same, so the knob could never raise the
    ceiling (and 0 did not unlimit in those paths).
    """
    from nomorals.media.download_swarm import resolve_workers

    monkeypatch.delenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", raising=False)
    assert resolve_workers(None) == 4
    assert resolve_workers(None, explicit=99) == 8
    assert resolve_workers(None, explicit=2) == 2
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", "20")
    assert resolve_workers(None, explicit=99) == 20
    assert resolve_workers(None, explicit=2) == 2
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", "0")
    assert resolve_workers(None, explicit=99) == 99
    assert resolve_workers(None, explicit=2) == 2


def test_plan_segments_honours_worker_and_segment_knobs(monkeypatch):
    from nomorals.media.download_swarm import plan_segments

    total = 10 << 20
    monkeypatch.delenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", raising=False)
    monkeypatch.delenv("NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES",
                       raising=False)
    assert len(plan_segments(total, 16)) == 8  # protective default
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", "4")
    assert len(plan_segments(total, 16)) == 4
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", "0")
    assert len(plan_segments(total, 16)) == 10  # 1 MiB floor only
    # Segment floor: 2 MiB over 8 workers is 2 ranges at the 1 MiB
    # default; 0 removes the floor.
    monkeypatch.delenv("NM_DOWNLOAD_SWARM_MAX_WORKERS", raising=False)
    assert len(plan_segments(2 << 20, 8)) == 2
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES", "0")
    assert len(plan_segments(2 << 20, 8)) == 8
    monkeypatch.setenv("NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES", "262144")
    assert len(plan_segments(2 << 20, 8)) == 8


def test_material_max_size_zero_really_unlimits(monkeypatch):
    """_resolve_size used the raw MAX_SIZE constant, so NM_MATERIAL_MAX_SIZE=0
    still clamped at 8192. The knob must actually unlimit."""
    from nomorals.media.material.eval import _resolve_size
    from nomorals.media.material.model import BaseParams, Graph, Node

    graph = Graph(size=256)
    node = Node(id="n", def_="uniform_color",
                base=BaseParams(size_mode="absolute", size=[10, 10]))
    monkeypatch.delenv("NM_MATERIAL_MAX_SIZE", raising=False)
    assert _resolve_size(graph, node, {}, None) == (8192, 8192)
    monkeypatch.setenv("NM_MATERIAL_MAX_SIZE", "0")
    assert _resolve_size(graph, node, {}, None) == (1048576, 1048576)
    monkeypatch.setenv("NM_MATERIAL_MAX_SIZE", "100")
    assert _resolve_size(graph, node, {}, None) == (100, 100)


def test_layout_columns_knob(monkeypatch):
    from nomorals.media.layout.model import Columns

    positions = [i * (1000.0 / 599) for i in range(600)]
    cols = Columns(count=300, positions=positions)
    monkeypatch.delenv("NM_MEDIA_LAYOUT_MAX_COLUMNS", raising=False)
    assert cols.valid_positions(1000.0) is None  # 300 > 216 default
    monkeypatch.setenv("NM_MEDIA_LAYOUT_MAX_COLUMNS", "0")
    assert cols.valid_positions(1000.0) == positions
    monkeypatch.setenv("NM_MEDIA_LAYOUT_MAX_COLUMNS", "500")
    assert cols.valid_positions(1000.0) == positions


def test_taste_min_examples_knob(monkeypatch):
    from nomorals.media.upgrade.taste_model import (
        TasteModel, keep_or_discard)

    model = TasteModel()
    warm = {"warmth": 1.0}
    for _ in range(5):
        model.learn(warm, kept=True)
    monkeypatch.delenv("NM_MEDIA_TASTE_MIN_EXAMPLES", raising=False)
    assert keep_or_discard(model, warm) == "undecided"  # 5 < 10
    monkeypatch.setenv("NM_MEDIA_TASTE_MIN_EXAMPLES", "0")
    assert keep_or_discard(model, warm) == "keep"
    monkeypatch.setenv("NM_MEDIA_TASTE_MIN_EXAMPLES", "5")
    assert keep_or_discard(model, warm) == "keep"


def test_telemetry_min_fights_knob(monkeypatch):
    from nomorals.games.telemetry import difficulty_recommendation

    stats = {"fights": 3, "win_rate": 0.9, "avg_duration_s": 30.0,
             "skill_use_rate": {}}
    monkeypatch.delenv("NM_GAMES_MIN_FIGHTS_FOR_TUNING", raising=False)
    rec = difficulty_recommendation(stats)
    assert rec["action"] == "hold"  # 3 < 10 default
    assert "need 10" in rec["reason"]
    monkeypatch.setenv("NM_GAMES_MIN_FIGHTS_FOR_TUNING", "0")
    assert difficulty_recommendation(stats)["action"] == "raise"
    monkeypatch.setenv("NM_GAMES_MIN_FIGHTS_FOR_TUNING", "3")
    assert difficulty_recommendation(stats)["action"] == "raise"


def test_new_media_and_games_knobs_registered(monkeypatch):
    """The finish-work knobs show up in the registry + _ENV_MAP."""
    import nomorals.media.caps  # noqa: F401
    import nomorals.games.limits  # noqa: F401
    from nomorals.core.config import _ENV_MAP
    from nomorals.core.limits import registered_caps

    keys = {spec.env_key for spec in registered_caps()}
    for key in ("NM_DOWNLOAD_SWARM_MAX_WORKERS",
                "NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES",
                "NM_MEDIA_LAYOUT_MAX_COLUMNS",
                "NM_MEDIA_SHOW_MIN_EXPORT_SIZE",
                "NM_MEDIA_TASTE_MIN_EXAMPLES",
                "NM_EXPLORE_MIN_MEMBERS",
                "NM_EXPLORE_MIN_SIGHTINGS",
                "NM_EXPLORE_MIN_SWEEPS",
                "NM_GAMES_MIN_FIGHTS_FOR_TUNING"):
        assert key in keys, key
        assert key in _ENV_MAP, key
