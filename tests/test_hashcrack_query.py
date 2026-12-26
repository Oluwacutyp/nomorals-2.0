"""Wave 193: hashcrack parity composition."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.storage.db import Database
from nomorals.tools.hashcrack import (
    HASHCRACK_QUERY_ACTIONS,
    Engine,
    MarkovChain,
    auto_detect,
    benchmark,
    crack_hash,
    format_hashcrack_query,
    generate_combinations,
    get_hash_fn,
    hashcrack_is_write,
    hashcrack_query,
    mutate,
    register,
)

MD5_PASSWORD = hashlib.md5(b"password").hexdigest()
SHA1_LETMEIN = hashlib.sha1(b"letmein").hexdigest()


def _ctx(tmp_path):
    db_path = str(tmp_path / "nomorals.db")
    Database(db_path).migrate()
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    return SimpleNamespace(
        db=Database(db_path),
        settings=SimpleNamespace(home_path=tmp_path,
                                 workspace_dir=workspace))


def test_catalogue_algorithms_modes_paged_nothing_touched(tmp_path):
    home = tmp_path / "home"
    page1 = hashcrack_query("status", home=home, limit=6)
    page2 = hashcrack_query("actions", home=home, limit=6, offset=6)
    page3 = hashcrack_query("home", home=home, limit=6, offset=12)
    assert page1["ok"] and page1["total"] == 16
    assert page1["total"] == len(HASHCRACK_QUERY_ACTIONS)
    names = [r["name"] for r in page1["catalogue"]
             + page2["catalogue"] + page3["catalogue"]]
    assert names == list(HASHCRACK_QUERY_ACTIONS)  # no repeat/skip
    assert page1["has_more"] and not page3["has_more"]
    assert "crack" in page1["post_only"]
    assert "status" not in page1["post_only"]
    assert page1["algorithms"] == ["md5", "ntlm", "sha1",
                                   "sha256", "sha512"]
    assert page1["modes"] == ["brute", "wordlist", "markov",
                              "hybrid"]
    assert page1["builtin_words"] > 0
    assert "crack this hash" in page1["reply"]
    # catalogue reads create nothing under the home
    assert not home.exists() or list(home.iterdir()) == []

    algos = hashcrack_query("algorithms", limit=2, offset=2)
    assert algos["total"] == 5 and algos["count"] == 2
    assert {r["name"] for r in algos["algorithms"]} == {
        "sha1", "sha256"}
    ntlm = hashcrack_query("algorithms", query="ntlm")
    assert ntlm["total"] == 1
    assert "algo=ntlm" in ntlm["algorithms"][0]["auto_detect"]
    modes = hashcrack_query("modes", query="hybrid")
    assert modes["total"] == 1
    assert "Markov" in modes["modes"][0]["description"]
    assert "Modes (1)" in format_hashcrack_query(modes)
    # corpus counts without a database: builtin layer, named
    corpus = hashcrack_query("corpus")
    assert corpus["ok"] and corpus["db_present"] is False
    assert corpus["corpus"]["base_words"] == page1["builtin_words"]
    assert "builtin layer only" in corpus["provenance"]


def test_validation_before_store_or_file_touch(tmp_path):
    home = tmp_path / "home"
    touched = []

    def factory():
        touched.append(1)
        return _ctx(tmp_path)

    bad = (
        {"action": "explode"},
        {"action": 123},
        {"action": "status", "limit": True},
        {"action": "status", "limit": 0},
        {"action": "status", "offset": -1},
        {"action": "status", "target": MD5_PASSWORD},
        {"action": "corpus", "query": "x"},
        {"action": "crack"},
        {"action": "crack", "target": "z" * 32},
        {"action": "crack", "target": "ab" * 10},
        {"action": "crack", "target": MD5_PASSWORD,
         "algo": "sha1"},
        {"action": "crack", "target": MD5_PASSWORD,
         "algo": "rot13"},
        {"action": "crack", "target": MD5_PASSWORD,
         "mode": "psychic"},
        {"action": "crack", "target": MD5_PASSWORD,
         "min_len": 5, "max_len": 2},
        {"action": "crack", "target": MD5_PASSWORD,
         "max_candidates": -1},
        {"action": "crack", "target": MD5_PASSWORD,
         "threads": True},
        {"action": "detect", "target": MD5_PASSWORD,
         "algo": "md5"},
        {"action": "detect",
         "target": f"{MD5_PASSWORD},{SHA1_LETMEIN}"},
        {"action": "hash", "word": "x", "mode": "brute"},
        {"action": "hash"},
        {"action": "learn", "word": "ab"},
        {"action": "forget", "word": "  "},
        {"action": "markov", "count": 0},
        {"action": "benchmark", "secs": 0},
        {"action": "benchmark", "secs": "fast"},
        {"action": "generate"},
        {"action": "generate", "output": "x.txt",
         "max_candidates": -5},
        {"action": "crack", "target": 123},
        {"action": "learn", "word": ["zebra"]},
        {"action": "status", "home": 123},
        {"action": "status", "context_factory": "nope"},
    )
    for kwargs in bad:
        kwargs.setdefault("home", home)
        kwargs.setdefault("context_factory", factory)
        out = hashcrack_query(**kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert MD5_PASSWORD not in json.dumps(out), kwargs
    assert touched == []  # store never opened for a bad request
    assert not home.exists() or list(home.iterdir()) == []

    # a missing wordlist is not_found and an escape is refused,
    # both before the store opens
    missing = hashcrack_query(
        "crack", target=MD5_PASSWORD, wordlist="nope.txt",
        home=home, context_factory=factory)
    assert missing["error_kind"] == "not_found"
    escape = hashcrack_query(
        "crack", target=MD5_PASSWORD, wordlist="../secret.txt",
        home=home, context_factory=factory)
    assert escape["error_kind"] == "refused"
    assert touched == []


def test_detect_hash_mutate_markov_benchmark_exact():
    detect = hashcrack_query("detect", target=MD5_PASSWORD)
    assert detect["ok"] and detect["algorithm"] == "md5"
    assert detect["candidates"] == ["md5", "ntlm"]
    assert detect["ambiguous"] is True
    assert MD5_PASSWORD not in json.dumps(detect)
    sha = hashcrack_query(
        "detect", target=hashlib.sha256(b"x").hexdigest())
    assert sha["algorithm"] == "sha256"
    assert sha["ambiguous"] is False

    hashed = hashcrack_query("hash", word="password",
                             algo="ntlm")
    assert hashed["digest"] == \
        "8846f7eaee8fb117ad06bdd830b7586c"
    empty = hashcrack_query("hash", word="")
    assert empty["algorithm"] == "md5"
    assert empty["digest"] == hashlib.md5(b"").hexdigest()

    page1 = hashcrack_query("mutate", word="password", limit=5)
    page2 = hashcrack_query("mutate", word="password", limit=5,
                            offset=5)
    assert page1["total"] == len(mutate("password"))
    assert not set(page1["variants"]) & set(page2["variants"])
    assert "password1" in page1["variants"] + page2["variants"]

    markov = hashcrack_query("markov", count=30, min_len=4,
                             max_len=8, limit=10)
    assert markov["ok"] and markov["requested"] == 30
    assert markov["generated"] >= markov["count"] == 10
    assert markov["total"] == markov["generated"]
    assert all(4 <= len(c) <= 8 for c in markov["candidates"])
    assert "builtin" in markov["provenance"]

    bench = hashcrack_query("benchmark", secs=0.01, limit=2,
                            offset=2)
    assert bench["ok"] and bench["total"] == 5
    assert bench["count"] == 2
    assert all(r["hashes_per_second"] > 0
               for r in bench["benchmark"])
    assert "hashes/sec" in bench["reply"]


def test_crack_round_trip_batch_wordlist_and_miss(tmp_path):
    ctx = _ctx(tmp_path)
    workspace = Path(ctx.settings.workspace_dir)
    # CRLF wordlist: the \r must not ride into candidates
    (workspace / "words.txt").write_bytes(
        b"letmein\r\npassword\r\nadmin\r\n")
    out = hashcrack_query(
        "crack", target=f"{MD5_PASSWORD},{SHA1_LETMEIN}",
        mode="wordlist", wordlist="words.txt", threads=1,
        context=ctx)
    assert out["ok"] and out["complete"] is True
    assert out["cracked_count"] == 2
    assert out["target_count"] == 2
    assert {r["plaintext"] for r in out["found"]} == {
        "password", "letmein"}
    assert {r["algorithm"] for r in out["found"]} == {
        "md5", "sha1"}
    assert out["learned"] is True
    assert out["wordlist"] == "words.txt"
    dumped = json.dumps(out)
    assert MD5_PASSWORD not in dumped
    assert SHA1_LETMEIN not in dumped
    assert "Cracked 2/2" in out["reply"]

    # ntlm pinned: same 32 chars, different algorithm
    ntlm = hashcrack_query(
        "crack",
        target="8846f7eaee8fb117ad06bdd830b7586c",
        algo="ntlm", mode="wordlist", wordlist="words.txt",
        threads=1, context=ctx)
    assert ntlm["found"] == [{"plaintext": "password",
                              "algorithm": "ntlm"}]

    # an honest miss is a result, not an error or a fake crack
    miss = hashcrack_query(
        "crack", target=hashlib.sha256(b"gamma").hexdigest(),
        mode="wordlist", wordlist="words.txt", threads=1,
        context=ctx)
    assert miss["ok"] and miss["complete"] is False
    assert miss["cracked_count"] == 0
    assert miss["remaining_count"] == 1
    assert "not cracked" in miss["reply"]

    # the candidate cap stops the run and says so
    capped = hashcrack_query(
        "crack", target="a" * 64, mode="brute", charset="ab",
        min_len=1, max_len=2, max_candidates=3, threads=1)
    assert capped["tested"] == 3 and capped["capped"] is True

    # generate materializes combinations inside the workspace;
    # 0 = unlimited, an existing output is never clobbered
    gen = hashcrack_query(
        "generate", output="combos.txt", charset="ab",
        min_len=1, max_len=2, max_candidates=0, context=ctx)
    assert gen["ok"] and gen["written"] == 6
    assert gen["space"] == 6 and gen["capped"] is False
    assert (workspace / "combos.txt").read_text().split() == [
        "a", "b", "aa", "ab", "ba", "bb"]
    again = hashcrack_query(
        "generate", output="combos.txt", charset="ab",
        context=ctx)
    assert again["error_kind"] == "refused"
    escape = hashcrack_query(
        "generate", output="../evil.txt", context=ctx)
    assert escape["error_kind"] == "refused"
    assert not (tmp_path / "evil.txt").exists()


def test_corpus_learn_list_forget_round_trip(tmp_path):
    ctx = _ctx(tmp_path)
    learned = hashcrack_query("learn", word="ZebraSunset99",
                              context=ctx)
    assert learned["ok"] and learned["added"] is True
    assert "ZebraSunset99" not in json.dumps(learned)
    assert "zebrasunset99" not in json.dumps(learned)
    again = hashcrack_query("learn", word="zebrasunset99",
                            context=ctx)
    assert again["added"] is False
    assert again["already_known"] is True

    stats = hashcrack_query("corpus", context=ctx)
    assert stats["db_present"] is True
    assert stats["corpus"]["learned_words"] >= 1
    assert stats["corpus"]["effective_base_words"] > \
        stats["corpus"]["base_words"]

    listed = hashcrack_query("corpus_list", query="zebra",
                             context=ctx)
    assert listed["ok"] and listed["total"] == 1
    assert listed["words"] == ["zebrasunset99"]
    assert listed["learned_total"] >= 1

    forgotten = hashcrack_query("forget", word="ZebraSunset99",
                                context=ctx)
    assert forgotten["ok"] and forgotten["removed"] is True
    ghost = hashcrack_query("forget", word="ZebraSunset99",
                            context=ctx)
    assert ghost["ok"] is False
    assert ghost["error_kind"] == "not_found"

    # no database: corpus writes are unavailable, never faked
    for action, kwargs in (("learn", {"word": "zebra99"}),
                           ("forget", {"word": "zebra99"}),
                           ("corpus_list", {})):
        out = hashcrack_query(action, **kwargs)
        assert out["ok"] is False
        assert out["error_kind"] == "unavailable"


def test_organ_garbage_and_corrupt_root_fixes(tmp_path):
    # detection is by hex + length, never length alone
    assert auto_detect("z" * 32) is None
    assert auto_detect(MD5_PASSWORD.upper()) == "md5"
    with pytest.raises(TypeError):
        auto_detect(123)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        get_hash_fn(None)  # type: ignore[arg-type]
    assert get_hash_fn(" MD5 ")("password") == MD5_PASSWORD
    with pytest.raises(TypeError):
        mutate(123)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        MarkovChain(order=0)
    with pytest.raises(ValueError):  # untrained, named
        MarkovChain().generate(5)
    with pytest.raises(ValueError):
        MarkovChain().train_default().generate(
            5, min_len=9, max_len=4)
    with pytest.raises(TypeError):
        MarkovChain().train("password")  # type: ignore[arg-type]
    with pytest.raises(FileNotFoundError):
        MarkovChain().train_from_file(str(tmp_path / "nope.txt"))

    # engine: no silent hybrid, no bare-string targets, no
    # missing-wordlist fallback, no garbage ranges
    with pytest.raises(TypeError):
        Engine(MD5_PASSWORD)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Engine(["z" * 32], quiet=True)
    with pytest.raises(ValueError):
        Engine([MD5_PASSWORD], mode="psychic", quiet=True)
    with pytest.raises(FileNotFoundError):
        Engine([MD5_PASSWORD], mode="wordlist",
               wordlist=str(tmp_path / "nope.txt"), quiet=True)
    with pytest.raises(ValueError):
        Engine([MD5_PASSWORD], threads=-1, quiet=True)
    with pytest.raises(ValueError):
        Engine([MD5_PASSWORD], min_len=5, max_len=2, quiet=True)
    with pytest.raises(ValueError):  # pinned algo, wrong length
        Engine([MD5_PASSWORD], algo="sha256", quiet=True)
    deduped = Engine([MD5_PASSWORD], charset="aabba", quiet=True)
    assert deduped.charset == "ab"

    # garbage params are refused before the known-hash chain
    ctx = _ctx(tmp_path)
    with pytest.raises(ValueError):
        crack_hash(MD5_PASSWORD, mode="psychic", db=ctx.db)
    with pytest.raises(TypeError):
        crack_hash(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        benchmark(secs=0)
    with pytest.raises(ValueError):
        generate_combinations(str(tmp_path / "x.txt"),
                              min_len=3, max_len=2)
    with pytest.raises(ValueError):
        generate_combinations(str(tmp_path / "x.txt"),
                              max_candidates=-1)
    written = generate_combinations(
        str(tmp_path / "all.txt"), charset="ab", min_len=1,
        max_len=2, max_candidates=0)
    assert written == 6  # 0 = unlimited, not an empty file

    # corrupt / garbage checkpoints raise by name, never a
    # silent fresh start or character-iterated remaining set
    for payload in ("{not json",
                    json.dumps({"remaining": MD5_PASSWORD}),
                    json.dumps({"found": {"b" * 32: "x"}}),
                    json.dumps({"tested": "many"})):
        checkpoint = tmp_path / "checkpoint.json"
        checkpoint.write_text(payload)
        with pytest.raises(ValueError):
            Engine([MD5_PASSWORD], algo="md5",
                   checkpoint=str(checkpoint), quiet=True)

    # brain tools share the same honesty: unknown corpus action
    # raises instead of silently returning stats
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    corpus_tool = registered["corpus"]
    assert corpus_tool(action="stats")["ok"] is True
    with pytest.raises(ValueError):
        corpus_tool(action="explode")
    with pytest.raises(ValueError):
        corpus_tool(action="learn", word="ab")
    taught = corpus_tool(action="learn", word="BrainWord42")
    assert taught["ok"] and taught["added"] is True
    assert "brainword42" not in json.dumps(taught)
    crack_tool = registered["hash_crack"]
    workspace = Path(ctx.settings.workspace_dir)
    (workspace / "brain.txt").write_text("password\n")
    cracked = crack_tool(target=MD5_PASSWORD, mode="wordlist",
                         wordlist="brain.txt")
    assert cracked["found"] == {MD5_PASSWORD: "password"}


def test_endpoint_reads_writes_and_brain_parity(tmp_path,
                                               monkeypatch):
    ctx = _ctx(tmp_path)
    workspace = Path(ctx.settings.workspace_dir)
    (workspace / "words.txt").write_text("password\nletmein\n")
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_hashcrack(req(
        {"action": "algorithms", "limit": "2", "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 5
    assert payload["count"] == 2
    status, _ctype, raw = svc.h_devon_hashcrack(req(
        {"action": "corpus"}))
    assert json.loads(raw)["db_present"] is True
    status, _ctype, raw = svc.h_devon_hashcrack(req(
        body={"action": "crack", "target": MD5_PASSWORD,
              "mode": "wordlist", "wordlist": "words.txt",
              "threads": 1},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200
    assert payload["found"] == [{"plaintext": "password",
                                 "algorithm": "md5"}]
    assert MD5_PASSWORD not in raw.decode()
    status, _ctype, raw = svc.h_devon_hashcrack(req(
        body={"action": "detect", "target": SHA1_LETMEIN},
        command="POST"))
    assert json.loads(raw)["algorithm"] == "sha1"
    status, _ctype, raw = svc.h_devon_hashcrack(req(
        body={"action": "learn", "word": "EndpointWord7"},
        command="POST"))
    assert json.loads(raw)["added"] is True
    status, _ctype, raw = svc.h_devon_hashcrack(req(
        body={"action": "corpus_list", "query": "endpoint"},
        command="POST"))
    assert json.loads(raw)["words"] == ["endpointword7"]

    with pytest.raises(HttpError) as exc:  # crack is POST-only
        svc.h_devon_hashcrack(req(
            {"action": "crack", "target": MD5_PASSWORD}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # detect POST-only
        svc.h_devon_hashcrack(req(
            {"action": "detect", "target": MD5_PASSWORD}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_hashcrack(req(
            body={"action": "status", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # missing target
        svc.h_devon_hashcrack(req(body={"action": "crack"},
                                  command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # missing wordlist
        svc.h_devon_hashcrack(req(
            body={"action": "crack", "target": MD5_PASSWORD,
                  "wordlist": "nope.txt"}, command="POST"))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:  # workspace escape
        svc.h_devon_hashcrack(req(
            body={"action": "generate", "output": "../evil.txt"},
            command="POST"))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # unknown learned word
        svc.h_devon_hashcrack(req(
            body={"action": "forget", "word": "ghostword99"},
            command="POST"))
    assert exc.value.status == 404
    assert hashcrack_is_write("crack")
    assert not hashcrack_is_write("corpus")
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/hashcrack",
            "devon_hashcrack") in ROUTES
    assert ("POST", "/v1/devon/hashcrack",
            "devon_hashcrack") in ROUTES
    assert "GET /v1/devon/hashcrack" in ROUTE_DOCS
    assert "POST /v1/devon/hashcrack" in ROUTE_DOCS
