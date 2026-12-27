"""person_id scope preference + notice persistence.

live=False: local partial tree, stub deps labelled.
"""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for _name, _attrs in {
        "nomorals.core.jobs": {
            "shared_registry": lambda: None,
            "terminal_job_ttl_s": lambda: 1800.0,
            "scoped_job_ttl_s": lambda: 7 * 86400.0,
            "presumed_dead_settle_s": lambda: 6 * 3600.0},
        "nomorals.core.limits": {
            "register_cap": lambda *a, **k: a[1],
            "clip_display": lambda s, n: str(s)[:n],
            "env_float": lambda k, d: d,
            "env_limit": lambda k, d: d},
        "nomorals.agents.partner.failures": {
            "record_failure": lambda *a, **k: None}}.items():
    _mod = types.ModuleType(_name)
    for _k, _v in _attrs.items():
        setattr(_mod, _k, _v)
    sys.modules.setdefault(_name, _mod)

from nomorals.agents.partner import tool_loop as tl  # noqa: E402
from nomorals.agents.partner.tool_loop import (  # noqa: E402
    ToolCallingLoop)

WA = {"platform": "whatsapp", "chat_key": "chat-a",
      "chat_kind": "dm", "private_audience": True,
      "sender_id": "111@s.whatsapp.net"}
WA_LID = {"platform": "whatsapp", "chat_key": "chat-a",
          "chat_kind": "dm", "private_audience": True,
          "sender_id": "999888777@lid"}
PERSON = dict(WA, person_id="person-abc123")
PERSON_LID = dict(WA_LID, person_id="person-abc123")
OTHER = dict(WA, sender_id="222", person_id="person-xyz999")
CONSOLE = {"platform": "local", "chat_key": "local:console",
           "chat_kind": "dm", "sender_id": "",
           "owner_identity": True}


class _Job:
    def __init__(self, jid, labels):
        self.id = jid
        self.labels = labels
        self.tool = "t"
        self.status = "done"
        self.result = "r"


class _Registry:
    def __init__(self, jobs):
        self.jobs = list(jobs)

    def collect_ready(self, labels=None):
        out = [j for j in self.jobs if all(
            j.labels.get(k) == v for k, v in labels.items())]
        for j in out:
            self.jobs.remove(j)
        return out

    def expire_terminal(self, ttl_s=None, predicate=None,
                        route_scopes=False):
        return []


def _loop(jobs=()):
    loop = ToolCallingLoop.__new__(ToolCallingLoop)
    loop._jobs = _Registry(jobs)
    return loop


