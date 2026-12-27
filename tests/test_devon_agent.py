"""Devon herself: personal-agent organ tests (local, fixture-labelled)."""
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest


def _load():
    for cand in (pathlib.Path(__file__).parent.parent
                 / "nomorals" / "tools" / "devon_agent.py",
                 pathlib.Path(__file__).parent / "devon_agent.py"):
        if cand.exists():
            spec = importlib.util.spec_from_file_location(
                "devon_agent", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise FileNotFoundError("devon_agent.py")


DA = _load()


class DevonAgentTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = str(pathlib.Path(self.dir) / "agent.json")
        self._env = {k: os.environ.pop(k, None)
                     for k in ("GITHUB_TOKEN", "GH_TOKEN")}

    def tearDown(self):
        for k, v in self._env.items():
            if v is not None:
                os.environ[k] = v

    def call(self, **kw):
        kw.setdefault("store_path", self.store)
        return DA.devon_agent(**kw)

    def test_status_shape_is_personal_agent(self):
        out = self.call(action="status")
        self.assertTrue(out["ok"])
        self.assertIn("personal agent", out["agent"])
        for leg in ("chat", "memory", "daily", "github"):
            self.assertIn(leg, out["capabilities"])

    def test_chat_remember_and_recall(self):
        out = self.call(action="chat", owner="anu",
                        text="remember my dentist is Dr Ada")
        self.assertEqual(out["routed_action"], "remember")
        out = self.call(action="chat", owner="anu",
                        text="what do you remember about dentist")
        self.assertIn("Dr Ada", out["reply"])

    def test_memory_scope_private_hidden_from_group(self):
        self.call(action="remember", owner="anu",
                  text="private thing", scope="dm")
        self.call(action="remember", owner="anu",
                  text="shared thing", scope="group")
        group = self.call(action="recall", owner="anu",
                          scope="group")
        texts = [m["text"] for m in group["memories"]]
        self.assertEqual(texts, ["shared thing"])
        self.assertEqual(group["hidden_private"], 1)

    def test_memory_owner_bound(self):
        self.call(action="remember", owner="anu", text="mine")
        other = self.call(action="recall", owner="someone")
        self.assertEqual(other["count"], 0)

    def test_secret_refused_no_echo(self):
        out = self.call(action="remember", owner="anu",
                        text="token: ghp_" + "a" * 30)
        self.assertFalse(out["ok"])
        self.assertNotIn("ghp_", json.dumps(out))
        self.assertEqual(
            self.call(action="recall", owner="anu")["count"], 0)

    def test_forget(self):
        self.call(action="remember", owner="anu", text="forget me")
        out = self.call(action="forget", owner="anu",
                        query="forget me")
        self.assertEqual(out["removed"], 1)

    def test_daily_life_tasks_reminders_brief(self):
        self.call(action="chat", owner="anu",
                  text="add task ship the demo")
        self.call(action="chat", owner="anu",
                  text="remind me to call mum in 2 hours")
        brief = self.call(action="daily", owner="anu")
        self.assertEqual(brief["open_task_count"], 1)
        self.assertEqual(len(brief["upcoming_reminders"]), 1)
        self.assertIn("not connected", brief["github_leg"])
        done = self.call(action="task_done", owner="anu",
                         query="ship")
        self.assertTrue(done["task"]["done"])

    def test_chat_my_day_and_tools(self):
        out = self.call(action="chat", owner="anu", text="my day")
        self.assertEqual(out["routed_action"], "daily")
        out = self.call(action="chat", owner="anu",
                        text="your tools")
        self.assertIn("github", out["reply"])

    def test_chat_unknown_named_not_guessed(self):
        out = self.call(action="chat", owner="anu",
                        text="flibberty gibbet")
        self.assertIsNone(out["routed_action"])
        self.assertIn("Named, not guessed", out["reply"])

    def test_github_write_refused_without_connector(self):
        out = self.call(action="github_issue_create", owner="anu",
                        repo="o/r", title="hi", confirm=True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_connected")

    def test_github_write_needs_confirm(self):
        out = self.call(action="github_issue_create", owner="anu",
                        repo="o/r", title="hi")
        self.assertEqual(out["error_kind"], "refused")

    def test_github_fixture_transport_labelled(self):
        calls = []

        def transport(method, path, payload):
            calls.append((method, path))
            if method == "GET":
                return 200, [{"number": 1, "title": "bug",
                              "html_url": "fixture://1",
                              "state": "open"},
                             {"number": 2, "title": "pr",
                              "pull_request": {}}]
            return 201, {"number": 3, "html_url": "fixture://3"}

        out = self.call(action="github_issues", repo="o/r",
                        transport=transport)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["transport"], "fixture")
        self.assertFalse(out["real"])
        out = self.call(action="github_issue_create", owner="anu",
                        repo="o/r", title="hi", confirm=True,
                        transport=transport)
        self.assertTrue(out["ok"])
        self.assertFalse(out["real"])
        self.assertIn("receipt_hash", out)

    def test_op_id_dedupes(self):
        a = self.call(action="remember", owner="anu", text="once",
                      op_id="m1")
        b = self.call(action="remember", owner="anu", text="once",
                      op_id="m1")
        self.assertTrue(b.get("deduped"))
        self.assertEqual(a["receipt_hash"], b["receipt_hash"])
        self.assertEqual(
            self.call(action="recall", owner="anu")["count"], 1)

    def test_verify_chain_and_tamper(self):
        self.call(action="remember", owner="anu", text="x")
        self.assertTrue(self.call(action="verify", owner="anu")
                        ["verified"])
        data = json.loads(pathlib.Path(self.store).read_text())
        data["receipts"][0]["detail"]["id"] = 999
        pathlib.Path(self.store).write_text(json.dumps(data))
        self.assertFalse(self.call(action="verify", owner="anu")
                         ["verified"])

    def test_sprite_status_booleans_only(self):
        out = self.call(action="sprite")
        self.assertTrue(out["ok"])
        self.assertIsInstance(out["github_connector_present"], bool)
        self.assertIn("off-Sprite", out["connector_credential"])

    def test_persistence_across_reload(self):
        self.call(action="remember", owner="anu",
                  text="survives restart")
        # Fresh call = fresh load from disk, as after Sprite restart.
        out = self.call(action="recall", owner="anu",
                        query="survives")
        self.assertEqual(out["count"], 1)

    def test_owner_required_and_caps(self):
        self.assertFalse(self.call(action="remember",
                                   text="x")["ok"])
        self.assertFalse(self.call(
            action="remember", owner="anu",
            text="x" * (DA.MAX_TEXT + 1))["ok"])

    def test_format(self):
        out = self.call(action="chat", owner="anu", text="my day")
        self.assertIn("open tasks", DA.format_devon_agent_query(out))


if __name__ == "__main__":
    unittest.main()
