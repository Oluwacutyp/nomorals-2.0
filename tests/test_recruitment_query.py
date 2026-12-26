"""Wave 148: recruitment parity composition."""
import json

from nomorals.recruitment.store import RecruitmentStore
from nomorals.tools.recruitment import (
    RECRUITMENT_QUERY_ACTIONS,
    format_recruitment_query,
    recruitment_query,
)


def _store(tmp_path):
    store = RecruitmentStore(tmp_path / "vacancies.json")
    vacs = []
    for i in range(3):
        vac = store.add_vacancy(
            f"Role {i}", f"Employer {i}",
            source_url="https://example.invalid/feed"
            if i == 0 else "",
            source_kind="json", required_skills="python,sql",
            min_years=2)
        vacs.append(vac)
        for j in range(3):
            store.add_candidate(
                vac.id, name=f"Person {i}-{j}",
                email=f"p{i}{j}@example.invalid",
                years=1 + j, skills="python,sql" if j else "python",
                cv_text="secret cv body " * (j + 1))
    return store, vacs


def test_home_catalogue_paged_no_repeat(tmp_path):
    a = recruitment_query("home", limit=4)
    b = recruitment_query("home", limit=4, offset=4)
    assert a["ok"] and a["has_more"] and a["total"] == 21
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert "scrape" in a["writes"] and "intake" in a["stages"]
    assert "shortlist" in format_recruitment_query(a)


def test_status_list_and_vacancy_paged(tmp_path):
    store, vacs = _store(tmp_path)
    st = recruitment_query("status", limit=2, store=store)
    assert st["ok"] and st["total"] == 3 and st["has_more"]
    assert st["funnel"]["total"] == 9
    assert "vacancy(ies)" in format_recruitment_query(st)
    page2 = recruitment_query("list", limit=2, offset=2,
                              store=store)
    assert page2["count"] == 1 and not page2["has_more"]
    assert not {v["id"] for v in st["vacancies"]} & \
        {v["id"] for v in page2["vacancies"]}
    one = recruitment_query("vacancy", vacancy=vacs[0].id, limit=2,
                            store=store)
    assert one["ok"] and one["total"] == 3 and one["has_more"]
    assert one["vacancy"]["queue_depth"] == 3
    assert "secret cv" not in json.dumps(one)
    assert one["candidates"][0]["cv_chars"] > 0
    assert "Employer 0" in format_recruitment_query(one)


def test_candidates_shortlist_funnel_tier_explain(tmp_path):
    store, vacs = _store(tmp_path)
    found = recruitment_query("candidates", query="python",
                              vacancy=vacs[0].id, limit=2,
                              store=store)
    assert found["ok"] and found["total"] == 3 and found["has_more"]
    scores = [c["score"] for c in found["candidates"]]
    assert scores == sorted(scores, reverse=True)
    short = recruitment_query("shortlist", vacancy="Role 0",
                              limit=2, store=store)
    assert short["ok"] and short["total"] == 3
    funnel = recruitment_query("funnel", store=store)
    assert funnel["ok"] and funnel["funnel"]["total"] == 9
    assert funnel["funnel"]["stage_counts"]["intake"] == 9
    assert "funnel" in format_recruitment_query(funnel)
    cid = short["candidates"][0]["id"]
    tier = recruitment_query("tier", candidate=cid, store=store)
    assert tier["ok"] and tier["candidate"]["tier"] in "ABCD"
    assert tier["candidate"]["history"]
    assert "tier" in format_recruitment_query(tier)
    why = recruitment_query("explain", candidate=cid, store=store)
    assert why["ok"] and why["explain"]


