"""Pass #117 pins: the download_kit failure ledger records every one of
the cluster's 19 silent handlers, with fallbacks held and healthy paths
recording nothing. No deliberate exclusions in this cluster.
"""
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.media import download_kit as dk
from nomorals.media.download_kit_failures import (
    Failure, clear_failures, failure_count, format_failures, recent_failures,
    record_failure,
)
from nomorals.media.source_registry import Licence


@pytest.fixture(autouse=True)
def _clean_ledger():
    clear_failures()
    yield
    clear_failures()


def _sites():
    return [f.site for f in recent_failures(1000)]


# ── ledger basics ─────────────────────────────────────────────────────

def test_ledger_basics_and_format():
    record_failure("matches", ValueError("bad pattern"))
    assert failure_count() == 1
    entries = recent_failures()
    assert len(entries) == 1
    assert entries[0].site == "matches"
    assert entries[0].exc_type == "ValueError"
    assert entries[0].message == "bad pattern"
    assert "matches: ValueError: bad pattern" in format_failures()
    assert isinstance(entries[0], Failure)


def test_ledger_bound_and_count(monkeypatch):
    # Slice 7: the ring cap is opt-in via NM_CORE_FAILURES_MAX_ENTRIES.
    monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "200")
    for i in range(250):
        record_failure(f"site-{i}", RuntimeError("boom"))
    assert failure_count() == 250
    assert len(recent_failures(1000)) == 200  # ring keeps the newest 200
    assert recent_failures(1)[0].site == "site-249"


def test_ledger_unprintable_exc():
    class BadStr(Exception):
        def __str__(self):
            raise RuntimeError("no str for you")

    record_failure("matches", BadStr())
    assert "unprintable" in recent_failures(1)[0].message


def test_format_empty():
    assert format_failures() == "no recorded download_kit failures"


def test_direct_import_surface():
    for fn in (record_failure, recent_failures, failure_count,
               clear_failures, format_failures):
        assert callable(fn)


def test_download_kit_all_unchanged():
    assert set(dk.__all__) == {
        "ExtractorDescriptor", "ExtractorRegistry", "descriptors_for_registry",
        "DEFAULT_EXTRACTORS", "CloudflareState", "CloudflareStateMachine",
        "ResumeReport", "ResumeDownloader", "Preflight", "disk_preflight",
        "IntegrityLedger", "get_or_request_cookie", "store_owner_cookie",
    }


# ── real converted sites ──────────────────────────────────────────────

def test_matches_bad_pattern_recorded():
    desc = dk.ExtractorDescriptor(url_patterns=("[",))
    assert desc.matches("http://example.com/x") is False
    assert _sites() == ["matches"]
    good = dk.ExtractorDescriptor(url_patterns=(r"example\.com",))
    assert good.matches("http://example.com/x") is True
    assert _sites() == ["matches"]  # healthy match records nothing


def test_format_for_bad_label_recorded():
    desc = dk.ExtractorDescriptor(quality_map=((None, "fmt"),))
    assert desc.format_for("audio") == ""
    assert _sites() == ["format_for"]
    good = dk.ExtractorDescriptor(quality_map=(("audio", "bestaudio/best"),))
    assert good.format_for("audio") == "bestaudio/best"
    assert _sites() == ["format_for"]


def _src(**over):
    base = dict(name="Example", domain="example.com",
                url_patterns=(r"example\.com",), auth_needed=False,
                extraction_rule="ytdlp", quality_map=(("audio", "bestaudio"),),
                licence=Licence.UNKNOWN, notes="", downloadable=True)
    base.update(over)
    return SimpleNamespace(**base)


def _raising(msg):
    def _f(*args, **kwargs):
        raise RuntimeError(msg)
    return _f


def test_effective_rule_falls_back_to_seed_and_records():
    reg = SimpleNamespace(all=lambda: [_src()],
                          effective_extraction_rule=_raising("evidence down"))
    out = dk.descriptors_for_registry(reg)
    assert out[0].extraction_rule == "ytdlp"  # seed facts held
    assert _sites() == ["descriptors_for_registry:effective_rule"]


