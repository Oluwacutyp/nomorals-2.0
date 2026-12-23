"""Wave 5: vision department REST surface.

Local test client only (APIServer.dispatch): no network, no
credentials.  Native actions run on synthetic images; model actions
run against a fake in-process router.  Capability grants are honored
per route and per image source.
"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from nomorals.api.server import APIServer, Principal
from nomorals.core.policy import CapabilitySet
from nomorals.vision.department import synthetic_image


class _FakeRouter:
    """In-process vision provider double (no network)."""

    def providers(self):
        return [SimpleNamespace(capabilities={"vision"})]

    def describe_image(self, payload, instruction):
        if "Locate" in instruction:
            text = ('{"x": 100, "y": 200, "w": 50, "h": 60, '
                    '"confidence": 0.9}')
        elif "ONLY a JSON" in instruction:
            text = ('{"summary": "a synthetic scene", '
                    '"key_text": "HELLO", '
                    '"notable_elements": ["rectangle"], '
                    '"scene_type": "other"}')
        else:
            text = "a synthetic test image with shapes"
        return SimpleNamespace(
            text=text, provider="fake", model="fake-vision",
            usage=SimpleNamespace(as_dict=lambda: {"tokens": 3}))


@pytest.fixture()
def api():
    context = SimpleNamespace(router=_FakeRouter(), settings=None,
                              tools=None)
    return APIServer(context)


@pytest.fixture()
def img_b64():
    return base64.b64encode(synthetic_image(3)).decode()


def test_routes_registered(api):
    vision = {(m, p) for (m, p) in api._routes
              if p.startswith("/vision")}
    assert len(vision) == 16
    for key in vision:
        assert api._route_docs[key]  # /docs never shows a blank


def test_department_reads(api):
    code, payload = api.dispatch("GET", "/vision", {}, {})
    assert code == 200 and payload["ok"] is True
    assert len(payload["routes"]) == 16

    code, payload = api.dispatch("GET", "/vision/status", {}, {})
    assert code == 200 and payload["department"] == "vision"
    assert payload["registry"]["unowned_capabilities"] == []

    code, payload = api.dispatch("GET", "/vision/doctor", {}, {})
    assert code == 200 and payload["ok"] is True

    code, payload = api.dispatch("GET", "/vision/capabilities", {}, {})
    assert code == 200 and payload["router_vision"] is True
    assert payload["department"]["doctor_ok"] is True

    code, payload = api.dispatch("GET", "/vision/metrics", {}, {})
    assert code == 200 and "metrics" in payload
    assert "learning" in payload


def test_native_actions(api, img_b64):
    code, payload = api.dispatch(
        "POST", "/vision/metadata", {"image_base64": img_b64}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["format"] == "png"
    assert payload["width"] == 320 and payload["height"] == 240

    code, payload = api.dispatch(
        "POST", "/vision/analyze", {"image_base64": img_b64}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["metadata"]["format"] == "png"

    # data: URL intake works too
    code, payload = api.dispatch(
        "POST", "/vision/metadata",
        {"image_base64": f"data:image/png;base64,{img_b64}"}, {})
    assert code == 200 and payload["ok"] is True


def test_batch_parallel_failure_isolation(api, img_b64):
    junk = base64.b64encode(b"not an image").decode()
    code, payload = api.dispatch(
        "POST", "/vision/analyze/batch",
        {"images": [img_b64, {"image_base64": img_b64}, junk]}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["count"] == 3
    assert payload["ok_count"] == 2  # bad image isolated, batch lives

    code, payload = api.dispatch(
        "POST", "/vision/analyze/batch", {"images": []}, {})
    assert payload["ok"] is False


def test_model_actions_with_fake_router(api, img_b64):
    code, payload = api.dispatch(
        "POST", "/vision/describe",
        {"image_base64": img_b64, "prompt": "what is this?"}, {})
    assert code == 200 and payload["ok"] is True
    assert "synthetic" in payload["description"]
    assert payload["provider"] == "fake"

    code, payload = api.dispatch(
        "POST", "/vision/extract", {"image_base64": img_b64}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["summary"] == "a synthetic scene"
    assert payload["key_text"] == "HELLO"

    code, payload = api.dispatch(
        "POST", "/vision/locate",
        {"image_base64": img_b64, "target": "the rectangle"}, {})
    assert code == 200 and payload["found"] is True
    assert payload["x"] == 100 and payload["approximate"] is True

    code, payload = api.dispatch(
        "POST", "/vision/read-text",
        {"image_base64": img_b64, "strategy": "model"}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["method"] in ("vlm", "vlm-ocr-floor")

    code, payload = api.dispatch(
        "POST", "/vision/screen",
        {"image_base64": img_b64, "focus": "shapes"}, {})
    assert code == 200 and payload["analysis"] == "screen"
    assert payload["focus"] == "shapes"


def test_compare_native_and_semantic(api, img_b64):
    other = base64.b64encode(synthetic_image(9)).decode()
    code, payload = api.dispatch(
        "POST", "/vision/compare",
        {"a_image_base64": img_b64, "b_image_base64": img_b64,
         "semantic": False}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["native"]["identical"] is True
    assert payload["semantic"] is False

    code, payload = api.dispatch(
        "POST", "/vision/compare",
        {"a_image_base64": img_b64, "b_image_base64": other,
         "semantic": True}, {})
    assert code == 200 and payload["ok"] is True
    assert payload["native"]["identical"] is False


def test_locate_template_native(api, img_b64):
    template = base64.b64encode(
        synthetic_image(3, size=(64, 48))).decode()
    code, payload = api.dispatch(
        "POST", "/vision/locate",
        {"image_base64": img_b64, "target": "template",
         "template_image_base64": template}, {})
    assert code == 200 and payload["ok"] is True
    assert "found" in payload


def test_honest_errors(api, img_b64):
    code, payload = api.dispatch(
        "POST", "/vision/analyze", {"image_base64": "!!!"}, {})
    assert payload["ok"] is False
    assert "base64" in payload["error"]

    code, payload = api.dispatch("POST", "/vision/analyze", {}, {})
    assert payload["ok"] is False
    assert "exactly one image source" in payload["error"]

    code, payload = api.dispatch(
        "POST", "/vision/locate", {"image_base64": img_b64}, {})
    assert payload["ok"] is False
    assert "target" in payload["error"]

    # Screenshot gate: disabled in settings -> honest refusal.
    code, payload = api.dispatch(
        "POST", "/vision/screenshot", {"confirm": True}, {})
    assert payload["ok"] is False
    assert "allow_screenshot" in payload["error"]

    code, payload = api.dispatch("DELETE", "/vision/status", {}, {})
    assert code == 405


def test_no_router_extract_is_honest_failure(img_b64):
    context = SimpleNamespace(router=None, settings=None, tools=None)
    api = APIServer(context)
    code, payload = api.dispatch(
        "POST", "/vision/extract", {"image_base64": img_b64}, {})
    assert payload["ok"] is False
    assert "no vision-capable model" in payload["error"]


def test_capability_grants_honored(api, img_b64):
    reader = Principal(name="reader",
                       grant=CapabilitySet.of("db.read"))
    code, _ = api.dispatch("GET", "/vision/status", {}, {},
                           principal=reader)
    assert code == 200
    code, payload = api.dispatch(
        "POST", "/vision/analyze", {"image_base64": img_b64}, {},
        principal=reader)
    assert code == 403 and payload["kind"] == "CapabilityDenied"
    code, _ = api.dispatch(
        "POST", "/vision/describe", {"image_base64": img_b64}, {},
        principal=reader)
    assert code == 403

    # fs.read alone: native yes, model no, url no.
    fs_only = Principal(name="fs", grant=CapabilitySet.of("fs.read"))
    code, payload = api.dispatch(
        "POST", "/vision/analyze", {"image_base64": img_b64}, {},
        principal=fs_only)
    assert code == 200 and payload["ok"] is True
    code, _ = api.dispatch(
        "POST", "/vision/describe", {"image_base64": img_b64}, {},
        principal=fs_only)
    assert code == 403
    code, _ = api.dispatch(
        "POST", "/vision/metadata",
        {"url": "https://example.invalid/x.png"}, {},
        principal=fs_only)
    assert code == 403  # url intake needs net.out
