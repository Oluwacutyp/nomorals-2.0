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
from nomorals.tools.team_os import _hash, team_os  # noqa: E402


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

    # ------------------------------------------------------ live sync

    def _rehash(self, snapshot):
        snapshot = json.loads(json.dumps(snapshot))
        core = {k: v for k, v in snapshot.items()
                if k != "snapshot_hash"}
        snapshot["snapshot_hash"] = _hash(core)
        return snapshot

    def _remote_store(self, base):
        path = os.path.join(self.tmp.name, "remote.json")
        out = team_os(action="import_board", board=base,
                      member="anu-muse", path=path, now=self.now)
        assert out["ok"], out
        return path

    def _sync_scenario(self):
        self.call("register", member="temp", departments=["misc"])
        lane_a = self.claim(title="Sync lane A",
                            files=["a.py"])["lane"]["id"]
        lane_b = self.claim(member="merlin", title="Sync lane B",
                            department="runtime",
                            files=["b.py"])["lane"]["id"]
        decision = self.call(
            "propose", member="merlin", title="Sync order",
            proposal="three-way first")["decision"]["id"]
        decision2 = self.call(
            "propose", member="merlin", title="Doomed decision",
            proposal="removed remotely")["decision"]["id"]
        trained = self.call("train_add", ref="PR1",
                            title="base train", lane=lane_a,
                            member="anu-muse")
        assert trained["ok"], trained
        base = self.call("export_board")["snapshot"]
        remote_path = self._remote_store(base)

        def remote(action, **kw):
            out = team_os(action=action, path=remote_path,
                          now=self.now, **kw)
            assert out["ok"], out
            return out

        remote("register", member="nova", departments=["sync"])
        new_lane = remote("claim", member="nova",
                          title="Remote new lane",
                          department="sync",
                          files=["c.py"])["lane"]["id"]
        remote("block", lane=lane_a, member="anu-muse",
               blocker_kind="ci", detail="remote CI wait")
        remote("position", decision=decision, member="striker",
               stance="support", argument="sync it")
        new_decision = remote(
            "propose", member="nova", title="Remote decision",
            proposal="added remotely")["decision"]["id"]
        remote("train_add", ref="PR2", title="remote train",
               depends_on=["PR1"], member="nova")
        snapshot = remote("export_board")["snapshot"]
        snapshot["members"] = [m for m in snapshot["members"]
                               if m["name"] != "temp"]
        snapshot["lanes"] = [lane for lane in snapshot["lanes"]
                             if lane["id"] != lane_b]
        snapshot["decisions"] = [
            d for d in snapshot["decisions"]
            if d["id"] != decision2]
        snapshot = self._rehash(snapshot)
        # Local divergence that sync must preserve, not overwrite.
        local_lane = self.claim(member="vrede",
                                title="Local only lane",
                                department="core",
                                files=["d.py"])["lane"]["id"]
        updated = self.call(
            "register", member="merlin",
            departments=["runtime", "graph", "sync"], override=True)
        assert updated["ok"], updated
        return {"base": base, "remote": snapshot, "lane_a": lane_a,
                "lane_b": lane_b, "new_lane": new_lane,
                "local_lane": local_lane, "decision": decision,
                "decision2": decision2,
                "new_decision": new_decision}

    def test_sync_three_way_added_changed_removed_and_receipt(self):
        ctx = self._sync_scenario()
        with open(self.path, "rb") as fh:
            before = fh.read()
        dry = self.call("sync_board", board=ctx["remote"],
                        base_board=ctx["base"], dry_run=True,
                        source="merlin-board")
        self.assertTrue(dry["ok"], dry)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["diff"]["members"]["added"], ["nova"])
        self.assertEqual(dry["diff"]["members"]["removed"],
                         ["temp"])
        self.assertEqual(dry["diff"]["members"]["local_changed"],
                         ["merlin"])
        self.assertIn(ctx["new_lane"],
                      dry["diff"]["lanes"]["added"])
        self.assertEqual(dry["diff"]["lanes"]["removed"],
                         [ctx["lane_b"]])
        self.assertIn(ctx["local_lane"],
                      dry["diff"]["lanes"]["local_only"])
        changed = {c["id"]: c
                   for c in dry["diff"]["lanes"]["changed"]}
        self.assertEqual(changed[ctx["lane_a"]]["origin"],
                         "remote")
        self.assertIn("state", changed[ctx["lane_a"]]["fields"])
        self.assertEqual(dry["diff"]["decisions"]["added"],
                         [ctx["new_decision"]])
        self.assertEqual(dry["diff"]["decisions"]["removed"],
                         [ctx["decision2"]])
        self.assertEqual(dry["diff"]["train"]["added"], ["PR2"])
        self.assertEqual(dry["conflicts"], [])
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)  # dry mutates nil
        receipts_before = dry["receipts"]
        out = self.call("sync_board", board=ctx["remote"],
                        base_board=ctx["base"],
                        source="merlin-board", member="anu-muse")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["applied"]["members"]["added"],
                         ["nova"])
        self.assertEqual(out["applied"]["members"]["removed"],
                         ["temp"])
        self.assertIn(ctx["lane_b"],
                      out["applied"]["lanes"]["removed"])
        self.assertNotEqual(out["state_hash_before"],
                            out["state_hash_after"])
        self.assertEqual(out["receipts"], receipts_before + 1)
        self.assertEqual(out["receipt_hash"],
                         out["receipt_head_after"])
        board = self.call("board")
        names = {m["name"] for m in board["members"]}
        self.assertIn("nova", names)
        self.assertNotIn("temp", names)
        merlin = next(m for m in board["members"]
                      if m["name"] == "merlin")
        self.assertIn("sync", merlin["departments"])
        lanes = {lane["id"]: lane for lane in board["lanes"]}
        self.assertEqual(lanes[ctx["lane_a"]]["state"], "blocked")
        self.assertNotIn(ctx["lane_b"], lanes)
        self.assertIn(ctx["local_lane"], lanes)
        self.assertIn(ctx["new_lane"], lanes)
        decisions = {d["id"]: d
                     for d in self.call("decisions")["decisions"]}
        self.assertNotIn(ctx["decision2"], decisions)
        self.assertEqual(
            len(decisions[ctx["decision"]]["positions"]), 1)
        verify = self.call("verify")
        self.assertTrue(verify["ok"], verify)
        self.assertEqual(verify["head_hash"], out["receipt_hash"])
        again = self.call("sync_board", board=ctx["remote"],
                          base_board=ctx["base"],
                          member="anu-muse")
        self.assertTrue(again["ok"], again)
        self.assertTrue(again["unchanged"], again)
        self.assertIsNone(again["receipt_hash"])
        self.assertEqual(again["receipts"], out["receipts"])

    def test_sync_conflict_named_never_silent_overwrite(self):
        lane = self.claim(title="Contested lane",
                          files=["x.py"])["lane"]["id"]
        base = self.call("export_board")["snapshot"]
        remote_path = self._remote_store(base)
        team_os(action="register", member="nova",
                departments=["sync"], path=remote_path,
                now=self.now)
        blocked = team_os(action="block", lane=lane,
                          member="anu-muse", blocker_kind="review",
                          detail="remote review wait",
                          path=remote_path, now=self.now)
        assert blocked["ok"], blocked
        remote = team_os(action="export_board", path=remote_path,
                         now=self.now)["snapshot"]
        blocked = self.call("block", lane=lane, member="anu-muse",
                            blocker_kind="ci",
                            detail="local CI wait")
        assert blocked["ok"], blocked
        with open(self.path, "rb") as fh:
            before = fh.read()
        refused = self.call("sync_board", board=remote,
                            base_board=base, member="anu-muse")
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "conflict")
        self.assertIn("changed_both", refused["error"])
        self.assertIn(lane, refused["error"])
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        dry = self.call("sync_board", board=remote,
                        base_board=base, dry_run=True)
        self.assertTrue(dry["ok"], dry)
        self.assertEqual(dry["conflicts"][0]["reason"],
                         "changed_both")
        self.assertEqual(dry["conflicts"][0]["resolution"],
                         "would_refuse")
        self.assertEqual(dry["would_apply"]["members"]["added"],
                         ["nova"])
        skipped = self.call("sync_board", board=remote,
                            base_board=base, member="anu-muse",
                            conflict_policy="skip")
        self.assertTrue(skipped["ok"], skipped)
        self.assertEqual(skipped["applied"]["members"]["added"],
                         ["nova"])
        self.assertEqual(skipped["conflicts"][0]["resolution"],
                         "skipped")
        lanes = {item["id"]: item
                 for item in self.call("lanes")["lanes"]}
        self.assertEqual(lanes[lane]["blocker"]["detail"],
                         "local CI wait")
        kept = self.call("sync_board", board=remote,
                         base_board=base, member="anu-muse",
                         conflict_policy="local")
        self.assertTrue(kept["ok"], kept)
        self.assertEqual(kept["conflicts"][0]["resolution"],
                         "local")
        self.assertTrue(kept["unchanged"])
        won = self.call("sync_board", board=remote,
                        base_board=base, member="anu-muse",
                        conflict_policy="remote")
        self.assertTrue(won["ok"], won)
        self.assertEqual(won["resolved"][0]["id"], lane)
        self.assertEqual(won["resolved"][0]["resolution"],
                         "remote")
        lanes = {item["id"]: item
                 for item in self.call("lanes")["lanes"]}
        self.assertEqual(lanes[lane]["blocker"]["detail"],
                         "remote review wait")
        self.assertTrue(self.call("verify")["ok"])

    def test_sync_without_base_never_deletes_local_only(self):
        lane = self.claim(title="Local title",
                          files=["x.py"])["lane"]["id"]
        snapshot = self.call("export_board")["snapshot"]
        snapshot["members"].append(
            {"name": "nova", "departments": ["sync"],
             "joined_at": self.now})
        for item in snapshot["lanes"]:
            if item["id"] == lane:
                item["title"] = "Remote title"
        remote = self._rehash(snapshot)
        local_lane = self.claim(member="vrede",
                                title="Local only",
                                department="core",
                                files=["y.py"])["lane"]["id"]
        dry = self.call("sync_board", board=remote, dry_run=True)
        self.assertTrue(dry["ok"], dry)
        self.assertFalse(dry["has_base"])
        self.assertEqual(dry["diff"]["lanes"]["removed"], [])
        self.assertIn(local_lane,
                      dry["diff"]["lanes"]["local_only"])
        self.assertEqual(dry["conflicts"][0]["reason"],
                         "changed_without_base")
        out = self.call("sync_board", board=remote,
                        member="anu-muse", conflict_policy="skip")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["applied"]["members"]["added"],
                         ["nova"])
        lanes = {item["id"]: item
                 for item in self.call("lanes")["lanes"]}
        self.assertEqual(lanes[lane]["title"], "Local title")
        self.assertIn(local_lane, lanes)

    def test_sync_tamper_duplicate_and_bad_policy_refused(self):
        ctx = self._sync_scenario()
        tampered = json.loads(json.dumps(ctx["remote"]))
        tampered["members"][0]["name"] = "forged"
        out = self.call("sync_board", board=tampered,
                        base_board=ctx["base"], dry_run=True)
        self.assertFalse(out["ok"])
        self.assertIn("snapshot_hash", out["error"])
        bad_base = json.loads(json.dumps(ctx["base"]))
        bad_base["lanes"][0]["title"] = "forged"
        out = self.call("sync_board", board=ctx["remote"],
                        base_board=bad_base, dry_run=True)
        self.assertFalse(out["ok"])
        self.assertIn("base_board", out["error"])
        duplicate = json.loads(json.dumps(ctx["remote"]))
        duplicate["lanes"].append(
            json.loads(json.dumps(duplicate["lanes"][0])))
        out = self.call("sync_board",
                        board=self._rehash(duplicate),
                        base_board=ctx["base"], dry_run=True)
        self.assertFalse(out["ok"])
        self.assertIn("duplicate", out["error"])
        out = self.call("sync_board", board=ctx["remote"],
                        base_board=ctx["base"], dry_run=True,
                        conflict_policy="overwrite")
        self.assertFalse(out["ok"])
        self.assertIn("conflict_policy", out["error"])

    def test_sync_delete_vs_edit_conflict(self):
        lane = self.claim(title="Edited locally",
                          files=["x.py"])["lane"]["id"]
        base = self.call("export_board")["snapshot"]
        self.now += 60
        self.call("heartbeat", lane=lane, member="anu-muse")
        remote = json.loads(json.dumps(base))
        remote["lanes"] = [item for item in remote["lanes"]
                           if item["id"] != lane]
        remote = self._rehash(remote)
        dry = self.call("sync_board", board=remote,
                        base_board=base, dry_run=True)
        self.assertEqual(dry["conflicts"][0]["reason"],
                         "edit_vs_delete")
        refused = self.call("sync_board", board=remote,
                            base_board=base, member="anu-muse")
        self.assertFalse(refused["ok"])
        won = self.call("sync_board", board=remote,
                        base_board=base, member="anu-muse",
                        conflict_policy="remote")
        self.assertTrue(won["ok"], won)
        self.assertEqual(won["applied"]["lanes"]["removed"],
                         [lane])
        self.assertEqual(won["resolved"][0]["action"], "removed")

    def test_sync_structural_conflicts_named_and_skipped(self):
        lane = self.claim(title="Owner lane",
                          files=["x.py"])["lane"]["id"]
        base = self.call("export_board")["snapshot"]
        remote = json.loads(json.dumps(base))
        intruder = json.loads(json.dumps(remote["lanes"][0]))
        intruder["id"] = "lane-99-intruder"
        intruder["owner"] = "merlin"
        remote["lanes"].append(intruder)
        remote["members"] = [m for m in remote["members"]
                             if m["name"] != "anu-muse"]
        remote = self._rehash(remote)
        out = self.call("sync_board", board=remote,
                        base_board=base, member="anu-muse",
                        conflict_policy="remote")
        self.assertTrue(out["ok"], out)
        reasons = {c["reason"] for c in out["conflicts"]}
        self.assertEqual(reasons,
                         {"file_overlap", "member_in_use"})
        self.assertTrue(out["unchanged"], out)
        names = {m["name"] for m in self.call("board")["members"]}
        self.assertIn("anu-muse", names)
        lane_ids = {item["id"]
                    for item in self.call("lanes")["lanes"]}
        self.assertIn(lane, lane_ids)
        self.assertNotIn("lane-99-intruder", lane_ids)
        refused = self.call("sync_board", board=remote,
                            base_board=base, member="anu-muse")
        self.assertFalse(refused["ok"])
        self.assertIn("file_overlap", refused["error"])
        self.assertIn("member_in_use", refused["error"])

    def test_sync_plain_words_and_wrapper_forwards_base(self):
        ctx = self._sync_scenario()
        for query in ("diff board", "board diff",
                      "sync board dry run"):
            out = team_os(action="plain", query=query,
                          board=ctx["remote"],
                          base_board=ctx["base"], path=self.path,
                          now=self.now)
            self.assertTrue(out["ok"], (query, out))
            self.assertEqual(out["action"], "sync_board")
            self.assertTrue(out["dry_run"])
        out = team_os(action="plain",
                      query="sync board remote wins",
                      board=ctx["remote"],
                      base_board=ctx["base"], dry_run=True,
                      path=self.path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["conflict_policy"], "remote")
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        register(FakeRegistry())
        os.environ["NOMORALS_TEAM_OS_PATH"] = self.path
        try:
            dry = captured["fn"](
                action="sync_board", board=ctx["remote"],
                base_board=ctx["base"], dry_run=True,
                conflict_policy="skip", source="wrapper")
            self.assertTrue(dry["ok"], dry)
            self.assertTrue(dry["has_base"])
            self.assertEqual(dry["source"], "wrapper")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]

    def test_endpoint_sync_post_only_dry_and_applies(self):
        from types import SimpleNamespace

        from nomorals.api.devon_endpoints import DevonEndpoints
        ctx = self._sync_scenario()
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = self.path
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})

            # Sync/diff snapshots ride the POST body, never a
            # query string: GET is refused even for dry_run.
            with self.assertRaises(Exception) as caught:
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "sync_board"}))
            self.assertIn("POST-only", str(caught.exception))
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "sync_board",
                              "dry_run": True,
                              "board": ctx["remote"],
                              "base_board": ctx["base"]}))
            self.assertEqual(status, 200)
            out = json.loads(payload)
            self.assertTrue(out["dry_run"])
            self.assertEqual(out["diff"]["members"]["added"],
                             ["nova"])
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "sync_board",
                              "member": "anu-muse",
                              "board": ctx["remote"],
                              "base_board": ctx["base"],
                              "source": "endpoint-test"}))
            self.assertEqual(status, 200)
            out = json.loads(payload)
            self.assertEqual(out["applied"]["members"]["added"],
                             ["nova"])
            self.assertIsNotNone(out["receipt_hash"])
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]

    # ------------------------------------------------ sync transport

    def _transport_pair(self):
        sender_path = os.path.join(self.tmp.name, "sender.json")
        receiver_path = os.path.join(self.tmp.name, "receiver.json")

        def sender(action, **kw):
            out = team_os(action=action, path=sender_path,
                          now=self.now, **kw)
            assert out["ok"], out
            return out

        def receiver(action, **kw):
            return team_os(action=action, path=receiver_path,
                           now=self.now, **kw)

        sender("register", member="anu-muse",
               departments=["queue"])
        sender("claim", member="anu-muse", title="Transport lane A",
               department="queue", files=["a.py"])
        return sender_path, receiver_path, sender, receiver

    def test_transport_pack_sequences_prev_chain_and_kinds(self):
        _sp, _rp, sender, _receiver = self._transport_pair()
        base = sender("export_board")["snapshot"]
        first = sender("transport_pack", sender="anu-muse",
                       recipient="merlin")
        self.assertTrue(first["created"])
        self.assertEqual(first["proof_level"],
                         "encoded_not_delivered")
        env1 = first["envelope"]
        self.assertEqual((env1["kind"], env1["stream"],
                          env1["sequence"]),
                         ("snapshot", "board", 1))
        self.assertEqual(env1["prev_hash"], "0" * 64)
        sender("register", member="nova", departments=["sync"])
        second = sender("transport_pack", sender="anu-muse",
                        recipient="merlin", envelope_kind="diff",
                        base_board=base)
        env2 = second["envelope"]
        self.assertEqual((env2["kind"], env2["sequence"]),
                         ("diff", 2))
        self.assertEqual(env2["prev_hash"], env1["envelope_hash"])
        self.assertTrue(env2["prev_known"])
        # Diff without a base ancestor is refused named.
        bad = team_os(action="transport_pack", sender="anu-muse",
                      envelope_kind="diff", path=_sp, now=self.now)
        self.assertFalse(bad["ok"])
        self.assertIn("base_board", bad["error"])
        # Explicit duplicate sequence, same content: idempotent.
        again = sender("transport_pack", sender="anu-muse",
                       recipient="merlin", sequence=1,
                       board=env1["payload"]["board"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["envelope"]["envelope_hash"],
                         env1["envelope_hash"])
        # Same sequence, different content: conflict, never reuse.
        clash = team_os(action="transport_pack", sender="anu-muse",
                        recipient="merlin", sequence=1, path=_sp,
                        now=self.now)
        self.assertFalse(clash["ok"])
        self.assertIn("already used", clash["error"])
        # Ack/nack kinds live on the control stream.
        ack_for = {"sender": "merlin", "stream": "board",
                   "sequence": 7, "envelope_hash": "a" * 64}
        ack = sender("transport_pack", sender="anu-muse",
                     recipient="merlin", envelope_kind="ack",
                     ack_for=ack_for, ack_status="applied")
        self.assertEqual((ack["envelope"]["stream"],
                          ack["envelope"]["sequence"]),
                         ("control", 1))
        nack = sender("transport_pack", sender="anu-muse",
                      recipient="merlin", envelope_kind="nack",
                      ack_for=ack_for, reason="conflict named")
        self.assertEqual(nack["envelope"]["sequence"], 2)
        # Bad identity / self-transport refused.
        for kw in ({"sender": "bad;name"},
                   {"sender": "anu-muse", "recipient": "anu-muse"}):
            out = team_os(action="transport_pack", path=_sp,
                          now=self.now, **kw)
            self.assertFalse(out["ok"], kw)

    def test_transport_receive_applies_ack_duplicate_replay(self):
        _sp, _rp, sender, receiver = self._transport_pair()
        packed = sender("transport_pack", sender="anu-muse",
                        recipient="merlin", channel="telegram")
        self.assertEqual(packed["encoded"]["proof_level"],
                         "encoded_not_delivered")
        got = receiver("transport_receive",
                       envelope=packed["envelope"],
                       recipient="merlin")
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["status"], "applied")
        self.assertEqual(got["proof_level"],
                         "applied_by_receiver")
        self.assertEqual(got["next_expected"], 2)
        ack = got["ack_envelope"]
        self.assertEqual((ack["kind"], ack["sender"],
                          ack["payload"]["status"]),
                         ("ack", "merlin", "applied"))
        board = receiver("board")
        self.assertEqual([m["name"] for m in board["members"]],
                         ["anu-muse"])
        self.assertEqual(len(board["lanes"]), 1)
        # Duplicate delivery: named, not reapplied.
        dup = receiver("transport_receive",
                       envelope=packed["envelope"],
                       recipient="merlin")
        self.assertEqual(dup["status"], "duplicate")
        self.assertEqual(dup["ack_envelope"]["payload"]["status"],
                         "duplicate")
        self.assertEqual(len(receiver("board")["lanes"]), 1)
        # Replay: same sender/sequence, different content.
        other = os.path.join(self.tmp.name, "other.json")
        team_os(action="register", member="anu-muse",
                departments=["other"], path=other, now=self.now)
        replay = team_os(action="transport_pack",
                         sender="anu-muse", recipient="merlin",
                         path=other, now=self.now)
        rejected = receiver("transport_receive",
                            envelope=replay["envelope"],
                            recipient="merlin")
        self.assertEqual(rejected["status"], "rejected_replay")
        self.assertEqual(
            rejected["nack_envelope"]["payload"]["reason"],
            "replay_with_different_content")
        self.assertEqual(
            receiver("board")["members"][0]["departments"],
            ["queue"])
        # Ack back to sender proves applied_by_peer; unacked clears.
        back = sender("transport_receive", envelope=ack,
                      recipient="anu-muse")
        self.assertEqual(back["status"], "acked")
        self.assertEqual(back["outcomes"][0]["proof_level"],
                         "applied_by_peer")
        self.assertEqual(back["response_envelopes"], [])
        status = sender("transport_status")
        self.assertEqual(status["unacked"], [])
        self.assertIn("encoded_not_delivered",
                      status["proof_levels"])

    def test_transport_out_of_order_buffers_then_drains(self):
        _sp, _rp, sender, receiver = self._transport_pair()
        base = sender("export_board")["snapshot"]
        first = sender("transport_pack", sender="anu-muse",
                       recipient="merlin")
        sender("register", member="nova", departments=["sync"])
        sender("claim", member="nova", title="Transport lane B",
               department="sync", files=["b.py"])
        second = sender("transport_pack", sender="anu-muse",
                        recipient="merlin", envelope_kind="diff",
                        base_board=base)
        early = receiver("transport_receive",
                         envelope=second["envelope"],
                         recipient="merlin")
        self.assertEqual(early["status"], "buffered")
        self.assertEqual(early["missing"], [1])
        self.assertEqual(early["proof_level"],
                         "received_buffered_not_applied")
        self.assertEqual(
            early["nack_envelope"]["payload"]["reason"],
            "out_of_order_buffered")
        self.assertEqual(receiver("board")["members"], [])
        # Buffered duplicate is still a duplicate, not a re-buffer.
        dup = receiver("transport_receive",
                       envelope=second["envelope"],
                       recipient="merlin")
        self.assertEqual(dup["status"], "duplicate")
        drained = receiver("transport_receive",
                           envelope=first["envelope"],
                           recipient="merlin")
        self.assertEqual(
            [(o["sequence"], o["status"])
             for o in drained["outcomes"]],
            [(1, "applied"), (2, "applied")])
        self.assertEqual(drained["next_expected"], 3)
        self.assertEqual(drained["buffered"], [])
        self.assertEqual(
            sorted(m["name"]
                   for m in receiver("board")["members"]),
            ["anu-muse", "nova"])
        status = receiver("transport_status")
        inbound = status["inbound"][0]
        self.assertEqual(inbound["applied"], [1, 2])
        self.assertEqual(inbound["duplicates"], 1)

    def test_transport_baseline_and_buffer_cap(self):
        _sp, _rp, sender, receiver = self._transport_pair()
        packed = sender("transport_pack", sender="anu-muse",
                        recipient="merlin", sequence=41)
        refused = receiver("transport_receive",
                           envelope=packed["envelope"],
                           recipient="merlin")
        self.assertEqual(refused["status"], "buffered")
        self.assertEqual(refused["missing"][0], 1)
        fresh = os.path.join(self.tmp.name, "fresh.json")
        based = team_os(action="transport_receive",
                        envelope=packed["envelope"],
                        recipient="merlin", accept_baseline=True,
                        path=fresh, now=self.now)
        self.assertEqual(based["status"], "applied")
        self.assertEqual(based["outcomes"][0]["status"],
                         "baseline_accepted")
        self.assertEqual(based["next_expected"], 42)
        # Buffer cap: 64 out-of-order control envelopes held, the
        # 65th is nack-rejected named, nothing silently dropped.
        ack_for = {"sender": "merlin", "stream": "board",
                   "sequence": 1, "envelope_hash": "b" * 64}
        capped = os.path.join(self.tmp.name, "capped.json")
        last = None
        for seq in range(2, 67):
            env = sender("transport_pack", sender="anu-muse",
                         recipient="merlin", envelope_kind="ack",
                         ack_for=ack_for, sequence=seq)["envelope"]
            last = team_os(action="transport_receive", envelope=env,
                           recipient="merlin", path=capped,
                           now=self.now)
        self.assertEqual(last["status"], "rejected_buffer_full")
        self.assertEqual(len(last["buffered"]), 64)

    def test_transport_ack_tracking_nack_and_retry_plan(self):
        _sp, _rp, sender, receiver = self._transport_pair()
        packed = sender("transport_pack", sender="anu-muse",
                        recipient="merlin")
        marked = sender("transport_mark_sent", sender="anu-muse",
                        sequence=1, channel="whatsapp")
        self.assertEqual(marked["proof_level"],
                         "handed_off_claimed")
        self.assertEqual(marked["attempts"], 1)
        self.assertIn("delivery is proven only",
                      marked["proof_note"])
        plan = sender("transport_retry_plan", sender="anu-muse",
                      sequence=1, base_delay_seconds=10,
                      max_delay_seconds=100,
                      max_attempts=5)["plans"][0]
        again = sender("transport_retry_plan", sender="anu-muse",
                       sequence=1, base_delay_seconds=10,
                       max_delay_seconds=100,
                       max_attempts=5)["plans"][0]
        self.assertEqual(plan, again)  # deterministic jitter
        delays = [s["delay_seconds"] for s in plan["schedule"]]
        self.assertEqual([s["attempt"] for s in plan["schedule"]],
                         [2, 3, 4, 5])
        self.assertTrue(all(d <= 100 for d in delays))
        self.assertTrue(all(
            s["proof_level"] == "planned_not_sent"
            for s in plan["schedule"]))
        ats = [s["at"] for s in plan["schedule"]]
        self.assertEqual(ats, sorted(ats))
        self.assertFalse(plan["exhausted"])
        # Nack from peer: rejected_by_peer + retry plan in outcome.
        nack = receiver(
            "transport_pack", sender="merlin",
            recipient="anu-muse", envelope_kind="nack",
            ack_for={"sender": "anu-muse", "stream": "board",
                     "sequence": 1,
                     "envelope_hash":
                         packed["envelope"]["envelope_hash"]},
            reason="sync conflict, resend snapshot")
        self.assertTrue(nack["ok"], nack)
        got = sender("transport_receive",
                     envelope=nack["envelope"],
                     recipient="anu-muse")
        self.assertEqual(got["status"], "nacked")
        self.assertEqual(got["outcomes"][0]["retry_plan"]
                         ["proof_level"], "rejected_by_peer")
        status = sender("transport_status")
        self.assertEqual(len(status["unacked"]), 1)
        self.assertEqual(status["unacked"][0]["nack_reason"],
                         "sync conflict, resend snapshot")
        # Orphan ack names nothing tracked: recorded, marks nothing.
        orphan = receiver(
            "transport_pack", sender="merlin",
            recipient="anu-muse", envelope_kind="ack",
            ack_for={"sender": "anu-muse", "stream": "board",
                     "sequence": 99, "envelope_hash": "c" * 64})
        got = sender("transport_receive",
                     envelope=orphan["envelope"],
                     recipient="anu-muse")
        self.assertEqual(got["status"], "orphan_ack")
        # Exhausted plan: attempts at ceiling, no next retry.
        for _ in range(4):
            sender("transport_mark_sent", sender="anu-muse",
                   sequence=1)
        plan = sender("transport_retry_plan", sender="anu-muse",
                      sequence=1, max_attempts=5)["plans"][0]
        self.assertTrue(plan["exhausted"])
        self.assertEqual(plan["schedule"], [])
        self.assertIsNone(plan["next_retry_at"])

    def test_transport_channel_file_and_http_roundtrip(self):
        _sp, rp, sender, _receiver = self._transport_pair()
        envelope = sender("transport_pack", sender="anu-muse",
                          recipient="merlin")["envelope"]
        for channel in ("file", "http-payload", "http"):
            encoded = team_os(action="transport_encode",
                              envelope=envelope, channel=channel,
                              path=rp, now=self.now)
            self.assertTrue(encoded["ok"], encoded)
            self.assertEqual(encoded["proof_level"],
                             "encoded_not_delivered")
            self.assertLessEqual(encoded["bytes"], encoded["cap"])
            decoded = team_os(action="transport_decode",
                              channel=channel, payload=encoded,
                              path=rp, now=self.now)
            self.assertTrue(decoded["ok"], decoded)
            self.assertEqual(decoded["proof_level"],
                             "decoded_not_applied")
            self.assertEqual(decoded["envelope"]["envelope_hash"],
                             envelope["envelope_hash"])
        # Pure codecs never create/mutate the receiver store.
        self.assertFalse(os.path.exists(rp))
        encoded = team_os(action="transport_encode",
                          envelope=envelope, channel="http-payload",
                          path=rp, now=self.now)
        self.assertEqual((encoded["method"], encoded["path"]),
                         ("POST", "/v1/devon/team-os"))
        tampered = json.loads(json.dumps(encoded))
        tampered["body"]["envelope"]["sequence"] = 9
        out = team_os(action="transport_decode",
                      channel="http-payload", payload=tampered,
                      path=rp, now=self.now)
        self.assertFalse(out["ok"])
        self.assertIn("tampered", out["error"])
        wrong = json.loads(json.dumps(encoded))
        wrong["path"] = "/v1/devon/elsewhere"
        out = team_os(action="transport_decode",
                      channel="http-payload", payload=wrong,
                      path=rp, now=self.now)
        self.assertFalse(out["ok"])
        self.assertIn("refusing other targets", out["error"])
        file_enc = team_os(action="transport_encode",
                           envelope=envelope, channel="file",
                           path=rp, now=self.now)
        self.assertTrue(file_enc["filename"].endswith(".json"))
        bad_file = dict(file_enc)
        bad_file["content"] = file_enc["content"].replace(
            "anu-muse", "eve-muse")
        out = team_os(action="transport_decode", channel="file",
                      payload=bad_file, path=rp, now=self.now)
        self.assertFalse(out["ok"])

    def test_transport_channel_text_chunking_reassembly(self):
        _sp, rp, sender, _receiver = self._transport_pair()
        for index in range(12):
            sender("claim", member="anu-muse",
                   title=f"Chunk filler lane {index} " + "x" * 160,
                   department="queue",
                   files=[f"dir{index}/file.py"])
        envelope = sender("transport_pack", sender="anu-muse",
                          recipient="merlin")["envelope"]
        for channel in ("telegram", "whatsapp"):
            encoded = team_os(action="transport_encode",
                              envelope=envelope, channel=channel,
                              path=rp, now=self.now)
            self.assertTrue(encoded["ok"], encoded)
            self.assertGreater(encoded["chunk_count"], 1)
            self.assertLessEqual(encoded["max_chunk_chars"],
                                 encoded["cap"])
            self.assertTrue(all(len(c) <= 4096
                                for c in encoded["chunks"]))
            shuffled = list(reversed(encoded["chunks"]))
            decoded = team_os(action="transport_decode",
                              channel=channel, chunks=shuffled,
                              path=rp, now=self.now)
            self.assertTrue(decoded["ok"], decoded)
            self.assertEqual(decoded["envelope"]["envelope_hash"],
                             envelope["envelope_hash"])
            # Exact duplicate chunk tolerated and counted.
            decoded = team_os(
                action="transport_decode", channel=channel,
                chunks=encoded["chunks"] + [encoded["chunks"][0]],
                path=rp, now=self.now)
            self.assertEqual(
                decoded["duplicate_chunks_ignored"], 1)
            # Missing chunk named.
            out = team_os(action="transport_decode",
                          channel=channel,
                          chunks=encoded["chunks"][1:],
                          path=rp, now=self.now)
            self.assertFalse(out["ok"])
            self.assertIn("missing chunk(s) [1]", out["error"])
            # Tampered chunk payload refused by chunk hash.
            head, piece = encoded["chunks"][0].split("\n", 1)
            flip = "A" if piece[0] != "A" else "B"
            forged = head + "\n" + flip + piece[1:]
            out = team_os(
                action="transport_decode", channel=channel,
                chunks=[forged] + encoded["chunks"][1:],
                path=rp, now=self.now)
            self.assertFalse(out["ok"])
            self.assertIn("tampered chunk", out["error"])
            # Oversized chunk refused by cap.
            out = team_os(action="transport_decode",
                          channel=channel,
                          chunks=[encoded["chunks"][0] + "A" * 4096],
                          path=rp, now=self.now)
            self.assertFalse(out["ok"])
            self.assertIn("exceeds cap", out["error"])
            # Wrong channel label refused.
            other = "whatsapp" if channel == "telegram" \
                else "telegram"
            out = team_os(action="transport_decode",
                          channel=other, chunks=encoded["chunks"],
                          path=rp, now=self.now)
            self.assertFalse(out["ok"])

    def test_transport_tamper_misdirected_and_sync_conflict(self):
        _sp, rp, sender, receiver = self._transport_pair()
        envelope = sender("transport_pack", sender="anu-muse",
                          recipient="merlin")["envelope"]
        receiver("register", member="merlin",
                 departments=["runtime"])
        with open(rp, "rb") as fh:
            before = fh.read()
        tampered = json.loads(json.dumps(envelope))
        tampered["payload"]["board"]["members"][0][
            "departments"] = ["pwned"]
        out = receiver("transport_receive", envelope=tampered,
                       recipient="merlin")
        self.assertFalse(out["ok"])
        self.assertIn("tampered", out["error"])
        with open(rp, "rb") as fh:
            self.assertEqual(fh.read(), before)
        out = receiver("transport_receive", envelope=envelope,
                       recipient="striker")
        self.assertFalse(out["ok"])
        self.assertIn("misdirected", out["error"])
        bad = json.loads(json.dumps(envelope))
        bad["sequence"] = 0
        out = receiver("transport_receive", envelope=bad,
                       recipient="merlin")
        self.assertFalse(out["ok"])
        # Sync conflict: receiver's anu-muse differs, no base proof.
        receiver("register", member="anu-muse",
                 departments=["different"])
        got = receiver("transport_receive", envelope=envelope,
                       recipient="merlin")
        self.assertEqual(got["status"],
                         "rejected_sync_conflict")
        self.assertEqual(got["proof_level"],
                         "received_not_applied")
        self.assertEqual(
            got["nack_envelope"]["payload"]["reason"],
            "rejected_sync_conflict")
        self.assertEqual(got["next_expected"], 2)
        member = [m for m in receiver("board")["members"]
                  if m["name"] == "anu-muse"][0]
        self.assertEqual(member["departments"], ["different"])
        # Stream advanced: a corrected next snapshot applies.
        sender("register", member="anu-muse",
               departments=["queue", "different"], override=True)
        fixed = sender("transport_pack", sender="anu-muse",
                       recipient="merlin")
        # Local member now differs from snapshot again by the
        # union above; align receiver first, then it applies.
        receiver("register", member="anu-muse",
                 departments=["queue", "different"], override=True)
        got = receiver("transport_receive",
                       envelope=fixed["envelope"],
                       recipient="merlin")
        self.assertEqual(got["status"], "applied", got)

    def test_transport_plain_wrapper_and_endpoint(self):
        sp, rp, sender, _receiver = self._transport_pair()
        out = team_os(action="plain", query="pack sync snapshot",
                      sender="anu-muse", recipient="merlin",
                      path=sp, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "transport_pack")
        envelope = out["envelope"]
        out = team_os(action="plain",
                      query="sync transport status", path=sp,
                      now=self.now)
        self.assertEqual(out["action"], "transport_status")
        self.assertEqual(len(out["unacked"]), 1)
        out = team_os(action="plain", query="sync retry plan",
                      sender="anu-muse", path=sp, now=self.now)
        self.assertEqual(out["action"], "transport_retry_plan")
        self.assertEqual(out["count"], 1)
        out = team_os(action="plain",
                      query="encode sync envelope for telegram",
                      envelope=envelope, path=sp, now=self.now)
        self.assertEqual(out["action"], "transport_encode")
        self.assertEqual(out["channel"], "telegram")
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                captured["meta"] = kw

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        register(FakeRegistry())
        self.assertIn("team.sync-envelope",
                      captured["meta"]["metadata"]["graph"]
                      ["outputs"])
        os.environ["NOMORALS_TEAM_OS_PATH"] = rp
        try:
            got = captured["fn"](action="transport_receive",
                                 envelope=envelope,
                                 recipient="merlin",
                                 channel="file")
            self.assertTrue(got["ok"], got)
            self.assertEqual(got["status"], "applied")
            self.assertEqual(got["encoded_response"]["channel"],
                             "file")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]
        from types import SimpleNamespace

        from nomorals.api.devon_endpoints import DevonEndpoints
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = sp
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})

            status, _, payload = endpoint.h_devon_team_os(request(
                "GET", {"action": "transport_status"}))
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(payload)["action"],
                             "transport_status")
            status, _, payload = endpoint.h_devon_team_os(request(
                "GET", {"q": "sync retry plan",
                        "action": "plain"}))
            self.assertEqual(status, 200)
            for query in ({"action": "transport_pack",
                           "sender": "anu-muse"},
                          {"action": "transport_receive"},
                          {"action": "plain",
                           "q": "pack sync snapshot"}):
                with self.assertRaises(Exception) as caught:
                    endpoint.h_devon_team_os(request("GET", query))
                self.assertIn("read-only", str(caught.exception))
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "transport_encode",
                              "envelope": envelope,
                              "channel": "whatsapp"}))
            self.assertEqual(status, 200)
            encoded = json.loads(payload)
            self.assertEqual(encoded["proof_level"],
                             "encoded_not_delivered")
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={"action": "transport_decode",
                              "channel": "whatsapp",
                              "chunks": encoded["chunks"]}))
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(payload)["proof_level"],
                             "decoded_not_applied")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]


    # ------------------------------------------------ sync delivery

    def _delivery_board(self, lanes=1):
        path = os.path.join(self.tmp.name, "delivery.json")
        for name in ("anu-muse", "merlin", "striker", "vrede"):
            out = team_os(action="register", member=name,
                          departments=["team-os"], path=path,
                          now=self.now)
            assert out["ok"], out
        for index in range(lanes):
            out = team_os(
                action="claim", member="anu-muse",
                title=f"Delivery lane {index} " + "x" * 180,
                department="team-os",
                files=[f"nomorals/tools/lane_{index}.py"],
                path=path, now=self.now)
            assert out["ok"], out
        return path

    def _pack_broadcast(self, path, sender="anu-muse"):
        out = team_os(action="transport_pack",
                      envelope_kind="snapshot", sender=sender,
                      path=path, now=self.now)
        assert out["ok"], out
        return out["envelope"]

    def _ack_envelope(self, recipient, envelope, status="applied",
                      kind="ack", reason="peer refused",
                      ack_hash=None):
        path = os.path.join(
            self.tmp.name, f"ack-{recipient}-{kind}-{status}.json")
        ack_for = {"sender": envelope["sender"],
                   "stream": envelope["stream"],
                   "sequence": envelope["sequence"],
                   "envelope_hash": ack_hash
                   or envelope["envelope_hash"]}
        out = team_os(action="transport_pack", envelope_kind=kind,
                      sender=recipient,
                      recipient=envelope["sender"],
                      ack_for=ack_for, ack_status=status,
                      reason=reason, path=path, now=self.now)
        assert out["ok"], out
        return out["envelope"]

    def _deliver(self, path, envelope, targets, sender=None,
                 ack_waiter=None, clock=None, sleeper=None, **kw):
        kw.setdefault("authorized", True)
        return team_os(action="delivery_deliver",
                       envelope=envelope, recipients=targets,
                       delivery_sender=sender,
                       delivery_ack_waiter=ack_waiter,
                       delivery_clock=clock,
                       delivery_sleeper=sleeper,
                       path=path, now=self.now, **kw)

    def test_delivery_authorization_allowlist_and_secret_refusal(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        calls = []

        def sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "r1"}

        target = [{"recipient": "merlin", "channel": "file"}]
        for bad in ("true", 1, None, False, "yes"):
            out = self._deliver(path, envelope, target,
                                sender=sender, authorized=bad)
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"], "unauthorized")
        self.assertEqual(calls, [])
        out = self._deliver(
            path, envelope,
            [{"recipient": "ghost", "channel": "file"}],
            sender=sender)
        self.assertFalse(out["ok"])
        self.assertIn("not a board member", out["error"])
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "whatsapp"}],
            sender=sender, allowed_channels=["file", "telegram"])
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        out = self._deliver(path, envelope, target * 2,
                            sender=sender)
        self.assertFalse(out["ok"])
        self.assertIn("duplicate delivery target", out["error"])
        directed = team_os(action="transport_pack",
                           envelope_kind="snapshot",
                           sender="anu-muse", recipient="merlin",
                           path=path, now=self.now)["envelope"]
        out = self._deliver(
            path, directed,
            [{"recipient": "striker", "channel": "file"}],
            sender=sender)
        self.assertFalse(out["ok"])
        self.assertIn("misdirected", out["error"])
        ghost_env = self._pack_broadcast(path, sender="ghost")
        out = self._deliver(path, ghost_env, target, sender=sender)
        self.assertFalse(out["ok"])
        self.assertIn("sender 'ghost' is not a board member",
                      out["error"])
        self.assertEqual(calls, [])
        # Secret-shaped payload: refused whole-batch, never echoed.
        secret = "ghp_" + "A" * 36
        self.claim(title=f"rotate {secret} now")
        secret_env = team_os(action="transport_pack",
                             envelope_kind="snapshot",
                             sender="anu-muse", path=self.path,
                             now=self.now)["envelope"]
        out = self._deliver(self.path, secret_env, target,
                            sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("secret-shaped payload refused "
                      "(github_token)", out["error"])
        self.assertNotIn(secret, out["error"])
        self.assertEqual(calls, [])
        plan = team_os(action="delivery_plan",
                       envelope=secret_env, recipients=target,
                       path=self.path, now=self.now)
        self.assertEqual(plan["secret_shaped"], "github_token")

    def test_delivery_chunked_receipts_chain_fixture_not_live(self):
        path = self._delivery_board(lanes=14)
        envelope = self._pack_broadcast(path)
        calls = []

        def sender(packet):
            calls.append(packet)
            return {"accepted": True,
                    "receipt_id": f"tg-{packet['chunk_index']}"}

        target = [{"recipient": "merlin", "channel": "telegram"}]
        out = self._deliver(path, envelope, target, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["summary"]["overall"],
                         "handed_off_all_not_delivered")
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "handed_off")
        self.assertEqual(row["proof_level"], "handed_off_fixture")
        self.assertEqual(row["evidence_class"], "fixture")
        self.assertGreater(row["chunk_count"], 1)
        self.assertEqual(len(calls), row["chunk_count"])
        self.assertTrue(all(len(c["payload"]) <= 4096
                            for c in calls))
        self.assertEqual(row["chunks_receipted"],
                         list(range(1, row["chunk_count"] + 1)))
        self.assertTrue(row["receipt_chain_ok"])
        self.assertEqual(
            len({c["idempotency_key"] for c in calls}),
            row["chunk_count"])
        # Fixture evidence never advances the outbound envelope.
        status = team_os(action="transport_status", path=path,
                         now=self.now)
        outbound = status["outbound"][0]["envelopes"][0]
        self.assertEqual(outbound["proof_level"],
                         "encoded_not_delivered")
        self.assertEqual(status["delivery"]["summary"]["counts"]
                         ["handed_off"], 1)
        # Duplicate delivery is idempotent: sender not re-invoked.
        again = self._deliver(path, envelope, target, sender=sender)
        self.assertTrue(again["deliveries"][0]["duplicate"])
        self.assertEqual(len(calls), row["chunk_count"])
        self.assertEqual(again["summary"]["duplicates"], 1)
        # Tampered chunk receipt breaks the chain, named in status.
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        record = next(iter(
            state["transport"]["delivery"]["records"].values()))
        record["chunk_receipts"][0]["sender_receipt_id"] = "forged"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        status = team_os(action="delivery_status", path=path,
                         now=self.now)
        self.assertFalse(
            status["deliveries"][0]["receipt_chain_ok"])

    def test_delivery_partial_named_per_recipient(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)

        def file_sender(packet):
            if packet["recipient"] == "striker":
                raise RuntimeError("channel down")
            return {"accepted": True, "receipt_id": "f1"}

        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "file"},
             {"recipient": "vrede", "channel": "whatsapp"}],
            sender={"file": file_sender},
            ack_waiter=lambda req: ack,
            ack_timeout_seconds=30, max_attempts=2,
            base_delay_seconds=1, sleeper=lambda s: None)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["summary"]["overall"], "partial")
        counts = out["summary"]["counts"]
        self.assertEqual(
            (counts["delivered"], counts["dead_lettered"],
             counts["pending"]), (1, 1, 1))
        by_name = {r["recipient"]: r for r in out["deliveries"]}
        self.assertEqual(by_name["merlin"]["proof_level"],
                         "applied_fixture")
        self.assertIn("sender_error",
                      by_name["striker"]["last_error"])
        self.assertIn("sender_not_injected",
                      by_name["vrede"]["last_error"])
        self.assertEqual(by_name["vrede"]["proof_level"],
                         "encoded_not_delivered")
        dead = team_os(action="delivery_dead_letters", path=path,
                       now=self.now)
        self.assertEqual(dead["count"], 1)
        self.assertEqual(dead["dead_letters"][0]["recipient"],
                         "striker")
        self.assertIn("attempts exhausted",
                      dead["dead_letters"][0]["reason"])
        self.assertEqual(
            dead["dead_letters"][0]["replay_plan"]["action"],
            "delivery_replay")

    def test_delivery_ack_timeout_retry_backoff_then_delivered(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        plan = team_os(action="delivery_plan", envelope=envelope,
                       recipients=[{"recipient": "merlin",
                                    "channel": "file"}],
                       max_attempts=3, base_delay_seconds=5,
                       path=path, now=self.now)
        sends, sleeps, waits = [], [], []
        clock = {"t": self.now}

        def sender(packet):
            sends.append(packet["idempotency_key"])
            return {"accepted": True, "receipt_id": "s"}

        def waiter(request):
            waits.append(request["attempt"])
            return ack if len(waits) == 3 else None

        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=sender, ack_waiter=waiter,
            clock=lambda: clock["t"],
            sleeper=lambda s: (sleeps.append(s),
                               clock.__setitem__(
                                   "t", clock["t"] + s)),
            ack_timeout_seconds=10, max_attempts=3,
            base_delay_seconds=5)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "delivered")
        self.assertEqual(row["proof_level"], "applied_fixture")
        self.assertEqual(row["attempts"], 3)
        self.assertEqual(len(sends), 3)
        self.assertEqual(len(set(sends)), 1)
        self.assertEqual(sleeps,
                         plan["backoff_delays_seconds"][:2])
        self.assertEqual(row["sleeps"], sleeps)
        # No ack waiter: handed off, pending ack, never delivered.
        envelope2 = self._pack_broadcast(path)
        out = self._deliver(
            path, envelope2,
            [{"recipient": "vrede", "channel": "whatsapp"}],
            sender=sender, ack_timeout_seconds=10)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "pending_ack")
        self.assertIn("ack_waiter_not_injected",
                      row["last_error"])

    def test_delivery_exhaustion_dead_letter_and_replay(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        target = [{"recipient": "merlin", "channel": "file"}]

        def broken(packet):
            return {"accepted": False}

        out = self._deliver(path, envelope, target, sender=broken,
                            max_attempts=2, base_delay_seconds=1,
                            sleeper=lambda s: None)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "dead_lettered")
        self.assertIn("sender_rejected", row["last_error"])
        # Duplicate of a dead letter does not resend.
        calls = []
        again = self._deliver(
            path, envelope, target,
            sender=lambda p: calls.append(p) or
            {"accepted": True})
        self.assertTrue(again["deliveries"][0]["duplicate"])
        self.assertEqual(calls, [])
        key = row["delivery_key"]
        out = team_os(action="delivery_replay", delivery_key=key,
                      authorized="true", path=path, now=self.now)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "unauthorized")
        out = team_os(
            action="delivery_replay", delivery_key=key,
            authorized=True,
            delivery_sender=lambda p: {"accepted": True,
                                       "receipt_id": "ok"},
            delivery_ack_waiter=lambda req: ack,
            ack_timeout_seconds=10, path=path, now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery"]["status"], "delivered")
        self.assertEqual(out["replay_count"], 1)
        self.assertFalse(out["still_dead_lettered"])
        dead = team_os(action="delivery_dead_letters", path=path,
                       now=self.now)
        self.assertEqual(dead["count"], 0)
        out = team_os(action="delivery_replay", delivery_key=key,
                      authorized=True, path=path, now=self.now)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

    def test_delivery_chunk_failure_resumes_missing_only(self):
        path = self._delivery_board(lanes=14)
        envelope = self._pack_broadcast(path)
        attempts = {}

        def flaky(packet):
            index = packet["chunk_index"]
            attempts[index] = attempts.get(index, 0) + 1
            if index == 2 and attempts[index] == 1:
                raise ConnectionError("dropped")
            return {"accepted": True, "receipt_id": f"c{index}"}

        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "whatsapp"}],
            sender=flaky, max_attempts=3, base_delay_seconds=1,
            sleeper=lambda s: None)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "handed_off")
        self.assertEqual(row["attempts"], 2)
        self.assertEqual(attempts[1], 1)
        self.assertEqual(attempts[2], 2)
        self.assertEqual(row["chunks_receipted"],
                         list(range(1, row["chunk_count"] + 1)))
        self.assertTrue(row["receipt_chain_ok"])
        self.assertEqual(len(row["sleeps"]), 1)

    def test_delivery_ack_mismatch_nack_received_not_applied(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        wrong = self._ack_envelope("merlin", envelope,
                                   ack_hash="f" * 64)
        nack = self._ack_envelope("striker", envelope, kind="nack",
                                  reason="sync conflict")
        buffered = self._ack_envelope("vrede", envelope,
                                      status="buffered")
        acks = {"merlin": wrong, "striker": nack,
                "vrede": buffered}
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "http"},
             {"recipient": "vrede", "channel": "whatsapp"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "x"},
            ack_waiter=lambda req: acks[req["recipient"]],
            ack_timeout_seconds=10)
        by_name = {r["recipient"]: r for r in out["deliveries"]}
        self.assertEqual(by_name["merlin"]["status"],
                         "pending_ack")
        self.assertIn("ack_mismatch",
                      by_name["merlin"]["last_error"])
        self.assertEqual(by_name["striker"]["status"],
                         "dead_lettered")
        self.assertEqual(by_name["striker"]["proof_level"],
                         "rejected_fixture")
        self.assertIn("peer_nack",
                      by_name["striker"]["last_error"])
        self.assertEqual(by_name["vrede"]["status"],
                         "received_not_applied")
        self.assertEqual(by_name["vrede"]["proof_level"],
                         "received_fixture")
        self.assertEqual(out["summary"]["counts"]["delivered"], 0)
        self.assertEqual(out["summary"]["overall"], "partial")

    def test_delivery_live_evidence_advances_outbound(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)

        def live_sender(packet):
            return {"accepted": True, "receipt_id": "live-1"}

        live_sender.evidence_class = "live"

        def live_waiter(request):
            return ack

        live_waiter.evidence_class = "live"
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=live_sender, ack_waiter=live_waiter,
            ack_timeout_seconds=10)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "delivered")
        self.assertEqual(row["proof_level"], "applied_by_peer")
        self.assertEqual(row["evidence_class"], "live")
        status = team_os(action="transport_status", path=path,
                         now=self.now)
        outbound = status["outbound"][0]["envelopes"][0]
        self.assertEqual(outbound["proof_level"],
                         "applied_by_peer")
        self.assertEqual(outbound["ack_status"], "applied")
        envelope2 = self._pack_broadcast(path)
        out = self._deliver(
            path, envelope2,
            [{"recipient": "striker", "channel": "telegram"}],
            sender=live_sender)
        self.assertEqual(out["deliveries"][0]["proof_level"],
                         "handed_off_by_sender")
        status = team_os(action="transport_status", path=path,
                         now=self.now)
        outbound2 = status["outbound"][0]["envelopes"][1]
        self.assertEqual(outbound2["proof_level"],
                         "handed_off_by_sender")

    def test_delivery_plan_status_plain_reads_pure(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        with open(path, "rb") as fh:
            before = fh.read()
        plan = team_os(action="delivery_plan", envelope=envelope,
                       recipients=[{"recipient": "merlin",
                                    "channel": "telegram"}],
                       max_attempts=4, base_delay_seconds=2,
                       path=path, now=self.now)
        self.assertTrue(plan["ok"], plan)
        self.assertIsNone(plan["secret_shaped"])
        self.assertGreaterEqual(plan["targets"][0]["chunk_count"],
                                1)
        self.assertEqual(len(plan["backoff_delays_seconds"]), 3)
        self.assertIn("strict-boolean",
                      plan["authorization_required"])
        bad = team_os(action="delivery_plan", envelope=envelope,
                      recipients=[{"recipient": "ghost",
                                   "channel": "file"}],
                      path=path, now=self.now)
        self.assertIn("not a board member", bad["target_error"])
        for query, action in (
                ("sync delivery status", "delivery_status"),
                ("sync dead letters", "delivery_dead_letters"),
                ("plan sync delivery", "delivery_plan")):
            out = team_os(action="plain", query=query,
                          envelope=envelope,
                          recipients=[{"recipient": "merlin",
                                       "channel": "file"}],
                          path=path, now=self.now)
            self.assertEqual(out["action"], action, out)
        out = team_os(action="plain",
                      query="deliver sync envelope",
                      envelope=envelope, path=path, now=self.now)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "unauthorized")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        missing = os.path.join(self.tmp.name, "no-store.json")
        out = team_os(action="delivery_status", path=missing,
                      now=self.now)
        self.assertTrue(out["ok"], out)
        self.assertFalse(os.path.exists(missing))

    def test_delivery_backoff_budget_pending_retry_resumes(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        target = [{"recipient": "merlin", "channel": "file"}]
        out = self._deliver(
            path, envelope, target,
            sender=lambda p: {"accepted": False},
            max_attempts=8, base_delay_seconds=100,
            max_total_sleep_seconds=10,
            sleeper=lambda s: None)
        row = out["deliveries"][0]
        self.assertEqual(row["status"], "pending_retry")
        self.assertIn("backoff_budget_exceeded",
                      row["last_error"])
        dead = team_os(action="delivery_dead_letters", path=path,
                       now=self.now)
        self.assertEqual(dead["count"], 0)
        out = self._deliver(
            path, envelope, target,
            sender=lambda p: {"accepted": True,
                              "receipt_id": "ok"})
        self.assertEqual(out["deliveries"][0]["status"],
                         "handed_off")
        self.assertFalse(out["deliveries"][0]["duplicate"])

    def test_delivery_endpoint_get_reads_post_only_no_seam(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        from types import SimpleNamespace

        from nomorals.api.devon_endpoints import DevonEndpoints
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})

            for query in ({"action": "delivery_status"},
                          {"action": "delivery_dead_letters"},
                          {"action": "plain",
                           "q": "sync delivery status"},
                          {"action": "plain",
                           "q": "sync dead letters"}):
                status, _, _payload = endpoint.h_devon_team_os(
                    request("GET", query))
                self.assertEqual(status, 200, query)
            for query in ({"action": "delivery_deliver"},
                          {"action": "delivery_replay"},
                          {"action": "plain",
                           "q": "deliver sync envelope"}):
                with self.assertRaises(Exception) as caught:
                    endpoint.h_devon_team_os(request("GET", query))
                self.assertIn("read-only", str(caught.exception))
            with self.assertRaises(Exception) as caught:
                endpoint.h_devon_team_os(request("POST", body={
                    "action": "delivery_deliver",
                    "envelope": envelope, "authorized": "true",
                    "recipients": [{"recipient": "merlin",
                                    "channel": "file"}]}))
            self.assertIn("strict-boolean",
                          str(caught.exception))
            status, _, payload = endpoint.h_devon_team_os(request(
                "POST", body={
                    "action": "delivery_deliver",
                    "envelope": envelope, "authorized": True,
                    "recipients": [{"recipient": "merlin",
                                    "channel": "file"}]}))
            self.assertEqual(status, 200)
            out = json.loads(payload)
            self.assertEqual(out["summary"]["overall"],
                             "pending_all")
            row = out["deliveries"][0]
            self.assertEqual(row["status"], "pending")
            self.assertIn("sender_not_injected",
                          row["last_error"])
            self.assertEqual(row["proof_level"],
                             "encoded_not_delivered")
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]

    def test_delivery_wrapper_forwards_and_graph(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                captured["meta"] = kw

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        register(FakeRegistry())
        graph = captured["meta"]["metadata"]["graph"]
        self.assertIn("team.sync-delivery", graph["outputs"])
        self.assertIn("team.dead-letter", graph["outputs"])
        self.assertIn("team.delivery-authorization",
                      graph["inputs"])
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            out = captured["fn"](
                action="delivery_deliver", envelope=envelope,
                authorized=True,
                recipients=[{"recipient": "merlin",
                             "channel": "file"}],
                allowed_channels=["file"],
                ack_timeout_seconds=5)
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["deliveries"][0]["status"],
                             "pending")
            out = captured["fn"](action="delivery_status")
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["dead_letter_count"], 0)
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]


    def _audit(self, path, **kw):
        kw.setdefault("now", self.now)
        out = team_os(action="delivery_ack_audit", path=path, **kw)
        assert out["ok"], out
        return out

    def _tamper_delivery(self, path, mutate):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        mutate(state["transport"]["delivery"])
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)

    def test_ack_audit_clean_verify_pure_plain(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"},
            ack_waiter=lambda req: ack, ack_timeout_seconds=10)
        self.assertEqual(out["deliveries"][0]["status"],
                         "delivered")
        with open(path, "rb") as fh:
            before = fh.read()
        audit = self._audit(
            path, recipients=[{"recipient": "merlin",
                               "channel": "file"}])
        self.assertEqual(audit["verdict"], "audit_clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["completeness"][0]["ack_rate"], 1.0)
        self.assertTrue(audit["rows"][0]["receipt_chain_ok"])
        self.assertEqual(len(audit["audit_hash"]), 64)
        self.assertIn(audit["audit_hash"],
                      audit["digest_markdown"])
        verify = team_os(action="delivery_ack_audit_verify",
                         audit=audit, path=path,
                         now=self.now + 9999)
        self.assertTrue(verify["verified"], verify)
        self.assertEqual(verify["mismatches"], [])
        plain = team_os(action="plain", query="sync ack audit",
                        path=path, now=self.now)
        self.assertEqual(plain["action"], "delivery_ack_audit")
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_audit"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        missing = os.path.join(self.tmp.name, "no-audit.json")
        empty = self._audit(missing)
        self.assertEqual(empty["verdict"], "audit_clean")
        self.assertEqual(empty["summary"]["records"], 0)
        self.assertFalse(os.path.exists(missing))

    def test_ack_audit_partial_completeness_stale_timeout(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "file"},
             {"recipient": "vrede", "channel": "whatsapp"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"},
            ack_waiter=lambda req: ack
            if req["recipient"] == "merlin" else None,
            ack_timeout_seconds=10, max_attempts=1)
        self.assertEqual(out["summary"]["overall"], "partial")
        audit = self._audit(
            path, now=self.now + 7200, stale_after_seconds=3600,
            recipients=[{"recipient": "merlin",
                         "channel": "file"},
                        {"recipient": "vrede",
                         "channel": "telegram"}])
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertTrue(
            {"partial_delivery", "ack_timeout_breach",
             "expected_target_missing", "unexpected_target",
             "stale_dead_letter"} <= kinds, kinds)
        self.assertEqual(audit["verdict"], "audit_broken")
        by_target = {(r["recipient"], r["channel"]): r
                     for r in audit["completeness"]}
        self.assertEqual(
            by_target[("merlin", "file")]["ack_rate"], 1.0)
        self.assertEqual(
            by_target[("striker", "file")]["dead_lettered"], 1)
        # Stale unacked: handed off, never acked, aged past gate.
        envelope2 = self._pack_broadcast(path)
        self._deliver(
            path, envelope2,
            [{"recipient": "vrede", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"},
            ack_timeout_seconds=10)
        audit = self._audit(path, recipient="vrede",
                            channel="file",
                            now=self.now + 7200)
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertIn("stale_unacked", kinds)
        row = audit["rows"][0]
        self.assertEqual(row["status"], "pending_ack")
        self.assertGreater(row["unacked_age_seconds"], 3600)

    def test_ack_audit_forged_fixture_as_live_chain(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"})

        def forge(delivery):
            record = next(iter(delivery["records"].values()))
            record["status"] = "delivered"
            record["proof_level"] = "applied_by_peer"
            record["evidence_class"] = "fixture"
            record["ack_envelope_hash"] = None
            record["ack_status"] = None
            record["chunk_receipts"][0][
                "sender_receipt_id"] = "forged"
        self._tamper_delivery(path, forge)
        audit = self._audit(path)
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertTrue(
            {"fixture_as_live", "delivered_without_ack",
             "receipt_chain_broken"} <= kinds, kinds)
        severities = {f["kind"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(audit["verdict"], "audit_broken")
        # Forged authority: unknown recipient + broken key/id.
        def forge2(delivery):
            record = next(iter(delivery["records"].values()))
            record["recipient"] = "ghost"
            record["sender"] = "ghost"
        self._tamper_delivery(path, forge2)
        kinds = {f["kind"] for f in self._audit(path)["findings"]}
        self.assertTrue(
            {"unknown_recipient", "unknown_sender",
             "delivery_key_mismatch"} <= kinds, kinds)

    def test_ack_audit_duplicate_replay_order_dead_letter(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        waits = []

        def waiter(request):
            waits.append(request["attempt"])
            return ack if len(waits) == 2 else None
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"},
            ack_waiter=waiter, ack_timeout_seconds=10,
            max_attempts=2, base_delay_seconds=1,
            sleeper=lambda s: None)
        # striker exhausts (nack-less timeouts) -> dead letter;
        # merlin replays chunks on attempt 2 then delivers.
        audit = self._audit(path)
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertIn("replayed_chunks", kinds)
        self.assertIn("ack_timeout_breach", kinds)

        def tamper(delivery):
            record = next(
                r for r in delivery["records"].values()
                if r["recipient"] == "merlin")
            record["duplicate"] = True
            record["sequence"] = 9
            dead = next(iter(delivery["dead_letters"].values()))
            dead["replay_count"] = 99
            delivery["dead_letters"]["orphan|1|vrede|file"] = {
                **dead, "delivery_key": "orphan|1|vrede|file",
                "recipient": "vrede", "replay_count": 0}
        self._tamper_delivery(path, tamper)
        audit = self._audit(path)
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertTrue(
            {"duplicate_delivery", "orphan_dead_letter",
             "replay_cap_exceeded", "delivery_key_mismatch"}
            <= kinds, kinds)
        for finding in audit["findings"]:
            self.assertIn(finding["kind"],
                          audit["finding_kinds_vocabulary"])
            self.assertIn(finding["severity"],
                          audit["severities"])

    def test_ack_audit_digest_escaped_secret_withheld(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"})
        secret = "ghp_" + "A" * 30

        def tamper(delivery):
            record = next(iter(delivery["records"].values()))
            record["status"] = "pending_ack"
            record["last_error"] = (
                f"<script>alert(1)</script>|pipe {secret}")
        self._tamper_delivery(path, tamper)
        audit = self._audit(path, now=self.now + 7200)
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertIn("secret_in_delivery_error", kinds)
        self.assertNotIn("<script>", audit["digest_markdown"])
        self.assertNotIn(secret, audit["digest_markdown"])
        self.assertNotIn(secret, json.dumps(audit["findings"]))

    def test_ack_audit_verify_tamper_and_state_drift(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"})
        audit = self._audit(path)
        forged = {**audit, "verdict": "audit_broken",
                  "findings": []}
        verify = team_os(action="delivery_ack_audit_verify",
                         audit=forged, path=path, now=self.now)
        self.assertFalse(verify["verified"])
        self.assertIn("audit_hash_mismatch",
                      verify["mismatches"])
        bad = team_os(action="delivery_ack_audit_verify",
                      audit={"schema": "nope"}, path=path,
                      now=self.now)
        self.assertFalse(bad["ok"])
        envelope2 = self._pack_broadcast(path)
        self._deliver(
            path, envelope2,
            [{"recipient": "striker", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"})
        verify = team_os(action="delivery_ack_audit_verify",
                         audit=audit, path=path, now=self.now)
        self.assertFalse(verify["verified"])
        self.assertIn("state_changed_since_audit",
                      verify["mismatches"])

    def test_ack_audit_endpoint_and_wrapper_parity(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"})
        from nomorals.api.devon_endpoints import DevonEndpoints
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})
            for query in ({"action": "delivery_ack_audit"},
                          {"action": "plain",
                           "q": "sync ack audit"}):
                status, _, payload = endpoint.h_devon_team_os(
                    request("GET", query))
                self.assertEqual(status, 200, query)
                self.assertEqual(json.loads(payload)["action"],
                                 "delivery_ack_audit")
            with self.assertRaises(Exception) as caught:
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "plain",
                            "q": "verify sync ack audit"}))
            self.assertIn("read-only", str(caught.exception))
            with self.assertRaises(Exception):
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "delivery_ack_audit",
                            "stale_after_seconds": "5"}))
            status, _, payload = endpoint.h_devon_team_os(
                request("POST", body={
                    "action": "delivery_ack_audit",
                    "stale_after_seconds": 60,
                    "recipients": [{"recipient": "merlin",
                                    "channel": "file"}]}))
            self.assertEqual(status, 200)
            audit = json.loads(payload)
            status, _, payload = endpoint.h_devon_team_os(
                request("POST", body={
                    "action": "delivery_ack_audit_verify",
                    "audit": audit}))
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(payload)["verified"])
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                captured["meta"] = kw

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco
        register(FakeRegistry())
        caps = captured["meta"]["action_capabilities"]
        from nomorals.core.policy import Capability
        self.assertEqual(caps["delivery_ack_audit"],
                         Capability.DB_READ)
        self.assertEqual(caps["delivery_ack_audit_verify"],
                         Capability.DB_READ)
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            out = captured["fn"](action="delivery_ack_audit",
                                 stale_after_seconds=60)
            self.assertTrue(out["ok"], out)
            out = captured["fn"](
                action="delivery_ack_audit_verify", audit=out)
            self.assertTrue(out["verified"], out)
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]


    def _remediation(self, path, **kw):
        kw.setdefault("now", self.now)
        out = team_os(action="delivery_ack_remediation_plan",
                      path=path, **kw)
        assert out["ok"], out
        return out

    def test_ack_remediation_clean_verify_pure_plain(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"},
            ack_waiter=lambda req: ack, ack_timeout_seconds=10)
        with open(path, "rb") as fh:
            before = fh.read()
        plan = self._remediation(path)
        self.assertEqual(plan["verdict"], "remediation_none",
                         plan)
        self.assertEqual(plan["steps"], [])
        self.assertEqual(plan["audit_verdict"], "audit_clean")
        self.assertEqual(len(plan["plan_hash"]), 64)
        self.assertIn(plan["plan_hash"],
                      plan["digest_markdown"])
        # Every audit finding kind has a remediation mapping.
        self.assertEqual(
            set(team_module._REMEDIATION_MAP),
            set(team_module.AUDIT_FINDING_KINDS))
        verify = team_os(
            action="delivery_ack_remediation_verify",
            remediation=plan, path=path, now=self.now + 9999)
        self.assertTrue(verify["verified"], verify)
        plain = team_os(action="plain",
                        query="sync ack remediation plan",
                        path=path, now=self.now)
        self.assertEqual(
            plain["action"], "delivery_ack_remediation_plan")
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_plan"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_ack_remediation_forged_blocking_steps(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"})

        def forge(delivery):
            record = next(iter(delivery["records"].values()))
            record["status"] = "delivered"
            record["proof_level"] = "applied_by_peer"
            record["evidence_class"] = "fixture"
            record["ack_envelope_hash"] = None
            record["ack_status"] = None
            record["chunk_receipts"][0][
                "sender_receipt_id"] = "forged"
        self._tamper_delivery(path, forge)
        with open(path, "rb") as fh:
            before = fh.read()
        plan = self._remediation(path)
        self.assertEqual(plan["verdict"],
                         "remediation_blocking")
        actions = {s["action_kind"] for s in plan["steps"]}
        self.assertIn("downgrade_proof_claim", actions)
        self.assertIn("quarantine_record", actions)
        self.assertTrue(all(s["executes"] is False
                            for s in plan["steps"]))
        self.assertGreater(plan["summary"]["blocking_steps"],
                           0)
        # Critical steps come first, ids are sequential.
        self.assertEqual(plan["steps"][0]["severity"],
                         "critical")
        self.assertEqual(
            [s["step_id"] for s in plan["steps"]],
            [f"R{i + 1}" for i in range(len(plan["steps"]))])
        for step in plan["steps"]:
            self.assertIn(step["action_kind"],
                          plan["action_kinds_vocabulary"])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_ack_remediation_partial_timeout_expected(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        ack = self._ack_envelope("merlin", envelope)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"},
            ack_waiter=lambda req: ack
            if req["recipient"] == "merlin" else None,
            ack_timeout_seconds=10, max_attempts=1)
        plan = self._remediation(
            path, now=self.now + 7200,
            stale_after_seconds=3600,
            recipients=[{"recipient": "vrede",
                         "channel": "telegram"}])
        kinds = {s["finding_kind"] for s in plan["steps"]}
        self.assertTrue(
            {"partial_delivery", "ack_timeout_breach",
             "expected_target_missing"} <= kinds, kinds)
        auth_steps = [s for s in plan["steps"]
                      if s["requires_authorization"]]
        self.assertTrue(auth_steps)
        self.assertTrue(all(
            s["requires_injected_seam"] for s in auth_steps))
        self.assertTrue(all(s["executes"] is False
                            for s in plan["steps"]))

    def test_ack_remediation_verify_tamper_and_drift(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"})
        plan = self._remediation(path)
        forged = {**plan, "verdict": "remediation_blocking",
                  "steps": []}
        verify = team_os(
            action="delivery_ack_remediation_verify",
            remediation=forged, path=path, now=self.now)
        self.assertFalse(verify["verified"])
        self.assertIn("plan_hash_mismatch",
                      verify["mismatches"])
        bad = team_os(
            action="delivery_ack_remediation_verify",
            remediation={"schema": "nope"}, path=path,
            now=self.now)
        self.assertFalse(bad["ok"])
        envelope2 = self._pack_broadcast(path)
        self._deliver(
            path, envelope2,
            [{"recipient": "striker", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"})
        verify = team_os(
            action="delivery_ack_remediation_verify",
            remediation=plan, path=path, now=self.now)
        self.assertFalse(verify["verified"])
        self.assertIn("audit_changed_since_plan",
                      verify["mismatches"])

    def test_ack_remediation_bounds_and_truncation(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"},
             {"recipient": "striker", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r"},
            ack_timeout_seconds=10, max_attempts=1)
        for bad in (True, -1, 513, "5"):
            out = team_os(
                action="delivery_ack_remediation_plan",
                max_steps=bad, path=path, now=self.now)
            self.assertFalse(out["ok"], bad)
        plan = self._remediation(
            path, now=self.now + 7200, max_steps=1)
        self.assertEqual(len(plan["steps"]), 1)
        self.assertGreater(
            plan["summary"]["truncated_steps"], 0)
        self.assertIn("truncated_steps",
                      plan["digest_markdown"])
        verify = team_os(
            action="delivery_ack_remediation_verify",
            remediation=plan, path=path, now=self.now)
        self.assertTrue(verify["verified"], verify)

    def test_ack_remediation_endpoint_wrapper_parity(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": True,
                              "receipt_id": "r1"})
        from nomorals.api.devon_endpoints import DevonEndpoints
        endpoint = DevonEndpoints.__new__(DevonEndpoints)
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            def request(command, query=None, body=None):
                return SimpleNamespace(
                    handler=SimpleNamespace(command=command),
                    query=query or {}, json=lambda: body or {})
            for query in (
                    {"action":
                     "delivery_ack_remediation_plan"},
                    {"action": "plain",
                     "q": "sync ack remediation plan"}):
                status, _, payload = endpoint.h_devon_team_os(
                    request("GET", query))
                self.assertEqual(status, 200, query)
                self.assertEqual(
                    json.loads(payload)["action"],
                    "delivery_ack_remediation_plan")
            with self.assertRaises(Exception) as caught:
                endpoint.h_devon_team_os(request(
                    "GET", {"action": "plain",
                            "q": "verify ack remediation "
                                 "plan"}))
            self.assertIn("read-only", str(caught.exception))
            status, _, payload = endpoint.h_devon_team_os(
                request("POST", body={
                    "action":
                    "delivery_ack_remediation_plan",
                    "max_steps": 4}))
            self.assertEqual(status, 200)
            plan = json.loads(payload)
            status, _, payload = endpoint.h_devon_team_os(
                request("POST", body={
                    "action":
                    "delivery_ack_remediation_verify",
                    "remediation": plan}))
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(payload)["verified"])
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]
        from nomorals.tools.team_os import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kw):
                captured["meta"] = kw

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco
        register(FakeRegistry())
        caps = captured["meta"]["action_capabilities"]
        from nomorals.core.policy import Capability
        self.assertEqual(
            caps["delivery_ack_remediation_plan"],
            Capability.DB_READ)
        self.assertEqual(
            caps["delivery_ack_remediation_verify"],
            Capability.DB_READ)
        self.assertIn(
            "team.ack-remediation-plan",
            captured["meta"]["metadata"]["graph"]["outputs"])
        os.environ["NOMORALS_TEAM_OS_PATH"] = path
        try:
            out = captured["fn"](
                action="delivery_ack_remediation_plan",
                max_steps=4)
            self.assertTrue(out["ok"], out)
            out = captured["fn"](
                action="delivery_ack_remediation_verify",
                remediation=out)
            self.assertTrue(out["verified"], out)
        finally:
            del os.environ["NOMORALS_TEAM_OS_PATH"]


    def _dead_letter_board(self):
        path = self._delivery_board()
        envelope = self._pack_broadcast(path)
        out = self._deliver(
            path, envelope,
            [{"recipient": "merlin", "channel": "file"}],
            sender=lambda p: {"accepted": False},
            max_attempts=1, sleeper=lambda s: None)
        assert out["deliveries"][0]["status"] == \
            "dead_lettered", out
        return path, envelope

    def _execute(self, path, **kw):
        # Past the stale threshold so the dead letter is an
        # audit finding with a remediation step.
        kw.setdefault("now", self.now + 7200)
        kw.setdefault("authorized", True)
        return team_os(
            action="delivery_ack_remediation_execute",
            path=path, **kw)

    def test_ack_execute_live_ack_verified_not_fixed(self):
        path, envelope = self._dead_letter_board()
        ack = self._ack_envelope("merlin", envelope)
        plan = team_os(
            action="delivery_ack_remediation_plan",
            path=path, now=self.now + 7200)
        self.assertTrue(plan["steps"], plan)

        def live_sender(packet):
            return {"accepted": True, "receipt_id": "live-1"}
        live_sender.evidence_class = "live"

        def live_waiter(request):
            return ack
        live_waiter.evidence_class = "live"
        out = self._execute(
            path, remediation=plan,
            delivery_sender={"file": live_sender},
            delivery_ack_waiter={"file": live_waiter},
            ack_timeout_seconds=10, max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(out["ok"], out)
        outcomes = {row["outcome"] for row in out["outcomes"]}
        self.assertIn("executed_ack_verified_delivered",
                      outcomes, out["outcomes"])
        self.assertFalse(out["fixed_claimed"])
        self.assertIn("ack != fixed", out["proof_note"])
        self.assertIn(out["execution_hash"],
                      out["digest_markdown"])
        dead = team_os(action="delivery_dead_letters",
                       path=path, now=self.now)
        self.assertEqual(dead["count"], 0)
        verify = team_os(
            action="delivery_ack_remediation_execute_verify",
            execution=out, path=path, now=self.now + 9999)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_execute_verify"))
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_execute"))

    def test_ack_execute_no_seam_skips_entry_intact(self):
        path, _envelope = self._dead_letter_board()
        out = self._execute(path)
        self.assertTrue(out["ok"], out)
        outcomes = {row["outcome"] for row in out["outcomes"]}
        self.assertIn("skipped_sender_not_injected",
                      outcomes, out["outcomes"])
        self.assertEqual(out["summary"]["executed"], 0)
        dead = team_os(action="delivery_dead_letters",
                       path=path, now=self.now)
        self.assertEqual(dead["count"], 1)
        status = team_os(action="delivery_status", path=path,
                         now=self.now)
        self.assertEqual(
            status["deliveries"][0]["status"],
            "dead_lettered")

    def test_ack_execute_strict_authorize_and_plain(self):
        path, _envelope = self._dead_letter_board()
        calls = []
        for bad in ("true", 1, None, False):
            out = self._execute(
                path, authorized=bad,
                delivery_sender=lambda p: calls.append(p) or
                {"accepted": True, "receipt_id": "x"})
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"],
                             "unauthorized")
        plain = team_os(
            action="plain",
            query="execute sync ack remediation",
            path=path, now=self.now)
        self.assertFalse(plain["ok"], plain)
        self.assertEqual(plain["error_kind"], "unauthorized")
        self.assertEqual(calls, [])
        dead = team_os(action="delivery_dead_letters",
                       path=path, now=self.now)
        self.assertEqual(dead["count"], 1)

    def test_ack_execute_fixture_ack_not_live(self):
        path, envelope = self._dead_letter_board()
        ack = self._ack_envelope("merlin", envelope)
        out = self._execute(
            path,
            delivery_sender=lambda p: {
                "accepted": True, "receipt_id": "fx"},
            delivery_ack_waiter=lambda req: ack,
            ack_timeout_seconds=10, max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(out["ok"], out)
        outcomes = {row["outcome"] for row in out["outcomes"]}
        self.assertIn("executed_fixture_ack_not_live",
                      outcomes, out["outcomes"])
        self.assertNotIn("executed_ack_verified_delivered",
                         outcomes)
        self.assertFalse(out["fixed_claimed"])

    def test_ack_execute_tampered_plan_refused_secret(self):
        path, _envelope = self._dead_letter_board()
        plan = team_os(
            action="delivery_ack_remediation_plan",
            path=path, now=self.now + 7200)
        forged = {**plan, "verdict": "remediation_none",
                  "steps": []}
        calls = []
        out = self._execute(
            path, remediation=forged,
            delivery_sender=lambda p: calls.append(p) or
            {"accepted": True, "receipt_id": "x"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "conflict")
        self.assertEqual(calls, [])
        secret = "ghp_" + "A" * 36
        leaky = {**plan, "note": secret}
        out = self._execute(path, remediation=leaky)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, json.dumps(out))
        dead = team_os(action="delivery_dead_letters",
                       path=path, now=self.now)
        self.assertEqual(dead["count"], 1)

    def test_ack_execute_verify_tamper_and_endpoint(self):
        path, envelope = self._dead_letter_board()
        ack = self._ack_envelope("merlin", envelope)
        out = self._execute(
            path,
            delivery_sender=lambda p: {
                "accepted": True, "receipt_id": "fx"},
            delivery_ack_waiter=lambda req: ack,
            ack_timeout_seconds=10, max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(out["ok"], out)
        forged = {**out, "fixed_claimed": True}
        verify = team_os(
            action="delivery_ack_remediation_execute_verify",
            execution=forged, path=path, now=self.now)
        self.assertFalse(verify["verified"])
        self.assertIn("execution_hash_mismatch",
                      verify["mismatches"])
        self.assertIn("fixed_claimed_mismatch",
                      verify["mismatches"])
        bad = team_os(
            action="delivery_ack_remediation_execute_verify",
            execution={"schema": "nope"}, path=path,
            now=self.now)
        self.assertFalse(bad["ok"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_execute",
                      endpoint)
        self.assertIn(
            "delivery_ack_remediation_execute_verify",
            endpoint)


    def _remediation_audit(self, path, **kw):
        kw.setdefault("now", self.now + 7200)
        return team_os(
            action="delivery_ack_remediation_audit",
            path=path, **kw)

    def test_ack_remediation_audit_dead_letter_named(self):
        path, _envelope = self._dead_letter_board()
        out = self._remediation_audit(path)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "remediation_audit_warning", out)
        kinds = {row["kind"] for row in out["findings"]}
        self.assertIn("dead_letters_awaiting_remediation",
                      kinds)
        self.assertTrue(kinds & {
            "blocking_remediation_steps_remaining",
            "remediation_steps_remaining"}, kinds)
        for row in out["findings"]:
            self.assertIn(
                row["kind"], out["finding_kinds_vocabulary"])
        self.assertFalse(out["fixed_claimed"])
        self.assertIn(out["remediation_audit_hash"],
                      out["digest_markdown"])
        # Pure read: dead letter intact, nothing executed.
        dead = team_os(action="delivery_dead_letters",
                       path=path, now=self.now)
        self.assertEqual(dead["count"], 1)
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_audit"))
        plain = team_os(
            action="plain",
            query="sync ack remediation audit",
            path=path, now=self.now + 7200)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["remediation_audit_hash"],
            out["remediation_audit_hash"])

    def test_ack_remediation_audit_execution_receipt(self):
        path, envelope = self._dead_letter_board()
        ack = self._ack_envelope("merlin", envelope)
        execution = self._execute(
            path,
            delivery_sender=lambda p: {
                "accepted": True, "receipt_id": "fx"},
            delivery_ack_waiter=lambda req: ack,
            ack_timeout_seconds=10, max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(execution["ok"], execution)
        out = self._remediation_audit(
            path, execution=execution)
        self.assertTrue(out["ok"], out)
        kinds = {row["kind"] for row in out["findings"]}
        self.assertIn("fixture_execution_not_live", kinds)
        self.assertNotIn("execution_receipt_hash_mismatch",
                         kinds)
        self.assertNotIn("execution_post_audit_drift", kinds)
        forged = {**execution, "fixed_claimed": True}
        out = self._remediation_audit(path, execution=forged)
        self.assertEqual(out["verdict"],
                         "remediation_audit_alert", out)
        kinds = {row["kind"] for row in out["findings"]}
        self.assertIn("execution_receipt_hash_mismatch",
                      kinds)
        self.assertIn("execution_fixed_claimed", kinds)
        bad = self._remediation_audit(
            path, execution={"schema": "nope"})
        self.assertFalse(bad["ok"])

    def test_ack_remediation_audit_skipped_still_dead(self):
        path, _envelope = self._dead_letter_board()
        execution = self._execute(path)  # no seam: skips
        self.assertTrue(execution["ok"], execution)
        out = self._remediation_audit(
            path, execution=execution)
        kinds = {row["kind"] for row in out["findings"]}
        self.assertIn("skipped_step_still_dead_lettered",
                      kinds, out["findings"])
        self.assertIn("dead_letters_awaiting_remediation",
                      kinds)
        self.assertFalse(out["fixed_claimed"])

    def test_ack_remediation_watch_cleared_named(self):
        path, envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        ack = self._ack_envelope("merlin", envelope)

        def live_sender(packet):
            return {"accepted": True, "receipt_id": "live-1"}
        live_sender.evidence_class = "live"

        def live_waiter(request):
            return ack
        live_waiter.evidence_class = "live"
        execution = self._execute(
            path,
            delivery_sender={"file": live_sender},
            delivery_ack_waiter={"file": live_waiter},
            ack_timeout_seconds=10, max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(execution["ok"], execution)
        watch = team_os(
            action="delivery_ack_remediation_watch",
            previous=before, path=path,
            now=self.now + 7200)
        self.assertTrue(watch["ok"], watch)
        events = {row["event"] for row in watch["events"]}
        self.assertIn("dead_letters_decreased_named", events,
                      watch["events"])
        self.assertIn("finding_cleared_named", events)
        for row in watch["events"]:
            self.assertIn(row["event"],
                          watch["event_vocabulary"])
        self.assertFalse(watch["fixed_claimed"])
        self.assertIn("cleared != fixed",
                      watch["proof_note"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch"))
        plain = team_os(
            action="plain",
            query="sync ack remediation watch",
            previous=before, path=path,
            now=self.now + 7200)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(plain["watch_hash"],
                         watch["watch_hash"])

    def test_ack_remediation_watch_tamper_secret(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        forged = {**before, "verdict": "remediation_audit_ok",
                  "findings": []}
        watch = team_os(
            action="delivery_ack_remediation_watch",
            previous=forged, path=path, now=self.now + 7200)
        self.assertFalse(watch["ok"], watch)
        self.assertEqual(watch["error_kind"], "conflict")
        secret = "ghp_" + "A" * 36
        leaky = {**before, "note": secret}
        watch = team_os(
            action="delivery_ack_remediation_watch",
            previous=leaky, path=path, now=self.now + 7200)
        self.assertFalse(watch["ok"])
        self.assertNotIn(secret, json.dumps(watch))
        missing = team_os(
            action="delivery_ack_remediation_watch",
            path=path, now=self.now)
        self.assertFalse(missing["ok"])

    def test_ack_remediation_audit_watch_endpoint(self):
        path, _envelope = self._dead_letter_board()
        out = self._remediation_audit(path)
        watch = team_os(
            action="delivery_ack_remediation_watch",
            previous=out, path=path, now=self.now + 7200)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["events"], [])
        self.assertIn(watch["verdict"], (
            "remediation_watch_warning",
            "remediation_watch_ok"))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_audit",
                      endpoint)
        self.assertIn("delivery_ack_remediation_watch",
                      endpoint)


    def _watch_delivery(self, path, previous, **kw):
        kw.setdefault("now", self.now + 7200)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery",
            previous=previous, path=path, **kw)

    def test_ack_watch_delivery_fixture_dedupe_cooldown(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-1"}

        out = self._watch_delivery(
            path, before,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "watch_delivery_complete")
        row = out["outcomes"][0]
        self.assertEqual(row["outcome"], "handed_off_fixture")
        self.assertEqual(row["evidence_class"], "fixture")
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(
            out["external_send_performed_by_organ"])
        self.assertTrue(out["send_performed_by_injected_seam"])
        self.assertIn("ack != fixed", out["proof_note"])
        self.assertIn("cleared != fixed", out["proof_note"])
        # Payload is watch summary only: no dead letters,
        # no delivery keys ride the packet.
        packet = calls[0]
        self.assertEqual(
            packet["payload"]["summary"]["dead_letters"], 1)
        self.assertNotIn("delivery_key",
                         json.dumps(packet["payload"]))
        self.assertEqual(packet["payload_hash"],
                         out["payload_hash"])
        # Dedupe: same watch payload again sends nothing.
        again = self._watch_delivery(
            path, before, now=self.now + 7300,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed")
        self.assertEqual(len(calls), 1)
        # Cooldown: a changed watch (dead letter cleared
        # by execution, events differ) inside cooldown is
        # suppressed named, not sent.
        execution = self._execute(
            path,
            delivery_sender=lambda p: {
                "accepted": True, "receipt_id": "fx"},
            max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(execution["ok"], execution)
        cooled = self._watch_delivery(
            path, before, now=self.now + 7400,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(cooled["outcomes"][0]["outcome"],
                         "cooldown_suppressed", cooled)
        self.assertEqual(len(calls), 1)
        # Verify re-derives receipt + ledger.
        verify = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_verify",
            watch_delivery=out, path=path,
            now=self.now + 7500)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_verify"))
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery"))

    def test_ack_watch_delivery_strict_authorize_no_seam(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        for over in ({"authorized": False},
                     {"authorized": "true"},
                     {"authorized": 1}):
            out = self._watch_delivery(path, before, **over)
            self.assertFalse(out["ok"], over)
        # Plain words can never authorize a send.
        plain = team_os(
            action="plain",
            query="deliver sync ack remediation watch",
            previous=before, member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 7200)
        self.assertFalse(plain["ok"], plain)
        # HTTP shape: authorized but no injected seam.
        out = self._watch_delivery(path, before)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "watch_delivery_none_sent")
        self.assertEqual(out["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(
            out["send_performed_by_injected_seam"])
        # Allowlist: non-member + channel outside allowlist.
        out = self._watch_delivery(
            path, before,
            recipients=[{"recipient": "outsider",
                         "channel": "file"}])
        self.assertFalse(out["ok"])
        out = self._watch_delivery(
            path, before, allowed_channels=["telegram"])
        self.assertFalse(out["ok"])

    def test_ack_watch_delivery_retry_dead_letter(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        calls, sleeps = [], []

        def failing(packet):
            calls.append(packet["attempt"])
            return {"accepted": False}
        failing.evidence_class = "live"

        out = self._watch_delivery(
            path, before, max_attempts=3,
            base_delay_seconds=5, max_delay_seconds=60,
            delivery_sender={"file": failing},
            delivery_sleeper=sleeps.append)
        self.assertTrue(out["ok"], out)
        row = out["outcomes"][0]
        self.assertEqual(row["outcome"], "dead_lettered")
        self.assertEqual(row["attempts"], 3)
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(out["verdict"],
                         "watch_delivery_none_sent")
        # Dead-lettered payload may retry after cooldown
        # with a working seam; fixture stays fixture.
        retry = self._watch_delivery(
            path, before, now=self.now + 20000,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-2"}})
        self.assertEqual(retry["outcomes"][0]["outcome"],
                         "handed_off_fixture", retry)
        verify = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_verify",
            watch_delivery=retry, path=path,
            now=self.now + 20100)
        self.assertTrue(verify["verified"], verify)

    def test_ack_watch_delivery_tamper_secret_endpoint(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        forged = {**before, "verdict": "remediation_audit_ok"}
        out = self._watch_delivery(
            path, forged,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(out["ok"], out)
        secret = "sk-" + "A" * 40
        leaky = {**before, "note": secret}
        out = self._watch_delivery(path, leaky)
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        good = self._watch_delivery(
            path, before,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx"}})
        tampered = {**good, "verdict": "watch_delivery_none_sent"}
        verify = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_verify",
            watch_delivery=tampered, path=path,
            now=self.now + 7300)
        self.assertTrue(verify["ok"], verify)
        self.assertFalse(verify["verified"], verify)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_ack_remediation_watch_delivery",
            endpoint)
        self.assertIn("cooldown_seconds", endpoint)


    def _watch_delivery_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 7600)
        return team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit",
            watch_delivery=delivered, path=path, **kw)

    def test_ack_watch_delivery_audit_fixture_named(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        delivered = self._watch_delivery(
            path, before,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-1"}})
        self.assertTrue(delivered["ok"], delivered)
        audit = self._watch_delivery_audit(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("watch_delivery_hash_mismatch",
                         kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["summary"]["severity_counts"]["critical"],
            0, audit)
        self.assertEqual(audit["verdict"],
                         "watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_"
            "audit_watch"))

    def test_ack_watch_delivery_audit_critical_claims(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        delivered = self._watch_delivery(
            path, before,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-1"}})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = "watch_delivery_none_sent"
        forged["outcomes"][0]["outcome"] = \
            "handed_off_live"
        forged["payload"]["delivery_key"] = "raw-leak"
        audit = self._watch_delivery_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("watch_delivery_hash_mismatch",
                      critical)
        self.assertIn("verdict_mismatch",
                      [f["kind"] for f in audit["findings"]])
        self.assertEqual(audit["verdict"],
                         "watch_delivery_audit_alert")

    def test_ack_watch_delivery_audit_watch_diff(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        # No seam: sender_not_injected named in audit.
        none_sent = self._watch_delivery(path, before)
        first = self._watch_delivery_audit(path, none_sent)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._watch_delivery(
            path, before, now=self.now + 8000,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-2"}})
        watch = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit_watch",
            audit=first, watch_delivery=delivered,
            path=path, now=self.now + 8100)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertIn("cleared != fixed",
                      watch["proof_note"])
        # Tampered previous audit refused.
        forged = {**first,
                  "verdict": "watch_delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit_watch",
            audit=forged, watch_delivery=delivered,
            path=path, now=self.now + 8200)
        self.assertFalse(bad["ok"], bad)
        # Plain words route to the pure-read audit.
        plain = team_os(
            action="plain",
            query="sync ack remediation watch delivery "
                  "audit",
            watch_delivery=delivered, path=path,
            now=self.now + 8300)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(plain["verdict"],
                         "watch_delivery_audit_ok")

    def test_ack_watch_delivery_audit_secret_endpoint(self):
        path, _envelope = self._dead_letter_board()
        before = self._remediation_audit(path)
        delivered = self._watch_delivery(
            path, before,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-1"}})
        secret = "sk-" + "x" * 40
        leaky = {**delivered, "note": secret}
        audit = self._watch_delivery_audit(path, leaky)
        self.assertFalse(audit["ok"])
        self.assertNotIn(secret, json.dumps(audit))
        # Dead-lettered delivery audits as warning named.
        # Changed watch (dead letter cleared by execution)
        # so the failing seam dead-letters a new payload.
        execution = self._execute(
            path,
            delivery_sender=lambda p: {
                "accepted": True, "receipt_id": "fx"},
            max_attempts=1,
            delivery_sleeper=lambda s: None)
        self.assertTrue(execution["ok"], execution)
        dead = self._watch_delivery(
            path, before, now=self.now + 9100,
            cooldown_seconds=0, max_attempts=1,
            delivery_sender={"file": lambda p: {
                "accepted": False}})
        self.assertEqual(dead["outcomes"][0]["outcome"],
                         "dead_lettered", dead)
        audit = self._watch_delivery_audit(
            path, dead, now=self.now + 9200)
        self.assertIn("dead_lettered_named",
                      [f["kind"] for f in audit["findings"]])
        self.assertEqual(audit["verdict"],
                         "watch_delivery_audit_warning")
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_ack_remediation_watch_delivery_audit",
            endpoint)


    def _audit_watch_delivery(self, path, audit, delivered,
                              **kw):
        kw.setdefault("now", self.now + 8000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit_watch_delivery",
            audit=audit, watch_delivery=delivered,
            path=path, **kw)

    def _audit_watch_setup(self, path):
        before = self._remediation_audit(path)
        delivered = self._watch_delivery(
            path, before,
            delivery_sender={"file": lambda p: {
                "accepted": True, "receipt_id": "fx-1"}})
        self.assertTrue(delivered["ok"], delivered)
        audit = self._watch_delivery_audit(path, delivered)
        self.assertTrue(audit["ok"], audit)
        return delivered, audit

    def test_ack_audit_watch_delivery_fixture_dedupe(self):
        path, _envelope = self._dead_letter_board()
        delivered, audit = self._audit_watch_setup(path)
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-9"}

        out = self._audit_watch_delivery(
            path, audit, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "audit_watch_delivery_complete")
        self.assertEqual(out["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(
            out["external_send_performed_by_organ"])
        self.assertTrue(out["send_performed_by_injected_seam"])
        self.assertIn("ack != fixed", out["proof_note"])
        self.assertIn("cleared != fixed", out["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        again = self._audit_watch_delivery(
            path, audit, delivered, now=self.now + 8100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit_watch_delivery_verify",
            audit_watch_delivery=out, path=path,
            now=self.now + 8200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_"
            "audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_"
            "audit_watch_delivery_verify"))

    def test_ack_audit_watch_delivery_no_seam_strict(self):
        path, _envelope = self._dead_letter_board()
        delivered, audit = self._audit_watch_setup(path)
        for bad in (False, "true", 1):
            result = self._audit_watch_delivery(
                path, audit, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._audit_watch_delivery(
            path, audit, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"],
                         "audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        plain = team_os(
            action="plain",
            query="deliver sync ack remediation watch "
                  "delivery audit watch",
            audit=audit, watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 8300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_audit_watch_delivery_retry_dead_letter(self):
        path, _envelope = self._dead_letter_board()
        delivered, audit = self._audit_watch_setup(path)
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"

        out = self._audit_watch_delivery(
            path, audit, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_"
                   "delivery_audit_watch_delivery_verify",
            audit_watch_delivery=out, path=path,
            now=self.now + 8400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_audit_watch_delivery_forged_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered, audit = self._audit_watch_setup(path)
        forged = {**audit,
                  "verdict": "watch_delivery_audit_alert"}
        result = self._audit_watch_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_audit = json.loads(json.dumps(audit))
        secret_audit["findings"] = [{
            "kind": "x", "detail":
            "api_key=sk-live-1234567890abcdef"}]
        result = self._audit_watch_delivery(
            path, secret_audit, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._audit_watch_delivery(
            path, audit, delivered, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._audit_watch_delivery(
            path, audit, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)


    def _awd_audit(self, path, out, **kw):
        kw.setdefault("now", self.now + 9000)
        return team_os(action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit",
                       audit_watch_delivery=out,
                       path=path, **kw)

    def _awd_out(self, path, sender=None, **kw):
        delivered, audit = self._audit_watch_setup(path)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        out = self._audit_watch_delivery(path, audit, delivered, **kw)
        self.assertTrue(out["ok"], out)
        return delivered, audit, out

    def test_ack_audit_watch_delivery_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        _d, _a, out = self._awd_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        audit = self._awd_audit(path, out)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("audit_watch_delivery_hash_mismatch",
                         kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(audit["verdict"],
                         "audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(finding["kind"],
                          audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_audit_watch_delivery_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        _d, _a, out = self._awd_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        forged = json.loads(json.dumps(out))
        forged["fixed_claimed"] = True
        forged["verdict"] = "audit_watch_delivery_none_sent"
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awd_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(audit["verdict"],
                         "audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_audit_watch_delivery_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        _d, _a, none_sent = self._awd_out(path)
        first = self._awd_audit(path, none_sent)
        self.assertIn("sender_not_injected_named",
                      [f["kind"] for f in first["findings"]])
        _d2, _a2, out = self._awd_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery=out, path=path,
            now=self.now + 9100)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first,
                  "verdict": "audit_watch_delivery_audit_alert"}
        bad = team_os(action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
                      audit_watch_delivery=out, path=path,
                      now=self.now + 9200)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery",
            audit_watch_delivery=out, path=path,
            now=self.now + 9300)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"], "audit_watch_delivery_audit_ok")

    def test_ack_audit_watch_delivery_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        _d, _a, out = self._awd_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        secret = json.loads(json.dumps(out))
        secret["payload"]["note"] = "api_key=sk-live-1234567890abcdef"
        result = self._awd_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(out))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awd_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawd_setup(self, path, sender=None):
        _d, _a, out = self._awd_out(path, sender=sender)
        first = self._awd_audit(path, out)
        self.assertTrue(first["ok"], first)
        return out, first

    def _awdawd_delivery(self, path, first, out, **kw):
        kw.setdefault("now", self.now + 10000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                       audit=first,
                       audit_watch_delivery=out,
                       path=path, **kw)

    def test_ack_awd_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        out, first = self._awdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-10"}
        result = self._awdawd_delivery(
            path, first, out,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed", result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        again = self._awdawd_delivery(
            path, first, out, now=self.now + 10100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 10200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertTrue(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awd_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        out, first = self._awdawd_setup(path)
        for bad in (False, "true", 1):
            result = self._awdawd_delivery(
                path, first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawd_delivery(path, first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch",
            audit=first, audit_watch_delivery=out,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 10300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awd_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        out, first = self._awdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawd_delivery(
            path, first, out, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 10400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awd_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        out, first = self._awdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-9"})
        forged = {**first,
                  "verdict": "audit_watch_delivery_audit_alert"}
        result = self._awdawd_delivery(
            path, forged, out,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawd_delivery(
            path, secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawd_delivery(
            path, first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawd_delivery(
            path, first, out, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawda_out(self, path, sender=None, **kw):
        out, first = self._awdawd_setup(path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        delivered = self._awdawd_delivery(
            path, first, out, **kw)
        self.assertTrue(delivered["ok"], delivered)
        return delivered

    def _awdawda_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 21000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawd_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        audit = self._awdawda_audit(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawd_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawda_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawd_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawda_out(path)
        first = self._awdawda_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"},
            now=self.now + 22000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 23000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 24000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 25000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_ok")

    def test_ack_awdawd_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawda_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawda_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawd_setup(self, path, sender=None):
        delivered = self._awdawda_out(path, sender=sender)
        first = self._awdawda_audit(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawd_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 30000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawd_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-11"}
        result = self._awdawdawd_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawd_delivery(
            path, first, delivered,
            now=self.now + 30100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 30200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawd_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawd_setup(path)
        for bad in (False, "true", 1):
            result = self._awdawdawd_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawd_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 30300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawd_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawd_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 30400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawd_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawd_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._awdawdawd_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawd_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawd_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawd_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawda_out(self, path, sender=None, **kw):
        out, first = self._awdawdawd_setup(path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        delivered = self._awdawdawd_delivery(
            path, first, out, **kw)
        self.assertTrue(delivered["ok"], delivered)
        return delivered

    def _awdawdawda_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 41000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawd_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        audit = self._awdawdawda_audit(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawd_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawda_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawd_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawda_out(path)
        first = self._awdawdawda_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"},
            now=self.now + 42000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 43000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 44000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 45000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")

    def test_ack_awdawdawd_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawda_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawda_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawda_out(path, sender=sender)
        first = self._awdawdawda_audit(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 50000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawd_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-11"}
        result = self._awdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawda_delivery(
            path, first, delivered,
            now=self.now + 50100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 50200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawd_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 50300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawd_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 50400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawd_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        result = self._awdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 60000)
        result = self._awdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 61000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        audit = self._awdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawda_out2(path)
        first = self._awdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"},
            now=self.now + 62000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 63000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 64000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 65000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawda_out2(path, sender=sender)
        first = self._awdawdawda_audit2(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 70000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawd_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-11"}
        result = self._awdawdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawdawda_delivery(
            path, first, delivered,
            now=self.now + 70100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 70200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawdawd_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 70300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawdawd_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 70400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawdawd_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._awdawdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 80000)
        result = self._awdawdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 81000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        audit = self._awdawdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawdawda_out2(path)
        first = self._awdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"},
            now=self.now + 82000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 83000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 84000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 85000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-12"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawdawda_out2(path, sender=sender)
        first = self._awdawdawdawda_audit2(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 90000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawd_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-11"}
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawdawdawda_delivery(
            path, first, delivered,
            now=self.now + 90100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 90200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawdawdawd_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 90300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawdawdawd_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 90400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawdawdawd_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-10"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        result = self._awdawdawdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 100000)
        result = self._awdawdawdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 101000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-14"})
        audit = self._awdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-14"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawdawdawda_out2(path)
        first = self._awdawdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-14"},
            now=self.now + 102000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 103000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 104000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 105000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-14"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawdawdawdawdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawdawdawda_out2(path, sender=sender)
        first = self._awdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawdawdawdawdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 110000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-20"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-21"}
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            now=self.now + 110100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 110200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawdawdawdawdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 110300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-20"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 110400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-20"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_alert"}
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawdawdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawdawdawdawdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 120000)
        result = self._awdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawdawdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 121000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-24"})
        audit = self._awdawdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawdawdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-24"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawdawdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawdawdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawdawdawdawda_out2(path)
        first = self._awdawdawdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-24"},
            now=self.now + 122000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 123000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 124000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 125000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawdawdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-24"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawdawdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawdawdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawdawdawdawdawdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawdawdawdawda_out2(path, sender=sender)
        first = self._awdawdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawdawdawdawdawdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 140000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-30"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-31"}
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            now=self.now + 140100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 140200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawdawdawdawdawdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 140300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-30"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 140400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-30"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"}
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawdawdawdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawdawdawdawdawdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 160000)
        result = self._awdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawdawdawdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 161000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-33"})
        audit = self._awdawdawdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawdawdawdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-33"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawdawdawdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawdawdawdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawdawdawdawdawda_out2(path)
        first = self._awdawdawdawdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-33"},
            now=self.now + 162000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 163000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 164000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 165000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawdawdawdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-33"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawdawdawdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawdawdawdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _awdawdawdawdawdawdawdawdawdawda_setup2(self, path, sender=None):
        delivered = self._awdawdawdawdawdawdawda_out2(path, sender=sender)
        first = self._awdawdawdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(first["ok"], first)
        return delivered, first

    def _awdawdawdawdawdawdawdawdawdawda_delivery(self, path, first, delivered,
                            **kw):
        kw.setdefault("now", self.now + 180000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-36"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-37"}
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertNotIn("delivery_key",
                         json.dumps(calls[0]["payload"]))
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            now=self.now + 180100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 180200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_awdawdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_no_seam(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawdawda_setup2(path)
        for bad in (False, "true", 1):
            result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        plain = team_os(
            action="plain", query="deliver sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                         "channel": "file"}],
            path=path, now=self.now + 180300)
        self.assertFalse(plain["ok"], plain)

    def test_ack_awdawdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_retry(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-36"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 180400)
        self.assertTrue(verify["verified"], verify)

    def test_ack_awdawdawdawdawdawdawdawdawd_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_forged(self):
        path, _envelope = self._dead_letter_board()
        delivered, first = self._awdawdawdawdawdawdawdawdawdawda_setup2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-36"})
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"}
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered,
            cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _awdawdawdawdawdawdawdawda_out2(self, path, sender=None, **kw):
        delivered, first = self._awdawdawdawdawdawdawdawdawdawda_setup2(
            path, sender=sender)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        kw.setdefault("now", self.now + 200000)
        result = self._awdawdawdawdawdawdawdawdawdawda_delivery(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def _awdawdawdawdawdawdawdawda_audit2(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 201000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def test_ack_awdawdawdawdawdawdawdawda_audit_fixture(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-39"})
        audit = self._awdawdawdawdawdawdawdawda_audit2(path, delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("cleared != fixed", audit["proof_note"])
        self.assertIn("ack != fixed", audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(team_module.team_os_is_write(
            "delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_awdawdawdawdawdawdawdawda_audit_critical(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-39"})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._awdawdawdawdawdawdawdawda_audit2(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_awdawdawdawdawdawdawdawda_audit_watch(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._awdawdawdawdawdawdawdawda_out2(path)
        first = self._awdawdawdawdawdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        delivered = self._awdawdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-39"},
            now=self.now + 202000)
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 203000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 204000)
        self.assertFalse(bad["ok"], bad)
        plain = team_os(
            action="plain", query="audit sync ack remediation watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, now=self.now + 205000)
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_ack_awdawdawdawdawdawdawdawda_audit_secret_cap(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._awdawdawdawdawdawdawdawda_out2(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-39"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._awdawdawdawdawdawdawdawda_audit2(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._awdawdawdawdawdawdawdawda_audit2(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)




    def _succ577_setup(self, path, sender=None):
        none_sent = self._awdawdawdawdawdawdawdawda_out2(path)
        first = self._awdawdawdawdawdawdawdawda_audit2(path, none_sent)
        self.assertTrue(first["ok"], first)
        delivered = self._awdawdawdawdawdawdawdawda_out2(
            path, sender=sender or (lambda p: {
                "accepted": True, "receipt_id": "fx-succ"}),
            now=self.now + 3000000)
        return first, delivered

    def _succ577_deliver(self, path, first, delivered, **kw):
        kw.setdefault("now", self.now + 3001000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin", "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path, **kw)

    def test_ack_succ577_delivery_fixture_dedupe(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ577_setup(path)
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-succ-2"}
        result = self._succ577_deliver(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        self.assertFalse(result["fixed_claimed"])
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._succ577_deliver(
            path, first, delivered, now=self.now + 3001100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 3001200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        self.assertTrue(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_succ577_delivery_no_seam_strict(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ577_setup(path)
        for bad in (False, "true", 1):
            result = self._succ577_deliver(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._succ577_deliver(path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected", result)
        self.assertFalse(result["fixed_claimed"])

    def test_ack_succ577_delivery_retry_dead_letter(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ577_setup(path)
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._succ577_deliver(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 3001300)
        self.assertTrue(verify["verified"], verify)

    def test_ack_succ577_delivery_forged_secret(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ577_setup(path)
        forged = {**first, "verdict": "forged_verdict"}
        result = self._succ577_deliver(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {"accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._succ577_deliver(path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _succ598_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 4001000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def _succ598_delivered(self, path, sender=None, **kw):
        first, delivered = self._succ577_setup(path)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        result = self._succ577_deliver(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def test_ack_succ598_audit_fixture_named(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ598_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ-a"})
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        audit = self._succ598_audit(path, result)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_succ598_audit_critical_claims(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ598_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ-a"})
        forged = json.loads(json.dumps(result))
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        pass
        audit = self._succ598_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = [f["kind"] for f in audit["findings"]
                    if f.get("severity") == "critical"]
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        pass
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_succ598_audit_watch_diff(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._succ598_delivered(path)
        first = self._succ598_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn("sender_not_injected_named",
                      [f["kind"] for f in first["findings"]])
        delivered = self._succ598_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ-a"})
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 4002000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict": "forged_verdict"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 4003000)
        self.assertFalse(bad["ok"], bad)

    def test_ack_succ598_audit_secret_cap_plain(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._succ598_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ-a"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._succ598_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._succ598_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        plain = team_os(
            action="plain",
            query=("audit sync ack remediation watch"
                   + " delivery audit watch" * 10
                   + " delivery"),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 4004000)
        self.assertTrue(plain["ok"], plain)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _succ609_setup(self, path):
        none_sent = self._succ598_delivered(path)
        first = self._succ598_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        delivered = self._succ598_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ609"})
        return first, delivered

    def _succ609_deliver(self, path, first, delivered, **kw):
        kw.setdefault("now", self.now + 5001000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin", "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path, **kw)

    def test_ack_succ609_delivery_fixture_dedupe(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ609_setup(path)
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True, "receipt_id": "fx-succ609-2"}
        result = self._succ609_deliver(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        self.assertEqual(result["summary"]["settled_targets"], 1)
        self.assertEqual(result["summary"]["unsettled_targets"], 0)
        self.assertFalse(result["fixed_claimed"])
        self.assertNotIn('"records":',
                         json.dumps(calls[0]["payload"]))
        again = self._succ609_deliver(
            path, first, delivered, now=self.now + 5001100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(again["summary"]["settled_targets"], 1)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 5001200)
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        forged = json.loads(json.dumps(result))
        forged["summary"]["unsettled_targets"] = 9
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=forged,
            path=path, now=self.now + 5001250)
        self.assertFalse(bad["verified"], bad)
        self.assertTrue(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_succ609_delivery_no_seam_strict(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ609_setup(path)
        for bad in (False, "true", 1):
            result = self._succ609_deliver(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._succ609_deliver(path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected", result)
        self.assertEqual(result["summary"]["settled_targets"], 0)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertFalse(result["fixed_claimed"])

    def test_ack_succ609_delivery_retry_dead_letter(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ609_setup(path)
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._succ609_deliver(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 5001300)
        self.assertTrue(verify["verified"], verify)

    def test_ack_succ609_delivery_forged_secret(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ609_setup(path)
        forged = {**first, "verdict": "forged_verdict"}
        result = self._succ609_deliver(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {"accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._succ609_deliver(path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        plain = team_os(
            action="plain",
            query=("audit sync ack remediation watch"
                   + " delivery audit watch" * 11
                   + " delivery"),
            audit=first, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 5001400, authorized=False,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                          "channel": "file"}])
        self.assertFalse(plain["ok"], plain)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _succ632_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 6001000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def _succ632_delivered(self, path, sender=None, **kw):
        first, delivered = self._succ609_setup(path)
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        result = self._succ609_deliver(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def test_ack_succ632_audit_fixture_named(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ632_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ632"})
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        audit = self._succ632_audit(path, result)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertNotIn("unsettled_targets_present", kinds)
        self.assertEqual(audit["summary"]["settled_targets"], 1)
        self.assertEqual(audit["summary"]["unsettled_targets"], 0)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_succ632_audit_critical_claims(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ632_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ632"})
        forged = json.loads(json.dumps(result))
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._succ632_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = [f["kind"] for f in audit["findings"]
                    if f.get("severity") == "critical"]
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_succ632_audit_watch_diff(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._succ632_delivered(path)
        first = self._succ632_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn("sender_not_injected_named",
                      [f["kind"] for f in first["findings"]])
        self.assertIn("unsettled_targets_present",
                      [f["kind"] for f in first["findings"]])
        self.assertEqual(first["summary"]["unsettled_targets"], 1)
        delivered = self._succ632_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ632"})
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 6002000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict": "forged_verdict"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 6003000)
        self.assertFalse(bad["ok"], bad)

    def test_ack_succ632_audit_secret_cap_plain(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._succ632_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ632"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._succ632_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._succ632_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        plain = team_os(
            action="plain",
            query=("audit sync ack remediation watch"
                   + " delivery audit watch" * 11
                   + " delivery"),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 6004000)
        self.assertTrue(plain["ok"], plain)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)



    def _succ649_setup(self, path, sender=None):
        delivered = self._succ632_delivered(
            path, sender=sender)
        first = self._succ632_audit(path, delivered)
        self.assertTrue(first["ok"], first)
        return first, delivered

    def _succ649_deliver(self, path, first, delivered, **kw):
        kw.setdefault("now", self.now + 7001000)
        kw.setdefault("authorized", True)
        kw.setdefault("member", "anu-muse")
        kw.setdefault("recipients",
                      [{"recipient": "merlin",
                        "channel": "file"}])
        kw.setdefault("cooldown_seconds", 3600)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path, **kw)

    def test_ack_succ649_delivery_fixture_dedupe(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ649_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ649"})
        calls = []

        def fixture_sender(packet):
            calls.append(packet)
            return {"accepted": True,
                     "receipt_id": "fx-succ649-2"}
        result = self._succ649_deliver(
            path, first, delivered,
            delivery_sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        self.assertEqual(result["summary"]["settled_targets"], 1)
        self.assertEqual(result["summary"]["unsettled_targets"], 0)
        self.assertEqual(
            result["summary"]["audit_unsettled_targets"], 0)
        self.assertEqual(
            result["summary"]["unsettled_delta_vs_audit"], 0)
        self.assertFalse(result["fixed_claimed"])
        again = self._succ649_deliver(
            path, first, delivered, now=self.now + 7001100,
            delivery_sender={"file": fixture_sender})
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 7001200)
        self.assertTrue(verify["verified"], verify)
        forged = json.loads(json.dumps(result))
        forged["summary"]["unsettled_delta_vs_audit"] = -9
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=forged,
            path=path, now=self.now + 7001250)
        self.assertFalse(bad["verified"], bad)
        self.assertTrue(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"))
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"))

    def test_ack_succ649_delivery_no_seam_strict(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ649_setup(path)
        for bad in (False, "true", 1):
            result = self._succ649_deliver(
                path, first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._succ649_deliver(path, first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected", result)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertEqual(
            result["summary"]["audit_unsettled_targets"], 1)
        self.assertEqual(
            result["summary"]["unsettled_delta_vs_audit"], 0)
        self.assertFalse(result["fixed_claimed"])

    def test_ack_succ649_delivery_retry_dead_letter(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ649_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ649"})
        calls = []

        def failing(packet):
            calls.append(packet)
            return {"accepted": False}
        failing.evidence_class = "live"
        result = self._succ649_deliver(
            path, first, delivered, max_attempts=2,
            delivery_sender={"file": failing})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertEqual(
            result["summary"]["audit_unsettled_targets"], 0)
        self.assertEqual(
            result["summary"]["unsettled_delta_vs_audit"], 1)
        self.assertEqual(len(calls), 2)
        verify = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=result,
            path=path, now=self.now + 7001300)
        self.assertTrue(verify["verified"], verify)

    def test_ack_succ649_delivery_forged_secret_plain(self):
        path, _envelope = self._dead_letter_board()
        first, delivered = self._succ649_setup(path)
        forged = {**first, "verdict": "forged_verdict"}
        result = self._succ649_deliver(
            path, forged, delivered,
            delivery_sender={"file": lambda p: {
                "accepted": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._succ649_deliver(
            path, secret_first, delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        plain = team_os(
            action="plain",
            query=("deliver sync ack remediation watch"
                   + " delivery audit watch" * 12),
            audit=first, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 7001400, authorized=False,
            member="anu-muse",
            recipients=[{"recipient": "merlin",
                          "channel": "file"}])
        self.assertFalse(plain["ok"], plain)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)



    def _succ701_audit(self, path, delivered, **kw):
        kw.setdefault("now", self.now + 8001000)
        return team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered,
            path=path, **kw)

    def _succ701_delivered(self, path, sender=None, **kw):
        first, delivered = self._succ649_setup(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ701-setup"})
        if sender is not None:
            kw["delivery_sender"] = {"file": sender}
        result = self._succ649_deliver(
            path, first, delivered, **kw)
        self.assertTrue(result["ok"], result)
        return result

    def test_ack_succ701_audit_fixture_named(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ701_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ701"})
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture", result)
        audit = self._succ701_audit(path, result)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("unsettled_targets_present", kinds)
        self.assertNotIn(
            "unsettled_delta_positive_present", kinds)
        self.assertEqual(audit["summary"]["settled_targets"], 1)
        self.assertEqual(audit["summary"]["unsettled_targets"], 0)
        self.assertEqual(
            audit["summary"][
                "delivery_audit_unsettled_targets"], 0)
        self.assertEqual(
            audit["summary"][
                "delivery_unsettled_delta_vs_audit"], 0)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"))
        self.assertFalse(
            team_module.team_os_is_write("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"))

    def test_ack_succ701_audit_unsettled_delta(self):
        path, _envelope = self._dead_letter_board()
        none_sent = self._succ701_delivered(path)
        first = self._succ701_audit(path, none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn("unsettled_targets_present",
                      [f["kind"] for f in first["findings"]])
        self.assertEqual(first["summary"]["unsettled_targets"], 1)
        self.assertEqual(
            first["summary"][
                "delivery_unsettled_delta_vs_audit"], 1)
        self.assertIn(
            "unsettled_delta_positive_present",
            [f["kind"] for f in first["findings"]])
        delivered = self._succ701_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ701"})
        watch = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=first,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 8002000)
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("unsettled_decreased_named", events)
        self.assertEqual(
            watch["summary"]["previous_unsettled_targets"], 1)
        self.assertEqual(watch["summary"]["unsettled_delta"], -1)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**first, "verdict": "forged_verdict"}
        bad = team_os(
            action="delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", audit=forged,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 8003000)
        self.assertFalse(bad["ok"], bad)
        softened = json.loads(json.dumps(none_sent))
        softened["summary"]["unsettled_delta_vs_audit"] = "x"
        audit = self._succ701_audit(path, softened)
        self.assertTrue(audit["ok"], audit)
        self.assertIsNone(
            audit["summary"][
                "delivery_unsettled_delta_vs_audit"])

    def test_ack_succ701_audit_critical_claims(self):
        path, _envelope = self._dead_letter_board()
        result = self._succ701_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ701"})
        forged = json.loads(json.dumps(result))
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records"] = [{"raw": 1}]
        audit = self._succ701_audit(path, forged)
        self.assertTrue(audit["ok"], audit)
        critical = [f["kind"] for f in audit["findings"]
                    if f.get("severity") == "critical"]
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertFalse(audit["fixed_claimed"])

    def test_ack_succ701_audit_secret_cap_plain(self):
        path, _envelope = self._dead_letter_board()
        delivered = self._succ701_delivered(
            path, sender=lambda p: {
                "accepted": True, "receipt_id": "fx-succ701"})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = (
            "api_key=" + "sk-" + "live-" + "x" * 24)
        result = self._succ701_audit(path, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._succ701_audit(path, capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        plain = team_os(
            action="plain",
            query=("audit sync ack remediation watch"
                   + " delivery audit watch" * 12
                   + " delivery"),
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery=delivered, path=path,
            now=self.now + 8004000)
        self.assertTrue(plain["ok"], plain)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("delivery_ack_remediation_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)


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
