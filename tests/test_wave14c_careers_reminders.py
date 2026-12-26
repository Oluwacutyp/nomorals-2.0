"""Wave 14C careers reminders: plan ranking, prep, offer clocks."""

from __future__ import annotations

import time

import nomorals.careers.reminders
from nomorals.careers import CareerStore
from nomorals.careers.reminders import (
    interview_prep,
    offer_decisions,
    reminder_plan,
)
from nomorals.careers.tools import run_careers_tool


def test_reminder_plan_ranking(tmp_path):
    now = time.time()
    store = CareerStore(tmp_path / "c.json")
    overdue = store.add("Acme", "Engineer")
    store.set_next_action(overdue.id, "follow up", now - 86400)
    offer = store.add("Globex", "Designer")
    store.move(offer.id, "offer")
    stale = store.add("Initech", "PM", now=now - 30 * 86400)
    closed = store.add("Umbrella", "Analyst")
    store.move(closed.id, "rejected")
    plan = reminder_plan(store.list(), now=now)
    kinds = [row["kind"] for row in plan]
    assert kinds[0] == "overdue"
    assert "offer_decision" in kinds
    assert all(row["id"] != closed.id for row in plan)
    assert all(row["reason"] for row in plan)
    assert stale.id in {row["id"] for row in plan}


def test_prep_and_offers(tmp_path):
    store = CareerStore(tmp_path / "c.json")
    app = store.add("Acme", "Engineer", link="https://example.invalid/job")
    store.move(app.id, "offer")
    prep = interview_prep(app)
    assert prep["company"] == "Acme"
    assert {c["item"] for c in prep["checklist"]} >= {"cv-attached"}
    offers = offer_decisions(store.list())
    assert len(offers) == 1 and offers[0]["id"] == app.id
    assert nomorals.careers.reminders.demo()["ok"]
    assert nomorals.careers.reminders.doctor()["ok"]


def test_tools_reminders_prep_offers(tmp_path):
    path = str(tmp_path / "c.json")
    added = run_careers_tool("add", path=path, company="Acme",
                             role="Engineer")
    assert run_careers_tool("reminders", path=path)["ok"]
    prep = run_careers_tool("prep", path=path,
                            ref=added["application"]["id"])
    assert prep["ok"] and prep["company"] == "Acme"
    assert run_careers_tool("offers", path=path)["offers"] == []
