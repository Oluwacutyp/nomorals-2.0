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
        self.assertEqual(group["hidden_private"], 0)  # no count leak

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
        self.call(action="connector_set", owner="anu",
                  connector="github", account="anu-gh",
                  present=True, confirm=True)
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

    def test_supersede_current_only_and_history(self):
        a = self.call(action="remember", owner="anu",
                      text="dentist is Dr Ada")
        b = self.call(action="remember", owner="anu",
                      text="dentist is Dr Bello",
                      supersedes=a["memory"]["id"])
        self.assertTrue(b["ok"])
        out = self.call(action="recall", owner="anu",
                        query="dentist")
        self.assertEqual([m["text"] for m in out["memories"]],
                         ["dentist is Dr Bello"])
        self.assertEqual(out["superseded_filtered"], 1)
        self.assertEqual(out["silent_drops"], 0)
        hist = self.call(action="recall", owner="anu",
                         query="dentist", include_superseded=True)
        self.assertEqual(len(hist["memories"]), 2)
        self.assertEqual(hist["memories"][0]["superseded_by"],
                         b["memory"]["id"])
        self.assertEqual(hist["memories"][1]["supersedes"],
                         a["memory"]["id"])
        prof = self.call(action="profile", owner="anu")
        self.assertEqual((prof["memory_count"],
                          prof["superseded_count"]), (1, 1))
        brief = self.call(action="daily", owner="anu")
        self.assertEqual([m["text"]
                          for m in brief["recent_memories"]],
                         ["dentist is Dr Bello"])

    def test_supersede_refusals_hidden_equals_absent(self):
        grp = self.call(action="remember", owner="anu",
                        text="shared plan", scope="group")
        cross = self.call(action="remember", owner="anu",
                          text="takeover", scope="dm",
                          supersedes=grp["memory"]["id"])
        self.assertEqual(cross["error_kind"], "not_found")
        other = self.call(action="remember", owner="someone",
                          text="hijack",
                          supersedes=grp["memory"]["id"])
        self.assertEqual(other["error_kind"], "not_found")
        miss = self.call(action="remember", owner="anu", text="x",
                         supersedes=9999)
        self.assertEqual(miss["error_kind"], "not_found")
        a = self.call(action="remember", owner="anu", text="v1")
        self.call(action="remember", owner="anu", text="v2",
                  supersedes=a["memory"]["id"])
        dbl = self.call(action="remember", owner="anu", text="v3",
                        supersedes=a["memory"]["id"])
        self.assertFalse(dbl["ok"])
        group = self.call(action="recall", owner="anu",
                          scope="group", query="shared")
        self.assertEqual(group["count"], 1)

    def test_measure_fixture_canary_read_only(self):
        self.call(action="remember", owner="anu", text="keep me")
        before = pathlib.Path(self.store).read_text()
        out = self.call(action="measure", owner="anu")
        self.assertTrue(out["ok"])
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertFalse(out["gating_authorized"])
        self.assertEqual(out["passed"], out["total"])
        self.assertEqual(out["stale_precision"], 1.0)
        self.assertEqual(out["stale_recall"], 1.0)
        self.assertTrue(out["owner_store"]["integrity"]["intact"])
        self.assertFalse(DA.devon_agent_is_write("measure"))
        self.assertEqual(pathlib.Path(self.store).read_text(),
                         before)

    def test_measure_names_broken_chain(self):
        a = self.call(action="remember", owner="anu", text="v1")
        self.call(action="remember", owner="anu", text="v2",
                  supersedes=a["memory"]["id"])
        data = json.loads(pathlib.Path(self.store).read_text())
        data["owners"][DA._namespace("anu")]["memories"][1]["supersedes"] = 777
        pathlib.Path(self.store).write_text(json.dumps(data))
        out = self.call(action="measure", owner="anu")
        self.assertFalse(out["owner_store"]["integrity"]["intact"])
        self.assertTrue(out["owner_store"]["integrity"]["dangling"])

    def test_forget_scope_load_bearing(self):
        self.call(action="remember", owner="anu",
                  text="private plan", scope="dm")
        self.call(action="remember", owner="anu",
                  text="shared plan", scope="group")
        out = self.call(action="forget", owner="anu", scope="group",
                        query="plan")
        self.assertEqual(out["removed"], 1)
        dm = self.call(action="recall", owner="anu", query="plan")
        self.assertEqual([m["text"] for m in dm["memories"]],
                         ["private plan"])

    def test_chat_supersede_and_what_changed(self):
        a = self.call(action="remember", owner="anu",
                      text="dentist is Dr Ada")
        out = self.call(
            action="chat", owner="anu",
            text=f"supersede {a['memory']['id']}: "
                 "dentist is Dr Bello")
        self.assertEqual(out["routed_action"], "remember")
        out = self.call(action="chat", owner="anu",
                        text="what changed about dentist")
        self.assertIn("Dr Ada (superseded)", out["reply"])
        self.assertIn("Dr Bello (current)", out["reply"])
        out = self.call(action="chat", owner="anu",
                        text="what do you remember about dentist")
        self.assertNotIn("Dr Ada", out["reply"])


    def test_supersede_strict_types_and_group_measure_scope(self):
        a = self.call(action="remember", owner="anu",
                      text="private v1")
        for bad in (True, "1", -1, 1.5):
            out = self.call(action="remember", owner="anu",
                            text="v2", supersedes=bad)
            self.assertFalse(out["ok"], bad)
        out = self.call(action="recall", owner="anu",
                        include_superseded="false")
        self.assertFalse(out["ok"])
        self.call(action="remember", owner="anu",
                  text="shared v1", scope="group")
        gm = self.call(action="measure", owner="anu", scope="group")
        self.assertEqual(gm["owner_store"]["memories"], 1)
        dm = self.call(action="measure", owner="anu")
        self.assertEqual(dm["owner_store"]["memories"], 2)
        self.assertEqual(a["memory"]["id"], 1)


    def test_forget_tombstone_no_resurrection(self):
        a = self.call(action="remember", owner="anu", text="v1 fact")
        b = self.call(action="remember", owner="anu", text="v2 fact",
                      supersedes=a["memory"]["id"])
        out = self.call(action="forget", owner="anu",
                        query="v2 fact")
        self.assertEqual(out["removed"], 1)
        rec = self.call(action="recall", owner="anu", query="fact",
                        include_superseded=True)
        self.assertEqual(rec["count"], 1)  # v1 stays superseded
        self.assertEqual(rec["memories"][0]["text"], "v1 fact")
        raw = pathlib.Path(self.store).read_text()
        self.assertNotIn("v2 fact", raw)
        meas = self.call(action="measure", owner="anu")
        self.assertTrue(meas["owner_store"]["integrity"]["intact"])
        self.assertEqual(meas["owner_store"]["tombstones"], 1)
        self.assertIn("cross_scope_stale_dm_correction_vs_group_fact",
                      meas["residuals"])
        self.assertEqual(meas["stale_counts"]["tp"], 2)

    def test_op_id_payload_swap_conflict(self):
        a = self.call(action="remember", owner="anu", text="once",
                      op_id="m9")
        swap = self.call(action="remember", owner="anu",
                         text="different", op_id="m9")
        self.assertFalse(swap["ok"])
        again = self.call(action="remember", owner="anu",
                          text="once", op_id="m9")
        self.assertTrue(again["deduped"])
        self.assertEqual(again["memory_id"], a["memory"]["id"])
        self.assertEqual(
            self.call(action="recall", owner="anu")["count"], 1)

    def test_measure_corrupt_store_named(self):
        self.call(action="remember", owner="anu", text="x")
        pathlib.Path(self.store).write_text("{corrupt")
        out = self.call(action="measure", owner="anu")
        self.assertEqual(out["owner_store"]["store_health"],
                         "corrupt_named_not_pristine")
        self.assertFalse(out["owner_store"]["integrity"]["intact"])

    def test_onboard_learns_never_hardcoded(self):
        out = self.call(action="onboard", owner="new-user")
        self.assertEqual(out["identity"], {})
        self.assertIn("call_me", out["missing_fields"])
        self.assertIn("hardcoded", out["note"])
        out = self.call(action="chat", owner="new-user",
                        text="call me Ada")
        self.assertEqual(out["routed_action"], "learn")
        out = self.call(action="chat", owner="new-user",
                        text="who am I")
        self.assertIn("call_me=Ada", out["reply"])
        self.assertIn("timezone", out["reply"])  # missing named

    def test_contradictory_users_isolated_supersession(self):
        for owner, name, tz in (("user-a", "Ada", "Africa/Lagos"),
                                ("user-b", "Bello",
                                 "America/Denver")):
            self.call(action="learn", owner=owner,
                      field="call_me", text=name)
            self.call(action="learn", owner=owner,
                      field="timezone", text=tz)
        self.call(action="learn", owner="user-a",
                  field="call_me", text="Adaeze")
        pa = self.call(action="profile", owner="user-a")
        pb = self.call(action="profile", owner="user-b")
        self.assertEqual(pa["identity"]["call_me"], "Adaeze")
        self.assertEqual(pb["identity"],
                         {"call_me": "Bello",
                          "timezone": "America/Denver"})
        self.assertNotEqual(pa["namespace"], pb["namespace"])
        self.assertNotIn("Bello", json.dumps(pa))
        self.assertNotIn("Ada", json.dumps(pb))
        # Same op_id, both users write (namespace-keyed ops).
        a = self.call(action="remember", owner="user-a",
                      text="mine", op_id="op1")
        b = self.call(action="remember", owner="user-b",
                      text="mine", op_id="op1")
        self.assertTrue(a["ok"] and b["ok"])
        self.assertFalse(b.get("deduped"))

    def test_group_learns_no_private_identity_or_account(self):
        self.call(action="learn", owner="user-a",
                  field="call_me", text="Ada")
        self.call(action="learn", owner="user-a",
                  field="display_name", text="Ada Public",
                  scope="group")
        self.call(action="connector_set", owner="user-a",
                  connector="github", account="ada-gh",
                  present=True, confirm=True)
        group = self.call(action="profile", owner="user-a",
                          scope="group")
        self.assertEqual(group["identity"],
                         {"display_name": "Ada Public"})
        self.assertNotIn("ada-gh", json.dumps(group))
        conns = self.call(action="connectors", owner="user-a",
                          scope="group")
        self.assertEqual(conns["connectors"],
                         {"github": {"present": True}})
        self.assertEqual(group["open_tasks"], 0)
        self.assertEqual(group["turns"], 0)

    def test_connector_per_user_gates_github_write(self):
        self.call(action="connector_set", owner="user-a",
                  connector="github", present=True, confirm=True)
        out = self.call(action="github_issue_create",
                        owner="user-b", repo="o/r", title="hi",
                        confirm=True,
                        transport=lambda m, p, b: (201, {}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_connected")
        self.assertIn("this user", out["error"])
        bad = self.call(action="connector_set", owner="user-b",
                        connector="github",
                        account="token: ghp_" + "a" * 30,
                        present=True, confirm=True)
        self.assertFalse(bad["ok"])
        self.assertNotIn("ghp_", json.dumps(bad))

    def test_learn_secret_field_and_value_refused(self):
        for kw in ({"field": "api_key", "text": "x"},
                   {"field": "call_me",
                    "text": "token: ghp_" + "a" * 30}):
            out = self.call(action="learn", owner="user-a", **kw)
            self.assertFalse(out["ok"])
            self.assertNotIn("ghp_", json.dumps(out))
        prof = self.call(action="profile", owner="user-a")
        self.assertEqual(prof["identity"], {})

    def test_measure_canary_contradictory_no_leak(self):
        out = self.call(action="measure", owner="anu")
        names = {c["name"]: c["passed"] for c in out["checks"]}
        for name in ("contradictory_users_isolated",
                     "connectors_per_user_no_bleed",
                     "group_learns_no_private_identity",
                     "same_op_id_both_users_write"):
            self.assertTrue(names[name], name)
        self.assertFalse(out["gating_authorized"])

    def test_settings_have_all_default_off_on_reset_per_user(self):
        out = self.call(action="settings", owner="user-a")
        self.assertTrue(all(out["settings"].values()))
        for key in ("commands", "economy", "gang", "federation",
                    "ux_buttons", "instant_feedback"):
            self.assertIn(key, out["settings"])
        off = self.call(action="settings_set", owner="user-a",
                        field="clan", text="off")
        self.assertTrue(off["ok"], off)
        self.assertFalse(off["settings"]["gang"])
        other = self.call(action="settings", owner="user-b")
        self.assertTrue(other["settings"]["gang"])
        chat = self.call(action="chat", owner="user-a",
                         text="turn on federation")
        self.assertEqual(chat["routed_action"], "settings_set")
        bad = self.call(action="settings_set", owner="user-a",
                        field="nope", text="off")
        self.assertFalse(bad["ok"])
        reset = self.call(action="chat", owner="user-a",
                          text="reset settings")
        self.assertIn("have-all", reset["reply"])
        self.assertTrue(self.call(
            action="settings", owner="user-a")["settings"]["gang"])
        self.assertFalse(DA.devon_agent_is_write("settings"))
        self.assertTrue(DA.devon_agent_is_write("settings_set"))

    def test_github_read_never_rides_production_account(self):
        os.environ["GITHUB_TOKEN"] = "fixture-env-token"
        seen = {}
        def transport(method, path, payload):
            seen["call"] = (method, path)
            return 200, [{"number": 1, "title": "t",
                          "html_url": "u", "state": "open"}]
        out = self.call(action="github_issues", owner="user-a",
                        repo="someone/project",
                        transport=transport)
        self.assertTrue(out["ok"], out)
        self.assertIn("production account not used",
                      out["credential"])
        help_out = self.call(action="help")
        self.assertNotIn("Oluwacutyp",
                         json.dumps(help_out))
        self.assertIn("github issues owner/repo",
                      help_out["examples"])



if __name__ == "__main__":
    unittest.main()
