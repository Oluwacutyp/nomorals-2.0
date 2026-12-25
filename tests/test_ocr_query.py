"""Wave 101: ocr_query composition over maker rung."""
from nomorals.tools.ocr import format_ocr_query, ocr_query


def _fn(data, *, language="eng"):
    assert data == b"img"
    return {"text": "hello brave\nnew world today",
            "mean_conf": 91.5, "words": 5,
            "language": language, "method": "tesseract"}


def _empty(data, *, language="eng"):
    return {"text": "", "mean_conf": None, "words": 0,
            "language": language, "method": "tesseract"}


def _down(data, *, language="eng"):
    raise RuntimeError(
        "OCR needs the tesseract binary (apt install "
        "tesseract-ocr)")


def _bad(data, *, language="eng"):
    raise RuntimeError("I couldn't read that file as an image")


def test_read_provenance():
    out = ocr_query("read", image=b"img", ocr_fn=_fn)
    assert out["ok"] and out["words"] == 5
    assert out["method"] == "tesseract" and not out["empty"]
    assert "hello brave" in format_ocr_query(out)


def test_lines_paged_no_repeat():
    p1 = ocr_query("lines", image=b"img", limit=1, ocr_fn=_fn)
    assert p1["count"] == 1 and p1["total"] == 2
    assert p1["has_more"] is True
    p2 = ocr_query("lines", image=b"img", limit=1, offset=1,
                   ocr_fn=_fn)
    assert p2["lines"][0]["text"] == "new world today"
    assert p2["has_more"] is False


def test_words_paged():
    out = ocr_query("words", image=b"img", limit=2, offset=4,
                    ocr_fn=_fn)
    assert out["total"] == 5
    assert out["words"][0]["text"] == "today"


def test_empty_is_named_not_error():
    out = ocr_query("read", image=b"img", ocr_fn=_empty)
    assert out["ok"] and out["empty"] is True
    assert "no text" in format_ocr_query(out)


def test_languages_status_no_network():
    out = ocr_query("languages", limit=3, offset=3)
    assert out["ok"] and out["total"] == 20
    assert out["languages"][0]["code"] == "ibo"
    for action in ("status", "home"):
        assert ocr_query(action)["ok"]


def test_bad_input_before_work():
    for kwargs in ({"action": "nope"},
                   {"action": "read"},
                   {"action": "read", "image": b""},
                   {"action": "read", "image": b"img",
                    "language": "english!"},
                   {"action": "languages", "limit": True},
                   {"action": "languages", "limit": 0},
                   {"action": "languages", "offset": -1}):
        out = ocr_query(ocr_fn=_fn, **kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs
    out = ocr_query("read", image=b"img", ocr_fn=_bad)
    assert out["error_kind"] == "bad_input"


def test_unavailable_named():
    out = ocr_query("read", image=b"img", ocr_fn=_down)
    assert not out["ok"]
    assert out["error_kind"] == "unavailable"
    assert "tesseract" in out["error"]
