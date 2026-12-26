"""Team OS organ tests: idle waiting is structurally impossible."""

import json
import os
import sys
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.tools import team_os as team_module  # noqa: E402
from nomorals.tools.team_os import team_os  # noqa: E402


class TeamOSTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "team.json")
        self.now = 1_700_000_000.0
        for name, depts in (("anu-muse", ["queue", "team-os"]),
                            ("merlin", ["runtime", "graph"]),
                            ("striker", ["breaker", "media"]),
                            ("vrede", ["core", "ci"])):
            out = self.call("register", member=name, departments=depts)
            assert out["ok"], out

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, action, **kw):
        kw.setdefault("path", self.path)
        kw.setdefault("now", self.now)
        return team_os(action=action, **kw)

    def claim(self, member="anu-muse", title="CI queue audit",
              department="queue", files=None):
        out = self.call("claim", member=member, title=title,
                        department=department, files=files or [])
        assert out["ok"], out
        return out

    def test_claim_assigns_rotating_roles(self):
        out = self.claim()
        roles = out["roles"]
        self.assertEqual(roles["author"], "anu-muse")
        self.assertNotEqual(roles["reviewer"], "anu-muse")
        self.assertNotEqual(roles["breaker"], "anu-muse")
        self.assertNotEqual(roles["reviewer"], roles["breaker"])

    def test_file_claim_conflict_refused(self):
        self.claim(files=["nomorals/tools/registry.py"])
        out = self.call("claim", member="merlin", title="registry work",
                        department="runtime",
                        files=["nomorals/tools/registry.py"])
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "conflict")

    def test_directory_claim_conflicts_with_file_inside(self):
        self.claim(files=["nomorals/tools"])
        out = self.call("claim", member="striker", title="media slice",
                        department="media",
                        files=["nomorals/tools/media.py"])
        self.assertFalse(out["ok"])

    def test_blocked_lane_emits_parallel_successors(self):
        lane = self.claim()["lane"]["id"]
        out = self.call("block", lane=lane, member="anu-muse",
                        blocker_kind="ci", detail="59 queued runs")
        self.assertTrue(out["ok"], out)
        self.assertGreaterEqual(len(out["successors"]), 2)
        kinds = {s["kind"] for s in out["successors"]}
        self.assertIn("queue-audit", kinds)
        self.assertIn("parallel-disjoint", kinds)
        for successor in out["successors"]:
            self.assertEqual(successor["state"], "unclaimed")
            self.assertEqual(successor["parent"], lane)
            # Successors spread to teammates before stacking on owner.
            self.assertNotEqual(successor["suggested_owner"],
                                "anu-muse")

    def test_every_blocker_kind_emits_successors(self):
        for kind in ("review", "decision", "dependency", "access",
                     "unknown"):
            lane = self.claim(title=f"lane {kind}")["lane"]["id"]
            out = self.call("block", lane=lane, member="anu-muse",
                            blocker_kind=kind)
            self.assertTrue(out["ok"], out)
            self.assertGreaterEqual(len(out["successors"]), 2, kind)

    def test_landed_lane_emits_successors_before_report(self):
        lane = self.claim()["lane"]["id"]
        out = self.call("land", lane=lane, member="anu-muse",
                        evidence="PR merged abc")
        self.assertTrue(out["ok"], out)
        kinds = {s["kind"] for s in out["successors"]}
        self.assertEqual(kinds, {"post-merge-measure",
                                 "successor-department",
                                 "train-advance"})

    def test_successor_is_claimable(self):
        lane = self.claim()["lane"]["id"]
        blocked = self.call("block", lane=lane, member="anu-muse",
                            blocker_kind="review")
        successor = blocked["successors"][0]
        out = self.call("claim", member=successor["suggested_owner"],
                        lane=successor["id"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["lane"]["state"], "active")

    def test_heartbeat_extends_and_wrong_owner_refused(self):
        lane = self.claim()["lane"]["id"]
        self.now += 600
        out = self.call("heartbeat", lane=lane, member="anu-muse")
        self.assertTrue(out["ok"], out)
        self.assertGreater(out["expires_at"], self.now)
        out = self.call("heartbeat", lane=lane, member="merlin")
        self.assertFalse(out["ok"])

    def test_expired_claim_reemits_handover_successor(self):
        lane = self.claim()["lane"]["id"]
        self.now += 7200  # past the 3600s TTL, no heartbeat
        board = self.call("board")
        self.assertTrue(board["ok"], board)
        expired = board["expired_on_sweep"]
        self.assertEqual([e["lane"] for e in expired], [lane])
        self.assertIsNotNone(expired[0]["successor"])
        self.assertNotEqual(expired[0]["suggested_owner"], "anu-muse")

    def test_board_assigns_every_idle_member(self):
        self.claim()  # only anu-muse busy
        board = self.call("board")
        self.assertEqual(set(board["idle_members"]),
                         {"merlin", "striker", "vrede"})
        assigned = {a["member"] for a in board["idle_assignments"]}
        self.assertEqual(assigned, {"merlin", "striker", "vrede"})

    def test_board_generates_expansion_when_no_successors(self):
        board = self.call("board")
        self.assertEqual(len(board["idle_assignments"]), 4)
        titles = " ".join(a["title"]
                          for a in board["idle_assignments"])
        self.assertIn("department slice", titles)

    def test_handover_moves_ownership_and_roles(self):
        lane = self.claim()["lane"]["id"]
        out = self.call("handover", lane=lane, member="anu-muse",
                        to="striker")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["lane"]["owner"], "striker")
        self.assertEqual(out["roles"]["author"], "striker")

    def test_release_reemits_reclaim_successor(self):
        lane = self.claim(files=["a.py"])["lane"]["id"]
        out = self.call("release", lane=lane, member="anu-muse",
                        reason="rotating")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["successor"]["files"], ["a.py"])

    def test_debate_quorum_and_dissent_preserved(self):
        decision = self.call("propose", member="merlin",
                             title="Merge order",
                             proposal="20 then 21 then 19")
        did = decision["decision"]["id"]
        early = self.call("decide", decision=did, member="merlin",
                          outcome="adopted")
        self.assertFalse(early["ok"])  # strict majority of 4 is 3 heard
        self.call("position", decision=did, member="striker",
                  stance="oppose", argument="27 hermeticity first")
        self.call("position", decision=did, member="vrede",
                  stance="support", argument="order is reconciled")
        two_heard = self.call("decide", decision=did, member="merlin",
                              outcome="adopted")
        self.assertFalse(two_heard["ok"])  # 2 of 4 is not a majority
        self.call("position", decision=did, member="anu-muse",
                  stance="support", argument="queue order checked")
        out = self.call("decide", decision=did, member="merlin",
                        outcome="adopted 20-21-19")
        self.assertTrue(out["ok"], out)
        outcome = out["decision"]["outcome"]
        self.assertEqual(outcome["tally"]["oppose"], 1)
        self.assertEqual(outcome["dissent"][0]["member"], "striker")
        self.assertIn("receipt_hash", outcome)

    def test_merge_train_readiness_computed(self):
        self.call("train_add", member="anu-muse", ref="PR20",
                  title="partial parity")
        self.call("train_add", member="merlin", ref="PR21",
                  title="lint 3",
                  depends_on=["PR20"])
        train = {e["ref"]: e for e in self.call("train")["train"]}
        self.assertTrue(train["PR20"]["ready"])
        self.assertFalse(train["PR21"]["ready"])
        self.assertEqual(train["PR21"]["waiting_on"], ["PR20"])
        early = self.call("train_land", member="merlin", ref="PR21")
        self.assertFalse(early["ok"])
        self.call("train_land", member="anu-muse", ref="PR20")
        train = {e["ref"]: e for e in self.call("train")["train"]}
        self.assertTrue(train["PR21"]["ready"])

    def test_receipt_chain_verifies_and_tamper_breaks(self):
        lane = self.claim()["lane"]["id"]
        self.call("block", lane=lane, member="anu-muse",
                  blocker_kind="ci")
        self.assertTrue(self.call("verify")["ok"])
        with open(self.path, encoding="utf-8") as fh:
            state = json.load(fh)
        state["receipts"][0]["actor"] = "forged"
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        self.assertFalse(self.call("verify")["ok"])

    def test_corrupt_store_refused_not_overwritten(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        out = self.call("board")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "store_corrupt")
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{not json")

    def test_plain_words(self):
        out = team_os(action="plain", query="status board",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        out = team_os(action="plain",
                      query="claim graph tranche for merlin",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        lane = out["lane"]["id"]
        out = team_os(action="plain",
                      query=f"block {lane} on review by merlin: seam pending",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertGreaterEqual(len(out["successors"]), 2)
        out = team_os(action="plain", query="who is idle",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertIn("idle_assignments", out)

    def test_board_export_import_roundtrip_and_idempotent(self):
        lane = self.claim(files=["nomorals/tools/team_os.py"])["lane"]["id"]
        blocked = self.call("block", lane=lane, member="anu-muse",
                            blocker_kind="ci", detail="queued")
        self.assertTrue(blocked["ok"], blocked)
        trained = self.call("train_add", ref="PR52",
                            title="team os", lane=lane,
                            member="anu-muse")
        self.assertTrue(trained["ok"], trained)
        exported = self.call("export_board")
        self.assertTrue(exported["ok"], exported)
        snapshot = exported["snapshot"]
        self.assertEqual(snapshot["schema"], "team-os-board/1")
        other = os.path.join(self.tmp.name, "other.json")
        imported = team_os(action="import_board", board=snapshot,
                           member="anu-muse", path=other,
                           now=self.now)
        self.assertTrue(imported["ok"], imported)
        self.assertEqual(imported["imported"]["members"], 4)
        self.assertGreaterEqual(imported["imported"]["lanes"], 4)
        board = team_os(action="board", path=other, now=self.now)
        self.assertIn(lane, board["blocked"])
        self.assertEqual(board["merge_train"][0]["ref"], "PR52")
        again = team_os(action="import_board", board=snapshot,
                        member="anu-muse", path=other, now=self.now)
        self.assertTrue(again["ok"], again)
        self.assertEqual(again["imported"]["lanes"], 0)
        self.assertGreater(again["skipped"]["lanes"], 0)
        self.assertTrue(team_os(action="verify", path=other,
                                now=self.now)["ok"])

    def test_board_import_tamper_and_dry_run(self):
        snapshot = self.call("export_board")["snapshot"]
        tampered = json.loads(json.dumps(snapshot))
        tampered["members"][0]["departments"] = ["forged"]
        out = self.call("import_board", board=tampered)
        self.assertFalse(out["ok"])
        other = os.path.join(self.tmp.name, "dry.json")
        dry = team_os(action="import_board", board=snapshot,
                      dry_run=True, path=other, now=self.now)
        self.assertTrue(dry["ok"], dry)
        self.assertFalse(os.path.exists(other))

    def test_board_import_conflict_policy(self):
        lane = self.claim(title="original")["lane"]["id"]
        snapshot = self.call("export_board")["snapshot"]
        # Same lane id, different title, rehashed snapshot.
        changed = json.loads(json.dumps(snapshot))
        for item in changed["lanes"]:
            if item["id"] == lane:
                item["title"] = "changed elsewhere"
        core = {k: v for k, v in changed.items()
                if k != "snapshot_hash"}
        import hashlib
        changed["snapshot_hash"] = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        refused = self.call("import_board", board=changed)
        self.assertFalse(refused["ok"])
        skipped = self.call("import_board", board=changed,
                            member="anu-muse",
                            conflict_policy="skip")
        self.assertTrue(skipped["ok"], skipped)
        self.assertEqual(skipped["conflicts"][0]["id"], lane)

    def test_legacy_claim_migration_varied_keys_and_successors(self):
        claims = [
            {"id": "old-1", "name": "Media hardening",
             "assignee": "striker", "team": "media",
             "paths": ["nomorals/tools/media.py"],
             "status": "waiting", "blocker_type": "review",
             "blocker_detail": "seam pending"},
            {"external_id": "old-2", "task": "Graph tranche",
             "owner": "new-muse", "area": "graph",
             "status": "in progress", "files": []},
            {"ref": "PR19", "summary": "Composition",
             "member": "merlin", "department": "runtime",
             "status": "merged"},
        ]
        out = self.call("migrate_claims", claims=claims,
                        member="anu-muse", source="legacy-board")
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["migrated"]), 3)
        self.assertGreaterEqual(len(out["successors"]), 5)
        board = self.call("board")
        names = {m["name"] for m in board["members"]}
        self.assertIn("new-muse", names)
        again = self.call("migrate_claims", claims=claims,
                          member="anu-muse", source="legacy-board")
        self.assertEqual(len(again["migrated"]), 0)
        self.assertEqual(len(again["skipped"]), 3)

    def test_legacy_claim_migration_dry_run_and_conflicts(self):
        self.claim(files=["nomorals/tools/registry.py"])
        claims = [{"id": "old-x", "title": "Registry rival",
                   "owner": "merlin", "department": "runtime",
                   "status": "active",
                   "files": ["nomorals/tools/registry.py"]}]
        dry = self.call("migrate_claims", claims=claims,
                        dry_run=True, conflict_policy="skip")
        self.assertTrue(dry["ok"], dry)
        self.assertEqual(len(dry["conflicts"]), 1)
        self.assertEqual(len(dry["migrated"]), 0)
        refused = self.call("migrate_claims", claims=claims)
        self.assertFalse(refused["ok"])
        lanes = self.call("lanes")["lanes"]
        self.assertFalse(any(lane.get("source_id") == "old-x"
                             for lane in lanes))

    def test_legacy_expired_active_claim_emits_handover(self):
        claims = [{"id": "old-stale", "title": "Stale lane",
                   "owner": "vrede", "department": "ci",
                   "status": "active", "files": ["a.py"],
                   "heartbeat_at": self.now - 7200,
                   "expires_at": self.now - 3600}]
        out = self.call("migrate_claims", claims=claims,
                        member="anu-muse")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["migrated"][0]["state"], "expired")
        self.assertEqual(len(out["successors"]), 1)

    def test_plain_export_board(self):
        out = team_os(action="plain", query="export board",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "export_board")
        self.assertIn("snapshot_hash", out)

    def test_import_migrate_require_known_actor(self):
        # Fix-head actor rule carried onto successor mutations:
        # anonymous/ghost import+migration refused, dry_run plans
        # mutate nothing, receipts name the true actor.
        snapshot = self.call("export_board")["snapshot"]
        for kw in ({}, {"member": "ghost"}):
            refused = self.call("import_board", board=snapshot, **kw)
            self.assertFalse(refused["ok"], refused)
            refused = self.call(
                "migrate_claims",
                claims=[{"id": "x1", "title": "T", "owner": "merlin",
                         "status": "merged"}], **kw)
            self.assertFalse(refused["ok"], refused)
        dry = self.call("import_board", board=snapshot, dry_run=True)
        self.assertTrue(dry["ok"], dry)
        out = self.call("migrate_claims", member="anu-muse",
                        claims=[{"id": "x1", "title": "T",
                                 "owner": "merlin",
                                 "status": "merged"}])
        self.assertTrue(out["ok"], out)
        with open(self.path, encoding="utf-8") as fh:
            receipts = json.load(fh)["receipts"]
        receipt = [r for r in receipts
                   if r["kind"] == "migrate_claims"][-1]
        self.assertEqual(receipt["actor"], "anu-muse")
        self.assertTrue(team_module.team_os_is_write("export_board"))

    def test_unknown_member_and_bad_ttl_refused(self):
        out = self.call("claim", member="ghost", title="x")
        self.assertFalse(out["ok"])
        out = self.call("claim", member="merlin", title="x",
                        ttl_seconds=5)
        self.assertFalse(out["ok"])

    def test_unblock_restores_active(self):
        lane = self.claim()["lane"]["id"]
        self.call("block", lane=lane, member="anu-muse",
                  blocker_kind="ci")
        out = self.call("unblock", lane=lane, member="anu-muse")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["lane"]["state"], "active")
        self.assertIsNone(out["lane"]["blocker"])

    def _rich_board(self):
        lane = self.claim(
            title="<script>alert(1)</script> | caf\u00e9",
            files=["nomorals/tools/team_os.py"])["lane"]["id"]
        blocked = self.call("block", lane=lane, member="anu-muse",
                            blocker_kind="ci",
                            detail="queued <b>& runs")
        assert blocked["ok"], blocked
        for kw in ({"ref": "PR65", "title": "board migration",
                    "lane": lane},
                   {"ref": "PR66", "title": "render successor",
                    "depends_on": ["PR65"]}):
            trained = self.call("train_add", member="anu-muse", **kw)
            assert trained["ok"], trained
        decision = self.call("propose", member="merlin",
                             title="Render order",
                             proposal="markdown first")
        self.call("position", decision=decision["decision"]["id"],
                  member="striker", stance="support",
                  argument="plain text travels")
        return lane

    def test_render_board_formats_and_sections(self):
        lane = self._rich_board()
        expected = {"markdown": "text/markdown",
                    "html": "text/html", "ascii": "text/plain"}
        for fmt, content_type in expected.items():
            out = self.call("render_board", format=fmt)
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["format"], fmt)
            self.assertEqual(out["content_type"], content_type)
            rendered = out["rendered"]
            for needle in ("Members and departments", "anu-muse",
                            "queue", "Lanes by state", "blocked",
                            "Blocked lanes and successors", lane,
                            "Idle assignments", "Merge train "
                            "readiness", "PR65", "ready", "PR66",
                            "waiting", "Decisions", "Render order",
                            "receipt head", out["receipt_head"]):
                self.assertIn(needle, rendered, (fmt, needle))
            self.assertEqual(out["source"], "current_board")
            self.assertEqual(out["counts"]["members"], 4)

    def test_render_board_escaping_no_script(self):
        self._rich_board()
        html_out = self.call("render_board", format="html")
        self.assertNotIn("<script>", html_out["rendered"])
        self.assertIn("&lt;script&gt;", html_out["rendered"])
        self.assertIn("&lt;b&gt;&amp;", html_out["rendered"])
        md = self.call("render_board", format="markdown")
        self.assertIn("\\<script\\>", md["rendered"])
        self.assertIn("\\|", md["rendered"])
        ascii_out = self.call("render_board", format="text")
        self.assertEqual(ascii_out["format"], "ascii")
        ascii_out["rendered"].encode("ascii")  # must not raise
        self.assertNotIn("caf\u00e9", ascii_out["rendered"])

    def test_render_board_plain_words(self):
        self._rich_board()
        for query, fmt in (("render board", "markdown"),
                           ("render board as markdown", "markdown"),
                           ("render board as html", "html"),
                           ("show board as ascii", "ascii")):
            out = team_os(action="plain", query=query,
                          path=self.path, now=self.now)
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["action"], "render_board")
            self.assertEqual(out["format"], fmt)

    def test_render_board_deterministic_and_snapshot(self):
        self._rich_board()
        first = self.call("render_board", format="markdown")
        second = self.call("render_board", format="markdown")
        self.assertEqual(first["rendered"], second["rendered"])
        snapshot = self.call("export_board")["snapshot"]
        other = os.path.join(self.tmp.name, "render-only.json")
        out = team_os(action="render_board", format="html",
                      board=snapshot, path=other, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["source"], "supplied_snapshot")
        self.assertEqual(out["snapshot_hash"],
                         snapshot["snapshot_hash"])
        self.assertFalse(os.path.exists(other))
        tampered = json.loads(json.dumps(snapshot))
        tampered["members"][0]["name"] = "forged"
        refused = team_os(action="render_board", board=tampered,
                          path=other, now=self.now)
        self.assertFalse(refused["ok"])

    def test_render_board_caps_named_and_bad_input(self):
        self._rich_board()
        out = self.call("render_board", format="markdown",
                        max_items=1)
        self.assertTrue(out["ok"], out)
        self.assertGreater(out["truncated"]["members"], 0)
        self.assertIn("Truncated:", out["rendered"])
        self.assertIn("max_items=1 per section", out["rendered"])
        self.assertEqual(out["caps"]["max_items_per_section"], 1)
        for kw in ({"format": "pdf"}, {"max_items": 0},
                   {"max_items": 513}, {"max_items": True}):
            refused = self.call("render_board", **kw)
            self.assertFalse(refused["ok"], kw)

    def test_registry_wrapper_forwards_board_claims_and_render(self):
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                captured["name"] = name
                captured["kw"] = kw

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        register(FakeRegistry())
        self.assertEqual(captured["name"], "team_os")
        fn = captured["fn"]
        snapshot = self.call("export_board")["snapshot"]
        os.environ["NOMORALS_TEAM_OS_PATH"] = self.path
        try:
            dry = fn(action="import_board", board=snapshot,
                     dry_run=True, conflict_policy="skip")
            self.assertTrue(dry["ok"], dry)
            self.assertTrue(dry["dry_run"])
            migrated = fn(
                action="migrate_claims", dry_run=True,
                source="wrapper-test",
                claims=[{"id": "w-1", "title": "Wrapper lane",
                         "owner": "merlin", "status": "queued"}])
            self.assertTrue(migrated["ok"], migrated)
            self.assertEqual(len(migrated["migrated"]), 1)
            rendered = fn(action="render_board", format="html",
                          max_items=2)
            self.assertTrue(rendered["ok"], rendered)
            self.assertEqual(rendered["format"], "html")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]

    def test_endpoint_render_post_only_and_post_render(self):
        from types import SimpleNamespace

        from nomorals.api.devon_endpoints import DevonEndpoints
        self._rich_board()
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = self.path
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})

            # Current-board render sweeps/generates: POST-only
            # under the fix-head GET rule, never a GET read.
            with self.assertRaises(Exception) as ctx:
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "render_board"}))
            self.assertIn("POST-only", str(ctx.exception))
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "render_board",
                              "format": "html", "max_items": 5}))
            self.assertEqual(status, 200)
            out = json.loads(payload)
            self.assertEqual(out["format"], "html")
            self.assertIn("Team OS board", out["rendered"])
            with self.assertRaises(Exception) as ctx:
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "claim", "member": "merlin",
                            "title": "sneaky"}))
            self.assertIn("POST-only", str(ctx.exception))
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "render_board",
                              "format": "ascii"}))
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(payload)["format"],
                             "ascii")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]


