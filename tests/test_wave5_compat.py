"""Wave-5 compat department: corporation surface, census, learning.

The compat department (package conversion of the flat module) must
keep every flat-module import working, cover the whole optional-
dependency domain, probe/load with true-label learning (missing =
denied access path, broken = errored), recover caches, fan the
census out on lanes with registry order preserved, and prove
itself standalone.
"""

from __future__ import annotations

import pytest

import nomorals.compat as compat
from nomorals.compat import (
    SPECIALISTS,
    Feature,
    available,
    binaries,
    compat_health,
    detect_optional_dep,
    feature_report,
    feature_version,
    features,
    learning_stats,
    load_optional,
    metrics,
    module_index,
    parallel_map,
    probe_all,
    qa_self_check,
    refresh_caches,
    register_binary,
    register_feature,
    report_as_text,
    require,
    resolve_workers,
    unregister_binary,
    unregister_feature,
    which,
)


def test_flat_module_imports_preserved():
    for name in ("Feature", "FEATURES", "available", "which",
                 "load_optional", "require", "feature_report",
                 "report_as_text", "native_section",
                 "detect_optional_dep"):
        assert hasattr(compat, name), name


def test_specialists_registry_covers_corporation():
    for dept in ("feature_registry", "binary_registry",
                 "probe_pipeline", "loader", "report",
                 "census_lanes", "metrics_learning", "corporation"):
        assert dept in SPECIALISTS
        assert SPECIALISTS[dept]["module"].startswith("nomorals.compat")


def test_registry_covers_optional_domain():
    names = {f.name for f in features()}
    # Original seven plus the rest of the pyproject extras domain.
    for expected in ("numpy", "yt_dlp", "torch", "transformers",
                     "huggingface_hub", "peft", "PIL", "faster_whisper",
                     "pandas", "playwright", "yaml", "pymongo",
                     "telethon", "cryptography", "pytest"):
        assert expected in names, expected
    assert len(features()) >= 40
    assert all(f.install and f.fallback for f in features())
    assert len(binaries()) >= 20
    for binary in ("ffmpeg", "git", "bwrap", "node", "gcc", "ruff"):
        assert binary in binaries()


def test_probe_true_labels():
    assert available("json") is True
    assert available("nomorals_no_such_module_xyz") is False
    assert which("python3") is not None or which("python") is not None
    shared = learning_stats()["shared"]
    assert shared["known"]
    # Missing probes teach as denied (access path), not failures of
    # the department: denied count is tracked separately.
    assert shared["access"]["denied"] >= 1


def test_load_and_require():
    assert load_optional("json") is not None
    assert load_optional("nomorals_no_such_module_xyz") is None
    assert require("json") is not None
    with pytest.raises(RuntimeError, match="pip install"):
        require("nomorals_no_such_module_xyz")
    actions = metrics()["actions"]
    assert actions["load_optional"]["success"] >= 1
    assert actions["require"]["failure"] >= 1


def test_feature_version_and_detect():
    assert feature_version("nomorals_no_such_module_xyz") is None
    detected = detect_optional_dep("numpy")
    assert detected["known"] is True
    assert "available" in detected and "version" in detected
    unknown = detect_optional_dep("nomorals_no_such_module_xyz")
    assert unknown["known"] is False and unknown["available"] is False


def test_feature_report_summary_and_text():
    report = feature_report()
    summary = report["summary"]
    assert summary["features_total"] == len(features())
    assert summary["binaries_total"] == len(binaries())
    assert 0 <= summary["features_present"] <= summary["features_total"]
    assert all("version" in f for f in report["features"])
    text = report_as_text(report)
    assert "optional python packages:" in text
    assert "external binaries:" in text


def test_native_section_shape():
    section = compat.native_section(
        {"built": True, "loaded": True, "mlp": {}, "bpe": {},
         "mem": {}, "compiler": "g++", "version": "1"})
    assert section["kernels"]["vecsim"] == "native"
    assert section["overall"] in ("native", "partial", "pure-python")


def test_owner_registration_and_cache_recovery():
    register_feature(Feature("wave5_probe_json", "json",
                             "test probe", "pip install json",
                             "stdlib json"))
    register_binary("wave5-probe-sh", "test probe binary")
    try:
        assert available("wave5_probe_json") is True
        assert "wave5-probe-sh" in binaries()
        result = refresh_caches()
        assert result["refreshed"] is True
        # After recovery the department re-probes from scratch and
        # still sees the registered feature.
        assert available("wave5_probe_json") is True
    finally:
        assert unregister_feature("wave5_probe_json") is True
        assert unregister_binary("wave5-probe-sh") is True
        refresh_caches()
    assert all(f.name != "wave5_probe_json" for f in features())


def test_module_index_agrees_with_find_spec():
    index, complete = module_index()
    assert "json" in index
    if complete:
        # Every feature verdict from the index must match the
        # authoritative find_spec probe.
        for feature in features():
            top = feature.module.split(".")[0]
            assert (top in index) == available(feature.name), \
                feature.name


def test_probe_all_census_ordered():
    census = probe_all()
    assert [r["name"] for r in census["features"]] == \
        [f.name for f in features()]
    assert [r["name"] for r in census["binaries"]] == \
        list(binaries())
    summary = census["summary"]
    assert summary["features_total"] == len(features())
    for row in census["features"]:
        assert row["available"] == available(row["name"])


def test_parallel_map_order_and_owner_unlimited():
    assert parallel_map(lambda n: n * n, range(50), workers=8) == \
        [n * n for n in range(50)]
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    assert captured[0] == 1 and captured[1]["ok"] is False
    assert resolve_workers(0, items=500) >= 500
    assert resolve_workers(7, items=100) == 7


def test_health_and_qa():
    health = compat_health()
    assert health["department"] == "compat"
    assert health["status"] == "ok"
    assert health["census"]["features_total"] == len(features())
    assert health["lanes"]["owner_override_env"] == "NM_COMPAT_WORKERS"
    qa = qa_self_check()
    assert qa["ok"], qa


def test_standalone_main_doctor_and_report(capsys):
    assert compat.main(["doctor"]) == 0
    assert "qa" in capsys.readouterr().out
    assert compat.main(["report"]) == 0
    assert "optional python packages:" in capsys.readouterr().out


def test_main_module_entry_importable():
    import nomorals.compat.__main__ as entry

    assert callable(entry.main)
