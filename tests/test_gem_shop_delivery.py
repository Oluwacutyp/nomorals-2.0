"""Gem-shop delivery integrity: every slug delivers or refunds."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from nomorals.games.economy import (
    GEM_SHOP, GameEconomy, gem_balance, grant_gems, spend_gems,
)


class _DB:
    def __init__(self):
        self._c = sqlite3.connect(":memory:")
        self._c.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        cur = self._c.execute(sql, params)
        self._c.commit()
        return cur

    def query_one(self, sql, params=()):
        row = self._c.execute(sql, params).fetchone()
        return dict(row) if row else None

    def query(self, sql, params=()):
        return [dict(r) for r in self._c.execute(sql, params).fetchall()]


class _Store:
    def __init__(self, db, fail=False):
        self.db = db
        self.items = {}
        self.fail = fail

    def grant_item(self, player, slug):
        if self.fail:
            raise RuntimeError("grant down")
        self.items[slug] = self.items.get(slug, 0) + 1


class _Gear:
    def latest_loot(self, key):
        return object()

    def reroll_latest_loot(self, key):
        return SimpleNamespace(
            affixes=[("sharp", 1)], display_name=lambda: "loot")


def _econ(fail=False):
    db = _DB()
    store = _Store(db, fail=fail)
    return db, store, GameEconomy(store, gear_store=_Gear())


PLAYER = SimpleNamespace(key="p1")


def test_laser_upgrade_delivers():
    db, store, econ = _econ()
    grant_gems(db, "p1", 20, "seed")
    ok, _msg = econ.purchase_gem(PLAYER, "laser_upgrade")
    assert ok and gem_balance(db, "p1") == 10
    assert store.items.get("laser_upgrade") == 1


def test_every_slug_delivers_or_refunds(monkeypatch):
    import nomorals.games.daily as daily
    monkeypatch.setattr(daily, "grant_freeze", lambda db, k, n: 1,
                        raising=False)
    for slug, _desc, cost in GEM_SHOP:
        db, store, econ = _econ()
        grant_gems(db, "p1", cost, "seed")
        ok, msg = econ.purchase_gem(PLAYER, slug)
        assert ok, (slug, msg)
        assert gem_balance(db, "p1") == 0, slug


def test_delivery_failure_refunds():
    db, store, econ = _econ(fail=True)
    grant_gems(db, "p1", 20, "seed")
    ok, msg = econ.purchase_gem(PLAYER, "laser_upgrade")
    assert not ok and "refunded" in msg
    assert gem_balance(db, "p1") == 20 and not store.items


def test_insufficient_refuses_before_spend():
    db, store, econ = _econ()
    grant_gems(db, "p1", 5, "seed")
    ok, _msg = econ.purchase_gem(PLAYER, "laser_upgrade")
    assert not ok and gem_balance(db, "p1") == 5 and not store.items


def test_spend_atomic_no_overdraw_and_bad_amounts():
    db, _store, _econ_ = _econ()
    grant_gems(db, "p1", 10, "seed")
    assert spend_gems(db, "p1", 10)
    assert not spend_gems(db, "p1", 1)
    assert gem_balance(db, "p1") == 0
    for bad in (0, -1, True, "5", 2.5, None):
        assert not spend_gems(db, "p1", bad)
    assert gem_balance(db, "p1") == 0


def test_grant_bad_amounts_and_failed_insert_no_ledger():
    db, _store, _econ_ = _econ()
    for bad in (True, "5", 2.5, None):
        assert grant_gems(db, "p1", bad, "x") == 0
    assert gem_balance(db, "p1") == 0
    rows = db.query("SELECT * FROM game_ledger") \
        if db.query_one(
            "SELECT name FROM sqlite_master WHERE name='game_ledger'") \
        else []
    assert rows == []
