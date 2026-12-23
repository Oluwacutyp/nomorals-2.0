"""i18n department corporation: parallel load/check/batch, catalog
cache invalidation, per-file fail-open, metrics/learning, health,
standalone proof."""

from __future__ import annotations

import os
import time

import pytest

from nomorals.i18n import (
    check_catalogs,
    control_i18n,
    default_translator,
    i18n_health,
    invalidate_catalog_cache,
    learning_stats,
    load_catalogs,
    load_catalogs_cached,
    qa_self_check,
    resolve_workers,
    self_proof,
)
from nomorals.i18n.catalog import catalog_cache_info
from nomorals.i18n.runtime import I18nError, Translator


def test_parallel_load_deterministic_and_cached():
    invalidate_catalog_cache()
    first = load_catalogs_cached()
    hits_before = catalog_cache_info()["hits"]
    second = load_catalogs_cached()
    assert second is first
    assert catalog_cache_info()["hits"] == hits_before + 1
    fresh = load_catalogs(workers=4)
    assert fresh.locales() == first.locales()
    assert fresh.completeness() == first.completeness()


def test_catalog_cache_invalidates_on_change(tmp_path):
    (tmp_path / "en.tsv").write_text("Hello\tHello\n")
    (tmp_path / "fr.tsv").write_text("Hello\tBonjour\n")
    invalidate_catalog_cache()
    first = load_catalogs_cached([tmp_path])
    assert first.catalog("fr").get("Hello").text == "Bonjour"
    time.sleep(0.01)
    (tmp_path / "fr.tsv").write_text("Hello\tSalut\n")
    os.utime(tmp_path / "fr.tsv",
             ns=(time.time_ns() + 1_000_000,) * 2)
    second = load_catalogs_cached([tmp_path])
    assert second is not first
    assert second.catalog("fr").get("Hello").text == "Salut"
    invalidate_catalog_cache()


def test_unreadable_catalog_file_fails_open(tmp_path):
    (tmp_path / "en.tsv").write_text("Hello\tHello\n")
    bad = tmp_path / "fr.tsv"
    bad.write_bytes(b"Hello\t\xff\xfe invalid utf8\n")
    catalogs = load_catalogs([tmp_path])
    assert catalogs.catalog("en") is not None
    assert catalogs.catalog("en").get("Hello").text == "Hello"
    issues = catalogs.all_issues()
    assert any("unreadable" in i.problem for i in issues)


def test_parallel_checker_gate():
    report = check_catalogs(workers=4)
    assert report.ok, report.issues[:5]
    assert report.workers >= 1 and report.elapsed_s >= 0
    assert len(report.locales) >= 10


def test_translate_batch_lanes_and_error_isolation():
    translator = default_translator()
    jobs = [{"key": "Welcome to **{group}**!", "locale": locale,
             "params": {"group": "Lagos"}}
            for locale in ("en", "yo", "fr", "de")]
    jobs.append({"key": "Welcome to **{group}**!", "locale": "en"})
    jobs.append({"locale": "en"})  # no key
    result = translator.translate_batch(jobs, workers=3)
    assert result["count"] == 6
    assert result["ok"] == 4 and result["failed"] == 2
    assert result["results"][1]["served_locale"] == "yo"
    assert result["results"][4]["ok"] is False
    stats = translator.stats()
    assert stats["batches"] >= 1 and stats["lookups"] >= 4


def test_lookup_cache_fallback_and_miss_metrics():
    translator = Translator(load_catalogs_cached())
    tr = translator.translate_detailed(
        "Welcome to **{group}**!", "pt-BR", group="Lagos")
    assert tr.text  # fallback chain serves something truthful
    again = translator.translate_detailed(
        "Welcome to **{group}**!", "pt-BR", group="Abuja")
    assert "Abuja" in again.text  # params not cached, template is
    assert translator.stats()["cache_hits"] >= 1
    miss = translator.translate_detailed("No such key xyzzy", "fr")
    assert miss.source == "source-string"
    assert translator.stats()["source_string_misses"] >= 1
    with pytest.raises(I18nError):
        translator.translate_detailed(
            "Welcome to **{group}**!", "en")
    assert translator.stats()["missing_parameter"] >= 1


def test_control_health_stats_batch_and_learning():
    assert "health" in control_i18n("health")
    assert "stats" in control_i18n("stats")
    batch = control_i18n(
        'batch yo "Welcome to **{group}**!"')
    assert "batch" in batch
    assert "unknown /i18n verb" in control_i18n("frobnicate")
    stats = learning_stats()
    assert stats["local"]["calls"] >= 3
    assert stats["local"]["failures"] >= 1


def test_health_qa_and_proof():
    assert resolve_workers(0, items=500) >= 500
    health = i18n_health()
    assert health["status"] == "ok", health.get("error")
    assert health["checker"]["ok"]
    assert qa_self_check()["ok"]
    proof = self_proof()
    assert proof["ok"] and proof["checker_ok"]
    assert proof["batch"]["jobs"] >= 100
