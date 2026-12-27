import unittest
from nomorals.arena.empire import EmpireWorld
DAY=1700000000.0  # phase checked via tz default; rob uses night below
class HubTests(unittest.TestCase):
    def setUp(self):
        self.w=EmpireWorld();self.t="t1"
        m=self.w._member(self.w._tenant(self.t),"alice")
        m["wallet"]=100000;self.w.state["minted"]=100000
    def test_hire_vest_mine_one_wallet_exactly_once(self):
        r=self.w.hire_mercenary(self.t,"alice",1,2,op_id="h1",now=DAY)
        self.assertTrue(r["ok"]);self.assertEqual(r["price"],140)
        d=self.w.hire_mercenary(self.t,"alice",1,2,op_id="h1",now=DAY)
        self.assertTrue(d["duplicate"])
        v=self.w.buy_vest(self.t,"alice",1,op_id="v1",now=DAY)
        self.assertTrue(v["ok"]);self.assertEqual(v["vest_charges"],3)
        mn=self.w.mine(self.t,"alice",op_id="m1",now=DAY)
        self.assertTrue(mn["ok"]);self.assertEqual(mn["diamonds"],1)
        again=self.w.mine(self.t,"alice",op_id="m2",now=DAY+60)
        self.assertFalse(again["ok"]);self.assertEqual(again["reason"],"mine_cooldown")
        later=self.w.mine(self.t,"alice",op_id="m3",now=DAY+3601)
        self.assertTrue(later["ok"]);self.assertEqual(later["diamonds"],2)
        bal=self.w.balance(self.t,"alice")
        self.assertEqual(bal["wallet"],100000-140-90)
        self.assertTrue(self.w.audit_conservation()["ok"] if isinstance(self.w.audit_conservation(),dict) else self.w.audit_conservation())
    def test_garbage_and_shortfall_named(self):
        self.assertEqual(self.w.hire_mercenary(self.t,"alice","x",op_id="g1",now=DAY)["reason"],"bad_contract")
        self.assertEqual(self.w.buy_vest(self.t,"alice",9,op_id="g2",now=DAY)["reason"],"bad_contract")
        m=self.w._member(self.w._tenant(self.t),"bob")
        r=self.w.buy_vest(self.t,"bob",3,op_id="g3",now=DAY)
        self.assertFalse(r["ok"]);self.assertEqual(r["shortfall"],520)
    def test_menu_dispatch_and_expiry(self):
        b=self.w.dispatch(self.t,"alice","hub",now=DAY)
        self.assertTrue(b["ok"])
        self.assertIn("empire_mercenary",b["actions"])
        self.assertEqual(b["action_args"]["empire_mercenary"],["1","1"])
        self.w.hire_mercenary(self.t,"alice",3,1,op_id="h9",now=DAY)
        st=self.w.hub_board(self.t,"alice",now=DAY+90000)
        self.assertEqual(st["mercenaries"],0)
    def test_vest_cap(self):
        for i in range(3):
            self.w.buy_vest(self.t,"alice",3,op_id=f"vc{i}",now=DAY)
        r=self.w.buy_vest(self.t,"alice",3,op_id="vc9",now=DAY)
        self.assertEqual(r["reason"],"vest_cap")
if __name__=="__main__":unittest.main()
