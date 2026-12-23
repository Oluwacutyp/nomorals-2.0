"""Wave-14 exporter: corpus wired into pipeline/health/QA/tool."""

from __future__ import annotations

from nomorals.exporter import department as dept
from nomorals.exporter import register
from nomorals.exporter.corpus import (
    build_dataset_card,
    import_whatsapp,
    stratified_split,
)


def test_imported_dialogs_flow_through_pipeline():
    text = "\n".join(
        f"[12/03/2024, 09:{10 + i}:00] Friend: question {i} "
        f"call 0803456789{i}\n"
        f"[12/03/2024, 09:{20 + i}:00] Owner: answer {i} "
        f"about topic {i}"
        for i in range(6))
    imported = import_whatsapp(text, owner_names=["Owner"],
                               title="Friend chat")
    kept, pii, dupes = dept.run_export_pipeline(imported.dialogs)
    assert kept
    blob = str([e.to_dict() for e in kept])
    assert "0803456789" not in blob  # PII scrub applies to imports
    split = stratified_split(kept * 10, seed=7)
    card = build_dataset_card(split.train, name="wired",
                              split=split.to_dict())
    assert card["examples"] == len(split.train)


def test_specialists_health_qa_and_tool():
    for name in ("sources", "splits", "dataset_card"):
        assert dept.SPECIALISTS[name]["module"].startswith(
            "nomorals.exporter.corpus.")
    health = dept.exporter_health()
    assert health["corpus"]["import_sources"] == [
        "whatsapp", "discord", "jsonl", "csv"]
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"corpus-whatsapp-import", "corpus-stratified-split",
            "corpus-dataset-card"} <= names

    registered = {}

    class FakeRegistry:
        context = None

        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert "exporter_corpus" in registered
    preview = registered["exporter_corpus"](
        source="jsonl",
        text='{"role": "user", "text": "hi"}\n'
             '{"role": "assistant", "text": "hello"}')
    assert preview["ok"] and preview["messages"] == 2
    assert not registered["exporter_corpus"](
        source="bogus")["ok"]
