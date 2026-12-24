"""Business-operator Devon, social slice: Instagram / Facebook / Threads.

Pins, per the census gaps 1-3:
  (a) the three native adapters publish (text+image where the platform
      allows it), read comments/engagement, read DMs where the platform
      allows, and fail per-platform with the manual step — no fake
      success, no silent text-only post on a photo-only platform;
  (b) the engagement poll ingests comments AND DMs from the new
      adapters, deduped across polls; draft_reply() threads an IG/FB
      reply onto the COMMENT id, drafts a DM as a DM (never a feed
      post), and the approved DM draft sends through the adapter and
      flips the item to replied; the triage escalation path applies
      to the new platforms' comment items and skips DM items (they
      have no post row to be gone from);
  (c) optimal_windows() reads REAL metrics per platform: seeded IG
      metrics move IG's windows and leave Facebook on the documented
      fallback — never another platform's numbers dressed up as its
      own.

No network: every adapter runs over a scripted fake HTTP client.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import datetime
from types import SimpleNamespace

import pytest

from nomorals.core.ids import new_id
from nomorals.social.base import Account, PostResult
from nomorals.social.content_pipeline import optimal_windows
from nomorals.social.engagement import (
    STATE_NEEDS_OWNER,
    STATE_NEW,
    STATE_REPLIED,
    EngagementStore,
    draft_reply,
    poll_engagement,
)
from nomorals.social.manager import SocialManager

NOW_DT = datetime(2026, 11, 9, 12, 0)  # a Monday
NOW = NOW_DT.timestamp()
HOUR = 3600.0


# ── fake HTTP (the test_instagram_connector shape) ───────────────────


class FakeResponse:
    def __init__(self, status: int = 200, payload=None) -> None:
        self.status = status
        self._payload = payload

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        return json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeHttp:
    """Scripted stand-in for HttpClient. No network."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object, object]] = []
        self.routes: list[tuple[str, str, FakeResponse]] = []

    def route(self, method: str, path: str, response: FakeResponse) -> None:
        self.routes.append((method.upper(), path, response))

    def _dispatch(self, method, url, payload=None, **kw):
        self.calls.append((method.upper(), url, payload, kw.get("headers")))
        for rm, rp, resp in sorted(self.routes, key=lambda r: -len(r[1])):
            if rm == method.upper() and rp in url:
                return resp
        return FakeResponse(400, {"error": {"message": "not mocked",
                                            "code": 1}})

    def _with_params(self, url, kw):
        params = kw.pop("params", None) or {}
        if params:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{urllib.parse.urlencode(params)}"
        return url

    def get(self, url, **kw):
        return self._dispatch("GET", self._with_params(url, kw), None, **kw)

    def post_json(self, url, payload, **kw):
        return self._dispatch("POST", self._with_params(url, kw), payload, **kw)

    def request(self, method, url, **kw):
        return self._dispatch(method, url, None, **kw)


def _db():
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    return db


def _manager(db, adapters):
    ctx = SimpleNamespace(db=db, tools=None, extras={})
    return SocialManager(ctx, adapters=adapters, enforce_policy=False)


def _queue(tmp_path):
    from nomorals.social.drafts import DraftQueue

    return DraftQueue(str(tmp_path / "drafts.db"))


def _seed_post(manager, account, *, content="hello world",
               external_id="ext-1", posted_at=NOW - 2 * HOUR,
               platform=None, metrics=None):
    row = manager.posts.create({
        "id": new_id(), "platform": platform or account.platform,
        "account_id": account.id, "content": content,
        "media_paths": [], "status": "posted",
        "external_id": external_id, "posted_at": posted_at,
        "created_at": posted_at, "metrics": metrics or {},
    })
    return row["id"]


def _ig_account(**kw):
    return Account(platform="instagram", handle="@shop", id="acc-ig",
                   credentials="tok-ig",
                   metadata={"ig_user_id": "1784140000"}, **kw)


def _fb_account(**kw):
    return Account(platform="facebook", handle="Shop Page", id="acc-fb",
                   credentials="tok-fb",
                   metadata={"page_id": "555"}, **kw)


def _th_account(**kw):
    return Account(platform="threads", handle="@shop", id="acc-th",
                   credentials="tok-th",
                   metadata={"threads_user_id": "12345"}, **kw)


# ── (a) Instagram adapter ────────────────────────────────────────────


