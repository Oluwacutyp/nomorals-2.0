"""Caps sweep slice 92: _ENV_MAP entries for the NM_DOCUMENTS_* caps.

Slice 91 left eleven registered ``NM_DOCUMENTS_*`` caps with no
``_ENV_MAP`` entry. All eleven are registered in
:mod:`nomorals.documents.limits` (via ``_resolve``) and resolved live
at call time — ``0`` means unlimited. No coverage test enforced the
``NM_DOCUMENTS_`` prefix: ``test_slice13_keys_in_env_map`` only
covers a fixed prefix list (``NM_GAMES_`` et al.) and
``NM_DOCUMENTS_`` is not in it, so it passed vacuously while the gap
stood. Extending that test's prefix list would change what slice 13
pins (its own knobs), so this slice pins the eleven keys directly
instead, slice-20 style, and proves each knob changes behaviour end
to end.

The ``direct:`` target is ``nomorals/documents/limits.py`` for all
eleven. That is the module that reads the env var: the literal key
strings appear in production code only there (the downstream modules
call the resolvers, never the env var — ``direct_env_consumer``'s own
package scan agrees for every key), and for the package/part caps
there are three behavioural consumers (word, sheets and decks
``ooxml``), so no single consumer module could be named. This
matches the existing precedent for limits-module caps
(``NM_AUDD_*`` -> ``nomorals/connectors/limits.py``,
``NM_GAMES_ARENA_HOUSE_POWER_CAP`` ->
``nomorals/games/limits.py``). The per-key behavioural consumers are
recorded in ``docs/CAPS_SWEEP_SLICE92.md``.

Unlike slice 91's league caps, these resolvers re-resolve at call
time (already proven by ``test_documents_slice12``'s ``patch.dict``
legs), so the in-process legs below are honest end-to-end proof;
the fresh-interpreter leg is belt and braces against any future
import-time caching.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import caps_data

#: key -> (default, area, owner module, protective, _ENV_MAP value)
SLICE92_CAPS = {
    "NM_DOCUMENTS_JSON_MAX_DEPTH": (
        0, "documents", "nomorals.documents.limits", False,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_GROUP_DEPTH": (
        100, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_ITEM_DEPTH": (
        100, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_PACKAGE_BYTES": (
        64 * 1024 * 1024, "documents", "nomorals.documents.limits",
        True, "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_PART_BYTES": (
        32 * 1024 * 1024, "documents", "nomorals.documents.limits",
        True, "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_SHEET_CELLS": (
        1_000_000, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_XML_DEPTH": (
        100, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_MAX_XML_ELEMENTS": (
        500_000, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_OCR_MAX_PAGES": (
        25, "documents", "nomorals.documents.limits", True,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_READ_MAX_CHARS": (
        0, "documents", "nomorals.documents.limits", False,
        "direct:nomorals/documents/limits.py"),
    "NM_DOCUMENTS_XML_MAX_DEPTH": (
        0, "documents", "nomorals.documents.limits", False,
        "direct:nomorals/documents/limits.py"),
}

#: key -> resolver in nomorals.documents.limits
SLICE92_RESOLVERS = {
    "NM_DOCUMENTS_JSON_MAX_DEPTH": "max_json_depth",
    "NM_DOCUMENTS_MAX_GROUP_DEPTH": "max_group_depth",
    "NM_DOCUMENTS_MAX_ITEM_DEPTH": "max_item_depth",
    "NM_DOCUMENTS_MAX_PACKAGE_BYTES": "max_package_bytes",
    "NM_DOCUMENTS_MAX_PART_BYTES": "max_part_bytes",
    "NM_DOCUMENTS_MAX_SHEET_CELLS": "max_sheet_cells",
    "NM_DOCUMENTS_MAX_XML_DEPTH": "max_xml_depth",
    "NM_DOCUMENTS_MAX_XML_ELEMENTS": "max_xml_elements",
    "NM_DOCUMENTS_OCR_MAX_PAGES": "max_ocr_pages",
    "NM_DOCUMENTS_READ_MAX_CHARS": "max_read_chars",
    "NM_DOCUMENTS_XML_MAX_DEPTH": "max_xml_parse_depth",
}

REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolvers():
    import nomorals.documents.limits as limits

    return {key: getattr(limits, name)
            for key, name in SLICE92_RESOLVERS.items()}


def test_slice92_keys_in_env_map():
    """The eleven NM_DOCUMENTS_* caps have exact direct: entries."""
    from nomorals.core.config import _ENV_MAP

    for key, (_d, _a, _m, _p, expected) in SLICE92_CAPS.items():
        assert _ENV_MAP.get(key) == expected, key


def test_slice92_keys_registered_with_right_defaults():
    """The eleven keys are registered caps with the expected specs."""
    caps_data()  # import every owner module so the registry is full
    specs = {s.env_key: s for s in registered_caps()}
    for key, (default, area, module, protective, _m) in SLICE92_CAPS.items():
        spec = specs[key]
        assert spec.default == default, key
        assert spec.area == area, key
        assert spec.module == module, key
        assert spec.protective is protective, key


def _check_cap_value(monkeypatch, key, default):
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = 7 if default == 0 else default + 1
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == probe
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def test_slice92_cap_values_follow_env(monkeypatch):
    """Every knob's live value follows the env var (0 = unlimited)."""
    for key, (default, _a, _m, _p, _mapped) in SLICE92_CAPS.items():
        _check_cap_value(monkeypatch, key, default)


