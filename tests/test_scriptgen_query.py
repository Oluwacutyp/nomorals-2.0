"""Wave 204: scriptgen parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.core.errors import ToolError
from nomorals.tools.scriptgen import (
    SCRIPTGEN_QUERY_ACTIONS,
    SCRIPT_KINDS,
    format_scriptgen_query,
    generate,
    register,
    scriptgen_is_write,
    scriptgen_query,
)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))


def test_catalogue_home_kinds_fields_services_paged_touch_nothing(
        tmp_path):
    ctx = _ctx(tmp_path)
    out = scriptgen_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(SCRIPTGEN_QUERY_ACTIONS) == 12
    assert out["has_more"]
    assert out["post_only"] == ["validate", "generate"]
    page2 = scriptgen_query("actions", context=ctx, limit=5,
                            offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    kinds = scriptgen_query("kinds", context=ctx, query="backup")
    assert kinds["total"] == 1
    assert kinds["kinds"][0]["name"] == "backup"
    assert kinds["kinds"][0]["ext"] == "sh"
    all_kinds = scriptgen_query("kinds", context=ctx, limit=100)
    assert all_kinds["total"] == len(SCRIPT_KINDS) == 9
    fields = scriptgen_query("fields", context=ctx, kind="backup",
                             limit=2, offset=2)
    assert fields["count"] == 1 and fields["total"] == 3
    services = scriptgen_query("services", context=ctx,
                               query="telegram")
    assert services["total"] == 1
    assert "last colon" in services["services"][0]["note"]
    home = scriptgen_query("home", context=ctx)
    assert home["ok"]
    assert home["generated_dir"] == str(tmp_path / "generated")
    status = scriptgen_query("status", context=ctx)
    assert status["ok"] and status["generated"] == 0
    assert status["kinds"] == 9
    assert not (tmp_path / "generated").exists()  # reads create 0


def test_validation_before_folder_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="generated", limit=True),
        dict(action="generated", limit=1.5),
        dict(action="generated", limit=0),
        dict(action="generated", offset=-1),
        dict(action="generated", offset="1"),
        dict(action="generate", name="x"),
        dict(action="generate", kind="backup"),
        dict(action="generate", kind="nope", name="x"),
        dict(action="generate", kind="backup", name="../escape"),
        dict(action="generate", kind="backup", name=42),
        dict(action="generate", kind="backup", name="x",
             config="not json"),
        dict(action="generate", kind="backup", name="x",
             config=[1]),
        dict(action="generate", kind="backup", name="x",
             config={"bogus": 1}),
        dict(action="generated", config={"keep": 1}),
        dict(action="generated", kind="backup"),
        dict(action="generated", ext="exe"),
        dict(action="show"),
        dict(action="show", name="../secret.sh"),
        dict(action="validate"),
        dict(action="status", query=42),
    ]
    for kwargs in bad:
        out = scriptgen_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    missing = scriptgen_query("show", context=ctx, name="nope")
    assert missing["error_kind"] == "not_found"
    empty = scriptgen_query("latest", context=ctx)
    assert empty["error_kind"] == "not_found"
    assert not (tmp_path / "generated").exists()


def test_validate_generate_generated_latest_show_lines_paged(
        tmp_path):
    ctx = _ctx(tmp_path)
    preview = scriptgen_query(
        "validate", context=ctx, kind="backup",
        config={"source": "~/data", "keep": 3}, limit=3)
    assert preview["ok"] and preview["validated"]
    assert preview["written"] is False
    assert preview["count"] == 3 and preview["has_more"]
    assert not (tmp_path / "generated").exists()
    made = []
    for name, kind, config in (
            ("nightly", "backup", {"keep": 3}),
            ("flatten", "jsonl_to_csv", {"columns": ["a", "b"],
                                         "dedupe": True}),
            ("ping", "webhook_notify",
             {"service": "ntfy", "target": "alerts"})):
        out = scriptgen_query("generate", context=ctx, kind=kind,
                              name=name, config=config)
        assert out["ok"] and out["written"], out
        assert os.path.exists(out["path"])
        made.append(out["name"] + "." + out["ext"])
    # Shell scripts are executable; python is not forced +x.
    assert os.access(tmp_path / "generated" / "nightly.sh",
                     os.X_OK)
    listing = scriptgen_query("generated", context=ctx, limit=2)
    assert listing["count"] == 2 and listing["total"] == 3
    assert listing["has_more"]
    page2 = scriptgen_query("generated", context=ctx, limit=2,
                            offset=2)
    names = [r["name"] for r in listing["generated"]
             + page2["generated"]]
    assert set(names) == set(made) and len(names) == 3
    only_py = scriptgen_query("generated", context=ctx, ext="py")
    assert [r["name"] for r in only_py["generated"]] == [
        "flatten.py"]
    latest = scriptgen_query("latest", context=ctx)
    assert latest["ok"] and latest["name"] in made
    shown = scriptgen_query("show", context=ctx, name="nightly")
    assert shown["ok"] and shown["name"] == "nightly.sh"
    assert shown["line_count"] > 5
    lines = scriptgen_query("lines", context=ctx,
                            name="nightly.sh", limit=2, offset=2)
    assert [r["line"] for r in lines["lines"]] == [3, 4]
    # Regenerating the same name replaces atomically.
    again = scriptgen_query("generate", context=ctx, kind="backup",
                            name="nightly", config={"keep": 9})
    assert again["ok"]
    assert "KEEP=9" in (tmp_path / "generated"
                        / "nightly.sh").read_text()


def test_garbage_config_and_silent_defaults_root_fixed(tmp_path):
    ctx = _ctx(tmp_path)
    bad_configs = [
        ("backup", {"keep": "abc"}), ("backup", {"keep": True}),
        ("backup", {"keep": 1.5}), ("backup", {"keep": 0}),
        ("backup", {"source": 42}), ("backup", {"source": ""}),
        ("webhook_notify", {"service": "myspace",
                            "target": "https://example.com"}),
        ("webhook_notify", {"service": 42, "target": "x"}),
        ("webhook_notify", {"service": "telegram",
                            "target": "nochat"}),
        ("jsonl_to_csv", {"columns": "abc"}),
        ("jsonl_to_csv", {"columns": [42]}),
        ("jsonl_to_csv", {"dedupe": "false"}),
        ("log_rotate", {"max_kb": -5}),
        ("log_rotate", {"keep": 0}),
        ("hf_download", {"repo": "a b;rm"}),
        ("hf_download", {"repo": "justname"}),
        ("git_autopush", {"branch": "-evil"}),
        ("cron_sh", {"schedule": "not cron"}),
        ("cron_sh", {"name": "a;rm"}),
        ("termux_service", {"service": "a b"}),
        ("dedupe_lines", {}),
    ]
    for kind, config in bad_configs:
        out = scriptgen_query("generate", context=ctx, kind=kind,
                              name="x", config=config)
        assert out["ok"] is False, (kind, config)
        assert out["error_kind"] == "bad_input", (kind, config)
    # Case-insensitive kind, digit-string int, bare ntfy topic and
    # @daily schedule are capability, not silent defaults.
    out = scriptgen_query("generate", context=ctx, kind="BACKUP",
                          name="caps", config={"keep": "4"})
    assert out["ok"] and out["kind"] == "backup"
    out = scriptgen_query(
        "validate", context=ctx, kind="webhook_notify",
        config={"service": "ntfy", "target": "alerts"})
    assert out["ok"] and "ntfy.sh/alerts" in out["preview"]
    out = scriptgen_query(
        "validate", context=ctx, kind="cron_sh",
        config={"schedule": "@daily", "command": "true"})
    assert out["ok"]
    # Invalid owner shell is bad_input, never shipped.
    out = scriptgen_query(
        "validate", context=ctx, kind="cron_sh",
        config={"command": "if then fi ("})
    assert out["ok"] is False
    assert out["error_kind"] == "bad_input"


def test_newline_injection_and_secret_echo_root_fixed(tmp_path):
    ctx = _ctx(tmp_path)
    injections = [
        ("dedupe_lines", {"src": "a\nrm -rf / #", "dst": "b"}),
        ("dedupe_lines", {"src": "a", "dst": 'b"\nrm x #'}),
        ("termux_service", {"service": "a\nrm x #"}),
        ("cron_sh", {"schedule": "* * * * *\nrm x"}),
        ("backup", {"source": "~/data\nrm x #"}),
        ("webhook_notify", {"service": "ntfy",
                            "target": "host/topic\nrm x"}),
        ("hf_download", {"repo": "owner/name\nrm x"}),
    ]
    for kind, config in injections:
        out = scriptgen_query("generate", context=ctx, kind=kind,
                              name="evil", config=config)
        assert out["ok"] is False, (kind, config)
    # A quote/$ in a path is shell-quoted, not executed.
    out = scriptgen_query(
        "generate", context=ctx, kind="backup", name="quoted",
        config={"source": "~/my $data's", "dest": "~/back ups"})
    assert out["ok"], out
    text = (tmp_path / "generated" / "quoted.sh").read_text()
    assert "SOURCE=" in text and "$data" in text
    assert "rm " not in text.split("SOURCE=")[1].splitlines()[0]
    # Telegram token keeps its colon in the file, and never
    # echoes in preview/lines/show.
    out = scriptgen_query(
        "generate", context=ctx, kind="webhook_notify",
        name="tg",
        config={"service": "telegram",
                "target": "123456:ABCsecret:-100999"})
    assert out["ok"], out
    assert "ABCsecret" not in out["preview"]
    assert "ABCsecret" not in out["reply"]
    on_disk = (tmp_path / "generated" / "tg.sh").read_text()
    assert "bot123456:ABCsecret/sendMessage" in on_disk
    assert "chat_id=-100999" in on_disk
    shown = scriptgen_query("show", context=ctx, name="tg")
    assert "ABCsecret" not in shown["preview"]
    lines = scriptgen_query("lines", context=ctx, name="tg",
                            limit=100)
    assert all("ABCsecret" not in r["text"]
               for r in lines["lines"])


def test_symlink_directory_nontext_ambiguous_refused(tmp_path):
    ctx = _ctx(tmp_path)
    gen = tmp_path / "generated"
    gen.mkdir()
    outside = tmp_path / "outside.sh"
    outside.write_text("#!/bin/sh\necho secret\n")
    (gen / "link.sh").symlink_to(outside)
    (gen / "folder.sh").mkdir()
    (gen / "binary.sh").write_bytes(b"\xff\xfe\x00bad")
    (gen / "twin.sh").write_text("#!/bin/sh\ntrue\n")
    (gen / "twin.py").write_text("print(1)\n")
    (gen / "notes.txt").write_text("hello\n")
    for name in ("link.sh", "folder.sh", "binary.sh", "twin",
                 "notes.txt"):
        out = scriptgen_query("show", context=ctx, name=name)
        assert out["ok"] is False, name
        assert out["error_kind"] == "refused", name
    # Writing through a symlink refuses; the target is untouched.
    out = scriptgen_query("generate", context=ctx, kind="backup",
                          name="link")
    assert out["ok"] is False
    assert out["error_kind"] == "refused"
    assert outside.read_text() == "#!/bin/sh\necho secret\n"
    # A generated folder that is a file is unavailable, honestly.
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    (blocked / "generated").write_text("not a dir")
    out = scriptgen_query("status", context=_ctx(blocked))
    assert out["ok"] is False
    assert out["error_kind"] == "unavailable"
    # Organ-level garbage types raise ToolError, never crash.
    for args in ((42, "x", {}), ("backup", 42, {}),
                 ("backup", "x", "nope")):
        with pytest.raises(ToolError):
            generate(ctx, *args)
    assert generate(ctx, "backup", "defaults", None)["validated"]


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_scriptgen(req(
        body={"action": "generate", "kind": "backup",
              "name": "nightly", "config": {"keep": 2}},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"] and payload["written"]
    assert (tmp_path / "workspace" / "generated"
            / "nightly.sh").exists()
    status, _ctype, raw = svc.h_devon_scriptgen(req(
        {"action": "kinds", "limit": "2", "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    for query, body, command, code in (
            ({"action": "generate", "kind": "backup",
              "name": "x"}, None, "GET", 400),
            ({"action": "validate", "kind": "backup"}, None,
             "GET", 400),
            ({"action": "generated",
              "config": "{}"}, None, "GET", 400),
            (None, {"action": "show", "name": "nope"},
             "POST", 404),
            (None, {"action": "generated", "limit": True},
             "POST", 400),
            (None, {"action": "generated", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "generate", "kind": "backup",
                    "name": "x", "config": {"keep": 0}},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_scriptgen(req(query, body=body,
                                      command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/scriptgen",
            "devon_scriptgen") in ROUTES
    assert ("POST", "/v1/devon/scriptgen",
            "devon_scriptgen") in ROUTES
    assert "GET /v1/devon/scriptgen" in ROUTE_DOCS
    assert "POST /v1/devon/scriptgen" in ROUTE_DOCS
    assert scriptgen_is_write("generate")
    assert scriptgen_is_write("validate")
    assert not scriptgen_is_write("generated")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path / "brain")

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    kinds = tools["script_kinds"]()
    assert set(kinds["kinds"]) == set(SCRIPT_KINDS)
    out = tools["script_gen"](
        "backup", "brainmade", config=json.dumps({"keep": 5}))
    assert out["validated"] and out["kind"] == "backup"
    assert os.path.exists(out["path"])
    with pytest.raises(ToolError):
        tools["script_gen"]("backup", "x", config="{not json")
    with pytest.raises(ToolError):
        tools["script_gen"](42, "x")
    assert format_scriptgen_query(
        {"ok": False, "error": "nope"}
    ) == "Script generator: nope"
