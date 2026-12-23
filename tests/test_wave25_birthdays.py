"""Wave 25 birthdays: consent-first, all-group-sizes, exactly-once.

Fake transport only; no network. Isolated sqlite (tmp / :memory:).
"""
from datetime import UTC, date, datetime, time

import pytest

from nomorals.birthdays import (
    BirthdayDate,
    BirthdayService,
    BirthdaySource,
    ConsentState,
    FakeTransport,
    LeapDayPolicy,
    WishStatus,
    declared_commands,
    parse_command,
    radar_source_descriptors,
)

T = "tenant-a"
OTHER = "tenant-b"


@pytest.fixture()
def svc():
    service = BirthdayService(db_path=":memory:")
    yield service
    service.close()


def opt_in(svc, tenant=T, cid="ada", name="Ada", bday="1990-06-15", **kw):
    kw.setdefault("share_in_groups", True)
    return svc.add_contact(
        tenant, cid, name, bday, consent=ConsentState.OPTED_IN,
        source=BirthdaySource.SELF_DECLARED, recorded_by=cid, **kw)


# -- dates / leap day -------------------------------------------------------

def test_birthday_date_validation_and_parse():
    assert BirthdayDate.parse("--02-29").is_leap_day
    assert BirthdayDate.parse("1990-06-15").year == 1990
    assert BirthdayDate.parse("06-15").iso() == "--06-15"
    with pytest.raises(ValueError):
        BirthdayDate.parse("2023-02-29")  # not a leap year
    with pytest.raises(ValueError):
        BirthdayDate(month=4, day=31)
    with pytest.raises(ValueError):
        BirthdayDate.parse("not-a-date")


def test_leap_day_policies():
    leap = BirthdayDate(month=2, day=29, year=2000)
    assert leap.occurrence_in(2027, LeapDayPolicy.FEB_28) == date(2027, 2, 28)
    assert leap.occurrence_in(2027, LeapDayPolicy.MAR_1) == date(2027, 3, 1)
    assert leap.occurrence_in(2027, LeapDayPolicy.LEAP_YEARS_ONLY) is None
    assert leap.occurrence_in(2028, LeapDayPolicy.MAR_1) == date(2028, 2, 29)
    assert leap.next_occurrence(date(2027, 3, 2),
                                LeapDayPolicy.LEAP_YEARS_ONLY) == date(2028, 2, 29)


# -- consent / provenance -----------------------------------------------------

def test_default_pending_is_invisible_everywhere(svc):
    svc.add_contact(T, "ada", "Ada", "1990-06-15",
                    source=BirthdaySource.CONTACT_IMPORT,
                    source_detail="phone contacts", recorded_by="owner")
    contact = svc.get_contact(T, "ada")
    assert contact.consent is ConsentState.PENDING
    assert contact.source is BirthdaySource.CONTACT_IMPORT
    assert contact.source_detail == "phone contacts"
    assert svc.upcoming(T, from_date=date(2026, 6, 1)) == []
    banner = svc.group_banner(T, "g1", ["ada"], on_date=date(2026, 6, 15))
    assert not banner.has_birthdays


def test_opt_out_and_revocation_clear_granular_grants(svc):
    opt_in(svc, show_age=True, receive_wishes=True)
    c = svc.set_consent(T, "ada", ConsentState.REVOKED, updated_by="ada")
    assert not (c.share_in_groups or c.show_age or c.receive_wishes)
    assert c.consent_updated_by == "ada"
    assert svc.upcoming(T, from_date=date(2026, 6, 1)) == []


def test_reimport_never_overrides_withdrawal(svc):
    opt_in(svc)
    svc.set_consent(T, "ada", ConsentState.OPTED_OUT)
    again = opt_in(svc)  # someone re-adds claiming opt-in
    assert again.consent is ConsentState.OPTED_OUT


def test_age_shown_only_with_age_consent(svc):
    opt_in(svc, cid="ada", show_age=False)
    opt_in(svc, cid="bea", name="Bea", show_age=True)
    entries = {e.contact_id: e for e in
               svc.upcoming(T, from_date=date(2026, 6, 15), within_days=0)}
    assert entries["ada"].turning_age is None
    assert entries["bea"].turning_age == 36


def test_milestone_only_when_age_public(svc):
    opt_in(svc, bday="2008-06-15", show_age=True)   # turns 18 in 2026
    (entry,) = svc.upcoming(T, from_date=date(2026, 6, 15), within_days=0)
    assert entry.turning_age == 18 and entry.milestone


# -- multi-tenant isolation ---------------------------------------------------

