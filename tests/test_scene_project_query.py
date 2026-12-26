"""Wave 219: scene-project parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.edit_engine.scene3d import Scene3D
from nomorals.media.project import Project, reset_projects
from nomorals.media.project.errors import ProjectError
from nomorals.media.project.manifest import ProjectManifest
from nomorals.media.rig import default_rig
from nomorals.tools.scene_project import (
    SCENE_PROJECT_QUERY_ACTIONS, format_scene_project_query,
    register, scene_project_is_write, scene_project_query)


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_projects()
    yield
    reset_projects()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _scene_file(tmp_path, name="level1.json"):
    path = tmp_path / name
    Scene3D(title="wave219").save(path)
    return path


def _rig_file(tmp_path, name="rig1.json"):
    path = tmp_path / name
    path.write_text(json.dumps(default_rig().to_dict()),
                    encoding="utf-8")
    return path


def test_catalogue_status_reads_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = scene_project_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(SCENE_PROJECT_QUERY_ACTIONS) == 27
    assert out["has_more"]
    names = []
    for offset in range(0, 27, 5):
        page = scene_project_query("actions", context=ctx,
                                   limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(SCENE_PROJECT_QUERY_ACTIONS)
    assert scene_project_is_write("add-scene")
    assert scene_project_is_write("create")
    assert not scene_project_is_write("entries")
    home = scene_project_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["projects_root"] == str(tmp_path / "projects")
    status = scene_project_query("status", context=ctx)
    assert status["ok"] and status["loaded"] == 0
    assert status["kinds"] == ["scenes", "takes", "rigs",
                               "assets"]
    kinds = scene_project_query("kinds", context=ctx, limit=2)
    assert kinds["total"] == 4 and kinds["has_more"]
    asset_kinds = scene_project_query("asset_kinds", context=ctx,
                                      query="image")
    assert asset_kinds["total"] >= 4
    modules = scene_project_query("modules", context=ctx)
    assert "scene" in modules["known"]
    plugins = scene_project_query("plugins", context=ctx,
                                  query="media")
    assert [r["name"] for r in plugins["plugins"]] == [
        "media_player"]
    assert plugins["plugins"][0]["enabled"] is False
    projects = scene_project_query("list", context=ctx)
    assert projects["ok"] and projects["total"] == 0
    missing = scene_project_query("project", context=ctx,
                                  name="nope")
    assert missing["error_kind"] == "not_found"
    assert str(tmp_path) not in missing["error"]
    # Reads created and loaded nothing.
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path="/tmp/secret"),
        dict(action="status", copy=False),
        dict(action="projects", name="zelda"),
        dict(action="create"),
        dict(action="create", name=42),
        dict(action="create", name="zelda", root=""),
        dict(action="create", name="zelda", root=42),
        dict(action="open"),
        dict(action="add_scene", name="zelda"),
        dict(action="add_scene", name="zelda", path="/tmp/x",
             copy="false"),
        dict(action="add_scene", name="zelda", path="/tmp/x",
             copy=0),
        dict(action="remove", name="zelda", kind="scenes"),
        dict(action="remove", name="zelda", kind="teleport",
             entry="x"),
        dict(action="remove", name="zelda", kind="scenes",
             entry="x", delete_file="false"),
        dict(action="entry", name="zelda"),
        dict(action="set_default", name="zelda"),
        dict(action="export", name="zelda"),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = scene_project_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
    assert list(tmp_path.iterdir()) == []


def test_create_add_entries_validate_export_drop(tmp_path):
    ctx = _ctx(tmp_path)
    created = scene_project_query(
        "create", context=ctx, name="zelda",
        description="wave219")
    assert created["ok"] and created["created"]
    # Default root is <home>/projects, never the cwd; the reply
    # names the project, not the filesystem path.
    assert (tmp_path / "projects" / "zelda"
            / "zelda.dvproject").is_file()
    assert created["project"]["root_name"] == "zelda"
    assert str(tmp_path) not in json.dumps(created)
    again = scene_project_query("create", context=ctx,
                                name="zelda")
    assert again["ok"] is False
    assert again["error_kind"] == "refused"

    scene = _scene_file(tmp_path)
    added = scene_project_query(
        "add_scene", context=ctx, name="zelda",
        path=str(scene), entry="level1")
    assert added["ok"], added
    assert added["receipt"]["stored"] == "copy"
    assert added["receipt"]["file"] == "level1.json"
    rig = _rig_file(tmp_path)
    linked = scene_project_query(
        "add_rig", context=ctx, name="zelda", path=str(rig),
        entry="hero", copy=False)
    assert linked["ok"] and linked["receipt"]["stored"] == "link"
    note = tmp_path / "note.txt"
    note.write_text("hello", encoding="utf-8")
    asset = scene_project_query(
        "add_asset", context=ctx, name="zelda", path=str(note),
        entry="note")
    assert asset["ok"]
    assert asset["receipt"]["asset_kind"] == "text"

    entries = scene_project_query("entries", context=ctx,
                                  name="zelda", limit=2)
    assert entries["total"] == 3 and entries["count"] == 2
    assert entries["has_more"]
    scenes = scene_project_query("entries", context=ctx,
                                 name="zelda", kind="scene")
    assert [r["entry"] for r in scenes["entries"]] == ["level1"]
    one = scene_project_query("entry", context=ctx, name="zelda",
                              entry="hero")
    assert one["entry"]["kind"] == "rigs"
    assert one["entry"]["exists"] is True
    assert str(tmp_path) not in json.dumps(one)
    missing = scene_project_query("entry", context=ctx,
                                  name="zelda", entry="nope")
    assert missing["error_kind"] == "not_found"

    default = scene_project_query(
        "set_default", context=ctx, name="zelda", scene="level1")
    assert default["ok"]
    opened = scene_project_query(
        "open_scene", context=ctx, name="zelda", scene="level1")
    assert opened["ok"] and opened["title"] == "wave219"
    valid = scene_project_query("validate", context=ctx,
                                name="zelda")
    assert valid["valid"] is True and valid["total"] == 0
    config = scene_project_query("config", context=ctx,
                                 name="zelda")
    assert config["config"]["render"]["width"] == 1920
    status = scene_project_query("status", context=ctx)
    assert status["loaded"] == 1 and status["scenes"] == 1
    assert "zelda" in format_scene_project_query(status)

    out_dir = tmp_path / "bundle"
    exported = scene_project_query(
        "export", context=ctx, name="zelda", output=str(out_dir))
    assert exported["ok"], exported
    assert exported["receipt"]["bundle_dir"] == "bundle"
    assert (out_dir / "bundle.json").is_file()
    assert str(tmp_path) not in json.dumps(exported)
    exported_again = scene_project_query(
        "export", context=ctx, name="zelda", output=str(out_dir))
    assert exported_again["ok"] is False

    removed = scene_project_query(
        "remove", context=ctx, name="zelda", kind="assets",
        entry="note", delete_file=True)
    assert removed["ok"]
    assert removed["receipt"]["deleted_file"] == "note.txt"
    dropped = scene_project_query("drop", context=ctx,
                                  name="zelda")
    assert dropped["ok"] and dropped["dropped"] == "zelda"
    # Drop forgets; the directory on disk is untouched.
    assert (tmp_path / "projects" / "zelda").is_dir()
    reopened = scene_project_query(
        "open", context=ctx,
        path=str(tmp_path / "projects" / "zelda"))
    assert reopened["ok"] and reopened["project"]["name"] == "zelda"


def test_corrupt_unsealed_symlink_and_traversal_refused(tmp_path):
    ctx = _ctx(tmp_path)
    project = Project.create("zelda", tmp_path)
    manifest_path = project.manifest_path
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    # Unsealed / falsy-widened manifests are corruption, never
    # silently defaulted.
    for mutate in (
            lambda d: d.pop("seal"),
            lambda d: d.update(modules=[]),
            lambda d: d.update(format_version=True),
            lambda d: d.update(description={"x": 1}),
            lambda d: d["plugins"][0].update(enabled="false"),
            lambda d: d.update(entries={"scenes": {"x": {
                "path": "../escape.json", "kind": "copy"}}}),
            lambda d: d.update(entries={"bogus": {}})):
        broken = json.loads(json.dumps(data))
        mutate(broken)
        with pytest.raises(ProjectError):
            ProjectManifest.from_dict(broken)
    # Tampered on disk: open refuses, error echoes no path.
    tampered = dict(data, description="tampered")
    manifest_path.write_text(json.dumps(tampered),
                             encoding="utf-8")
    out = scene_project_query("open", context=ctx,
                              path=str(manifest_path))
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert str(tmp_path) not in out["error"]

    # Symlinked source / project / export target refused.
    reset_projects()
    good = Project.create("link", tmp_path)
    from nomorals.media.project import load_project
    load_project(good.manifest_path)
    scene = _scene_file(tmp_path)
    alias = tmp_path / "alias.json"
    alias.symlink_to(scene)
    out = scene_project_query("add_scene", context=ctx,
                              name="link", path=str(alias))
    assert out["ok"] is False and out["error_kind"] == "refused"
    dir_alias = tmp_path / "proj-alias"
    dir_alias.symlink_to(good.root)
    out = scene_project_query("open", context=ctx,
                              path=str(dir_alias))
    assert out["ok"] is False
    bundle_alias = tmp_path / "bundle-alias"
    bundle_alias.symlink_to(tmp_path / "nowhere")
    out = scene_project_query("export", context=ctx, name="link",
                              output=str(bundle_alias))
    assert out["ok"] is False
    # A directory is not an entry file; a missing file is
    # not_found, not a parse refusal.
    out = scene_project_query("add_asset", context=ctx,
                              name="link", path=str(tmp_path))
    assert out["error_kind"] == "not_found"
    out = scene_project_query(
        "add_scene", context=ctx, name="link",
        path=str(tmp_path / "missing.json"))
    assert out["error_kind"] == "not_found"
    # Create into a non-empty non-project directory refuses
    # instead of adopting it; no half-scaffold remains.
    occupied = tmp_path / "occupied"
    (occupied / "busy").mkdir(parents=True)
    (occupied / "busy" / "keep.txt").write_text(
        "keep", encoding="utf-8")
    out = scene_project_query("create", context=ctx, name="busy",
                              root=str(occupied))
    assert out["ok"] is False
    assert (occupied / "busy" / "keep.txt").is_file()
    assert not (occupied / "busy" / "busy.dvproject").exists()


def test_import_uproject_garbage_and_home_seam(tmp_path,
                                                monkeypatch):
    ctx = _ctx(tmp_path)
    uproject = tmp_path / "StreamTwo.uproject"
    uproject.write_text(json.dumps({
        "FileVersion": 3, "EngineAssociation": "4.25",
        "Description": "second stream",
        "Modules": [{"Name": "StreamTwo", "Type": "Runtime",
                     "LoadingPhase": "Default"}],
        "Plugins": [
            {"Name": "VocodesPlugin", "Enabled": True},
            {"Name": "EventCenterPlugin", "Enabled": True}],
    }), encoding="utf-8")
    out = scene_project_query("import_uproject", context=ctx,
                              path=str(uproject))
    assert out["ok"], out
    assert out["import_receipt"]["unmapped_plugins"] == [
        "EventCenterPlugin"]
    assert (tmp_path / "projects" / "StreamTwo").is_dir()
    # Garbage plugin shapes refuse instead of coercing.
    for plugins in ("VocodesPlugin",
                    [{"Name": "VocodesPlugin",
                      "Enabled": "false"}],
                    [{"Name": "VocodesPlugin"},
                     {"Name": "VocodesPlugin"}]):
        bad = tmp_path / "Bad.uproject"
        bad.write_text(json.dumps({
            "Modules": [{"Name": "Bad", "Type": "Runtime"}],
            "Plugins": plugins}), encoding="utf-8")
        out = scene_project_query(
            "import_uproject", context=ctx, path=str(bad),
            root=str(tmp_path / "elsewhere"))
        assert out["ok"] is False, plugins
        assert not (tmp_path / "elsewhere" / "Bad").exists()

    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(from_env))
    out = scene_project_query("home", context=ctx,
                              home=str(explicit))
    assert out["home"] == str(explicit)
    out = scene_project_query("home", context=ctx)
    assert out["home"] == str(tmp_path)
    out = scene_project_query("home")
    assert out["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    out = scene_project_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_scene_project(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 27
    status, _, body = call(
        "POST", {"action": "create", "name": "zelda"})
    assert status == 200
    assert json.loads(body)["project"]["name"] == "zelda"
    assert (tmp_path / "projects" / "zelda").is_dir()
    status, _, body = call(
        "GET", {"action": "entries", "name": "zelda"})
    assert json.loads(body)["total"] == 0
    for command, src, want in (
            ("GET", {"action": "create", "name": "x"}, 400),
            ("GET", {"action": "status",
                     "path": "/tmp/secret"}, 400),
            ("GET", {"action": "drop", "name": "zelda"}, 400),
            ("GET", {"action": "project", "name": "nope"}, 404),
            ("POST", {"action": "add_scene", "name": "zelda",
                      "path": "/tmp/x", "copy": "false"}, 400),
            ("POST", {"action": "add_scene", "name": "zelda",
                      "path": "/tmp/x", "copy": 0}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400),
            ("POST", {"action": "create", "name": "zelda"}, 403)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)


def test_brain_cli_chat_legacy_delegate(tmp_path):
    captured = {}

    class FakeRegistry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _, fn = captured["scene_project"]
    created = fn(action="create", node="zelda",
                 params={"root": str(tmp_path)})
    assert created["created"] and created["name"] == "zelda"
    assert created["root"] == "zelda"  # no path echo
    listed = fn(action="list")
    assert [p["name"] for p in listed["projects"]] == ["zelda"]
    scene = _scene_file(tmp_path)
    receipt = fn(action="add_scene", node="zelda",
                 sources=[str(scene)], params={"entry": "level1"})
    assert receipt["entry"] == "level1"
    assert fn(action="status", node="zelda")["scenes"] == [
        "level1"]
    assert fn(action="validate", node="zelda") == {
        "project": "zelda", "valid": True, "problems": []}
    # Bare-string sources never char-split; garbage refuses.
    with pytest.raises(ValueError):
        fn(action="add_scene", node="zelda", sources=str(scene))
    with pytest.raises(ValueError):
        fn(action="add_scene", node="zelda",
           sources=[str(scene), str(scene)])
    with pytest.raises(ValueError):
        fn(action="create", node="x",
           params={"root": str(tmp_path), "bogus": 1})
    with pytest.raises(ValueError):
        fn(action="add_scene", node="zelda",
           sources=[str(scene)], params={"copy": "false"})
    with pytest.raises(ValueError) as caught:
        fn(action="nope")
    assert "nope" in str(caught.value)

    # CLI delegates to the same query.
    from nomorals.cmdline.commands.sceneproject import (
        _cmd_sceneproject)
    from nomorals.cmdline.parser import _parser
    args = _parser().parse_args(
        ["sceneproject", "status", "--name", "zelda"])
    assert _cmd_sceneproject(args, _ctx(tmp_path)) == 0
    args = _parser().parse_args(
        ["sceneproject", "status", "--name", "nope"])
    assert _cmd_sceneproject(args, _ctx(tmp_path)) == 2

    # Chat plain words delegate too, subject-first verbs fixed.
    from nomorals.agents.partner.runtime_mocap import (
        RuntimeMocapMixin)
    mixin = RuntimeMocapMixin()
    assert "projects:" in mixin._control_project("list", "test")
    status = mixin._control_project("status zelda", "test")
    assert '"name": "zelda"' in status
    assert "whole" in mixin._control_project(
        "validate zelda", "test")
    assert "default scene level1" in mixin._control_project(
        "set-default level1 zelda", "test")
    assert "/project create" in mixin._control_project(
        "bogus", "test")
    assert Path(tmp_path, "zelda").is_dir()
