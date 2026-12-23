"""Wave-14 i18n: durable locale store, overrides, control verbs.

Hermetic: temp store paths via NM_I18N_STORE, no network.
"""

from __future__ import annotations

import json

import pytest

from nomorals.i18n.catalog import CatalogSet
from nomorals.i18n.runtime import Translator
from nomorals.i18n.store import LocaleStore, StoreError


def test_preference_roundtrip_and_scope_fallback(tmp_path):
    path = tmp_path / "store.json"
    store = LocaleStore(path)
    assert store.set_preference("chat:1", "yo") == "yo"
    store.set_preference("owner", "pcm")
    reloaded = LocaleStore(path)
    assert reloaded.preference("chat:1") == "yo"
    assert reloaded.preference("chat:other") == "pcm"  # owner fallback
    assert reloaded.clear_preference("chat:1") is True
    assert reloaded.preference("chat:1") == "pcm"
    assert reloaded.clear_preference("chat:1") is False
    with pytest.raises(StoreError):
        store.set_preference("chat:1", "!!!")


def test_override_beats_catalog_with_honest_source(tmp_path):
    store = LocaleStore(tmp_path / "store.json")
    store.set_override("yo", "Welcome", "Kaabo")
    translator = Translator(CatalogSet(), overrides=store)
    tr = translator.translate_detailed("Welcome", "yo")
    assert tr.text == "Kaabo" and tr.source == "override"
    # Live change is seen immediately (overrides are never cached).
    store.set_override("yo", "Welcome", "Kaabo o")
    assert translator.translate("Welcome", "yo") == "Kaabo o"
    assert store.clear_override("yo", "Welcome") is True
    tr = translator.translate_detailed("Welcome", "yo")
    assert tr.source == "source-string"


def test_v1_migration_and_newer_schema_refusal(tmp_path):
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"owner": "pcm", "chat:9": "ha"}),
                      encoding="utf-8")
    store = LocaleStore(legacy)
    assert store.migrated_from == 1
    assert store.preference("chat:9") == "ha"
    store.set_preference("chat:10", "ig")  # rewrites at schema 2
    doc = json.loads(legacy.read_text(encoding="utf-8"))
    assert doc["schema"] == 2 and doc["preferences"]["owner"] == "pcm"

    future = tmp_path / "future.json"
    future.write_text(json.dumps({"schema": 99, "preferences": {}}),
                      encoding="utf-8")
    guarded = LocaleStore(future)
    assert guarded.load_errors  # named, not silently guessed


def test_corrupt_main_recovers_from_backup(tmp_path):
    path = tmp_path / "store.json"
    store = LocaleStore(path)
    store.set_preference("chat:1", "yo")
    store.set_override("yo", "Welcome", "Kaabo")  # .bak now holds pref
    path.write_text("{corrupt", encoding="utf-8")
    recovered = LocaleStore(path)
    assert recovered.recovered_from_backup
    assert recovered.preference("chat:1") == "yo"
    assert recovered.load_errors


def test_corrupt_without_backup_quarantines_on_save(tmp_path):
    path = tmp_path / "store.json"
    path.write_text("{corrupt", encoding="utf-8")
    store = LocaleStore(path)
    assert store.load_errors and store.preferences() == {}
    store.set_preference("owner", "en")
    quarantined = list(tmp_path.glob("store.json.corrupt-*"))
    assert quarantined, "corrupt file must be kept, not overwritten"
    assert LocaleStore(path).preference() == "en"


def test_export_import_merge_and_replace(tmp_path):
    source = LocaleStore(tmp_path / "a.json")
    source.set_preference("chat:1", "yo")
    source.set_override("yo", "Welcome", "Kaabo")
    target = LocaleStore(tmp_path / "b.json")
    target.set_preference("chat:2", "ha")
    out = target.import_dict(source.export_dict())
    assert out["preferences"] == 2 and out["overrides"] == 1
    assert target.preference("chat:2") == "ha"
    target.import_dict(source.export_dict(), replace=True)
    assert target.preference("chat:2", default="en") == "en"
    assert "chat:2" not in target.preferences()


def test_audit_ledger_records_mutations(tmp_path):
    store = LocaleStore(tmp_path / "store.json")
    store.set_preference("chat:1", "yo")
    store.set_override("yo", "Welcome", "Kaabo")
    audit = store.export_dict()["audit"]
    assert [row["action"] for row in audit] == [
        "set_preference", "set_override"]
    assert store.stats()["audit_rows"] == 2


def test_control_pref_and_override_verbs(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_I18N_STORE", str(tmp_path / "store.json"))
    import nomorals.i18n.store as store_mod

    monkeypatch.setattr(store_mod, "_DEFAULT", None)
    from nomorals.i18n.control import VERBS, control_i18n

    assert "pref" in VERBS and "override" in VERBS
    out = control_i18n("pref yo", chat_key="chat:42")
    assert "yo" in out
    out = control_i18n("pref", chat_key="chat:42")
    assert "yo" in out
    out = control_i18n("override yo Welcome Kaabo")
    assert "Kaabo" in out
    out = control_i18n("override list")
    assert "Welcome" in out
    out = control_i18n("pref clear", chat_key="chat:42")
    assert "cleared" in out
    monkeypatch.setattr(store_mod, "_DEFAULT", None)
