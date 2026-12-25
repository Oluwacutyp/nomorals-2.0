"""Wave 105: download_query composition over download chain."""
from nomorals.tools.download import (download_query,
                                     format_download_query)


def test_inspect_platform():
    out = download_query(
        "inspect", url="https://www.youtube.com/watch?v=abc&t=3")
    assert out["ok"] and out["platform"] == "youtube"
    assert out["label"] == "YouTube"
    assert out["host"] == "www.youtube.com"
    assert out["total"] == 2
    assert "YouTube" in format_download_query(out)


def test_inspect_media_file_and_unknown():
    out = download_query(
        "inspect", url="https://cdn.example.com/clip.mp4")
    assert out["ok"] and out["media_file"] is True
    assert out["platform"] == ""


def test_inspect_params_paged_no_repeat():
    url = "https://example.com/v?a=1&b=2&c=3"
    p1 = download_query("inspect", url=url, limit=2)
    p2 = download_query("inspect", url=url, limit=2, offset=2)
    assert p1["count"] == 2 and p1["has_more"] is True
    assert p2["count"] == 1 and p2["has_more"] is False
    seen = [r["name"] for r in p1["params"] + p2["params"]]
    assert len(seen) == len(set(seen))


def test_plan_audio():
    out = download_query("plan", url="https://youtu.be/abc",
                         want="audio", quality="audio")
    assert out["ok"] and out["audio_only"] is True
    assert out["stages"][0] == "direct"
    assert "plan:" in format_download_query(out)


def test_platforms_paged_no_repeat():
    p1 = download_query("platforms", limit=5)
    assert p1["count"] == 5 and p1["total"] >= 13
    p2 = download_query("platforms", limit=5, offset=5)
    seen = [r["platform"]
            for r in p1["platforms"] + p2["platforms"]]
    assert len(seen) == len(set(seen))


def test_rungs_status_home():
    out = download_query("rungs")
    assert out["ok"] and out["total"] == 6
    for action in ("status", "home"):
        out = download_query(action)
        assert out["ok"] and "direct" in out["rungs"]


def test_bad_input_before_work():
    for kwargs in ({"action": "nope"},
                   {"action": "inspect"},
                   {"action": "inspect", "url": "ftp://x/y"},
                   {"action": "plan",
                    "url": "https://youtu.be/a",
                    "want": "gif"},
                   {"action": "plan",
                    "url": "https://youtu.be/a",
                    "quality": "4k"},
                   {"action": "platforms", "limit": True},
                   {"action": "rungs", "offset": -1}):
        out = download_query(**kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs
