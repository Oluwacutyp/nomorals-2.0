"""Wave-119 flight_query composition over fake feed/watcher."""
from nomorals.tools.flight_track import flight_query, format_flight_query
from nomorals.travel.tracking import AircraftState


class _Feed:
    def __init__(self, states=(), error=""):
        self.states, self.error = list(states), error
    def fetch(self, box=None):
        return self.states, ({"error": self.error} if self.error
                             else {"count": len(self.states)})

def _states(n=12):
    return [AircraftState(icao24=f"{i:06x}", callsign=f"TEST{i}",
                          latitude=6.5, longitude=3.4,
                          baro_altitude=10000.0)
            for i in range(n)]

class _Watch:
    def __init__(self, flight): self.flight, self.id = flight, "w1"
    def to_dict(self): return {"id": self.id, "flight": self.flight}

class _Watcher:
    def __init__(self): self.rows = [_Watch(f"BA{i}") for i in range(3)]
    def watch(self, flight, destination="", expect_at=0.0):
        w = _Watch(flight.upper()); self.rows.append(w); return w
    def list_watches(self, active_only=True): return list(self.rows)
    def unwatch(self, wid):
        self.rows = [w for w in self.rows if w.id != wid]; return True

def test_status_home_no_feed():
    for a in ("status", "home"):
        out = flight_query(a)
        assert out["ok"] and "track" in out["actions"]
    assert "Flight:" in format_flight_query(flight_query("status"))

def test_area_paged():
    out = flight_query("area", lat_min=6, lon_min=3, lat_max=7,
                       lon_max=4, limit=5, offset=5,
                       feed=_Feed(_states()))
    page = out["aircraft"]
    assert [r["callsign"] for r in page["rows"]] == \
        [f"TEST{i}" for i in range(5, 10)]
    assert (page["count"], page["total"], page["has_more"]) == (5, 12, True)

def test_track_no_live_not_found():
    out = flight_query("track", flight="BA249", feed=_Feed())
    assert not out["ok"] and out["error_kind"] == "not_found"

def test_feed_down_upstream():
    out = flight_query("feed", feed=_Feed(error="feed down"))
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "feed down" in format_flight_query(out)

def test_watch_unwatch_watches():
    w = _Watcher()
    out = flight_query("watch", flight="BA249", destination="LOS",
                       watcher=w)
    assert out["ok"] and out["watch"]["flight"] == "BA249"
    out = flight_query("watches", limit=2, offset=2, watcher=w)
    assert out["watches"]["total"] == 4
    assert out["watches"]["count"] == 2
    out = flight_query("unwatch", flight="BA0", watcher=w)
    assert out["ok"] and out["removed"] == 1

def test_bad_input_before_feed():
    class Boom:
        def fetch(self, box=None): raise AssertionError("feed touched")
    for kw in ({"action": "nope"}, {"action": "track"},
               {"action": "track", "flight": "B!"},
               {"action": "track", "flight": "BA249",
                "destination": "LO"},
               {"action": "area"},
               {"action": "area", "lat_min": 7, "lon_min": 3,
                "lat_max": 6, "lon_max": 4},
               {"action": "area", "near": "LO"},
               {"action": "watches", "limit": True},
               {"action": "watches", "offset": -1},
               {"action": "watch", "flight": "BA249",
                "expect_at": -5}):
        out = flight_query(feed=Boom(), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw

def test_unknown_airport_not_found():
    out = flight_query("area", near="XXX", feed=_Feed())
    assert not out["ok"] and out["error_kind"] == "not_found"