class TeamOSBreakerRegressionTests(unittest.TestCase):
    """Striker BROKEN findings 1-10 on a2bb4cc, each test-pinned."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "team.json")
        self.now = 1_700_000_000.0
        for name in ("Anu", "Merlin", "Striker", "Vrede"):
            out = self.call("register", member=name,
                            departments=["core"])
            assert out["ok"], out

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, action, **kw):
        kw.setdefault("path", self.path)
        kw.setdefault("now", self.now)
        return team_os(action=action, **kw)

    def claim(self, member="Anu", title="Audit", files=None):
        out = self.call("claim", member=member, title=title,
                        department="core", files=files or [])
        assert out["ok"], out
        return out["lane"]["id"]

    def store(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def raw(self):
        with open(self.path, "rb") as fh:
            return fh.read()

    # 1+2: GET/read truthfulness — snapshot pure, board is a write.
    def test_snapshot_is_pure_read_board_is_write(self):
        lane = self.claim()
        self.now += 7200  # past TTL: sweep is pending
        before = self.raw()
        snap = self.call("snapshot")
        self.assertTrue(snap["ok"], snap)
        self.assertTrue(snap["read_only"])
        self.assertEqual(snap["sweep_pending"], [lane])
        self.assertEqual(snap["expired_on_sweep"], [])
        self.assertEqual(self.raw(), before)
        for action in ("train", "verify", "members", "lanes",
                       "decisions"):
            self.assertTrue(self.call(action)["ok"], action)
            self.assertEqual(self.raw(), before, action)
        self.assertIn("snapshot", team_module.READ_ACTIONS)
        for write in ("status", "board", "claim", "land", "plain",
                      "register", "train_land", "export_board",
                      "import_board", "migrate_claims"):
            self.assertTrue(team_module.team_os_is_write(write), write)
        board = self.call("board")
        self.assertFalse(board["read_only"])
        self.assertEqual([e["lane"] for e in board["expired_on_sweep"]],
                         [lane])
        self.assertNotEqual(self.raw(), before)

    def test_endpoint_get_never_mutates(self):
        from nomorals.api.devon_endpoints import (DevonEndpoints,
                                                  HttpError)
        service = object.__new__(DevonEndpoints)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {}, json=lambda: body or {})

        with mock.patch.dict(os.environ,
                             {"NOMORALS_TEAM_OS_PATH": self.path}):
            for action in ("claim", "land", "block", "register",
                           "board", "status", "plain", "train_land",
                           "export_board", "import_board",
                           "migrate_claims"):
                with self.assertRaises(HttpError) as caught:
                    service.h_devon_team_os(request(
                        "GET", query={"action": action,
                                      "member": "Anu"}))
                self.assertEqual(caught.exception.status, 400, action)
            status, _ctype, raw = service.h_devon_team_os(
                request("GET", query={"action": "snapshot"}))
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(raw)["read_only"])
            with self.assertRaises(HttpError):  # content on GET
                service.h_devon_team_os(request(
                    "GET", query={"action": "snapshot",
                                  "member": "Anu"}))
            with self.assertRaises(HttpError):  # unknown POST field
                service.h_devon_team_os(request(
                    "POST", body={"action": "board", "bogus": 1}))
            status, _ctype, _raw = service.h_devon_team_os(
                request("POST", body={"action": "board"}))
            self.assertEqual(status, 200)

    # 3: actor/owner authorization, true-actor receipts, register.
    def test_non_owner_and_anonymous_lane_actions_refused(self):
        lane = self.claim()
        for action, kw in (
                ("block", {"blocker_kind": "ci"}),
                ("land", {"evidence": "done"}),
                ("release", {}),
                ("handover", {"to": "Vrede"}),
                ("heartbeat", {})):
            anonymous = self.call(action, lane=lane, **kw)
            self.assertFalse(anonymous["ok"], (action, anonymous))
            stranger = self.call(action, lane=lane, member="Merlin",
                                 **kw)
            self.assertFalse(stranger["ok"], (action, stranger))
            self.assertEqual(stranger["error_kind"], "forbidden",
                             action)
        ghost = self.call("land", lane=lane, member="Ghost",
                          evidence="done")
        self.assertFalse(ghost["ok"])
        empty = self.call("land", lane=lane, member="Anu",
                          evidence="")
        self.assertFalse(empty["ok"])  # evidence is required

    def test_override_records_true_actor(self):
        lane = self.claim()
        out = self.call("land", lane=lane, member="Merlin",
                        evidence="merged while owner offline",
                        override=True)
        self.assertTrue(out["ok"], out)
        receipt = [r for r in self.store()["receipts"]
                   if r["kind"] == "land"][-1]
        self.assertEqual(receipt["actor"], "Merlin")
        self.assertTrue(receipt["detail"]["override"])

    def test_register_overwrite_refused_update_receipted(self):
        refused = self.call("register", member="Striker",
                            departments=["hijacked"])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "conflict")
        members = {m["name"]: m
                   for m in self.call("members")["members"]}
        self.assertEqual(members["Striker"]["departments"], ["core"])
        updated = self.call("register", member="Striker",
                            departments=["breaker"], override=True)
        self.assertTrue(updated["ok"], updated)
        receipt = self.store()["receipts"][-1]
        self.assertEqual(receipt["kind"], "register_update")
        self.assertEqual(receipt["detail"]["previous"], ["core"])

    # 4: live caps + archive + bounded receipts; landing at cap.
    def test_terminal_history_does_not_brick_claims(self):
        with mock.patch.object(team_module, "MAX_LANES", 10), \
                mock.patch.object(team_module,
                                  "MAX_ARCHIVED_LANES", 2):
            for index in range(4):
                lane = self.claim(title=f"lane {index}")
                out = self.call("land", lane=lane, member="Anu",
                                evidence="done")
                self.assertTrue(out["ok"], out)
            # Successors are live but claims still work after they
            # are claimed/landed; archived history stays bounded.
            state = self.store()
            terminal = [item for item in state["lanes"].values()
                        if item["state"] == "landed"]
            self.assertLessEqual(len(terminal), 2)

    def test_land_at_live_cap_and_receipt_rotation(self):
        lane = self.claim()
        with mock.patch.object(team_module, "MAX_LANES", 1):
            refused = self.call("claim", member="Merlin",
                                title="one too many")
            self.assertFalse(refused["ok"])
            self.assertEqual(refused["error_kind"], "cap")
            landed = self.call("land", lane=lane, member="Anu",
                               evidence="done at cap")
            self.assertTrue(landed["ok"], landed)
            self.assertEqual(len(landed["successors"]), 3)
        with mock.patch.object(team_module, "MAX_RECEIPTS", 5):
            for index in range(8):
                self.call("register", member=f"extra-{index}",
                          departments=[])
            state = self.store()
            self.assertLessEqual(len(state["receipts"]), 5)
            self.assertIsNotNone(state["receipt_anchor"])
            self.assertGreater(state["receipt_anchor"]["dropped"], 0)
            self.assertTrue(self.call("verify")["ok"])

    def test_block_unblock_cycle_does_not_grow_successors(self):
        lane = self.claim()
        first = self.call("block", lane=lane, member="Anu",
                          blocker_kind="ci")
        self.assertGreaterEqual(len(first["successors"]), 2)
        self.call("unblock", lane=lane, member="Anu")
        second = self.call("block", lane=lane, member="Anu",
                           blocker_kind="ci")
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["successors"], [])

    # 5: path-spelling conflict bypass.
    def test_path_spelling_variants_conflict(self):
        self.claim(files=["nomorals/tools/x.py"])
        for spelling in ("./nomorals/tools/x.py",
                         "/nomorals/tools/x.py",
                         "nomorals//tools/x.py",
                         "nomorals/tools/../tools/x.py",
                         "nomorals/./tools/x.py"):
            out = self.call("claim", member="Merlin", title="sneak",
                            files=[spelling])
            self.assertFalse(out["ok"], spelling)
            self.assertEqual(out["error_kind"], "conflict", spelling)
        escape = self.call("claim", member="Merlin", title="escape",
                           files=["../outside.py"])
        self.assertFalse(escape["ok"])

    # 6: malformed store + depends_on type/length, named errors.
    def test_malformed_store_named_refusal_not_crash(self):
        for payload in ('{"schema": "team-os/1"}',
                        '{"schema": "team-os/1", "members": [],'
                        ' "lanes": {}, "decisions": {}, "train": [],'
                        ' "receipts": [], "counters":'
                        ' {"lane": 0, "decision": 0}}',
                        '{"schema": "team-os/1", "members": {},'
                        ' "lanes": {"lane-1-x": {"id": "lane-1-x"}},'
                        ' "decisions": {}, "train": [],'
                        ' "receipts": [], "counters":'
                        ' {"lane": 1, "decision": 0}}'):
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.write(payload)
            out = self.call("snapshot")
            self.assertFalse(out["ok"], payload)
            self.assertEqual(out["error_kind"], "store_corrupt")
            with open(self.path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), payload)

    def test_depends_on_type_and_length_validated(self):
        for depends in (123, {"PR1": True}, ["PR1"] * 100_000,
                        [123], ["x" * 500]):
            out = self.call("train_add", member="Anu", ref="PR9",
                            depends_on=depends)
            self.assertFalse(out["ok"], type(depends))
        ok = self.call("train_add", member="Anu", ref="PR9",
                       depends_on=["PR8", "PR8"])
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["entry"]["depends_on"], ["PR8"])
        anonymous = self.call("train_add", ref="PR10")
        self.assertFalse(anonymous["ok"])

    # 7: quorum strict majority, oppose outcome, strict bool.
    def test_quorum_oppose_and_override_string(self):
        decision = self.call("propose", member="Merlin",
                             title="Order", proposal="adopt")
        did = decision["decision"]["id"]
        stringy = self.call("decide", decision=did, member="Merlin",
                            outcome="adopt", override="false")
        self.assertFalse(stringy["ok"])
        self.assertIn("boolean", stringy["error"])
        for member, stance in (("Striker", "oppose"),
                               ("Vrede", "oppose"),
                               ("Anu", "support")):
            self.call("position", decision=did, member=member,
                      stance=stance, argument="because")
        opposed = self.call("decide", decision=did, member="Merlin",
                            outcome="adopt")
        self.assertFalse(opposed["ok"])  # support 1 <= oppose 2
        forced = self.call("decide", decision=did, member="Merlin",
                           outcome="adopt despite dissent",
                           override=True)
        self.assertTrue(forced["ok"], forced)
        outcome = forced["decision"]["outcome"]
        self.assertEqual(outcome["quorum"], 3)
        self.assertTrue(outcome["override"])
        self.assertEqual(len(outcome["dissent"]), 2)

    # 8: plain words preserve case.
    def test_plain_words_preserve_member_case(self):
        out = team_os(action="plain",
                      query="claim Graph Tranche for Striker",
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["lane"]["owner"], "Striker")
        self.assertEqual(out["lane"]["title"], "Graph Tranche")
        lane = out["lane"]["id"]
        blocked = team_os(
            action="plain",
            query=f"BLOCK {lane} ON CI by Striker: Queue Full",
            path=self.path, now=self.now)
        self.assertTrue(blocked["ok"], blocked)
        landed = team_os(
            action="plain",
            query=f"land {lane} by Striker: PR Merged ABC",
            path=self.path, now=self.now)
        self.assertTrue(landed["ok"], landed)
        registered = team_os(
            action="plain",
            query="register NewMuse departments Media,Core",
            path=self.path, now=self.now)
        self.assertTrue(registered["ok"], registered)
        self.assertEqual(registered["member"]["name"], "NewMuse")
        self.assertEqual(registered["member"]["departments"],
                         ["Media", "Core"])

    # 10: store permissions + lock file; cooperating writers lock.
    def test_store_file_permissions_0600(self):
        self.claim()
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertTrue(os.path.exists(self.path + ".lock"))
        lock_mode = stat.S_IMODE(os.stat(self.path + ".lock").st_mode)
        self.assertEqual(lock_mode, 0o600)




if __name__ == "__main__":
    unittest.main()
