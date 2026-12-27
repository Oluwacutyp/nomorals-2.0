import unittest
from nomorals.arena.empire import EmpireWorld
NOW=1700000000.0
NIGHT=NOW+12*3600
class Fake:
    def __init__(self,price=100000.0,ts=NOW): self.price,self.ts=price,ts
    def __call__(self,symbol):
        assert symbol=="BTC"
        return {"price":self.price,"quote_ts":self.ts,"freshness":"fresh"}
class IndexTests(unittest.TestCase):
    def setUp(self):
        self.fake=Fake(); self.w=EmpireWorld(price_fn=self.fake); self.t="t1"
        m=self.w._member(self.w._tenant(self.t),"alice")
        m["wallet"]=100000; self.w.state["minted"]=100000
        v=self.w._member(self.w._tenant(self.t),"bob")
        v["wallet"]=50000; self.w.state["minted"]+=50000
    def test_open_close_profit_exactly_once_conservation(self):
        r=self.w.index_open(self.t,"alice","long",1000,5,op_id="i1",now=NOW)
        self.assertTrue(r["ok"],r); self.assertTrue(r["paper"])
        d=self.w.index_open(self.t,"alice","long",1000,5,op_id="i1",now=NOW)
        self.assertTrue(d["duplicate"])
        self.fake.price=110000.0; self.fake.ts=NOW+60
        c=self.w.index_close(self.t,"alice",r["position"]["id"],op_id="c1",now=NOW+60)
        self.assertTrue(c["ok"],c); self.assertEqual(c["pnl"],500)
        self.assertEqual(c["payout"],1500)
        self.assertTrue(self.w.audit_conservation()["ok"])
    def test_stale_and_unverified_refuse_move_nothing(self):
        self.fake.ts=NOW-1000
        r=self.w.index_open(self.t,"alice","long",1000,5,op_id="s1",now=NOW)
        self.assertFalse(r["ok"]); self.assertEqual(r["reason"],"oracle_stale")
        self.w.price_fn=lambda s: 100000.0
        r=self.w.index_open(self.t,"alice","long",1000,5,op_id="s2",now=NOW)
        self.assertEqual(r["reason"],"oracle_unverified")
        self.assertEqual(self.w.balance(self.t,"alice")["wallet"],100000)
    def test_liquidation_exactly_once(self):
        r=self.w.index_open(self.t,"alice","long",1000,10,op_id="i9",now=NOW)
        self.fake.price=90000.0; self.fake.ts=NOW+60
        chk=self.w.index_check(self.t,"alice",op_id="k1",now=NOW+60)
        self.assertEqual(len(chk["liquidated"]),1)
        chk2=self.w.index_check(self.t,"alice",op_id="k2",now=NOW+60)
        self.assertEqual(len(chk2["liquidated"]),0)
        self.assertTrue(self.w.audit_conservation()["ok"])
    def test_rob_cooldown_seed_not_op_id_and_garbage(self):
        # night phase depends on tz; try both offsets via tenant tz
        self.w._tenant(self.t)["tz_offset"]=0.0
        night=1700000000.0
        # find a night instant
        from nomorals.arena.empire import day_phase
        while day_phase(night,0.0)!="night": night+=3600
        r1=self.w.rob(self.t,"alice","bob",op_id="grind-me",now=night)
        r2=self.w.rob(self.t,"alice","bob",op_id="other",now=night+60)
        self.assertEqual(r2.get("reason"),"rob_cooldown")
        g=self.w.grant_diamonds(self.t,"alice",-5,op_id="g1")
        self.assertFalse(g["ok"]); self.assertEqual(g["reason"],"bad_amount")
    def test_promotion_real_exam(self):
        m=self.w._member(self.w._tenant(self.t),"alice"); m["xp"]=500
        q=self.w.promotion(self.t,"alice",op_id="p1",now=NOW)
        self.assertEqual(q["reason"],"exam_required")
        wrong=self.w.promotion(self.t,"alice",answer=-1,op_id="p1",now=NOW)
        self.assertEqual(wrong["reason"],"exam_wrong")
        a,b,expected=self.w._exam(self.t,"alice",0)
        ok=self.w.promotion(self.t,"alice",answer=expected,op_id="p1",now=NOW)
        self.assertTrue(ok["ok"],ok); self.assertEqual(ok["rank"],1)
    def test_downgrade_refused_and_menu(self):
        m=self.w._member(self.w._tenant(self.t),"alice"); m["gun"]="rifle"
        r=self.w.buy_gun(self.t,"alice","pistol",op_id="d1")
        self.assertEqual(r["reason"],"downgrade_refused")
        b=self.w.dispatch(self.t,"alice","index",now=NOW)
        self.assertTrue(b["ok"]); self.assertIn("empire_index",b["actions"])
if __name__=="__main__": unittest.main()