class TestInstagramAdapter:
    def test_publish_image_url(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("POST", "/1784140000/media",
                   FakeResponse(200, {"id": "creation-1"}))
        http.route("POST", "/1784140000/media_publish",
                   FakeResponse(200, {"id": "media-1"}))
        http.route("GET", "/media-1",
                   FakeResponse(200, {"permalink": "https://www.instagram.com/p/ABC/"}))
        result = InstagramAdapter(http).post(
            _ig_account(), "New drop 👗",
            media_paths=["https://cdn.example.com/dress.jpg"])
        assert result.ok is True
        assert result.external_id == "media-1"
        assert result.url == "https://www.instagram.com/p/ABC/"
        assert result.metrics["media_attached"] == 1
        container = next(c for c in http.calls
                         if c[0] == "POST" and "/media" in c[1]
                         and "media_publish" not in c[1])
        assert container[2]["image_url"] == "https://cdn.example.com/dress.jpg"
        assert container[2]["caption"] == "New drop 👗"

    def test_text_only_is_refused_not_faked(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        result = InstagramAdapter(FakeHttp()).post(
            _ig_account(), "just words")
        assert result.ok is False
        assert "no text-only posts" in result.error

    def test_local_file_is_refused_with_the_manual_step(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        result = InstagramAdapter(FakeHttp()).post(
            _ig_account(), "New drop",
            media_paths=["/home/user/photos/dress.jpg"])
        assert result.ok is False
        assert "public URL" in result.error
        assert "local file" in result.error

    def test_no_token_is_an_auth_failure(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        result = InstagramAdapter(FakeHttp()).post(
            Account(platform="instagram", handle="@shop"), "hi",
            media_paths=["https://cdn.example.com/x.jpg"])
        assert result.ok is False
        assert result.error_code == "auth"
        assert "Manual step" in result.error

    def test_reply_threads_onto_the_comment(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("POST", "/c-99/replies",
                   FakeResponse(200, {"id": "r-1"}))
        result = InstagramAdapter(http).post(
            _ig_account(), "Thanks! Sizes run true to size.",
            reply_to="c-99")
        assert result.ok is True
        assert result.external_id == "r-1"
        assert http.calls[0][2] == {"message": "Thanks! Sizes run true to size."}

    def test_video_waits_for_the_container(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("POST", "/1784140000/media",
                   FakeResponse(200, {"id": "creation-9"}))
        http.route("GET", "/creation-9",
                   FakeResponse(200, {"status_code": "FINISHED"}))
        http.route("POST", "/1784140000/media_publish",
                   FakeResponse(200, {"id": "media-9"}))
        result = InstagramAdapter(http).post(
            _ig_account(), "Watch this",
            media_paths=["https://cdn.example.com/clip.mp4"])
        assert result.ok is True
        assert result.external_id == "media-9"
        assert any("creation-9" in c[1] for c in http.calls)

    def test_read_engagement_parses_comments(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("GET", "/media-1/comments", FakeResponse(200, {"data": [
            {"id": "c-1", "text": "Do you have this in blue?",
             "username": "ada", "timestamp": "2026-11-09T10:00:00+00:00"},
            {"id": "c-2", "text": "mine now",
             "username": "shop", "timestamp": "2026-11-09T10:05:00+00:00"},
        ]}))
        items = InstagramAdapter(http).read_engagement(
            _ig_account(), "media-1")
        assert len(items) == 1  # his own follow-up is not engagement
        assert items[0]["item_id"] == "c-1"
        assert items[0]["kind"] == "comment"
        assert items[0]["author"] == "ada"
        assert items[0]["text"] == "Do you have this in blue?"

    def test_read_engagement_failure_raises(self):
        from nomorals.social.adapters.instagram import InstagramAdapter
        from nomorals.social.base import SocialError

        http = FakeHttp()
        http.route("GET", "/media-1/comments",
                   FakeResponse(400, {"error": {"message": "bad id",
                                                "code": 100}}))
        with pytest.raises(SocialError):
            InstagramAdapter(http).read_engagement(
                _ig_account(), "media-1")

    def test_metrics_are_real_counts(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("GET", "/media-1",
                   FakeResponse(200, {"like_count": 42,
                                      "comments_count": 7}))
        http.route("GET", "/media-1/insights", FakeResponse(200, {"data": [
            {"name": "reach", "values": [{"value": 500}]},
            {"name": "shares", "values": [{"value": 3}]},
            {"name": "saved", "values": [{"value": 9}]},
        ]}))
        metrics = InstagramAdapter(http).metrics(_ig_account(), "media-1")
        assert metrics == {"likes": 42, "comments": 7, "reach": 500,
                           "shares": 3, "saved": 9}

    def test_metrics_failure_is_empty_not_zero(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("GET", "/media-1",
                   FakeResponse(500, {"error": {"message": "boom",
                                                "code": 1}}))
        assert InstagramAdapter(http).metrics(_ig_account(), "media-1") == {}

    def test_dm_read_and_send(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("GET", "/1784140000/conversations", FakeResponse(200, {
            "data": [{
                "id": "conv-1",
                "participants": {"data": [{"id": "1784140000"},
                                          {"id": "cust-9"}]},
                "messages": {"data": [
                    {"id": "m-1", "message": "Is this in stock?",
                     "from": {"id": "cust-9", "username": "ada"},
                     "created_time": "2026-11-09T10:00:00+00:00"},
                    {"id": "m-2", "message": "yes it is",
                     "from": {"id": "1784140000", "username": "shop"},
                     "created_time": "2026-11-09T10:01:00+00:00"},
                ]},
            }]
        }))
        items = InstagramAdapter(http).read_direct_messages(_ig_account())
        assert len(items) == 1  # his own sent message is not inbound
        assert items[0]["kind"] == "dm"
        assert items[0]["item_id"] == "m-1"
        assert items[0]["dm_conversation_id"] == "conv-1"

        http.route("GET", "/conv-1", FakeResponse(200, {
            "participants": {"data": [{"id": "1784140000"},
                                      {"id": "cust-9"}]}}))
        http.route("POST", "/1784140000/messages",
                   FakeResponse(200, {"message_id": "m-9"}))
        result = InstagramAdapter(http).send_direct_message(
            _ig_account(), "conv-1", "Yes — in stock in all sizes.")
        assert result.ok is True
        assert result.external_id == "m-9"
        send = next(c for c in http.calls
                    if c[0] == "POST" and "/messages" in c[1])
        assert send[2]["recipient"] == {"id": "cust-9"}
        assert send[2]["message"] == {"text": "Yes — in stock in all sizes."}

    def test_ig_user_id_falls_back_to_the_api(self):
        from nomorals.social.adapters.instagram import InstagramAdapter

        http = FakeHttp()
        http.route("GET", "/me/accounts", FakeResponse(200, {"data": [{
            "id": "555", "name": "Shop Page",
            "instagram_business_account": {"id": "1784140000",
                                           "username": "shop"}}]}))
        http.route("POST", "/1784140000/media",
                   FakeResponse(200, {"id": "creation-1"}))
        http.route("POST", "/1784140000/media_publish",
                   FakeResponse(200, {"id": "media-1"}))
        account = Account(platform="instagram", handle="@shop",
                          credentials="tok-ig")
        result = InstagramAdapter(http).post(
            account, "hi", media_paths=["https://cdn.example.com/x.jpg"])
        assert result.ok is True


# ── (a) Facebook adapter ─────────────────────────────────────────────


class TestFacebookAdapter:
    def test_text_post(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("POST", "/555/feed",
                   FakeResponse(200, {"id": "555_100"}))
        result = FacebookAdapter(http).post(
            _fb_account(), "New arrivals are in!")
        assert result.ok is True
        assert result.external_id == "555_100"
        assert result.url == "https://www.facebook.com/555_100"

    def test_single_photo(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("POST", "/555/photos",
                   FakeResponse(200, {"id": "555_101"}))
        result = FacebookAdapter(http).post(
            _fb_account(), "New drop",
            media_paths=["https://cdn.example.com/dress.jpg"])
        assert result.ok is True
        assert result.metrics["media_attached"] == 1
        assert http.calls[0][2]["caption"] == "New drop"

    def test_multi_photo_posts_one_feed_post(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("POST", "/555/photos",
                   FakeResponse(200, {"id": "photo-1"}))
        http.route("POST", "/555/feed",
                   FakeResponse(200, {"id": "555_102"}))
        result = FacebookAdapter(http).post(
            _fb_account(), "The collection",
            media_paths=["https://cdn.example.com/a.jpg",
                         "https://cdn.example.com/b.jpg"])
        assert result.ok is True
        assert result.metrics["media_attached"] == 2
        feed = next(c for c in http.calls
                    if c[0] == "POST"
                    and c[1].split("?")[0].endswith("/555/feed"))
        assert len(feed[2]["attached_media"]) == 2
        assert feed[2]["message"] == "The collection"

    def test_local_file_is_refused(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        result = FacebookAdapter(FakeHttp()).post(
            _fb_account(), "hi", media_paths=["/tmp/dress.jpg"])
        assert result.ok is False
        assert "public URL" in result.error

    def test_reply_threads_onto_the_comment(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("POST", "/c-7/comments",
                   FakeResponse(200, {"id": "c-8"}))
        result = FacebookAdapter(http).post(
            _fb_account(), "Thanks for asking!",
            reply_to="c-7")
        assert result.ok is True
        assert result.external_id == "c-8"

    def test_read_engagement_and_metrics(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("GET", "/555_100/comments", FakeResponse(200, {"data": [
            {"id": "c-1", "message": "Price please?",
             "from": {"name": "Ada"},
             "created_time": "2026-11-09T10:00:00+00:00"},
        ]}))
        http.route("GET", "/555_100", FakeResponse(200, {
            "likes": {"summary": {"total_count": 12}},
            "comments": {"summary": {"total_count": 4}},
            "shares": {"count": 2}}))
        items = FacebookAdapter(http).read_engagement(
            _fb_account(), "555_100")
        assert len(items) == 1
        assert items[0]["text"] == "Price please?"
        assert items[0]["kind"] == "comment"
        assert FacebookAdapter(http).metrics(
            _fb_account(), "555_100") == {"likes": 12, "comments": 4,
                                          "shares": 2}

    def test_dm_read_and_send(self):
        from nomorals.social.adapters.facebook import FacebookAdapter

        http = FakeHttp()
        http.route("GET", "/555/conversations", FakeResponse(200, {
            "data": [{
                "id": "conv-fb",
                "participants": {"data": [{"id": "555"},
                                          {"id": "cust-5"}]},
                "messages": {"data": [
                    {"id": "m-1", "message": "Do you deliver to Abuja?",
                     "from": {"id": "cust-5", "name": "Ada"},
                     "created_time": "2026-11-09T10:00:00+00:00"},
                ]},
            }]
        }))
        items = FacebookAdapter(http).read_direct_messages(_fb_account())
        assert len(items) == 1
        assert items[0]["dm_conversation_id"] == "conv-fb"
        http.route("GET", "/conv-fb", FakeResponse(200, {
            "participants": {"data": [{"id": "555"}, {"id": "cust-5"}]}}))
        http.route("POST", "/555/messages",
                   FakeResponse(200, {"message_id": "m-9"}))
        result = FacebookAdapter(http).send_direct_message(
            _fb_account(), "conv-fb", "Yes, we deliver to Abuja.")
        assert result.ok is True
        assert result.external_id == "m-9"


# ── (a) Threads adapter ──────────────────────────────────────────────


class TestThreadsAdapter:
    def test_text_post(self):
        from nomorals.social.adapters.threads import ThreadsAdapter

        http = FakeHttp()
        http.route("POST", "/12345/threads",
                   FakeResponse(200, {"id": "creation-1"}))
        http.route("POST", "/12345/threads_publish",
                   FakeResponse(200, {"id": "thread-1"}))
        http.route("GET", "/thread-1", FakeResponse(200, {
            "permalink": "https://www.threads.net/t/thread-1"}))
        result = ThreadsAdapter(http).post(_th_account(), "Morning!")
        assert result.ok is True
        assert result.external_id == "thread-1"
        assert result.url == "https://www.threads.net/t/thread-1"
        container = next(c for c in http.calls
                         if c[0] == "POST" and "/threads_publish" not in c[1])
        assert container[2]["media_type"] == "TEXT"
        assert container[2]["text"] == "Morning!"

    def test_image_post_and_reply(self):
        from nomorals.social.adapters.threads import ThreadsAdapter

        http = FakeHttp()
        http.route("POST", "/12345/threads",
                   FakeResponse(200, {"id": "creation-2"}))
        http.route("POST", "/12345/threads_publish",
                   FakeResponse(200, {"id": "thread-2"}))
        result = ThreadsAdapter(http).post(
            _th_account(), "Look at this",
            media_paths=["https://cdn.example.com/dress.jpg"],
            reply_to="thread-0")
        assert result.ok is True
        container = next(c for c in http.calls
                         if c[0] == "POST" and "/threads_publish" not in c[1])
        assert container[2]["media_type"] == "IMAGE"
        assert container[2]["image_url"] == "https://cdn.example.com/dress.jpg"
        assert container[2]["reply_to_id"] == "thread-0"
        assert result.metrics["media_attached"] == 1

    def test_carousel_posts_children_first(self):
        from nomorals.social.adapters.threads import ThreadsAdapter

        http = FakeHttp()
        http.route("POST", "/12345/threads",
                   FakeResponse(200, {"id": "child-1"}))
        http.route("POST", "/12345/threads_publish",
                   FakeResponse(200, {"id": "thread-3"}))
        result = ThreadsAdapter(http).post(
            _th_account(), "The drop",
            media_paths=["https://cdn.example.com/a.jpg",
                         "https://cdn.example.com/b.jpg"])
        assert result.ok is True
        assert result.metrics["media_attached"] == 2
        parent = [c for c in http.calls
                  if c[0] == "POST" and "/threads_publish" not in c[1]][-1]
        assert parent[2]["media_type"] == "CAROUSEL"
        assert len(parent[2]["children"]) == 2

    def test_local_file_is_refused(self):
        from nomorals.social.adapters.threads import ThreadsAdapter

        result = ThreadsAdapter(FakeHttp()).post(
            _th_account(), "hi", media_paths=["/tmp/x.jpg"])
        assert result.ok is False
        assert "public URL" in result.error

    def test_read_engagement_and_metrics(self):
        from nomorals.social.adapters.threads import ThreadsAdapter

        http = FakeHttp()
        http.route("GET", "/thread-1/replies", FakeResponse(200, {"data": [
            {"id": "r-1", "text": "Love this", "username": "ada",
             "timestamp": "2026-11-09T10:00:00+00:00"},
        ]}))
        http.route("GET", "/thread-1/insights", FakeResponse(200, {"data": [
            {"name": "views", "values": [{"value": 1000}]},
            {"name": "likes", "values": [{"value": 55}]},
            {"name": "replies", "values": [{"value": 6}]},
            {"name": "reposts", "values": [{"value": 2}]},
            {"name": "quotes", "values": [{"value": 1}]},
        ]}))
        items = ThreadsAdapter(http).read_engagement(_th_account(), "thread-1")
        assert len(items) == 1
        assert items[0]["kind"] == "reply"
        assert ThreadsAdapter(http).metrics(
            _th_account(), "thread-1") == {
            "views": 1000, "likes": 55, "replies": 6,
            "reposts": 2, "quotes": 1}

    def test_no_dm_route(self):
        """Threads has no public DM API — DMs ride the browser
        rung, and the DM poll gates (not fails) where that rung
        cannot run."""
        from nomorals.social.adapters.threads import ThreadsAdapter
        from nomorals.social.base import PlatformAdapter

        assert (type(ThreadsAdapter()).read_direct_messages
                is not PlatformAdapter.read_direct_messages)
        assert callable(ThreadsAdapter().dm_engagement_gate)


# ── (a) registration + failure isolation ─────────────────────────────


class TestRegistration:
    def test_builtins_register_the_new_platforms(self):
        db = _db()
        manager = _manager(db, {})
        manager.register_builtins()
        assert {"instagram", "facebook", "threads"} <= set(manager.adapters)
        assert manager.adapters["instagram"].max_chars == 2200
        assert manager.adapters["facebook"].max_chars == 63206
        assert manager.adapters["threads"].max_chars == 500
        assert manager.adapters["instagram"].supports_reply is True
        assert manager.adapters["facebook"].supports_reply is True
        assert manager.adapters["threads"].supports_reply is True

    def test_one_platform_failing_does_not_stop_the_others(self):
        from nomorals.social.adapters.facebook import FacebookAdapter
        from nomorals.social.adapters.instagram import InstagramAdapter

        db = _db()
        ig_http = FakeHttp()
        ig_http.route("POST", "/1784140000/media",
                      FakeResponse(200, {"id": "creation-1"}))
        ig_http.route("POST", "/1784140000/media_publish",
                      FakeResponse(200, {"id": "media-1"}))
        fb_http = FakeHttp()
        fb_http.route("POST", "/555/feed",
                      FakeResponse(403, {"error": {"message": "forbidden",
                                                   "code": 200}}))
        manager = _manager(db, {
            "instagram": InstagramAdapter(ig_http),
            "facebook": FacebookAdapter(fb_http),
        })
        ig = manager.connect("instagram", "@shop", credentials="tok",
                             metadata={"ig_user_id": "1784140000"})
        fb = manager.connect("facebook", "Shop Page", credentials="tok",
                             metadata={"page_id": "555"})
        outcome = manager.publish(
            "New drop",
            platforms=["instagram", "facebook"],
            media_paths=["https://cdn.example.com/dress.jpg"],
            parallel=False)
        assert len(outcome.posted) == 1
        assert outcome.posted[0].platform == "instagram"
        assert len(outcome.failed) == 1
        assert outcome.failed[0].platform == "facebook"


# ── (b) engagement: comments + DMs → inbox, replies, triage ─────────


def _engagement_manager(tmp_path):
    """Manager with all three adapters over scripted HTTP + accounts."""
    from nomorals.social.adapters.facebook import FacebookAdapter
    from nomorals.social.adapters.instagram import InstagramAdapter
    from nomorals.social.adapters.threads import ThreadsAdapter

    db = _db()
    ig_http = FakeHttp()
    ig_http.route("GET", "/media-1/comments", FakeResponse(200, {"data": [
        {"id": "c-1", "text": "Do you have this in blue?",
         "username": "ada", "timestamp": "2026-11-09T10:00:00+00:00"},
    ]}))
    ig_http.route("POST", "/c-1/replies",
                  FakeResponse(200, {"id": "r-1"}))
    ig_http.route("GET", "/1784140000/conversations", FakeResponse(200, {
        "data": [{
            "id": "conv-1",
            "participants": {"data": [{"id": "1784140000"},
                                      {"id": "cust-9"}]},
            "messages": {"data": [
                {"id": "m-1", "message": "Is this in stock?",
                 "from": {"id": "cust-9", "username": "ada"},
                 "created_time": "2026-11-09T10:00:00+00:00"},
            ]},
        }]
    }))
    fb_http = FakeHttp()
    fb_http.route("GET", "/555_100/comments", FakeResponse(200, {"data": [
        {"id": "c-2", "message": "Price please?",
         "from": {"name": "Ada"},
         "created_time": "2026-11-09T10:00:00+00:00"},
    ]}))
    fb_http.route("GET", "/555/conversations", FakeResponse(200, {
        "data": [{
            "id": "conv-fb",
            "participants": {"data": [{"id": "555"},
                                      {"id": "cust-5"}]},
            "messages": {"data": [
                {"id": "m-2", "message": "Do you deliver to Abuja?",
                 "from": {"id": "cust-5", "name": "Ada"},
                 "created_time": "2026-11-09T10:00:00+00:00"},
            ]},
        }]
    }))
    th_http = FakeHttp()
    th_http.route("GET", "/thread-1/replies", FakeResponse(200, {"data": [
        {"id": "r-9", "text": "Love this", "username": "ada",
         "timestamp": "2026-11-09T10:00:00+00:00"},
    ]}))
    manager = _manager(db, {
        "instagram": InstagramAdapter(ig_http),
        "facebook": FacebookAdapter(fb_http),
        "threads": ThreadsAdapter(th_http),
    })
    ig = manager.connect("instagram", "@shop", credentials="tok",
                         metadata={"ig_user_id": "1784140000"})
    fb = manager.connect("facebook", "Shop Page", credentials="tok",
                         metadata={"page_id": "555"})
    th = manager.connect("threads", "@shop", credentials="tok",
                         metadata={"threads_user_id": "12345"})
    _seed_post(manager, ig, external_id="media-1", platform="instagram")
    _seed_post(manager, fb, external_id="555_100", platform="facebook")
    _seed_post(manager, th, external_id="thread-1", platform="threads")
    return manager, EngagementStore(db), (ig_http, fb_http, th_http)


class TestEngagementPoll:
    def test_poll_ingests_comments_and_dms(self, tmp_path):
        manager, store, _https = _engagement_manager(tmp_path)
        report = poll_engagement(manager, now=NOW, feed_outcomes=False)
        assert report["new_items"] == 5  # 3 comments + 2 DMs
        assert report["dm_new"] == 2
        assert report["failed"] == 0
        assert report["dm_failed"] == 0
        assert report["unavailable"] == 0
        items = store.items()
        kinds = sorted((i["platform"], i["kind"]) for i in items)
        assert kinds == [("facebook", "comment"), ("facebook", "dm"),
                         ("instagram", "comment"), ("instagram", "dm"),
                         ("threads", "reply")]
        dm = next(i for i in items if i["kind"] == "dm"
                  and i["platform"] == "instagram")
        assert dm["post_external_id"] == "conv-1"  # the conversation id
        assert dm["post_id"] == ""

    def test_poll_dedups_across_runs(self, tmp_path):
        manager, store, _https = _engagement_manager(tmp_path)
        first = poll_engagement(manager, now=NOW, feed_outcomes=False)
        second = poll_engagement(manager, now=NOW, feed_outcomes=False)
        assert first["new_items"] == 5
        assert second["new_items"] == 0
        assert second["duplicates"] == 5

    def test_dm_failure_is_named_not_silent(self, tmp_path):
        manager, store, (ig_http, _fb, _th) = _engagement_manager(tmp_path)
        ig_http.routes = [
            r for r in ig_http.routes
            if "/conversations" not in r[1]]
        ig_http.route("GET", "/1784140000/conversations",
                      FakeResponse(403, {"error": {
                          "message": "missing instagram_manage_messages",
                          "code": 200}}))
        report = poll_engagement(manager, now=NOW, feed_outcomes=False)
        assert report["dm_failed"] == 1
        assert report["dm_failures"][0]["platform"] == "instagram"
        # The comment read still landed; the DM failure did not sink it.
        assert report["new_items"] == 4

    def test_triage_escalation_applies_to_new_platforms(self, tmp_path):
        manager, store, _https = _engagement_manager(tmp_path)
        poll_engagement(manager, now=NOW, feed_outcomes=False)
        # The post row behind the IG comment is gone from the ledger:
        # that item escalates to the owner on the next poll.
        ig_row = next(r for r in manager.db.query(
            "SELECT * FROM social_posts WHERE platform = 'instagram'"))
        manager.posts.delete(ig_row["id"])
        report = poll_engagement(manager, now=NOW, feed_outcomes=False)
        assert report["escalated"] == 1
        escalated = store.items(states=(STATE_NEEDS_OWNER,))
        assert len(escalated) == 1
        assert escalated[0]["platform"] == "instagram"
        assert escalated[0]["kind"] == "comment"
        # DM items have no post row by design — never escalated here.
        assert all(i["kind"] != "dm" for i in escalated)


class TestDraftReply:
    def test_ig_reply_threads_onto_the_comment_id(self, tmp_path):
        from nomorals.social.drafts import handle_draft_callback

        manager, store, (ig_http, _fb, _th) = _engagement_manager(tmp_path)
        poll_engagement(manager, now=NOW, feed_outcomes=False)
        item = next(i for i in store.items()
                    if i["platform"] == "instagram"
                    and i["kind"] == "comment")
        queue = _queue(tmp_path)
        result = draft_reply(store, queue, item["id"],
                             adapters=manager.adapters)
        assert result["ok"] is True
        assert result["reply_native"] is True
        draft = queue.get(result["draft_id"])
        assert draft.metadata["reply_to"] == "c-1"  # the comment, not the post
        reply = handle_draft_callback(
            queue, f"draft:post:{result['draft_id']}", manager=manager)
        assert reply == "posted to 1 platform(s)."
        assert any(c[0] == "POST" and "/c-1/replies" in c[1]
                   for c in ig_http.calls)
        assert store.get(item["id"])["state"] == STATE_REPLIED

    def test_dm_reply_drafts_a_dm_and_sends_it(self, tmp_path):
        from nomorals.social.drafts import handle_draft_callback

        manager, store, (ig_http, _fb, _th) = _engagement_manager(tmp_path)
        poll_engagement(manager, now=NOW, feed_outcomes=False)
        item = next(i for i in store.items()
                    if i["platform"] == "instagram" and i["kind"] == "dm")
        queue = _queue(tmp_path)
        result = draft_reply(store, queue, item["id"],
                             adapters=manager.adapters)
        assert result["ok"] is True
        draft = queue.get(result["draft_id"])
        assert "reply_to" not in draft.metadata  # never a feed post
        assert draft.metadata["dm_conversation_id"] == "conv-1"
        assert "direct message" in draft.metadata["reply_note"]
        ig_http.route("GET", "/conv-1", FakeResponse(200, {
            "participants": {"data": [{"id": "1784140000"},
                                      {"id": "cust-9"}]}}))
        ig_http.route("POST", "/1784140000/messages",
                      FakeResponse(200, {"message_id": "m-9"}))
        reply = handle_draft_callback(
            queue, f"draft:post:{result['draft_id']}", manager=manager)
        assert reply == "posted to 1 platform(s)."
        send = next(c for c in ig_http.calls
                    if c[0] == "POST" and "/messages" in c[1])
        assert send[2]["recipient"] == {"id": "cust-9"}
        after = store.get(item["id"])
        assert after["state"] == STATE_REPLIED
        assert after["reply_post_external_id"] == "m-9"

    def test_threads_reply_threads_onto_the_post(self, tmp_path):
        manager, store, _https = _engagement_manager(tmp_path)
        poll_engagement(manager, now=NOW, feed_outcomes=False)
        item = next(i for i in store.items()
                    if i["platform"] == "threads")
        queue = _queue(tmp_path)
        result = draft_reply(store, queue, item["id"],
                             adapters=manager.adapters)
        assert result["reply_native"] is True
        draft = queue.get(result["draft_id"])
        assert draft.metadata["reply_to"] == "thread-1"


# ── (c) optimal windows: real per-platform metrics ───────────────────


class TestOptimalWindows:
    def _seed(self, manager, account, platform, days_hours, likes):
        for day, hour in days_hours:
            ts = datetime(2026, 10, day, hour, 0).timestamp()
            _seed_post(manager, account, external_id=f"{platform}-{day}-{hour}",
                       posted_at=ts, platform=platform,
                       metrics={"likes": likes})

    def test_windows_come_from_each_platforms_own_data(self):
        db = _db()
        manager = _manager(db, {})
        ig = manager.connect("instagram", "@shop")
        fb = manager.connect("facebook", "Shop Page")
        # Instagram: Tuesdays 18:00 are hot (three Tuesdays in October).
        self._seed(manager, ig, "instagram",
                   [(13, 18), (20, 18), (27, 18)], likes=50)
        # Facebook: one quiet post, Thursdays 09:00.
        self._seed(manager, fb, "facebook", [(15, 9)], likes=1)
        # An X post with huge numbers must NOT leak into IG's windows.
        x = manager.connect("x", "@shop")
        self._seed(manager, x, "x", [(14, 3)], likes=10000)

        ig_windows, ig_data = optimal_windows(
            db, days=90, n=1, now=NOW_DT, platform="instagram")
        assert ig_data is True
        assert ig_windows == [datetime(2026, 11, 10, 18, 0)]  # next Tue 18:00

        fb_windows, fb_data = optimal_windows(
            db, days=90, n=1, now=NOW_DT, platform="facebook")
        assert fb_data is True
        assert fb_windows == [datetime(2026, 11, 12, 9, 0)]  # next Thu 09:00

        x_windows, x_data = optimal_windows(
            db, days=90, n=1, now=NOW_DT, platform="x")
        assert x_data is True
        assert x_windows == [datetime(2026, 11, 11, 3, 0)]  # next Wed 03:00

    def test_no_data_for_a_platform_is_the_honest_fallback(self):
        from nomorals.social.content_pipeline import FALLBACK_WINDOWS

        db = _db()
        manager = _manager(db, {})
        ig = manager.connect("instagram", "@shop")
        self._seed(manager, ig, "instagram", [(13, 18)], likes=50)
        windows, from_data = optimal_windows(
            db, days=90, n=2, now=NOW_DT, platform="threads")
        assert from_data is False
        assert [(w.weekday(), w.hour) for w in windows] == \
            [(dow, hour) for dow, hour in FALLBACK_WINDOWS[:2]]

    def test_metrics_refresh_feeds_windows_with_real_numbers(self):
        """The measurement spine + the new metrics() = windows move:
        a Threads post whose real insights are large outranks its
        publish-time numbers."""
        from nomorals.social.adapters.threads import ThreadsAdapter
        from nomorals.social.metrics import refresh_post_metrics

        th_http = FakeHttp()
        th_http.route("GET", "/thread-1/insights", FakeResponse(200, {
            "data": [
                {"name": "views", "values": [{"value": 10}]},
                {"name": "likes", "values": [{"value": 1}]},
            ]}))
        th_http.route("GET", "/thread-2/insights", FakeResponse(200, {
            "data": [
                {"name": "views", "values": [{"value": 5000}]},
                {"name": "likes", "values": [{"value": 200}]},
            ]}))
        db = _db()
        manager = _manager(db, {"threads": ThreadsAdapter(th_http)})
        th = manager.connect("threads", "@shop", credentials="tok",
                             metadata={"threads_user_id": "12345"})
        # Slot A: Tue 09:00, publish-time likes 5. Slot B: Thu 21:00,
        # publish-time likes 0 — but real insights for B are huge.
        ts_a = datetime(2026, 10, 13, 9, 0).timestamp()
        _seed_post(manager, th, external_id="thread-1", posted_at=ts_a,
                   platform="threads", metrics={"likes": 5})
        ts_b = datetime(2026, 10, 15, 21, 0).timestamp()
        _seed_post(manager, th, external_id="thread-2", posted_at=ts_b,
                   platform="threads", metrics={})
        before, from_data = optimal_windows(
            db, days=90, n=1, now=NOW_DT, platform="threads")
        assert from_data is True
        assert before == [datetime(2026, 11, 10, 9, 0)]
        from nomorals.marketing.briefs import BriefStore

        report = refresh_post_metrics(
            manager, now=NOW, brief_store=BriefStore(db_path=":memory:"))
        assert report["refreshed"] == 2
        after, from_data = optimal_windows(
            db, days=90, n=1, now=NOW_DT, platform="threads")
        assert from_data is True
        assert after == [datetime(2026, 11, 12, 21, 0)]
        assert after != before
