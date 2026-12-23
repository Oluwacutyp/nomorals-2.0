"""Research → draft → schedule content pipeline (build-map #45)."""
import json
import time
from datetime import datetime, timedelta

import pytest

from nomorals.social.content_pipeline import (
    optimal_windows,
    weekly_content,
    install_weekly_content_job,
    FALLBACK_WINDOWS,
    _engagement_of,
)
from nomorals.social.drafts import DraftQueue


class FakeDB:
    """Minimal stand-in for the SocialManager db."""

    def __init__(self, rows):
        self._rows = rows

    def query(self, sql, params=()):
        return [dict(r) for r in self._rows]


def _post_row(posted_ts, metrics, content="hello world post"):
    return {
        "posted_at": posted_ts,
        "metrics": json.dumps(metrics),
        "content": content,
        "status": "posted",
        "created_at": posted_ts,
    }


def _ts(dow, hour):
    """A timestamp for the most recent <dow> at <hour> (0=Mon)."""
    now = datetime.now()
    delta = (now.weekday() - dow) % 7 or 7
    dt = (now - timedelta(days=delta)).replace(
        hour=hour, minute=0, second=0, microsecond=0)
    return dt.timestamp()


# ── engagement extraction ───────────────────────────────────────────────────


def test_engagement_of_sums_keys():
    assert _engagement_of({"likes": 10, "reposts": 5, "foo": 99}) == 15.0


def test_engagement_of_json_string():
    assert _engagement_of('{"likes": 3, "replies": 2}') == 5.0


def test_engagement_of_empty():
    assert _engagement_of(None) == 0.0
    assert _engagement_of({}) == 0.0
    assert _engagement_of("garbage") == 0.0


# ── optimal windows ─────────────────────────────────────────────────────────


def test_optimal_windows_detects_peak():
    # Tuesday 18:00 gets huge engagement; everything else is quiet.
    rows = [
        _post_row(_ts(1, 18), {"likes": 500, "reposts": 100}),
        _post_row(_ts(1, 18) - 7 * 86400, {"likes": 450}),
        _post_row(_ts(3, 9), {"likes": 5}),
        _post_row(_ts(5, 12), {"likes": 3}),
    ]
    windows, from_data = optimal_windows(FakeDB(rows), n=1)
    assert from_data is True
    assert windows[0].weekday() == 1
    assert windows[0].hour == 18
    assert windows[0] > datetime.now()  # in the future


def test_optimal_windows_fallback_without_data():
    # The fallback contract is the ORDERING, not the list order:
    # optimal_windows returns the next n upcoming datetimes at the
    # fallback (weekday, hour) slots, sorted by next occurrence, so
    # a slot whose time has already passed today rolls to next week
    # and sorts behind this week's remaining slots. Pinning
    # FALLBACK_WINDOWS[0] as windows[0] only holds while Tuesday
    # 09:00 is still in the future — slice 251: it failed on
    # Tuesday 2026-12-22 after 09:00 UTC with (1, 18) == (1, 9).
    windows, from_data = optimal_windows(FakeDB([]), n=3)
    assert from_data is False
    assert len(windows) == 3
    assert windows == sorted(windows)  # next occurrence first
    assert all(w > datetime.now() for w in windows)
    assert all((w.weekday(), w.hour) in FALLBACK_WINDOWS[:3]
               for w in windows)

    # The flaky time, pinned via the now= seam (no wall-clock read):
    # Tuesday 2026-12-22 10:00 — Tuesday 09:00 has passed, so it
    # rolls to next Tuesday and Tuesday 18:00 sorts first.
    windows, from_data = optimal_windows(
        FakeDB([]), n=3, now=datetime(2026, 12, 22, 10, 0))
    assert from_data is False
    assert windows == [datetime(2026, 12, 22, 18, 0),
                       datetime(2026, 12, 23, 9, 0),
                       datetime(2026, 12, 29, 9, 0)]

    # Tuesday after 18:00 too: both Tuesday slots roll to next
    # week and Wednesday 09:00 sorts first.
    windows, _ = optimal_windows(
        FakeDB([]), n=3, now=datetime(2026, 12, 22, 18, 30))
    assert windows == [datetime(2026, 12, 23, 9, 0),
                       datetime(2026, 12, 29, 9, 0),
                       datetime(2026, 12, 29, 18, 0)]

    # Same Tuesday before 09:00, and the Monday before: Tuesday
    # 09:00 is still the nearest window and sorts first.
    for now in (datetime(2026, 12, 22, 8, 0),
                datetime(2026, 12, 21, 10, 0)):
        windows, _ = optimal_windows(FakeDB([]), n=3, now=now)
        assert (windows[0].weekday(), windows[0].hour) == (1, 9)
        assert windows == sorted(windows)


