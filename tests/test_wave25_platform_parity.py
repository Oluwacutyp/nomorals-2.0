"""Wave 25 builder C: platform feature-parity audit organ.

Isolated: synthetic trees for evidence verification, no network,
no adapter imports beyond the organ itself.
"""
from __future__ import annotations

import json
import re

from nomorals.tech_radar.models import SignalKind
from nomorals.tech_radar.platform_parity import (
    CATALOG,
    Feature,
    ParityStatus,
    PlatformParityProducer,
    audit,
    catalog,
    catalog_dict,
    counts,
    gap_report,
    main,
    render_markdown,
    signals_for_gaps,
    verify_evidence,
)

PLATFORMS = {"whatsapp", "telegram", "discord"}


def test_catalog_integrity():
    ids = [r.id for r in CATALOG]
    assert len(ids) == len(set(ids)), "duplicate feature ids"
    assert len(CATALOG) >= 150
    for r in CATALOG:
        assert r.platform in PLATFORMS
        assert r.id.startswith({"whatsapp": "wa.", "telegram": "tg.",
                                "discord": "dc."}[r.platform])
        assert r.feature and r.routes and r.benchmark
        assert r.evidence and r.remedy and r.probe
        re.compile(r.probe)  # probe is a valid regex
        assert r.files(), "every row names probe files"
        if r.status is ParityStatus.GAP:
            assert "none found" in r.evidence, r.id
        if r.status is ParityStatus.IMPLEMENTED:
            assert ".py" in r.evidence, r.id


def test_task_named_features_present():
    ids = {r.id for r in CATALOG}
    for required in (
            "wa.status_2x", "wa.sticker_reactions",
            "wa.sticker_annotations", "wa.channels", "wa.communities",
            "wa.polls", "wa.view_once_send", "wa.edits", "wa.reactions",
            "wa.list_messages", "wa.buttons", "wa.business_catalog",
            "wa.business_labels", "wa.broadcast_lists",
            "wa.disappearing", "wa.pinned", "wa.starred",
            "wa.voice_speed", "wa.voice_transcription",
            "tg.forum_topics", "tg.stories", "tg.mini_apps",
            "tg.channels", "tg.polls_quiz", "tg.edits", "tg.reactions",
            "dc.slash_commands", "dc.components", "dc.threads",
            "dc.forum_channels", "dc.polls", "dc.reactions"):
        assert required in ids, required
    # wave25: every platform carried real gaps.  Waves 26/32/33
    # lifted them all to partial, so gap is now empty — but every
    # platform still carries open partial rows, not a victory lap
    # (partial = code-side only, live proof owed).
    for platform in PLATFORMS:
        assert catalog(platform, "gap") == (), platform
        assert catalog(platform, "partial"), platform


def test_counts_and_filters():
    c = counts()
    assert c["total"] == len(CATALOG)
    assert sum(c["by_status"].values()) == c["total"]
    for platform, per in c["by_platform"].items():
        assert sum(per.values()) == len(catalog(platform))
    assert all(r.platform == "discord" for r in catalog("discord"))
    assert all(r.status is ParityStatus.GAP
               for r in catalog(status="gap"))
    assert catalog("whatsapp", "implemented")


def test_catalog_dict_machine_readable():
    # wave33: no gap rows remain; partial rows carry the shape
    payload = catalog_dict("telegram", "partial")
    json.dumps(payload)  # serializable
    assert payload["counts"]["total"] == len(payload["features"])
    row = payload["features"][0]
    for key in ("id", "platform", "feature", "routes", "benchmark",
                "status", "evidence", "remedy", "probe",
                "probe_files", "priority"):
        assert key in row


def test_gap_report_priority_ordered_and_honest():
    report = gap_report()
    assert report["open"]
    assert all(r["status"] != "implemented" for r in report["open"])
    priorities = [r["priority"] for r in report["open"]]
    assert priorities == sorted(priorities, reverse=True)
    assert all(r["remedy"] for r in report["open"])
    md = render_markdown(report)
    assert "gap report" in md and "grep-based" in md
    assert "wa.status_2x" in md