def test_effective_qmap_falls_back_to_seed_and_records():
    reg = SimpleNamespace(all=lambda: [_src(quality_map=())],
                          effective_quality_map=_raising("evidence down"))
    out = dk.descriptors_for_registry(reg)
    assert out[0].quality_map == ()
    assert _sites() == ["descriptors_for_registry:effective_qmap"]


def test_registry_outer_failure_keeps_structural_fallbacks_only():
    reg = SimpleNamespace(all=_raising("registry down"))
    out = dk.descriptors_for_registry(reg)
    assert [d.name for d in out] == ["direct-media", "ytdlp-generic"]
    assert _sites() == ["descriptors_for_registry"]


def test_register_failure_recorded():
    registry = dk.ExtractorRegistry(descriptors=[])
    registry.register(None)  # desc.name raises AttributeError
    assert registry._descs == []
    assert _sites() == ["ExtractorRegistry.register"]


def test_for_url_failure_recorded():
    class RaisingDesc:
        def matches(self, url):
            raise RuntimeError("matcher down")

    registry = dk.ExtractorRegistry(descriptors=[RaisingDesc()])
    assert registry.for_url("http://example.com/x") == []
    assert _sites() == ["ExtractorRegistry.for_url"]


def test_is_cloudflare_challenge_bad_input_recorded():
    assert dk.is_cloudflare_challenge(123) is False
    assert _sites() == ["is_cloudflare_challenge"]
    assert dk.is_cloudflare_challenge("just a moment, verifying") is True
    assert _sites() == ["is_cloudflare_challenge"]


def test_feed_bad_signal_recorded():
    machine = dk.CloudflareStateMachine()
    assert machine.feed(123) is dk.CloudflareState.IDLE
    assert _sites() == ["CloudflareStateMachine.feed"]
    assert machine.feed("challenge") is dk.CloudflareState.CHALLENGE_DETECTED
    assert _sites() == ["CloudflareStateMachine.feed"]


def test_ask_owner_move_failure_recorded(monkeypatch):
    machine = dk.CloudflareStateMachine()
    monkeypatch.setattr(machine, "_move", _raising("move down"))
    assert machine.ask_owner() == ""
    assert _sites() == ["CloudflareStateMachine.ask_owner"]
    fresh = dk.CloudflareStateMachine()
    assert fresh.ask_owner() != ""
    assert _sites() == ["CloudflareStateMachine.ask_owner"]


def test_store_owner_cookie_failure_recorded():
    class RaisingStore:
        def set(self, key, value):
            raise RuntimeError("vault down")

    assert dk.store_owner_cookie(RaisingStore(), "example.com", "abc") is False
    assert _sites() == ["store_owner_cookie"]
    saved = {}

    class DictStore:
        def set(self, key, value):
            saved[key] = value

    assert dk.store_owner_cookie(DictStore(), "example.com", "abc") is True
    assert _sites() == ["store_owner_cookie"]


def test_vault_read_failure_recorded_inner_only():
    class RaisingStore:
        def get(self, key):
            raise RuntimeError("vault down")

    status, _msg = dk.get_or_request_cookie(RaisingStore(), "example.com")
    assert status == "ask"
    assert _sites() == ["get_or_request_cookie:vault_read"]


def test_outer_cookie_failure_recorded_outer_only():
    class StaleStore:
        def get(self, key):
            return {"value": "v", "expires_at": object()}  # float() raises

    status, msg = dk.get_or_request_cookie(StaleStore(), "example.com")
    assert status == "ask"
    assert msg == "paste a fresh cf_clearance cookie value."
    assert _sites() == ["get_or_request_cookie"]


def test_meta_read_failure_forces_restart_and_records(tmp_path):
    dest = tmp_path / "vid.mp4"
    dest.write_bytes(b"partial")
    meta = dest.with_suffix(".mp4.resume.json")
    meta.write_text("{not json", encoding="utf-8")

    def head(url):
        return {"etag": "e1", "last_modified": "lm", "content_length": ""}

    dl = dk.ResumeDownloader(head=head, get_range=lambda u, s, e: b"CHUNK")
    report = dl.download("http://example.com/vid.mp4", dest)
    assert report.ok is True
    assert report.restarted is True  # corrupt meta -> never splice blind
    assert _sites() == ["ResumeDownloader.download:meta_read"]