def test_tenant_isolation(svc):
    opt_in(svc, tenant=T)
    opt_in(svc, tenant=OTHER, name="Ada (other tenant)", bday="1991-01-01")
    assert svc.get_contact(T, "ada").birthday.year == 1990
    assert svc.get_contact(OTHER, "ada").birthday.year == 1991
    assert svc.get_contact("tenant-c", "ada") is None
    svc.set_consent(T, "ada", ConsentState.OPTED_OUT)
    assert svc.get_contact(OTHER, "ada").opted_in  # untouched
    assert svc.upcoming(OTHER, from_date=date(2026, 12, 20),
                        within_days=20)[0].contact_id == "ada"
    with pytest.raises(KeyError):
        svc.set_consent("tenant-c", "ada", ConsentState.OPTED_IN)


# -- group banner: all sizes ----------------------------------------------------

def test_banner_works_far_beyond_whatsapp_32_member_cap(svc):
    opt_in(svc, show_age=True)
    members = ["ada"] + [f"member-{i}" for i in range(4999)]
    banner = svc.group_banner(T, "huge-group", members, on_date=date(2026, 6, 15))
    assert banner.group_size == 5000
    assert [e.contact_id for e in banner.entries] == ["ada"]
    assert "turns 36" in banner.text()


def test_banner_excludes_non_members_and_non_group_consent(svc):
    opt_in(svc, cid="ada")
    opt_in(svc, cid="bea", name="Bea", share_in_groups=False)
    opt_in(svc, cid="cy", name="Cy")  # opted in, but not in this group
    banner = svc.group_banner(T, "g", ["ada", "bea"], on_date=date(2026, 6, 15))
    assert [e.contact_id for e in banner.entries] == ["ada"]


def test_banner_upcoming_window_and_cake_intents(svc):
    opt_in(svc)
    banner = svc.group_banner(T, "g", ["ada"], on_date=date(2026, 6, 10),
                              upcoming_days=7)
    assert banner.entries[0].days_until == 5
    assert svc.banner_intents(banner) == []  # cake hooks only on the day
    today = svc.group_banner(T, "g", ["ada"], on_date=date(2026, 6, 15))
    intents = svc.banner_intents(today)
    assert {i["intent"] for i in intents} == {
        "birthday.cake_reaction", "birthday.cake_sticker"}
    assert intents[0]["reaction"] == "🎂"
    assert intents[1]["sticker_hook"]["pack"] == "birthdays"


# -- reminders: advance + day-of, timezone, exactly-once ------------------------

def test_advance_and_day_of_reminders_exactly_once(svc):
    opt_in(svc)
    svc.set_reminder_preference(T, "owner", timezone="UTC",
                                advance_days=(7, 1, 0), at_time=time(9, 0))
    week_before = datetime(2026, 6, 8, 10, 0, tzinfo=UTC)
    due = svc.due_reminders(T, now=week_before)
    assert [(r.contact_id, r.advance_days) for r in due] == [("ada", 7)]
    assert svc.due_reminders(T, now=week_before) == []  # ledger: exactly once
    day_of = svc.due_reminders(T, now=datetime(2026, 6, 15, 9, 30, tzinfo=UTC))
    assert [r.advance_days for r in day_of] == [0]
    assert "Today is Ada's birthday" in day_of[0].text()


def test_reminder_respects_subscriber_timezone_and_send_time(svc):
    opt_in(svc)
    # Subscriber in Tokyo (UTC+9): 2026-06-15 09:00 JST == 00:00 UTC.
    svc.set_reminder_preference(T, "owner", timezone="Asia/Tokyo",
                                advance_days=(0,), at_time=time(9, 0))
    assert svc.due_reminders(T, now=datetime(2026, 6, 14, 23, 0, tzinfo=UTC)) == []
    due = svc.due_reminders(T, now=datetime(2026, 6, 15, 0, 30, tzinfo=UTC))
    assert len(due) == 1 and due[0].timezone == "Asia/Tokyo"
    with pytest.raises(ValueError):
        svc.set_reminder_preference(T, "owner", timezone="Not/AZone")


def test_reminders_skip_self_and_non_opted_in_and_disabled(svc):
    opt_in(svc, cid="owner", name="Owner")
    svc.add_contact(T, "ada", "Ada", "1990-06-15")  # pending
    svc.set_reminder_preference(T, "owner", advance_days=(0,))
    assert svc.due_reminders(T, now=datetime(2026, 6, 15, 10, tzinfo=UTC)) == []
    svc.set_reminder_preference(T, "owner", advance_days=(0,), enabled=False)
    opt_in(svc, cid="ada")
    assert svc.due_reminders(T, now=datetime(2026, 6, 15, 10, tzinfo=UTC)) == []


