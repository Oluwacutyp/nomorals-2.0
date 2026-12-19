"""Offline tests for the white-label travel clients (#73)."""

import tempfile

import pytest

from nomorals.travel.whitelabel import (
    TravelClientStore, client_knowledge, add_knowledge, answer,
    client_sender, client_spend_report, viki_template, NG_AIRLINES,
)


@pytest.fixture()
def store(tmp_path):
    return TravelClientStore(db_path=str(tmp_path / "clients.db"))


def test_create_and_get(store):
    c = store.create("Lagos Tourism", whatsapp_number="+2348000000001")
    assert c.id.startswith("tcl_")
    got = store.get(c.id)
    assert got is not None and got.name == "Lagos Tourism"
    assert got.whatsapp_number == "+2348000000001"


def test_list(store):
    store.create("A")
    store.create("B")
    names = [c.name for c in store.list()]
    assert "A" in names and "B" in names


def test_deactivate(store):
    c = store.create("A")
    assert store.deactivate(c.id)
    assert c.id not in [x.id for x in store.list()]


def test_knowledge_isolation(tmp_path):
    # client A and B get separate index files — no cross-visibility
    from unittest import mock

    import nomorals.travel.whitelabel as wl
    # mock.patch, not a save/restore assignment: the constant is
    # provided lazily by module __getattr__, so restoring a captured
    # value would write it back as a permanent override and freeze
    # the dir (slice 166); mock.patch deletes the override on exit.
    with mock.patch.object(wl, "_KNOWLEDGE_DIR", str(tmp_path)):
        assert add_knowledge("clientA", "Lagos Guide", "Lagos has great beaches and suya spots.")
        assert add_knowledge("clientB", "Abuja Guide", "Abuja has Aso Rock and Millennium Park.")
        res_a = answer("clientA", "beaches")
        res_b = answer("clientB", "beaches")
        assert res_a["grounded"]
        assert not res_b["grounded"], "client B must not see client A's docs"


def test_answer_no_corpus(tmp_path):
    from unittest import mock

    import nomorals.travel.whitelabel as wl
    with mock.patch.object(wl, "_KNOWLEDGE_DIR", str(tmp_path)):
        res = answer("nobody", "flights")
        assert res["hits"] == [] and not res["grounded"]


def test_client_sender_scoped(tmp_path):
    sent = []
    aware = client_sender("clientX", sender=lambda p, t: sent.append((p, t)) or True,
                          db_path=str(tmp_path / "cost.db"))
    assert aware("2341", "hello")
    assert aware.client == "clientX"
    assert len(sent) == 1


def test_client_spend_report(tmp_path):
    report = client_spend_report("clientX", db_path=str(tmp_path / "cost.db"))
    assert "clientX" in report or "no spend" in report.lower() or "₦" in report


def test_viki_template_structure():
    tpl = viki_template("ValueJet")
    assert "ValueJet" in tpl["name"]
    flow_ids = [f["id"] for f in tpl["flows"]]
    assert flow_ids == ["search", "book", "checkin", "status"]
    assert tpl["context"]["currency"] == "NGN (₦)"
    assert "Air Peace" in tpl["context"]["airlines"]
    assert "Pidgin" in tpl["context"]["greeting"] or "Wetin" in tpl["context"]["greeting"]


def test_viki_default_airline():
    tpl = viki_template()
    assert "ValueJet" in tpl["name"]


def test_ng_airlines():
    assert len(NG_AIRLINES) >= 5
    assert "Ibom Air" in NG_AIRLINES


def test_budget_key():
    from nomorals.travel.whitelabel import TravelClient
    c = TravelClient(id="tcl_1", name="X")
    assert c.budget_key == "tcl_1"
    c2 = TravelClient(id="tcl_2", name="Y", cost_client="y-corp")
    assert c2.budget_key == "y-corp"


def test_never_raises_on_bad_db(tmp_path):
    s = TravelClientStore(db_path="/nonexistent-dir-xyz/clients.db")
    assert s.list() == []
    assert s.get("x") is None


def test_default_db_and_knowledge_dir_honour_nm_home(tmp_path, monkeypatch):
    """Slice 166: the clients DB and the knowledge dir honour NM_HOME.

    NM_HOME is set after import, so the test also pins laziness: the
    old import-time constants froze both paths under ``~``.
    """
    import nomorals.travel.whitelabel as wl
    from nomorals.core.paths import nm_path

    nm_home = tmp_path / "nmhome"
    fake_home = tmp_path / "fakehome"
    nm_home.mkdir()
    fake_home.mkdir()
    monkeypatch.setenv("NM_HOME", str(nm_home))
    monkeypatch.setenv("HOME", str(fake_home))
    default_db = wl._DEFAULT_DB
    knowledge_dir = wl._KNOWLEDGE_DIR
    assert default_db == str(nm_path("travel", "clients.db"))
    assert knowledge_dir == str(nm_path("travel", "knowledge"))
    store = TravelClientStore()
    client = store.create("Probe Client")
    assert client is not None and store.get(client.id) is not None
    assert (nm_home / "travel" / "clients.db").exists()
    # per-client knowledge isolation under the isolated dir
    path_a = wl._knowledge_path("clientA")
    path_b = wl._knowledge_path("clientB")
    assert path_a != path_b
    assert wl._knowledge_path("clientA") == path_a
    assert path_a.startswith(knowledge_dir)
    assert path_b.startswith(knowledge_dir)
    assert add_knowledge("clientA", "Lagos Guide",
                         "Lagos has great beaches and suya spots.")
    assert add_knowledge("clientB", "Abuja Guide",
                         "Abuja has Aso Rock and Millennium Park.")
    assert answer("clientA", "beaches")["grounded"]
    assert not answer("clientB", "beaches")["grounded"], \
        "client B must not see client A's docs"
    assert not list(fake_home.rglob("*"))
    # an explicit db_path still wins
    explicit = tmp_path / "explicit.db"
    TravelClientStore(db_path=str(explicit))
    assert explicit.exists()
    assert str(explicit) != default_db
    # unset: the defaults are unchanged from the old locations
    monkeypatch.delenv("NM_HOME")
    monkeypatch.setenv("HOME", str(fake_home))
    unset_db = wl._DEFAULT_DB
    unset_dir = wl._KNOWLEDGE_DIR
    assert unset_db == str(fake_home / ".nomorals" / "travel" / "clients.db")
    assert unset_dir == str(fake_home / ".nomorals" / "travel" / "knowledge")