class PersonScopeNotice(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ.pop("NM_CORE_JOBS_NOTICE_STORE", None)
        os.environ.pop("NM_CORE_JOBS_SCOPE_SECRET", None)
        with tl._EXPIRED_NOTICES_LOCK:
            tl._EXPIRED_NOTICES.clear()
            tl._SCOPED_NOTICES.clear()
            tl._SCOPED_NOTICES_DROPPED.clear()
            tl._EXPIRED_NOTICES_DROPPED = 0
            tl._NOTICE_STORE_LOADED.clear()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        with tl._EXPIRED_NOTICES_LOCK:
            tl._EXPIRED_NOTICES.clear()
            tl._SCOPED_NOTICES.clear()
            tl._SCOPED_NOTICES_DROPPED.clear()
            tl._EXPIRED_NOTICES_DROPPED = 0
            tl._NOTICE_STORE_LOADED.clear()

    def test_person_scope_stable_across_sender_forms(self):
        loop = _loop()
        a = loop._job_labels("", PERSON)
        b = loop._job_labels("", PERSON_LID)
        self.assertEqual(a["sender_scope"], b["sender_scope"])
        self.assertEqual(a["chat_scope"], b["chat_scope"])
        legacy = loop._job_labels("", WA)
        self.assertNotEqual(a["sender_scope"],
                            legacy["sender_scope"])

    def test_person_scope_never_crosses_chat_or_person(self):
        loop = _loop()
        a = loop._job_labels("", PERSON)
        other_chat = loop._job_labels(
            "", dict(PERSON, chat_key="chat-b"))
        other_person = loop._job_labels("", OTHER)
        self.assertNotEqual(a["chat_scope"],
                            other_chat["chat_scope"])
        self.assertNotEqual(a["sender_scope"],
                            other_person["sender_scope"])

    def test_malformed_person_id_falls_back_sender(self):
        loop = _loop()
        legacy = loop._job_labels("", WA)
        for bad in ("x", "has space", "a/b", "../etc",
                    "p" * 200, "1087968824"):
            got = loop._job_labels(
                "", dict(WA, person_id=bad))
            self.assertEqual(got["sender_scope"],
                             legacy["sender_scope"], bad)

    def test_console_scope_unchanged_by_person_id(self):
        loop = _loop()
        plain = loop._job_labels("", CONSOLE)
        with_person = loop._job_labels(
            "", dict(CONSOLE, person_id="person-abc123"))
        self.assertEqual(plain, with_person)
        self.assertNotEqual(
            plain["sender_scope"],
            loop._job_labels("", PERSON)["sender_scope"])

    def test_harvest_dual_collects_legacy_and_person(self):
        loop = _loop()
        legacy_labels = dict(loop._job_labels("", WA),
                             owner="loop")
        person_labels = dict(loop._job_labels("", PERSON),
                             owner="loop")
        other_labels = dict(loop._job_labels("", OTHER),
                            owner="loop")
        loop._jobs = _Registry([
            _Job("legacy", legacy_labels),
            _Job("person", person_labels),
            _Job("other", other_labels)])
        got = loop._harvest_ready("", PERSON)
        self.assertEqual({j.id for j in got},
                         {"legacy", "person"})
        # Exactly once: second harvest empty.
        self.assertEqual(loop._harvest_ready("", PERSON),
                         [])

    def test_notice_persistence_roundtrip_scoped(self):
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "notices.json")
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = store
            loop = _loop()
            scope = loop._job_labels("", PERSON)
            key = (scope["chat_scope"], scope["sender_scope"],
                   scope["actor_scope"])
            with tl._EXPIRED_NOTICES_LOCK:
                tl._load_notice_store()
                tl._SCOPED_NOTICES[key] = [{
                    "id": "job1", "tool": "t",
                    "status": "done", "age_s": 10,
                    "outcome_unknown": False}]
                tl._EXPIRED_NOTICES.append({
                    "id": "legacy1", "tool": "t",
                    "status": "failed", "age_s": 5,
                    "outcome_unknown": True})
                tl._persist_notice_store()
            self.assertEqual(
                oct(os.stat(store).st_mode)[-3:], "600")
            # Simulate restart: clear queues + loaded set.
            with tl._EXPIRED_NOTICES_LOCK:
                tl._SCOPED_NOTICES.clear()
                tl._EXPIRED_NOTICES.clear()
                tl._NOTICE_STORE_LOADED.clear()
            drained = loop._drain_expired_notices(scope)
            self.assertEqual([n.id for n in drained],
                             ["job1"])
            legacy = loop._drain_expired_notices()
            self.assertEqual([n.id for n in legacy],
                             ["legacy1"])
            # Drained state persisted: restart sees empty.
            with tl._EXPIRED_NOTICES_LOCK:
                tl._NOTICE_STORE_LOADED.clear()
            self.assertEqual(
                loop._drain_expired_notices(scope), [])

    def test_scope_secret_stable_with_store(self):
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "notices.json")
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = store
            loop = _loop()
            first = loop._job_labels("", PERSON)
            # Simulate restart secret cache loss.
            tl._SCOPE_SECRET_CACHE.clear()
            second = loop._job_labels("", PERSON)
            self.assertEqual(first, second)
            sidecar = Path(store + ".scope-secret")
            self.assertTrue(sidecar.exists())
            self.assertEqual(
                oct(sidecar.stat().st_mode)[-3:], "600")

    def test_corrupt_store_preserved_aside(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "notices.json"
            store.write_text("{not json")
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = str(
                store)
            loop = _loop()
            self.assertEqual(loop._drain_expired_notices(),
                             [])
            self.assertFalse(store.exists())
            self.assertEqual(
                len(list(Path(td).glob("*.corrupt-*"))), 1)

    def test_store_rejects_garbage_scope_keys(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "notices.json"
            store.write_text(json.dumps({
                "schema": 1, "legacy": [],
                "legacy_dropped": 0,
                "scoped": {"not.hex.keys": [{
                    "id": "x", "tool": "t",
                    "status": "done", "age_s": 1,
                    "outcome_unknown": False}]},
                "scoped_dropped": {}}))
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = str(
                store)
            loop = _loop()
            scope = loop._job_labels("", PERSON)
            self.assertEqual(
                loop._drain_expired_notices(scope), [])
            with tl._EXPIRED_NOTICES_LOCK:
                self.assertEqual(tl._SCOPED_NOTICES, {})


    def test_group_audience_scope_differs(self):
        loop = _loop()
        private = loop._job_labels("", PERSON)
        group = loop._job_labels("", dict(
            PERSON, chat_kind="group",
            private_audience=False))
        self.assertNotEqual(private["chat_scope"],
                            group["chat_scope"])
        # Group turn does not dual-collect legacy.
        legacy_labels = dict(loop._job_labels("", WA),
                             owner="loop")
        loop._jobs = _Registry([_Job("legacy",
                                     legacy_labels)])
        got = loop._harvest_ready("", dict(
            PERSON, chat_kind="group",
            private_audience=False))
        self.assertEqual(got, [])

    def test_short_sidecar_repaired(self):
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "notices.json")
            Path(store + ".scope-secret").write_bytes(b"")
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = store
            loop = _loop()
            first = loop._job_labels("", PERSON)
            tl._SCOPE_SECRET_CACHE.clear()
            second = loop._job_labels("", PERSON)
            self.assertEqual(first, second)
            self.assertGreaterEqual(
                Path(store + ".scope-secret").stat().st_size,
                32)

    def test_drain_withheld_on_persist_failure(self):
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "notices.json")
            os.environ["NM_CORE_JOBS_NOTICE_STORE"] = store
            loop = _loop()
            with tl._EXPIRED_NOTICES_LOCK:
                tl._load_notice_store()
                tl._EXPIRED_NOTICES.append({
                    "id": "legacy1", "tool": "t",
                    "status": "failed", "age_s": 5,
                    "outcome_unknown": False})
                self.assertTrue(tl._persist_notice_store())
            orig = tl._persist_notice_store
            tl._persist_notice_store = lambda: False
            try:
                self.assertEqual(
                    loop._drain_expired_notices(), [])
            finally:
                tl._persist_notice_store = orig
            drained = loop._drain_expired_notices()
            self.assertEqual([n.id for n in drained],
                             ["legacy1"])


if __name__ == "__main__":
    unittest.main()