def test_send_due_reminders_via_fake_transport(svc):
    opt_in(svc, show_age=True)
    svc.set_reminder_preference(T, "owner", advance_days=(1,))
    fake = FakeTransport()
    sent = svc.send_due_reminders(
        T, fake, now=datetime(2026, 6, 14, 10, tzinfo=UTC))
    assert len(sent) == len(fake.sent) == 1
    assert fake.sent[0].recipient_id == "owner"
    assert "turning 36" in fake.sent[0].text
    assert fake.sent[0].intent["intent"] == "birthday.reminder"


def test_reminder_across_new_year(svc):
    opt_in(svc, bday="1990-01-02")
    svc.set_reminder_preference(T, "owner", advance_days=(7,))
    due = svc.due_reminders(T, now=datetime(2026, 12, 26, 10, tzinfo=UTC))
    assert len(due) == 1 and due[0].occurrence == date(2027, 1, 2)


# -- wishes: durable, exactly-once, consent re-checked --------------------------

def test_wish_requires_wish_consent(svc):
    opt_in(svc, receive_wishes=False)
    with pytest.raises(ValueError, match="not opted in"):
        svc.schedule_wish(T, "ada", "owner", message="hi",
                          send_at=datetime(2026, 6, 15, 9, tzinfo=UTC))


def test_wish_exactly_once_per_occurrence_durable(tmp_path):
    db = tmp_path / "birthdays.db"
    svc = BirthdayService(db_path=db)
    opt_in(svc, receive_wishes=True)
    send_at = datetime(2026, 6, 15, 9, tzinfo=UTC)
    wish, created = svc.schedule_wish(T, "ada", "owner", message="Happy birthday!",
                                      send_at=send_at, include_cake_sticker=True)
    dup, created2 = svc.schedule_wish(T, "ada", "owner", message="again!",
                                      send_at=send_at)
    assert created and not created2 and dup.wish_id == wish.wish_id
    svc.close()

    # Restart: the durable row survives and still sends exactly once.
    svc2 = BirthdayService(db_path=db)
    fake = FakeTransport()
    sent = svc2.dispatch_due_wishes(fake, now=datetime(2026, 6, 15, 10, tzinfo=UTC))
    assert len(sent) == 1 and sent[0].status is WishStatus.SENT
    assert fake.texts() == ["Happy birthday!"]
    assert fake.sent[0].intent["sticker"]["intent"] == "birthday.cake_sticker"
    assert svc2.dispatch_due_wishes(fake, now=datetime(2026, 6, 15, 11, tzinfo=UTC)) == []
    assert len(fake.sent) == 1
    svc2.close()


def test_wish_transport_failure_retries_then_sends_once(svc):
    opt_in(svc, receive_wishes=True)
    svc.schedule_wish(T, "ada", "owner", message="hi",
                      send_at=datetime(2026, 6, 15, 9, tzinfo=UTC))
    fake = FakeTransport(fail_next=1)
    assert svc.dispatch_due_wishes(fake, now=datetime(2026, 6, 15, 10, tzinfo=UTC)) == []
    (wish,) = svc.list_wishes(T)
    assert wish.status is WishStatus.PENDING and wish.attempts == 1
    sent = svc.dispatch_due_wishes(fake, now=datetime(2026, 6, 15, 10, 5, tzinfo=UTC))
    assert len(sent) == 1 and len(fake.sent) == 1


def test_wish_cancelled_if_consent_withdrawn_before_send(svc):
    opt_in(svc, receive_wishes=True)
    svc.schedule_wish(T, "ada", "owner", message="hi",
                      send_at=datetime(2026, 6, 15, 9, tzinfo=UTC))
    svc.set_consent(T, "ada", ConsentState.REVOKED)
    fake = FakeTransport()
    assert svc.dispatch_due_wishes(fake, now=datetime(2026, 6, 15, 10, tzinfo=UTC)) == []
    assert fake.sent == []
    (wish,) = svc.list_wishes(T)
    assert wish.status is WishStatus.CANCELLED


def test_schedule_wish_for_next_birthday_uses_person_timezone(svc):
    # Ada in Tokyo; "now" is Jun 14 20:00 UTC == Jun 15 05:00 JST (her day).
    opt_in(svc, receive_wishes=True, timezone="Asia/Tokyo")
    wish, created = svc.schedule_wish_for_next_birthday(
        T, "ada", "owner", message="hi", at_time=time(9, 0),
        now=datetime(2026, 6, 14, 20, 0, tzinfo=UTC))
    assert created and wish.occurrence == date(2026, 6, 15)
    assert wish.send_at == datetime(2026, 6, 15, 0, 0, tzinfo=UTC)  # 09:00 JST


