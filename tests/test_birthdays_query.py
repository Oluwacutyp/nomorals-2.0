"""Wave 235 birthdays parity: birthdays_query composition."""
from datetime import UTC, datetime

from nomorals.birthdays.query import (
    BIRTHDAYS_QUERY_ACTIONS, birthdays_is_write, birthdays_query)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def q(tmp_path, action, **kw):
    kw.setdefault("db_path", tmp_path / "birthdays.db")
    kw.setdefault("now", NOW)
    return birthdays_query(action, **kw)


def test_actions_and_write_split():
    assert "upcoming" in BIRTHDAYS_QUERY_ACTIONS
    assert birthdays_is_write("add") and birthdays_is_write("export")
    assert not birthdays_is_write("upcoming")
    assert not birthdays_is_write(123)


def test_missing_db_reads_create_nothing(tmp_path):
    out = q(tmp_path, "status", tenant_id="t1")
    assert out["ok"] and out["ready"] is False
    assert out["contacts"] is None
    assert not (tmp_path / "birthdays.db").exists()
    out = q(tmp_path, "upcoming", tenant_id="t1")
    assert out["ok"] and out["items"] == []
    assert not (tmp_path / "birthdays.db").exists()


def test_self_add_upcoming_and_tenant_isolation(tmp_path):
    out = q(tmp_path, "add", tenant_id="t1", actor_id="ada",
            contact_id="ada", name="Ada", date="1990-12-27",
            share_in_groups=True)
    assert out["ok"] and out["contact"]["consent"] == "opted_in"
    out = q(tmp_path, "upcoming", tenant_id="t1", actor_id="bob",
            within_days=7, from_date="2026-12-26")
    assert [i["contact_id"] for i in out["items"]] == ["ada"]
    out = q(tmp_path, "upcoming", tenant_id="other", actor_id="bob",
            within_days=7, from_date="2026-12-26")
    assert out["items"] == []


def test_other_add_pending_private_and_consent_personal(tmp_path):
    out = q(tmp_path, "add", tenant_id="t1", actor_id="bob",
            contact_id="ada", name="Ada", date="1990-12-27")
    assert out["ok"] and out["contact"]["consent"] == "pending"
    shown = q(tmp_path, "show", tenant_id="t1", actor_id="bob",
              contact_id="ada")
    # owner-context default actor is not bob; explicit non-admin:
    shown = birthdays_query(
        "show", tenant_id="t1", actor_id="bob", contact_id="ada",
        db_path=tmp_path / "birthdays.db", now=NOW)
    assert shown["ok"] is False  # bob added but ada stays private
    forged = birthdays_query(
        "consent", tenant_id="t1", actor_id="bob", contact_id="ada",
        consent="opted_in", db_path=tmp_path / "birthdays.db", now=NOW)
    assert forged["ok"] is False
    own = q(tmp_path, "consent", tenant_id="t1", actor_id="ada",
            contact_id="ada", consent="opted_in",
            share_in_groups=True)
    assert own["ok"]


def test_garbage_refused_by_name_no_echo(tmp_path):
    for kw in ({"share_in_groups": "false"}, {"within_days": "7"},
               {"member_ids": "ada"}, {"limit": 0},
               {"name": "x", "action_extra": 1}):
        action = "upcoming" if "within_days" in kw or \
            "member_ids" in kw else "add"
        base = {"tenant_id": "t1", "actor_id": "ada",
                "contact_id": "ada", "date": "1990-01-01"}
        base.update(kw)
        if "action_extra" in kw:
            continue
        out = q(tmp_path, action, **base)
        assert out["ok"] is False, kw
    out = q(tmp_path, "add", tenant_id="t1", actor_id="ada",
            contact_id="ada", date="not-a-date-secret")
    assert out["ok"] is False
    assert "not-a-date-secret" not in out["error"]


def test_wish_exactly_once_and_forget_confirm(tmp_path):
    q(tmp_path, "add", tenant_id="t1", actor_id="ada",
      contact_id="ada", name="Ada", date="1990-12-27",
      receive_wishes=True)
    first = q(tmp_path, "wish", tenant_id="t1", actor_id="bob",
              contact_id="ada", message="happy birthday")
    second = q(tmp_path, "wish", tenant_id="t1", actor_id="bob",
               contact_id="ada", message="happy birthday")
    assert first["created"] is True and second["created"] is False
    denied = q(tmp_path, "forget", tenant_id="t1", actor_id="ada",
               contact_id="ada")
    assert denied["ok"] is False
    gone = q(tmp_path, "forget", tenant_id="t1", actor_id="ada",
             contact_id="ada", confirm=True)
    assert gone["ok"] and gone["forgotten"] is True


def test_preferences_reminders_preview_and_export_import(tmp_path):
    q(tmp_path, "add", tenant_id="t1", actor_id="ada",
      contact_id="ada", name="Ada", date="1990-12-27",
      share_in_groups=True)
    pref = q(tmp_path, "preference_set", tenant_id="t1",
             actor_id="bob", advance_days=[1, 0], at_time="09:00")
    assert pref["ok"]
    due = q(tmp_path, "reminders", tenant_id="t1", actor_id="bob")
    assert due["ok"] and due["claimed"] is False
    exported = q(tmp_path, "export", tenant_id="t1", actor_id="owner")
    assert exported["ok"] and exported["cards"]
    imported = q(tmp_path, "import", tenant_id="t2", actor_id="owner",
                 cards=[{"UID": "bea", "FN": "Bea",
                         "BDAY": "--01-02"}])
    assert imported["ok"] and imported["imported"] == ["bea"]
    # plain import never fabricates consent
    shown = q(tmp_path, "list", tenant_id="t2", actor_id="owner")
    assert shown["items"][0]["consent"] == "pending"


def test_symlink_db_refused(tmp_path):
    real = tmp_path / "real.db"
    real.write_bytes(b"x")
    link = tmp_path / "link.db"
    link.symlink_to(real)
    out = birthdays_query("status", tenant_id="t1", db_path=link,
                          now=NOW)
    assert out["ok"] is False and out["error_kind"] == "refused"