def test_partial_save_failure_recorded(monkeypatch, tmp_path):
    def head(url):
        return {"etag": "e1", "last_modified": "lm", "content_length": ""}

    def failing_range(url, start, end):
        raise RuntimeError("net down")

    def raise_os(self, data):
        raise OSError("disk down")

    monkeypatch.setattr(Path, "write_bytes", raise_os)
    dl = dk.ResumeDownloader(head=head, get_range=failing_range)
    report = dl.download("http://example.com/vid.mp4", tmp_path / "vid.mp4")
    assert report.error.startswith("fetch failed")
    assert _sites() == ["ResumeDownloader.download:partial_save"]


def test_meta_unlink_failure_recorded(monkeypatch, tmp_path):
    def head(url):
        return {"etag": "e1", "last_modified": "lm", "content_length": "4"}

    def raise_os(self, missing_ok=False):
        raise OSError("unlink down")

    monkeypatch.setattr(Path, "unlink", raise_os)
    dl = dk.ResumeDownloader(head=head, get_range=lambda u, s, e: b"DATA")
    report = dl.download("http://example.com/vid.mp4", tmp_path / "vid.mp4")
    assert report.ok is True  # unlink failure never fails the download
    assert _sites() == ["ResumeDownloader.download:meta_unlink"]


def test_ledger_init_fallback_recorded(tmp_path):
    blocker = tmp_path / "afile"
    blocker.write_text("x", encoding="utf-8")
    ledger = dk.IntegrityLedger(path=blocker / "ledger.jsonl")
    assert ledger.path == Path(tempfile.gettempdir()) / "nomorals-integrity-ledger.jsonl"
    assert _sites() == ["IntegrityLedger.__init__"]
    healthy = dk.IntegrityLedger(path=tmp_path / "sub" / "l.jsonl")
    assert healthy.path == tmp_path / "sub" / "l.jsonl"
    assert _sites() == ["IntegrityLedger.__init__"]


def test_append_failure_recorded(tmp_path):
    ledger = dk.IntegrityLedger(path=tmp_path / "l.jsonl")
    assert ledger.append(url="http://x", sha256="a" * 64, size_bytes=3) is True
    assert _sites() == []
    ledger.path = tmp_path  # a directory: open(..., "a") raises
    assert ledger.append(url="http://x", sha256="a" * 64, size_bytes=3) is False
    assert _sites() == ["IntegrityLedger.append"]


def test_bad_ledger_line_skipped_and_recorded(tmp_path):
    dest = tmp_path / "f.bin"
    dest.write_bytes(b"hello")
    digest = hashlib.sha256(b"hello").hexdigest()
    row = {"url": "http://x", "sha256": digest, "size_bytes": 5,
           "dest": str(dest), "source": "", "ts": 0}
    ledger_file = tmp_path / "led.jsonl"
    ledger_file.write_text("{oops\n" + json.dumps(row) + "\n", encoding="utf-8")
    ledger = dk.IntegrityLedger(path=ledger_file)
    ok, reason = ledger.verify(dest)
    assert ok is True
    assert reason == "hash + size match ledger"
    assert _sites() == ["IntegrityLedger.verify:bad_line"]
    clean_file = tmp_path / "clean.jsonl"
    clean_file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    clean = dk.IntegrityLedger(path=clean_file)
    assert clean.verify(dest)[0] is True
    assert _sites() == ["IntegrityLedger.verify:bad_line"]


def test_subsystem_scan_clean(monkeypatch):
    from nomorals.tools import error_scan as es
    monkeypatch.setattr(es, "_noqa_suppresses", lambda line, rule: False)
    root = Path(__file__).resolve().parent.parent
    report = es.scan([str(root / "nomorals" / "media" / "download_kit.py"),
                      str(root / "nomorals" / "media" / "download_kit_failures.py")])
    assert report.findings == []  # all 19 converted, no deliberate exclusions


# ── slice 5: guarded transport, caps, 206 discipline, .part ──────────

