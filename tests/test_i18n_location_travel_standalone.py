"""Standalone round #23: i18n + location + travel.

Covers the new surfaces end to end (controls, brain tools,
registry loading, CLI parsing, chat registration, scheduler
revival, configurable caps) — all offline, all on tmp state.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest


class _DecoRegistry:
    """Minimal stand-in for ToolRegistry.register — captures fns."""

    def __init__(self, context=None):
        self.context = context
        self.registered: dict[str, object] = {}

    def register(self, name, fn=None, **_kw):
        def deco(f):
            self.registered[name] = f
            return f

        if fn is not None:
            return deco(fn)
        return deco


def _tool_fn(module, name, context=None):
    deco = _DecoRegistry(context=context)
    module.register(deco)
    return deco.registered[name]


# ── i18n formatting rung ──────────────────────────────────────────────


def test_format_number_locales():
    from nomorals.i18n.format import format_number

    assert format_number(1234567.89, "en") == "1,234,567.89"
    assert format_number(1234567.89, "de") == "1.234.567,89"
    assert format_number(1234567.89, "fr") == "1 234 567,89"
    assert format_number(1234567.89, "ar") == "1٬234٬567٫89"
    assert format_number(1234567.89, "ja") == "1,234,567.89"
    assert format_number(100000, "hi") == "1,00,000"
    assert format_number(1234.5, "en", decimals=2) == "1,234.50"
    assert format_number(1234, "ar", digits="arab") == "١٬٢٣٤"


def test_format_date_currency_percent():
    from nomorals.i18n.format import (
        format_currency,
        format_date,
        format_percent,
        format_time,
    )

    assert format_date("2026-03-05", "en") == "March 5, 2026"
    assert format_date("2026-03-05", "de") == "5. März 2026"
    assert format_date("2026-03-05", "fr") == "5 mars 2026"
    assert format_date("2026-03-05", "ja") == "2026年3月5日"
    assert format_date("2026-03-05", "ru") == "5 марта 2026 г."
    assert format_date("2026-03-05", "yo") == "5 Oṣù Kẹta 2026"
    assert format_date("2026-03-05", "de", style="short") == "05.03.2026"
    assert format_date("2026-03-05", "en", style="short") == "03/05/2026"
    assert format_date("2026-03-05", "ja", style="short") == "2026/03/05"
    assert format_currency(1234.5, "NGN", "en") == "₦1,234.50"
    assert format_currency(1234.5, "EUR", "de") == "1.234,50 €"
    assert format_currency(1234, "JPY", "ja") == "¥1,234"
    assert format_percent(0.125, "en") == "12.5%"
    assert format_percent(0.125, "fr") == "12,5 %"
    assert format_time("15:04", "en") == "3:04 PM"
    assert format_time("15:04", "de") == "15:04"


def test_format_unknown_locale_falls_back_honestly():
    from nomorals.i18n.format import format_info, format_number

    assert format_number(1234.5, "xx") == "1,234.5"  # decimals preserved
    info = format_info("xx")
    assert info["served_locale"] == "en" and not info["exact"]


# ── i18n control ──────────────────────────────────────────────────────


def test_i18n_control_status_locales_translate():
    from nomorals.i18n.control import control_i18n

    status = control_i18n("")
    assert "locales" in status
    locales = control_i18n("locales")
    assert "yo" in locales and "ha" in locales
    out = control_i18n('translate yo "Welcome to **{group}**!" group=Lagos')
    assert "Lagos" in out and "exact in yo" in out
    missing = control_i18n("translate yo This key is not in any catalog")
    assert "source string" in missing
    plural = control_i18n('plural ru "{count} member" 5')
    assert "form" in plural
    check = control_i18n("check")
    assert "100" in check
    assert "unknown /i18n verb" in control_i18n("frobnicate")


def test_i18n_control_format_bridge_mt():
    from nomorals.i18n.control import control_i18n

    assert control_i18n("format number de 1234567.89") == "1.234.567,89"
    assert control_i18n("format date fr 2026-03-05") == "5 mars 2026"
    assert "€" in control_i18n("format currency de 1234.5 EUR")
    assert control_i18n("format percent en 0.125") == "12.5%"
    bridge = control_i18n("bridge ng")
    assert "yo" in bridge and "MT code" in bridge
    assert "pcm" in control_i18n("mt pcm")
    assert "no code" in control_i18n("mt xx")


# ── location control ──────────────────────────────────────────────────


def test_location_control_full_loop(tmp_path):
    from nomorals.location.control import control_location

    root = tmp_path / "loc"
    assert "not granted" in control_location("", root=root)
    assert "granted" in control_location(
        "consent grant geofence", root=root)
    added = control_location(
        "fence add circle 6.5244,3.3792 500 home", root=root)
    assert "saved" in added
    assert "home" in control_location("fence list", root=root)
    # First pin establishes the baseline (no event); leaving fires exit.
    assert "evaluated" in control_location("pin 6.5244,3.3792", root=root)
    out = control_location("pin 6.6000,3.5000", root=root)
    assert "exited" in out
    rem = control_location("remind home enter buy milk", root=root)
    assert "saved" in rem
    assert "buy milk" in control_location("reminders", root=root)
    assert "removed" in control_location("fence remove home", root=root)
    assert "no fences" in control_location("fence list", root=root)


def test_location_reminder_fires_on_entry(tmp_path):
    from nomorals.location.control import control_location

    root = tmp_path / "loc"
    control_location("fence add circle 6.5244,3.3792 500 home", root=root)
    control_location("remind home enter welcome home", root=root)
    control_location("pin 6.6000,3.5000", root=root)  # outside: baseline
    out = control_location("pin 6.5244,3.3792", root=root)  # enter
    assert "entered" in out and "welcome home" in out
    # Fired once: a second entry does not re-fire.
    control_location("pin 6.6000,3.5000", root=root)
    out2 = control_location("pin 6.5244,3.3792", root=root)
    assert "welcome home" not in out2


def test_location_pin_without_consent_refuses(tmp_path):
    from nomorals.location.control import control_location

    root = tmp_path / "loc"
    out = control_location("pin 6.5244,3.3792", root=root)
    assert "not evaluated" in out or "consent" in out


def test_location_share_cap_configurable(tmp_path, monkeypatch):
    from nomorals.location.live import LiveLocationBroker
    from nomorals.location.privacy import ConsentStore

    root = tmp_path / "loc"
    consent = ConsentStore(root)
    consent.grant("owner", "live-share")
    monkeypatch.setenv("NM_LOCATION_MAX_SHARE_S", "60")
    broker = LiveLocationBroker(root, consent=consent)
    assert broker.max_share_s == 60.0
    with pytest.raises(Exception, match="capped"):
        broker.start_session("owner", ["telegram:1"], ttl_s=3600)
    monkeypatch.setenv("NM_LOCATION_MAX_SHARE_S", "0")
    broker2 = LiveLocationBroker(root, consent=consent)
    session = broker2.start_session("owner", ["telegram:1"],
                                    ttl_s=7 * 86400)
    assert session.state == "active"
    assert broker2.stop_session(session.id) is not None


def test_location_share_default_is_unlimited(tmp_path, monkeypatch):
    from nomorals.location.live import LiveLocationBroker
    from nomorals.location.privacy import ConsentStore

    monkeypatch.delenv("NM_LOCATION_MAX_SHARE_S", raising=False)
    root = tmp_path / "loc"
    consent = ConsentStore(root)
    consent.grant("owner", "live-share")
    broker = LiveLocationBroker(root, consent=consent)
    assert broker.max_share_s == 0.0
    session = broker.start_session("owner", ["telegram:1"],
                                   ttl_s=30 * 86400)
    assert session.state == "active"


# ── travel control ────────────────────────────────────────────────────


def _travel_paths(tmp_path):
    return {"watchers": str(tmp_path / "w.db"),
            "trips": str(tmp_path / "t.db"),
            "clients": str(tmp_path / "c.db")}


def test_travel_control_watchers(tmp_path):
    from nomorals.travel.control import control_travel
    from nomorals.travel.watchers import PriceWatcher

    paths = _travel_paths(tmp_path)
    status = control_travel("", paths=paths)
    assert "price watchers" in status and "trips" in status
    added = control_travel(
        "watch add LOS LHR 2027-01-15 threshold 5", paths=paths)
    assert "watching LOS→LHR" in added
    assert "LOS→LHR" in control_travel("watches", paths=paths)
    wid = PriceWatcher(db_path=paths["watchers"]).list_watches()[0].id
    checked = control_travel(f"check {wid}", paths=paths)
    assert "no fare" in checked or "checked" in checked
    assert "removed" in control_travel(f"unwatch {wid}", paths=paths)
    assert "no watch" in control_travel(f"unwatch {wid}", paths=paths)


def test_travel_control_trip_and_visa(tmp_path):
    from nomorals.travel.control import control_travel

    paths = _travel_paths(tmp_path)
    added = control_travel(
        "trip add Booking confirmation: BA075 LOS to LHR departs "
        "22:45 PNR ABC123", paths=paths)
    assert "trip id" in added
    tid = added.rsplit("trip id: ", 1)[1].strip().rstrip(")")
    assert tid in control_travel("trip list", paths=paths)
    shown = control_travel(f"trip {tid}", paths=paths)
    assert "BA075" in shown or "LHR" in shown
    assert "no conflicts" in control_travel(
        f"trip conflicts {tid}", paths=paths)
    visa = control_travel("visa NG GH NG", paths=paths)
    assert "GH" in visa and "visa" in visa.lower()
    unknown = control_travel("visa NG ZZ NG", paths=paths)
    assert "unknown" in unknown.lower()
    assert "unknown travel verb" in control_travel(
        "frobnicate", paths=paths)


def test_travel_control_airports_and_clients(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from nomorals.travel.control import control_travel

    paths = _travel_paths(tmp_path)
    assert "LOS: NG" in control_travel("airports LOS", paths=paths)
    assert "does not know" in control_travel("airports XXX", paths=paths)
    created = control_travel("client create TestAir", paths=paths)
    assert "created client" in created
    cid = created.split("`")[1]
    assert "TestAir" in control_travel("client list", paths=paths)
    assert "templates" in control_travel("client templates", paths=paths)
    assert "no escalation" in control_travel(
        "client escalate what time is my flight", paths=paths)
    assert cid  # the client id round-trips


def test_travel_control_gtrip_needs_group(tmp_path):
    from nomorals.travel.control import control_travel

    out = control_travel("gtrip list", paths={})
    assert "group" in out.lower()


def test_price_watch_tick_runs_without_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from nomorals.travel.watchers import (
        PriceWatcher,
        run_price_watch_tick_once,
    )

    watcher = PriceWatcher(db_path=str(tmp_path / "w.db"))
    watcher.watch("LOS", "LHR", "2027-01-15")
    out = run_price_watch_tick_once(watcher=watcher)
    assert out["ok"] is True and out["watched"] == 1
    assert out["alerts"] == 0  # no fare provider in the test env


def test_price_watch_ensure_schedule_registers_job_and_tick_tool():
    from nomorals.travel.watchers import (
        PRICE_WATCH_JOB,
        PRICE_WATCH_TOOL,
        ensure_schedule,
    )

    class FakeAgentsScheduler:
        """The runtime scheduler's shape: add/list_jobs/remove."""

        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **_kw):
            row = {"name": name, "spec": spec, "kind": kind,
                   "payload": payload, "id": f"job-{len(self.jobs)}"}
            self.jobs.append(row)
            return row

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    sched = FakeAgentsScheduler()
    assert ensure_schedule(sched) is True
    assert len(sched.jobs) == 1
    job = sched.jobs[0]
    assert job["name"] == PRICE_WATCH_JOB
    assert job["payload"] == {"tool": PRICE_WATCH_TOOL, "args": {}}
    # Idempotent: a second registration does not duplicate the job.
    assert ensure_schedule(sched) is True
    assert len(sched.jobs) == 1
    # The tick tool the job dispatches to exists in the registry.
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()
    reg.register_builtins()
    assert PRICE_WATCH_TOOL in reg._tools