def test_signals_for_gaps_radar_shape():
    signals = signals_for_gaps(now=123.0)
    assert signals
    assert all(s.kind is SignalKind.PLATFORM for s in signals)
    assert all(s.source == "producer:platform_parity_audit"
               for s in signals)
    assert all(s.external_id.startswith("parity-audit:")
               for s in signals)
    assert all(s.discovered_at == 123.0 for s in signals)
    # stable dedupe identity across runs (ledger-safe)
    again = signals_for_gaps(now=999.0)
    assert [s.id for s in signals] == [s.id for s in again]
    # implemented rows never emit; limit respected
    impl_ids = {r.id for r in catalog(status="implemented")}
    assert not impl_ids & {s.external_id.split(":", 1)[1]
                           for s in signals}
    assert len(signals_for_gaps(now=0, limit=3)) == 3
    # wave33: gap rows are gone, so gap-only signals are empty;
    # partial rows still emit radar signals with their status
    assert signals_for_gaps(now=0, statuses=(ParityStatus.GAP,)) == []
    partial_only = signals_for_gaps(
        now=0, statuses=(ParityStatus.PARTIAL,))
    assert partial_only and all(
        dict(s.raw)["parity_status"] == "partial"
        for s in partial_only)


def test_producer_duck_typed_context():
    class Ctx:
        def clock(self):
            return 42.0

        def cap(self, signals):
            return signals[:2]

    producer = PlatformParityProducer()
    signals = producer.produce(Ctx())
    assert len(signals) == 2
    assert producer.last_scan["signals"] == 2
    assert producer.last_scan["counts"]["total"] == len(CATALOG)
    assert producer.produce()  # no ctx still works


def _row(fid, status, probe):
    return Feature(fid, "whatsapp", "f", "routes", "bench",
                   ParityStatus(status), "evidence", "remedy", probe,
                   ("nomorals/social/chat/whatsapp.py",))


def test_verify_evidence_drift_kinds(tmp_path):
    target = tmp_path / "nomorals/social/chat/whatsapp.py"
    target.parent.mkdir(parents=True)
    target.write_text("def send_status(): ...\ndef new_thing(): ...\n")
    rows = [
        _row("wa.ok", "implemented", r"def send_status"),
        _row("wa.rotted", "implemented", r"def vanished"),
        _row("wa.partial_rotted", "partial", r"def also_vanished"),
        _row("wa.still_gap", "gap", r"def never_built"),
        _row("wa.maybe_built", "gap", r"def new_thing"),
        # manual-check statuses never drift-flag either way
        _row("wa.limited", "platform-limited", r"def send_status"),
        _row("wa.unknown", "unverified", r"def vanished"),
    ]
    drift = {(d.feature_id, d.kind)
             for d in verify_evidence(tmp_path, rows)}
    assert drift == {("wa.rotted", "evidence_missing"),
                     ("wa.partial_rotted", "evidence_missing"),
                     ("wa.maybe_built", "gap_probe_present")}


def test_audit_bundles_counts_open_drift_signals(tmp_path):
    result = audit(tmp_path, now=7.0)
    assert result.counts["total"] == len(CATALOG)
    assert result.open_items
    # empty tree: every implemented/partial probe is missing
    assert result.drift
    assert all(d.kind == "evidence_missing" for d in result.drift)
    assert result.signals
    json.dumps(result.to_dict())


def test_cli_json_gaps_signals_verify(tmp_path, capsys):
    # wave33: --status gap is honestly empty; partial carries rows
    assert main(["--json", "--platform", "discord",
                 "--status", "gap"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["features"] == []
    assert main(["--json", "--platform", "discord",
                 "--status", "partial"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["features"]
    assert all(f["platform"] == "discord"
               and f["status"] == "partial"
               for f in payload["features"])

    assert main(["--gaps", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert all(f["status"] != "implemented" for f in payload["open"])

    assert main(["--signals", "--platform", "telegram"]) == 0
    out = capsys.readouterr().out
    assert "sig-" in out and "telegram" in out

    # verify against an empty tree drifts (exit 1), JSON-shaped
    assert main(["--verify-root", str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["drift"]

    assert main([]) == 0
    assert "gap report" in capsys.readouterr().out