_URL5 = "https://cdn.example.org/song.mp3"

@pytest.fixture(autouse=True)
def _slice5_dns(monkeypatch):
    """cdn.example.org has no DNS; stub only that host, real SSRF
    guard still judges every other URL (127.0.0.1 test)."""
    real = dk.validate_public_url
    monkeypatch.setattr(
        dk, "validate_public_url",
        lambda url, **kw: url if "cdn.example.org" in str(url)
        else real(url, **kw))



def _head5(total=5, etag="e1"):
    def head(url):
        return {"etag": etag, "last_modified": "lm",
                "content_length": str(total) if total else "",
                "accept_ranges": "bytes"}
    return head


def _seed_part(tmp_path, data=b"HEL", *, url=_URL5, total=5, etag="e1"):
    dest = tmp_path / "song.mp3"
    part = tmp_path / "song.mp3.part"
    part.write_bytes(data)
    (tmp_path / "song.mp3.resume.json").write_text(json.dumps(
        {"url": url, "total": total, "etag": etag,
         "last_modified": "lm"}), encoding="utf-8")
    return dest, part


def _range_fake(body=b"HELLO", *, status_for_start=None, calls=None):
    """open_range seam: honest 206 for a resume, 200 fresh."""
    @contextmanager
    def open_range(url, start, end):
        if calls is not None:
            calls.append(start)
        if status_for_start is not None:
            status, headers, chunks = status_for_start(start)
            yield status, headers, iter(chunks)
        elif start:
            yield (206,
                   {"content-range":
                    f"bytes {start}-{len(body) - 1}/{len(body)}"},
                   iter([body[start:]]))
        else:
            yield 200, {}, iter([body])
    return open_range


def test_slice5_206_resume_appends_and_lands_atomically(tmp_path):
    dest, part = _seed_part(tmp_path)
    calls = []
    dl = dk.ResumeDownloader(head=_head5(),
                             open_range=_range_fake(calls=calls))
    report = dl.download(_URL5, dest)
    assert report.ok and report.resumed and not report.restarted
    assert calls == [3]
    assert dest.read_bytes() == b"HELLO"
    assert not part.exists()
    assert not (tmp_path / "song.mp3.resume.json").exists()
    assert report.total_bytes == 5 and not report.total_unknown


def test_slice5_200_after_range_restarts_never_appends(tmp_path):
    dest, _part = _seed_part(tmp_path)
    calls = []

    def ignore_range(start):
        return 200, {}, [b"HELLO"]  # whole body, range ignored

    dl = dk.ResumeDownloader(
        head=_head5(),
        open_range=_range_fake(status_for_start=ignore_range,
                               calls=calls))
    report = dl.download(_URL5, dest)
    assert report.ok and report.restarted and not report.resumed
    assert calls == [3]  # restarted from THIS body, no re-fetch
    assert dest.read_bytes() == b"HELLO"  # not HEL+HELLO splice


def test_slice5_content_range_mismatch_restarts_fresh(tmp_path):
    dest, _part = _seed_part(tmp_path)
    calls = []

    def lying_range(start):
        if start:
            return (206, {"content-range": "bytes 0-4/5"}, [b"HELLO"])
        return 200, {}, [b"HELLO"]

    dl = dk.ResumeDownloader(
        head=_head5(),
        open_range=_range_fake(status_for_start=lying_range,
                               calls=calls))
    report = dl.download(_URL5, dest)
    assert report.ok and report.restarted
    assert calls == [3, 0]
    assert dest.read_bytes() == b"HELLO"


def test_slice5_truncated_vs_total_is_error_then_resumes(tmp_path):
    dest = tmp_path / "song.mp3"

    def short(start):
        return 200, {}, [b"1234"]

    dl = dk.ResumeDownloader(
        head=_head5(total=10),
        open_range=_range_fake(status_for_start=short))
    report = dl.download(_URL5, dest)
    assert not report.ok and report.error_code == "truncated"
    assert not dest.exists()  # dest never holds a partial
    part = tmp_path / "song.mp3.part"
    assert part.read_bytes() == b"1234"
    assert report.part_path == str(part)
    meta = json.loads(
        (tmp_path / "song.mp3.resume.json").read_text())
    assert meta["url"] == _URL5 and meta["total"] == 10
    # The kept partial resumes honestly to the exact file.
    dl2 = dk.ResumeDownloader(
        head=_head5(total=10),
        open_range=_range_fake(body=b"1234567890"))
    report2 = dl2.download(_URL5, dest)
    assert report2.ok and report2.resumed
    assert dest.read_bytes() == b"1234567890"