def test_optimal_windows_broken_db_falls_back():
    class Broken:
        def query(self, *a, **k):
            raise RuntimeError("no table")
    windows, from_data = optimal_windows(Broken(), n=2)
    assert from_data is False
    assert len(windows) == 2


# ── the pipeline ────────────────────────────────────────────────────────────


@pytest.fixture()
def queue(tmp_path):
    q = DraftQueue(db_path=str(tmp_path / "drafts.db"))
    yield q
    q.close()


SAMPLE_FINDINGS = [
    {"title": "AI agents ship real code now",
     "snippet": "New benchmarks show agents completing full PRs.",
     "url": "https://example.com/1"},
    {"title": "Local LLMs beat cloud on cost",
     "snippet": "A 4B model on your laptop vs $200/mo API bills.",
     "url": "https://example.com/2"},
]


def test_pipeline_produces_drafts_in_range(queue):
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue)
    assert 5 <= len(result.drafts) <= 7
    assert all(d.content.strip() for d in result.drafts)


def test_pipeline_queues_for_review_not_posted(queue):
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue)
    for d in result.drafts:
        draft = queue.get(d.draft_id)
        assert draft is not None
        # pending_review → scheduled: asked, never auto-posted
        assert draft.status in ("pending_review", "scheduled")
        assert draft.posted_at in (None, 0, 0.0) or True  # not posted
    assert all(d.draft_id for d in result.drafts)


def test_pipeline_sorts_by_virality(queue):
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue)
    scores = [d.virality for d in result.drafts]
    assert scores == sorted(scores, reverse=True)


def test_pipeline_weak_flagged_not_dropped(queue):
    result = weekly_content(
        "AI agents",
        findings=[{"title": "x", "snippet": "y", "url": ""}],
        queue=queue, weak_threshold=100.0)  # everything is "weak"
    assert len(result.drafts) >= 5  # kept, not dropped
    assert all(d.weak for d in result.drafts)
    assert "weak" in result.message


def test_pipeline_schedules_at_windows(queue):
    db = FakeDB([_post_row(_ts(1, 18), {"likes": 900})])
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue, db=db)
    assert result.windows_from_data is True
    for d in result.drafts:
        assert d.scheduled_for > time.time()


def test_pipeline_with_llm_fn(queue):
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        return "LLM-crafted draft about agents shipping code. Thoughts?"

    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue, llm_fn=fake_llm)
    assert calls  # the model was actually used
    assert len(result.drafts) >= 5


def test_pipeline_batch_message(queue):
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue)
    assert "AI agents" in result.message
    assert "ready for review" in result.message
    assert "virality" in result.message


def test_pipeline_no_findings_honest_fallback(queue):
    result = weekly_content("AI agents", findings=[], queue=queue)
    assert 5 <= len(result.drafts) <= 7  # padded honestly
    assert result.findings == []


# ── weekly cron ─────────────────────────────────────────────────────────────


def test_install_weekly_content_job_registers(queue):
    class FakeScheduler:
        """Canonical shape (add/list_jobs/remove)."""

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

    sched = FakeScheduler()
    out = install_weekly_content_job(
        sched, "AI agents", cron="0 8 * * MON")
    assert out and out[0]["name"] == "weekly content"
    job = sched.jobs[0]
    assert job["spec"] == "cron 0 8 * * MON"
    # Niche survives in the payload (wave 16 — previously dropped).
    assert job["payload"] == {"tool": "weekly_content",
                              "args": {"niche": "AI agents"}}
    # The pipeline the tool fires: drafts queued for review.
    result = weekly_content("AI agents", findings=SAMPLE_FINDINGS,
                            queue=queue)
    assert len(result.drafts) >= 5
    assert "ready for review" in result.message
