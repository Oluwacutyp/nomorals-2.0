"""Wave 38 suite: measured-duration LPT weights (the wave-37
chunk-timeout root: a render-heavy file hiding in a light
def-count chunk)."""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def _suite_shards():
    spec = importlib.util.spec_from_file_location(
        "suite_shards_w38", ROOT / "scripts" / "suite_shards.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_duration_weights_parse_and_skip_malformed(tmp_path):
    ss = _suite_shards()
    ledger = tmp_path / "slow_files.json"
    ledger.write_text(json.dumps([
        {"file": "tests/test_music_composer.py", "seconds": 227.4},
        {"file": "tests/test_x.py", "seconds": "slow"},
        {"seconds": 10},
        "junk",
        {"file": "tests/test_y.py", "seconds": -5},
    ]), encoding="utf-8")
    assert ss.load_duration_weights(ledger) == {
        "tests/test_music_composer.py": 228}
    assert ss.load_duration_weights(tmp_path / "absent.json") == {}


def test_measured_weight_dominates_def_count():
    ss = _suite_shards()
    files = ["tests/test_music_composer.py",
             "tests/test_plan_spec.py"]
    plain = ss.build_plan(ROOT, 2, 15, files)
    assert plain.weights["tests/test_music_composer.py"] < 100
    measured = ss.build_plan(
        ROOT, 2, 15, files,
        duration_weights={"tests/test_music_composer.py": 228})
    assert measured.weights["tests/test_music_composer.py"] == 228
    # LPT puts the heavy file alone-ish: its chunk outweighs the
    # other chunk, so the scheduler sees the true cost.
    heavy = [c for c in measured.chunks
             if "tests/test_music_composer.py" in c.files]
    assert heavy and heavy[0].weight >= 228
