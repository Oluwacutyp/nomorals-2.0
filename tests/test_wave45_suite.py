"""Wave 45 suite queue root fixes (campaign shard1-chunk016/017/018).

Product pins: prompt-listing defaults whose repr carries parens
render bare (hijack_guard's tuple-repr defaults closed the
listing's "(...):" grammar and minted a phantom parameter), and
a corrupt Kaggle cache summary falls back to the default backend
name instead of a swallowed exception (directed E103 scan).
"""
from unittest import mock

from nomorals.tools.registry import _format_params


def test_format_params_paren_default_renders_bare():
    schema = {"parameters": {
        "type": "object",
        "properties": {
            "prefixes": {"type": "any", "default": "()"},
            "actions": {"type": "any", "default": "('write',)"},
            "source": {"type": "string", "default": "agent"},
        },
        "required": [],
    }}
    rendered = _format_params(schema)
    assert rendered == "prefixes, actions, source='agent'", rendered
    assert ")" not in rendered and "(" not in rendered


def test_kaggle_corrupt_cache_summary_falls_back(tmp_path, monkeypatch):
    from nomorals.media.directed import kaggle_gpu

    clip_dir = tmp_path / "key1"
    clip_dir.mkdir()
    (clip_dir / "realistic.mp4").write_bytes(b"clip")
    (clip_dir / "summary.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(kaggle_gpu, "CACHE_ROOT", tmp_path)
    with mock.patch.object(kaggle_gpu, "_ffprobe_ok", return_value=True):
        out = kaggle_gpu._cached("key1")
    assert out is not None and out["ok"] is True
    assert out["i2v_backend"] == "wan-kaggle"
