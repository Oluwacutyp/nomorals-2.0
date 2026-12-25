"""Wave-115 shows_query composition over a fake store + tmp home."""

from types import SimpleNamespace

from nomorals.tools.shows import format_shows_query, shows_query


class _Store:
    def __init__(self):
        self.shows = [{"id": f"show-{i}", "title": f"Show {i}",
                       "schedule": "daily 06:00"} for i in range(12)]
        self.eps = {s["id"]: [{"id": f"ep-{i}", "title": f"Ep {i}",
                               "published": i == 0,
                               "rss_item": f"<item>{i}</item>"}
                              for i in range(3)] for s in self.shows}

    def list_shows(self):
        return list(self.shows)

    def get_show(self, ref):
        return next((s for s in self.shows if s["id"] == ref), None)

    def list_episodes(self, show_id):
        return list(self.eps.get(show_id, []))

    def get_episode(self, ref):
        for eps in self.eps.values():
            hit = next((e for e in eps if e["id"] == ref), None)
            if hit:
                return hit
        return None


def test_status_home_no_store():
    for action in ("status", "home"):
        out = shows_query(action)
        assert out["ok"] and "publish" in out["actions"]
        assert "approve=true" in out["publish_gate"]
    assert "Shows:" in format_shows_query(shows_query("status"))


def test_list_paged_with_episode_counts():
    out = shows_query("list", limit=5, offset=5, store=_Store())
    page = out["shows"]
    assert [s["id"] for s in page["rows"]] == [f"show-{i}"
                                               for i in range(5, 10)]
    assert (page["count"], page["total"], page["has_more"]) == (5, 12, True)
    assert page["rows"][0]["episode_count"] == 3
    tail = shows_query("list", limit=5, offset=10, store=_Store())
    assert tail["shows"]["count"] == 2 and not tail["shows"]["has_more"]


def test_show_episodes_and_rss():
    store = _Store()
    out = shows_query("episodes", target="show-1", limit=2, store=store)
    assert out["ok"] and out["episodes"]["total"] == 3
    assert out["episodes"]["has_more"]
    assert "1 of 3" not in format_shows_query(out)
    out = shows_query("rss", target="ep-1", store=store)
    assert out["ok"] and out["rss_item"] == "<item>1</item>"


def test_validation_before_store():
    class Boom:
        def __getattr__(self, name):
            raise AssertionError("store touched")

    for kwargs in ({"action": "bogus"},
                   {"action": "show"},
                   {"action": "list", "limit": True},
                   {"action": "list", "limit": 0},
                   {"action": "list", "offset": -1},
                   {"action": "episode", "target": "s", "title": "t",
                    "text": "bogus:hi"},
                   {"action": "publish", "target": "e", "approve": "yes"}):
        out = shows_query(store=Boom(), **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs


def test_not_found_reads():
    store = _Store()
    for action, target in (("show", "nope"), ("rss", "nope")):
        out = shows_query(action, target=target, store=store)
        assert not out["ok"] and out["error_kind"] == "not_found"


def test_schedule_classification():
    out = shows_query("schedule", target="daily 06:00")
    assert out["ok"] and "understood" in out["text"]
    out = shows_query("schedule", target="whenever lol")
    assert not out["ok"] and out["error_kind"] == "bad_input"


def test_mutation_publish_gate_via_context(tmp_path):
    ctx = SimpleNamespace(settings=SimpleNamespace(home_path=str(tmp_path)))
    out = shows_query("create", target="Morning Pulse",
                      text="daily 06:00 | Devon", context=ctx)
    assert out["ok"] and "show created" in out["text"]
    show_id = shows_query("list", context=ctx)["shows"]["rows"][0]["id"]
    out = shows_query("episode", target=show_id, title="Ep 1",
                      text="script:Good morning", context=ctx)
    assert out["ok"] and "episode composed" in out["text"]
    ep_id = shows_query("episodes", target=show_id,
                        context=ctx)["episodes"]["rows"][0]["id"]
    out = shows_query("publish", target=ep_id, context=ctx)
    assert not out["ok"] and out["error_kind"] == "refused"
    out = shows_query("publish", target=ep_id, approve=True, context=ctx)
    assert out["ok"] and "published:" in out["text"]