def test_slice5_over_total_and_unknown_total_named(tmp_path):
    dest = tmp_path / "song.mp3"
    dl = dk.ResumeDownloader(
        head=_head5(total=4),
        open_range=_range_fake(body=b"12345"))
    report = dl.download(_URL5, dest)
    assert not report.ok and report.error_code == "total_mismatch"
    assert not dest.exists()
    dest2 = tmp_path / "other.mp3"
    dl2 = dk.ResumeDownloader(head=_head5(total=0),
                              open_range=_range_fake(body=b"DATA"))
    report2 = dl2.download(_URL5, dest2)
    assert report2.ok and report2.total_unknown
    assert report2.size_bytes == 4 and report2.total_bytes == 0


def test_slice5_meta_url_mismatch_and_old_meta_restart(tmp_path):
    dest, _part = _seed_part(tmp_path, url="https://cdn.example.org/other")
    calls = []
    dl = dk.ResumeDownloader(head=_head5(),
                             open_range=_range_fake(calls=calls))
    report = dl.download(_URL5, dest)
    assert report.ok and report.restarted and calls == [0]
    assert dest.read_bytes() == b"HELLO"
    # Pre-slice-5 meta without a URL is unprovable: restart.
    dest2, _p2 = _seed_part(tmp_path)
    (tmp_path / "song.mp3.resume.json").write_text(json.dumps(
        {"etag": "e1", "last_modified": "lm"}), encoding="utf-8")
    calls2 = []
    dl2 = dk.ResumeDownloader(head=_head5(),
                              open_range=_range_fake(calls=calls2))
    report2 = dl2.download(_URL5, dest2)
    assert report2.ok and report2.restarted and calls2 == [0]


def test_slice5_cap_refused_at_head_and_aborts_during(tmp_path):
    dest = tmp_path / "song.mp3"
    calls = []
    dl = dk.ResumeDownloader(head=_head5(total=100),
                             open_range=_range_fake(calls=calls))
    report = dl.download(_URL5, dest, max_bytes=50)
    assert not report.ok and report.error_code == "size_cap"
    assert calls == []  # refused before the body
    assert not dest.exists()
    assert not (tmp_path / "song.mp3.part").exists()
    # Unknown total: abort during, partial kept at exactly the cap.
    def chunks(start):
        return 200, {}, [b"1234", b"5678", b"9abc"]

    dl2 = dk.ResumeDownloader(
        head=_head5(total=0),
        open_range=_range_fake(status_for_start=chunks))
    report2 = dl2.download(_URL5, dest, max_bytes=6)
    assert not report2.ok and report2.error_code == "size_cap"
    assert (tmp_path / "song.mp3.part").read_bytes() == b"123456"
    assert not dest.exists()
    # A raised cap resumes from the kept partial.
    dl3 = dk.ResumeDownloader(
        head=_head5(total=12),
        open_range=_range_fake(body=b"123456789abc"))
    report3 = dl3.download(_URL5, dest, max_bytes=12)
    assert report3.ok and report3.resumed
    assert dest.read_bytes() == b"123456789abc"
    # Zero is a real cap, not "unlimited".
    dest4 = tmp_path / "zero.mp3"
    dl4 = dk.ResumeDownloader(head=_head5(total=5),
                              open_range=_range_fake())
    assert dl4.download(_URL5, dest4, max_bytes=0).error_code == "size_cap"


def test_slice5_ssrf_refused_before_head(tmp_path):
    head_calls = []

    def head(url):
        head_calls.append(url)
        return _head5()(url)

    dl = dk.ResumeDownloader(head=head, open_range=_range_fake())
    report = dl.download("http://127.0.0.1/admin.mp3",
                         tmp_path / "x.mp3")
    assert not report.ok and report.error_code == "ssrf_block"
    assert head_calls == []


