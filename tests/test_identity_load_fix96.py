"""fix96: identity2/3 verdict — corrupt store top level.

IdentityStore._load assumed a dict: a JSON list/string/number
store crashed load (AttributeError), taking runtime intake
down. Corrupt rows already skip; corrupt top level must too.
Legit stores unchanged.
"""
import json, pathlib, tempfile, unittest
from nomorals.social.identity import IdentityStore
def store(raw):
    p = str(pathlib.Path(tempfile.mkdtemp()) / "i.json")
    pathlib.Path(p).write_text(raw if isinstance(raw, str) else json.dumps(raw))
    return IdentityStore(p)
class CorruptTopLevel(unittest.TestCase):
    def test_non_dict_top_level_no_crash(self):
        for raw in ([], ["x"], "hello", 42, None, True):
            self.assertEqual(store(raw).people(), [], raw)
    def test_non_dict_people_no_crash(self):
        for raw in ({"people": []}, {"people": "x"}, {"people": 7}):
            self.assertEqual(store(raw).people(), [], raw)
    def test_legit_store_unchanged(self):
        s = store({"people": {"p1": {
            "person_id": "p1", "display_name": "Anu",
            "identities": [{"platform": "telegram",
                            "platform_id": "111",
                            "display_name": "Anu", "username": "",
                            "phone": "", "phone_source": ""}],
            "links": {}, "is_owner": True, "notes": "",
            "quarantine": {}, "created_at": 1.0}}})
        self.assertEqual([p.person_id for p in s.people()], ["p1"])
        self.assertTrue(s.owner().is_owner)
if __name__ == "__main__":
    unittest.main()
