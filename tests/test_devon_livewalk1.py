import datetime, importlib.util, json, pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("devon_live_walk", ROOT/"scripts/devon_live_walk.py")
w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
SHA = "3398b89d31a59cbd0b90167ba8e801b3d237ef2f"
NOW = datetime.datetime(2026,12,31,7,0,tzinfo=datetime.timezone.utc)
def web_fetch(health=None, home=None, status=200, secs=0.5):
    def f(url):
        if url.endswith("/health"):
            return {"url":url,"status":status,"seconds":secs,
                    "body":health if health is not None else json.dumps({"ok":True,"build":SHA,"mock":False})}
        return {"url":url,"status":status,"seconds":secs,
                "body":home if home is not None else "<h1>Good evening</h1><textarea></textarea><button>Send</button>"}
    return f
def tg_fetch(url):
    return {"url":url,"status":200,"seconds":0.2,
            "body":json.dumps({"ok":True,"result":{"username":"Nomorals_bot"}})}
def wa_fetch(url):
    return {"url":url,"status":200,"seconds":0.2,"body":'{"ok":true}'}
CFG = {"web_url":"https://devon.example","expected_sha":SHA,
       "telegram_token":"SECRETTOKEN","whatsapp_url":"https://wa.example/health"}
FETCH = {"web":web_fetch(),"telegram":tg_fetch,"whatsapp":wa_fetch}
TAP = {"surface":"telegram","result":"pass","build_sha":SHA,
       "at":"2026-12-31T06:30:00+00:00","actor":"anu"}
class LiveWalk1(unittest.TestCase):
    def test_fixture_word_chat_not_live(self):
        r = w.walk("https://x.example", fetcher=web_fetch(health="ok", home="chat composer"), expected_sha=SHA)
        self.assertFalse(r["live"]); self.assertIn("composer_present", r["missing"])
        self.assertIn("build_stamp_matches", r["missing"])
    def test_localhost_never_live(self):
        r = w.walk("http://localhost:8000", fetcher=web_fetch(), expected_sha=SHA, allow_local=True)
        self.assertFalse(r["live"]); self.assertEqual(r["verdict"], "LOCAL_ONLY")
    def test_mock_and_billing_not_live(self):
        r = w.walk("https://x.example", fetcher=web_fetch(health='{"mock": true, "build":"'+SHA+'"}'), expected_sha=SHA)
        self.assertIn("not_mock", r["missing"]); self.assertFalse(r["live"])
        r = w.walk("https://x.example", fetcher=web_fetch(health="billing_blocked", status=402), expected_sha=SHA)
        self.assertIn("not_billing_blocked", r["missing"])
    def test_sha_missing_or_mismatch_blocked(self):
        self.assertFalse(w.walk("https://x.example", fetcher=web_fetch())["live"])
        r = w.walk("https://x.example", fetcher=web_fetch(), expected_sha="0"*40)
        self.assertIn("build_stamp_matches", r["missing"])
    def test_slow_greeting_blocked(self):
        r = w.walk("https://x.example", fetcher=web_fetch(secs=41), expected_sha=SHA)
        self.assertIn("greeting_within_budget", r["missing"])
    def test_endpoints_without_tap_not_live(self):
        r = w.walk_all(CFG, FETCH, now=NOW)
        self.assertEqual(r["verdict"], "ENDPOINTS_LIVE_TAP_OWED")
        self.assertFalse(r["live"]); self.assertEqual(r["send_and_tap"], "owed-manual")
    def test_fresh_tap_all_surfaces_live(self):
        r = w.walk_all(CFG, FETCH, tap_evidence=TAP, now=NOW)
        self.assertTrue(r["live"], r); self.assertEqual(r["verdict"], "LIVE")
        self.assertNotIn("SECRETTOKEN", json.dumps(r))
    def test_stale_or_wrong_sha_tap_blocked(self):
        stale = dict(TAP, at="2026-12-29T06:30:00+00:00")
        self.assertFalse(w.walk_all(CFG, FETCH, tap_evidence=stale, now=NOW)["live"])
        wrong = dict(TAP, build_sha="f"*40)
        self.assertFalse(w.walk_all(CFG, FETCH, tap_evidence=wrong, now=NOW)["live"])
    def test_unconfigured_all_blocked_named(self):
        r = w.walk_all({}, {}, now=NOW)
        self.assertEqual(r["verdict"], "BLOCKED"); self.assertFalse(r["live"])
        for s in ("web","telegram","whatsapp"):
            self.assertTrue(any(m.startswith(s+":") for m in r["missing"]), r["missing"])
    def test_scoped_require_names_scope(self):
        cfg = dict(CFG, require=["web"])
        r = w.walk_all(cfg, FETCH, tap_evidence=TAP, now=NOW)
        self.assertEqual(r["scope"], ["web"]); self.assertTrue(r["live"])
if __name__ == "__main__":
    unittest.main()