def test_slice5_orphan_cleanup_stale_only_never_recent(tmp_path):
    dest = tmp_path / "song.mp3"
    part = tmp_path / "song.mp3.part"
    meta = tmp_path / "song.mp3.resume.json"
    dl = dk.ResumeDownloader(head=_head5(total=100),
                             open_range=_range_fake())
    # Stale .part with no meta: cleaned even on a cap refusal.
    part.write_bytes(b"orphan")
    old = time.time() - 2 * 24 * 3600
    os.utime(part, (old, old))
    assert dl.download(_URL5, dest, max_bytes=50).error_code == "size_cap"
    assert not part.exists()
    # Recent .part with no meta: cleanup never deletes it.
    part.write_bytes(b"active?")
    assert dl.download(_URL5, dest, max_bytes=50).error_code == "size_cap"
    assert part.read_bytes() == b"active?"
    part.unlink()
    # Stale meta with no .part/dest: cleaned; recent meta kept.
    meta.write_text("{}", encoding="utf-8")
    os.utime(meta, (old, old))
    dl.download(_URL5, dest, max_bytes=50)
    assert not meta.exists()
    meta.write_text("{}", encoding="utf-8")
    dl.download(_URL5, dest, max_bytes=50)
    assert meta.exists()


def test_slice5_failure_keeps_part_dest_absent(tmp_path):
    dest = tmp_path / "song.mp3"

    @contextmanager
    def dying(url, start, end):
        def gen():
            yield b"123"
            raise ConnectionError("reset")
        yield 200, {}, gen()

    dl = dk.ResumeDownloader(head=_head5(total=10), open_range=dying)
    report = dl.download(_URL5, dest)
    assert not report.ok and report.error_code == "fetch_failed"
    assert not dest.exists()
    assert (tmp_path / "song.mp3.part").read_bytes() == b"123"
    assert report.size_bytes == 3


def test_slice5_legacy_dest_partial_migrates_and_resumes(tmp_path):
    dest = tmp_path / "song.mp3"
    dest.write_bytes(b"HEL")
    (tmp_path / "song.mp3.resume.json").write_text(json.dumps(
        {"url": _URL5, "total": 5, "etag": "e1",
         "last_modified": "lm"}), encoding="utf-8")
    calls = []
    dl = dk.ResumeDownloader(head=_head5(),
                             open_range=_range_fake(calls=calls))
    report = dl.download(_URL5, dest)
    assert report.ok and report.resumed and calls == [3]
    assert dest.read_bytes() == b"HELLO"
    assert not (tmp_path / "song.mp3.part").exists()


def test_slice5_default_transport_rides_guarded_client(tmp_path):
    body = b"HELLO"
    seen = {}

    class FakeStream:
        def __init__(self, start):
            self.status = 206 if start else 200
            self.headers = (
                {"content-range": f"bytes {start}-4/5"} if start
                else {})
            self._chunks = [body[start:]]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __iter__(self):
            return iter(self._chunks)

    class FakeClient:
        def head(self, url, headers=None, timeout=None):
            seen["head"] = (url, headers)
            return SimpleNamespace(
                status=200, url=url,
                headers={"content-length": "5", "etag": "e1",
                         "last-modified": "lm",
                         "accept-ranges": "bytes"})

        def open_stream(self, method, url, headers=None,
                        timeout=None, max_bytes=0, chunk_bytes=0):
            seen["open"] = (method, url, headers, max_bytes)
            range_hdr = (headers or {}).get("Range", "")
            start = int(range_hdr.split("=")[1].split("-")[0]) \
                if range_hdr else 0
            return FakeStream(start)

    dest, _part = _seed_part(tmp_path)
    dl = dk.ResumeDownloader(http_client=FakeClient())
    report = dl.download(_URL5, dest, max_bytes=10)
    assert report.ok and report.resumed
    assert dest.read_bytes() == body
    # Guarded client saw the Range and the remaining cap (10 - 3).
    assert seen["open"][2] == {"Range": "bytes=3-"}
    assert seen["open"][3] == 7