def test_slice92_resolvers_follow_env(monkeypatch):
    """Every documents resolver reads its knob live; 0 = unlimited."""
    resolvers = _resolvers()
    for key, (default, _a, _m, _p, _mapped) in SLICE92_CAPS.items():
        monkeypatch.delenv(key, raising=False)
        assert resolvers[key]() == default, key
        probe = 7 if default == 0 else default + 1
        monkeypatch.setenv(key, str(probe))
        assert resolvers[key]() == probe, key
        monkeypatch.setenv(key, "0")
        assert resolvers[key]() == 0, key


def test_slice92_xml_parse_depth_consumer_follows_env(monkeypatch):
    """A real consumer (the XML parser) honours NM_DOCUMENTS_XML_MAX_DEPTH.

    Nested ``<d>deep</d>`` sits at depth 2 (a sibling ``<a>top</a>``
    keeps the document non-empty, so the parser's empty-document
    fallback cannot mask the drop); the default (0 = unlimited)
    keeps it, a cap of 1 drops it.
    """
    from nomorals.documents.parsers import parse_bytes

    xml = b"<root><a>top</a><b><c><d>deep</d></c></b></root>"

    def _text():
        doc = parse_bytes(xml, filename="x.xml")
        return "\n".join(s.text for s in doc.sections)

    monkeypatch.delenv("NM_DOCUMENTS_XML_MAX_DEPTH", raising=False)
    assert "deep" in _text()
    monkeypatch.setenv("NM_DOCUMENTS_XML_MAX_DEPTH", "1")
    assert "deep" not in _text()
    assert "top" in _text()
    monkeypatch.setenv("NM_DOCUMENTS_XML_MAX_DEPTH", "0")
    assert "deep" in _text()


def test_slice92_resolvers_follow_env_fresh_interpreter():
    """Env vars set before import drive every resolver in a new process.

    Guards against any future import-time caching of the limits
    module: each resolver is called in a fresh interpreter with a
    distinct probe value.
    """
    probes = {
        "NM_DOCUMENTS_JSON_MAX_DEPTH": "6",
        "NM_DOCUMENTS_MAX_GROUP_DEPTH": "7",
        "NM_DOCUMENTS_MAX_ITEM_DEPTH": "8",
        "NM_DOCUMENTS_MAX_PACKAGE_BYTES": "9",
        "NM_DOCUMENTS_MAX_PART_BYTES": "10",
        "NM_DOCUMENTS_MAX_SHEET_CELLS": "11",
        "NM_DOCUMENTS_MAX_XML_DEPTH": "12",
        "NM_DOCUMENTS_MAX_XML_ELEMENTS": "13",
        "NM_DOCUMENTS_OCR_MAX_PAGES": "14",
        "NM_DOCUMENTS_READ_MAX_CHARS": "15",
        "NM_DOCUMENTS_XML_MAX_DEPTH": "16",
    }
    calls = ", ".join(
        f"L.{name}()" for name in SLICE92_RESOLVERS.values())
    code = (
        "import nomorals.documents.limits as L; "
        f"print({calls})"
    )
    env = dict(os.environ)
    env.update(probes)
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True,
        text=True, cwd=REPO_ROOT, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "6 7 8 9 10 11 12 13 14 15 16", \
        result.stdout


def test_slice92_config_env_status_reports_direct():
    """Doctor's config audit: all eleven land in set_direct, none ignored."""
    from nomorals.core.config import config_env_status

    env = {key: "7" for key in SLICE92_CAPS}
    status = config_env_status(env=env)
    for key in SLICE92_CAPS:
        assert key in status["set_direct"], key
    assert status["ignored"] == [], status["ignored"]