def test_writes_add_intake_stage_note_retier_remove(tmp_path):
    store, vacs = _store(tmp_path)
    added = recruitment_query(
        "add", title="Designer", employer="Studio",
        skills="figma", deadline="2027-01-31", store=store)
    assert added["ok"] and added["write"] is True
    assert "Opened Studio" in format_recruitment_query(added)
    vid = added["vacancy"]["id"]
    intake = recruitment_query(
        "candidate", vacancy=vid, name="Ada Lovelace",
        email="ada@example.invalid", years=5, skills="figma",
        cv="private cv text", store=store)
    assert intake["ok"] and intake["is_new"]
    assert "private cv" not in json.dumps(intake)
    again = recruitment_query(
        "candidate", vacancy=vid, name="Ada Lovelace",
        email="ada@example.invalid", store=store)
    assert again["ok"] and not again["is_new"]
    assert again["candidate"]["id"] == intake["candidate"]["id"]
    cid = intake["candidate"]["id"]
    moved = recruitment_query("stage", candidate=cid,
                              stage="interview", note="strong",
                              store=store)
    assert moved["ok"] and moved["candidate"]["stage"] == "interview"
    noted = recruitment_query("note", candidate=cid,
                              note="called Tuesday", store=store)
    assert noted["ok"] and any(
        h.get("note") == "called Tuesday"
        for h in noted["candidate"]["history"])
    retiered = recruitment_query("retier", vacancy=vid, store=store)
    assert retiered["ok"] and retiered["retiered"] == 1
    removed = recruitment_query("remove-candidate", candidate=cid,
                                store=store)
    assert removed["ok"] and removed["removed"] is True
    assert "Removed" in format_recruitment_query(removed)


def test_validation_before_store():
    class Spy:
        def __getattr__(self, name):
            raise AssertionError("store touched")

    for kw in ({"action": "bogus"}, {"action": "vacancy"},
               {"action": "tier"}, {"action": "add", "title": "X"},
               {"action": "candidate", "vacancy": "v"},
               {"action": "stage", "candidate": "c"},
               {"action": "note", "candidate": "c"},
               {"action": "list", "limit": True},
               {"action": "list", "offset": -1},
               {"action": "list", "vacancy_status": "live"},
               {"action": "candidates", "stage": "hired-ish"},
               {"action": "candidates", "tier": "E"},
               {"action": "add", "title": "T", "employer": "E",
                "deadline": "31-01-2027"},
               {"action": "add", "title": "T", "employer": "E",
                "source_kind": "xml"},
               {"action": "candidate", "vacancy": "v", "name": "N",
                "years": -1},
               {"action": "candidate", "vacancy": "v", "name": "N",
                "years": True},
               {"action": "list", "query": 3}):
        out = recruitment_query(store=Spy(), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw


def test_not_found_refused_and_ops_reads(tmp_path):
    store, vacs = _store(tmp_path)
    for kw in ({"action": "vacancy", "vacancy": "NoSuchRoleXYZ"},
               {"action": "tier", "candidate": "NoSuchPersonXYZ"},
               {"action": "shortlist", "vacancy": "NoSuchRoleXYZ"}):
        out = recruitment_query(store=store, **kw)
        assert not out["ok"] and out["error_kind"] == "not_found"
    store.set_vacancy_status(vacs[1].id, "paused")
    refused = recruitment_query(
        "candidate", vacancy=vacs[1].id, name="Late Person",
        store=store)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    for action in ("health", "doctor", "integrity", "learning"):
        out = recruitment_query(action, store=store)
        assert out["ok"] and out[action], action
    audit = recruitment_query("audit", limit=3, store=store)
    assert audit["ok"] and audit["count"] == 3 and audit["has_more"]
    dupes = recruitment_query("duplicates", store=store)
    assert dupes["ok"] and dupes["total"] == 0
    assert "multiple queues" in format_recruitment_query(dupes)


def test_scrape_write_flagged_via_fake_client(tmp_path):
    store, vacs = _store(tmp_path)

    class Resp:
        ok = True
        status = 200
        text = json.dumps([
            {"name": "Feed Person",
             "email": "feed@example.invalid", "years": 4,
             "skills": ["python", "sql"]}])

    class FakeClient:
        def get(self, url):
            assert url.startswith("https://example.invalid")
            return Resp()

    out = recruitment_query("scrape", vacancy=vacs[0].id,
                            store=store, client=FakeClient())
    assert out["ok"] and out["write"] is True
    assert out["scrape"]["new"] == 1
    assert "live source fetch" in out["provenance"]
    assert "1 new" in format_recruitment_query(out)
    no_source = recruitment_query("scrape", vacancy=vacs[1].id,
                                  store=store, client=FakeClient())
    assert not no_source["ok"]
    assert no_source["error_kind"] == "unavailable"
    all_out = recruitment_query("scrape-all", store=store,
                                client=FakeClient())
    assert all_out["ok"] and all_out["total"] == 1
    assert all_out["failed"] == 0
    assert set(RECRUITMENT_QUERY_ACTIONS) >= {
        "status", "shortlist", "scrape", "health"}