def test_leap_day_wish_occurrence_follows_policy(svc):
    opt_in(svc, bday="2000-02-29", receive_wishes=True,
           leap_day_policy=LeapDayPolicy.MAR_1)
    wish, _ = svc.schedule_wish_for_next_birthday(
        T, "ada", "owner", message="hi",
        now=datetime(2027, 1, 1, tzinfo=UTC))
    assert wish.occurrence == date(2027, 3, 1)


# -- import / export --------------------------------------------------------------

def test_vcard_round_trip_with_trusted_consent(svc):
    opt_in(svc, show_age=True, receive_wishes=True, timezone="Europe/London")
    card = svc.export_vcard_dict(T, "ada")
    assert card["BDAY"] == "1990-06-15" and card["FN"] == "Ada"

    fresh = BirthdayService(db_path=":memory:")
    result = fresh.import_vcard_dicts(T, [card], trust_consent_assertions=True)
    assert result == {"imported": ["ada"], "errors": []}
    imported = fresh.get_contact(T, "ada")
    assert imported.opted_in and imported.show_age and imported.receive_wishes
    assert imported.source is BirthdaySource.VCARD_IMPORT
    fresh.close()


def test_external_vcard_import_lands_pending_and_reports_errors(svc):
    result = svc.import_vcard_dicts(T, [
        {"FN": "Ada", "UID": "ada", "BDAY": "--06-15",
         "X-NOMORALS-CONSENT": "opted_in"},          # untrusted assertion
        {"FN": "Broken", "UID": "broken", "BDAY": "2023-02-29"},
        {"FN": "NoDate", "UID": "nodate"},
    ], recorded_by="owner", evidence_ref="import-batch-1")
    assert result["imported"] == ["ada"]
    assert {e["card"] for e in result["errors"]} == {"broken", "nodate"}
    ada = svc.get_contact(T, "ada")
    assert ada.consent is ConsentState.PENDING  # consent never fabricated
    assert ada.birthday.year is None and ada.evidence_ref == "import-batch-1"


# -- commands / intents -------------------------------------------------------------

def test_declared_commands_birthday_and_birthdays():
    specs = {c["name"]: c for c in declared_commands()}
    assert specs["birthday"]["intent"] == "birthday.manage"
    assert specs["birthdays"]["intent"] == "birthday.list"
    assert "opt-in" in specs["birthday"]["subcommands"]


def test_parse_command_shapes():
    add = parse_command("/birthday add ada 1990-06-15 Ada Lovelace")
    assert add.intent == "birthday.add"
    assert add.args["contact_id"] == "ada"
    assert add.args["display_name"] == "Ada Lovelace"
    opt = parse_command("birthday opt-in ada --age --groups --wishes")
    assert opt.intent == "birthday.consent"
    assert opt.args["show_age"] and opt.args["share_in_groups"]
    assert parse_command("/birthdays upcoming 14").args["within_days"] == 14
    assert parse_command("/birthdays@DevonBot today").intent == "birthday.today"
    assert parse_command("/birthdays").args["within_days"] == 30
    assert parse_command("/unrelated thing") is None
    assert "error" in parse_command("/birthday add ada").args


# -- radar sources ---------------------------------------------------------------------

def test_radar_sources_honest_unverified_descriptors():
    sources = {s["name"]: s for s in radar_source_descriptors()}
    assert set(sources) == {"wabetainfo", "whatsapp-help-center",
                            "whatsapp-beta-changelogs"}
    assert sources["wabetainfo"]["url"] == "https://wabetainfo.com/"
    assert sources["whatsapp-help-center"]["url"] == "https://faq.whatsapp.com/"
    assert sources["whatsapp-beta-changelogs"]["url"] is None  # never guessed
    for source in sources.values():
        assert source["fetch_verified"] is False
        assert source["fetch_status"] == "unverified"
    assert "screenshot" in sources["wabetainfo"]["evidence_note"]
    assert "<=32" in sources["wabetainfo"]["evidence_note"]


# -- forget -----------------------------------------------------------------------------

def test_forget_contact_erases_record(svc):
    opt_in(svc)
    assert svc.forget_contact(T, "ada")
    assert svc.get_contact(T, "ada") is None
    assert not svc.forget_contact(T, "ada")