def test_price_watch_ensure_schedule_canonical_only(
        tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from nomorals.travel.watchers import (
        PRICE_WATCH_TICK_TOOL,
        ensure_schedule,
        run_price_watch_tick_once,
    )

    class FakeCanonicalScheduler:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kwargs):
            job = {"id": f"job-{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]
            return True

    sched = FakeCanonicalScheduler()
    assert ensure_schedule(sched) is True
    assert sched.jobs[0]["payload"]["tool"] == PRICE_WATCH_TICK_TOOL
    # Legacy DB shape refused, nothing registered.
    class FakeDBScheduler:
        def list_jobs(self):
            return []

        async def schedule_cron(self, **kw):
            raise AssertionError("must not register on retired store")

    assert ensure_schedule(FakeDBScheduler()) is False
    # The tick the tool fires (no watches, no provider: 0 alerts).
    out = run_price_watch_tick_once()
    assert out["ok"] is True and out["alerts"] == 0


# ── caps ──────────────────────────────────────────────────────────────


def test_refresh_caps_configurable(monkeypatch):
    from nomorals.travel.refresh import (
        configured_max_dropped_fraction,
        configured_max_rows,
        validate_mapping,
    )

    monkeypatch.delenv("NM_TRAVEL_REFRESH_MAX_ROWS", raising=False)
    monkeypatch.delenv("NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION",
                       raising=False)
    assert configured_max_rows() == 0  # unlimited by default
    assert configured_max_dropped_fraction() == 1.0
    # A 60k-row dump is no longer refused by the old 50k ceiling.
    codes = [f"AA{i:03d}" for i in range(60000)]
    countries = [f"C{i % 150:02d}" if False else
                 chr(65 + (i % 26)) + chr(65 + ((i // 26) % 26))
                 for i in range(60000)]
    mapping = dict(zip(codes, countries))
    stats = {"total_rows": 60000, "dropped": 0, "codes": 60000,
             "countries": 150}
    assert "too many" not in validate_mapping(mapping, stats)
    monkeypatch.setenv("NM_TRAVEL_REFRESH_MAX_ROWS", "50000")
    assert "too many" in validate_mapping(mapping, stats)


def test_tracking_caps_configurable(monkeypatch):
    from nomorals.travel.tracking import (
        TrackStore,
        configured_live_max_age_s,
        configured_track_max_points,
    )

    monkeypatch.delenv("NM_TRAVEL_LIVE_MAX_AGE_S", raising=False)
    assert configured_live_max_age_s() == 120.0
    monkeypatch.setenv("NM_TRAVEL_LIVE_MAX_AGE_S", "0")
    assert configured_live_max_age_s() == 0.0
    monkeypatch.setenv("NM_TRAVEL_TRACK_MAX_POINTS", "0")
    assert configured_track_max_points() == 0
    store = TrackStore(str(Path("/tmp") / "nm-test-nope"), max_points=0)
    assert store._max_points == 0


# ── registry: brain-tool parity ───────────────────────────────────────


def test_registry_loads_new_tools():
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()
    reg.register_builtins()
    for name in ("i18n", "location", "travel", "travelclient",
                 "gtrip", "flight_track"):
        assert name in reg._tools, f"tool {name!r} missing from registry"
    failed = {f["module"] for f in reg._failed_modules}
    assert not ({"i18n", "location", "travel",
                 "nomorals.travel.whitelabel",
                 "nomorals.travel.groups"} & failed), \
        f"new tool modules failed: {reg._failed_modules}"


def test_tools_callable_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from nomorals.tools import i18n as i18n_mod
    from nomorals.tools import location as loc_mod
    from nomorals.tools import travel as travel_mod
    from nomorals.travel import groups as groups_mod
    from nomorals.travel import whitelabel as wl_mod

    i18n_fn = _tool_fn(i18n_mod, "i18n")
    out = i18n_fn(action="translate",
                  key="Welcome to **{group}**!", locale="yo",
                  group="Lagos")
    assert "Lagos" in out["text"] and out["served_locale"] == "yo"
    assert i18n_fn(action="locales")["locales"][:1] == ["ar"]
    loc_fn = _tool_fn(loc_mod, "location")
    status = loc_fn(action="status", root=str(tmp_path / "loc"))
    assert "consent" in status["text"].lower()
    travel_fn = _tool_fn(travel_mod, "travel")
    paths = _travel_paths(tmp_path)
    status = travel_fn(action="status", watchers=paths["watchers"],
                       trips=paths["trips"], clients=paths["clients"])
    assert "price watchers" in status
    assert "visa" in travel_fn(action="visa", origin="NG",
                               destination="GH", passport="NG",
                               watchers=paths["watchers"],
                               trips=paths["trips"],
                               clients=paths["clients"])
    wl_fn = _tool_fn(wl_mod, "travelclient")
    assert "airline" in wl_fn(None, action="templates")
    assert "no travel clients" in wl_fn(None, action="list")
    gtrip_fn = _tool_fn(groups_mod, "gtrip")
    assert "group" in gtrip_fn(None, action="list").lower()
    created = gtrip_fn(None, action="new", tail="Lagos weekend",
                       group="telegram:999")
    assert "created" in created.lower()
    assert "Lagos weekend" in gtrip_fn(None, action="list",
                                       group="telegram:999")


# ── CLI + chat registration ───────────────────────────────────────────


def test_cli_parses_new_verbs():
    from nomorals.cmdline.parser import _parser

    parser = _parser()
    for argv in (["i18n", "locales"], ["i18n", "check"],
                 ["location", "status"], ["location", "consent"],
                 ["travel", "status"], ["travel", "watches"],
                 ["travel", "gtrip", "list", "--group", "telegram:1"]):
        args = parser.parse_args(argv)
        assert args is not None


def test_cli_dispatch_has_new_verbs():
    from nomorals.cmdline.dispatch import _COMMANDS  # noqa: SLF001

    for name in ("i18n", "location", "travel"):
        assert name in _COMMANDS


def test_chat_registers_new_kinds():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
    )

    for kind in ("i18n", "location", "travel"):
        assert kind in CONTROL_COMMANDS
        assert kind in COMMAND_DETAILS
        assert COMMAND_DETAILS[kind]["usage"]
        assert COMMAND_DETAILS[kind]["example"]


def test_i18n_catalog_gate_still_green():
    from nomorals.i18n import check_catalogs

    report = check_catalogs()
    assert report.ok, f"catalog issues: {report.issues[:3]}"
