import importlib.util, json, pathlib, unittest
spec = importlib.util.spec_from_file_location(
    "live_walk", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "devon_live_walk.py")
w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
SHA = "a" * 40
TOKEN = "123456789:" + "A" * 35
CFG = {"web_url": "https://devon.example", "expected_sha": SHA,
       "telegram_token": TOKEN, "whatsapp_url": "https://wa.example/health"}

class Readiness(unittest.TestCase):
    def test_coherent_config_ready_but_not_live_no_deploy(self):
        r = w.readiness(CFG)
        self.assertEqual(r["verdict"], "CONFIG_READY_DEPLOY_OWED")
        self.assertTrue(r["ready"]); self.assertFalse(r["live"])
        self.assertFalse(r["deploy_performed"]); self.assertFalse(r["network_probed"])
        self.assertNotIn(TOKEN, json.dumps(r))
    def test_unconfigured_not_ready_names_all(self):
        r = w.readiness({})
        self.assertEqual(r["verdict"], "NOT_READY"); self.assertFalse(r["live"])
        for k in ("expected_sha_full_40hex", "web_url_https_nonlocal_clean",
                  "telegram_token_shape", "whatsapp_url_https_nonlocal_clean"):
            self.assertIn(k, r["missing"])
    def test_short_or_garbage_sha_not_ready(self):
        for sha in ("a", "abc123", "z" * 40, SHA + "a"):
            self.assertFalse(w.readiness(dict(CFG, expected_sha=sha))["ready"], sha)
    def test_credential_query_local_http_urls_refused(self):
        for url in ("https://user:pass@devon.example", "https://devon.example/?token=x",
                    "https://localhost:8000", "http://devon.example", "https://x.local"):
            self.assertFalse(w.readiness(dict(CFG, web_url=url))["ready"], url)
    def test_malformed_token_refused_never_echoed(self):
        r = w.readiness(dict(CFG, telegram_token="not-a-token-secret"))
        self.assertFalse(r["ready"]); self.assertNotIn("not-a-token-secret", json.dumps(r))
    def test_empty_and_unknown_scope_not_ready(self):
        self.assertFalse(w.readiness(dict(CFG, require=[]))["ready"])
        r = w.readiness(dict(CFG, require=["web", "bogus"]))
        self.assertFalse(r["ready"]); self.assertIn("unknown_surfaces:bogus", r["missing"])
    def test_scoped_readiness_only_checks_scope(self):
        r = w.readiness({"expected_sha": SHA, "require": ["web"],
                         "web_url": "https://devon.example"})
        self.assertTrue(r["ready"]); self.assertEqual(r["scope"], ["web"])
    def test_short_sha_cannot_fake_stamp_or_tap(self):
        def fetch(url):
            body = '{"build":"healthy"}' if url.endswith("/health") else "hello <textarea>send"
            return {"url": url, "status": 200, "seconds": 0.1, "body": body}
        r = w.walk("https://x.example", fetcher=fetch, expected_sha="e")
        self.assertFalse(r["live"]); self.assertIn("build_stamp_matches", r["missing"])
        ok, _ = w.tap_evidence_ok({"surface": "web", "result": "pass",
            "build_sha": "a", "actor": "op", "at": "2999-01-01T00:00:00+00:00"}, SHA)
        self.assertFalse(ok)
    def test_unknown_scope_cannot_be_live(self):
        r = w.walk_all(dict(CFG, require=["bogus"]))
        self.assertFalse(r["live"]); self.assertEqual(r["verdict"], "BLOCKED")
        self.assertTrue(any("unknown_surfaces" in m for m in r["missing"]))
    def test_readiness_cli_unconfigured_exit(self):
        self.assertEqual(w.main(["--readiness", "--check", "--url", "",
                                 "--expected-sha", "", "--require", "web"]), 1)

if __name__ == "__main__":
    unittest.main()
