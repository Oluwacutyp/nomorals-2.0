"""Workshop 12 semantic merge: seed faults first, then the happy paths."""
import tempfile
from pathlib import Path

from nomorals.agents.patch import apply_semantic_merge
from nomorals.agents.semantic_merge import MAX_SOURCE_CHARS, merge_python

BASE = "import os\n\n\ndef alpha():\n    return 1\n\n\ndef beta():\n    return 2\n"


def test_disjoint_edits_merge():
    ours = BASE.replace("return 1", "return 10")
    theirs = BASE.replace("return 2", "return 20")
    r = merge_python(BASE, ours, theirs)
    assert r["verdict"] == "merged", r
    assert "return 10" in r["merged"] and "return 20" in r["merged"]
    acts = {a["key"]: a["action"] for a in r["actions"]}
    assert acts["def:alpha"] == "changed_ours"
    assert acts["def:beta"] == "changed_theirs"


def test_same_def_both_modified_conflicts_no_output():
    r = merge_python(BASE, BASE.replace("return 1", "return 10"),
                     BASE.replace("return 1", "return 99"))
    assert r["verdict"] == "conflict" and r["merged"] is None
    assert r["conflicts"][0]["kind"] == "both_modified"
    assert r["conflicts"][0]["key"] == "def:alpha"


def test_delete_vs_modify_conflicts():
    ours = "import os\n\n\ndef beta():\n    return 2\n"
    r = merge_python(BASE, ours, BASE.replace("return 1", "return 10"))
    assert r["verdict"] == "conflict"
    assert r["conflicts"][0]["kind"] == "delete_modify"


def test_add_add_different_conflicts_identical_merges():
    ours = BASE + "\n\ndef gamma():\n    return 3\n"
    theirs = BASE + "\n\ndef gamma():\n    return 33\n"
    assert merge_python(BASE, ours, theirs)["conflicts"][0]["kind"] == "add_add"
    r = merge_python(BASE, ours, ours)
    assert r["verdict"] == "merged" and r["merged"].count("def gamma") == 1


def test_reformat_only_is_not_a_change():
    ours = "import os\n\ndef alpha():\n    return 1\n\ndef beta():\n    return 2\n"
    theirs = BASE.replace("return 2", "return 20")
    r = merge_python(BASE, ours, theirs)
    assert r["verdict"] == "merged" and "return 20" in r["merged"]


def test_disjoint_additions_both_kept_order_named():
    ours = BASE + "\n\ndef gamma():\n    return 3\n"
    theirs = BASE + "\n\ndef delta():\n    return 4\n"
    r = merge_python(BASE, ours, theirs)
    assert r["verdict"] == "merged"
    assert r["order"][-2:] == ["def:gamma", "def:delta"]


def test_import_and_assign_keys():
    base = "import os\n\nLIMIT = 5\n"
    ours = "import os\nimport sys\n\nLIMIT = 5\n"
    theirs = "import os\n\nLIMIT = 9\n"
    r = merge_python(base, ours, theirs)
    assert r["verdict"] == "merged", r
    assert "import sys" in r["merged"] and "LIMIT = 9" in r["merged"]


def test_both_delete_and_one_side_delete():
    ours = "import os\n\n\ndef beta():\n    return 2\n"
    r = merge_python(BASE, ours, ours)
    assert r["verdict"] == "merged" and "def alpha" not in r["merged"]
    r2 = merge_python(BASE, ours, BASE)
    assert r2["verdict"] == "merged" and "def alpha" not in r2["merged"]


def test_garbage_and_parse_error_name_side():
    assert merge_python(None, BASE, BASE)["field"] == "base"
    r = merge_python(BASE, "def broken(:\n", BASE)
    assert r["verdict"] == "bad_input" and r["field"] == "ours"
    assert "does not parse" in r["detail"]


def test_duplicate_symbol_refused():
    dup = "def alpha():\n    return 1\n\n\ndef alpha():\n    return 2\n"
    r = merge_python(BASE, dup, BASE)
    assert r["verdict"] == "bad_input" and "twice" in r["detail"]


def test_decorators_preserved_and_class_key():
    base = "class Box:\n    pass\n"
    ours = "import dataclasses\n\n\n@dataclasses.dataclass\nclass Box:\n    x: int = 1\n"
    r = merge_python(base, ours, base)
    assert r["verdict"] == "merged", r
    assert "@dataclasses.dataclass" in r["merged"]


def test_empty_base_and_notes_name_comment_loss():
    r = merge_python("", "def a():\n    return 1\n", "def b():\n    return 2\n")
    assert r["verdict"] == "merged"
    assert any("comments between" in n for n in r["notes"])
    assert any("owes tests" in n for n in r["notes"])


def test_patch_door_writes_clean_merge_only():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "mod.py").write_text(BASE)
        r = apply_semantic_merge(BASE, BASE.replace("return 1", "return 10"),
                                 BASE.replace("return 2", "return 20"),
                                 root, "pkg/mod.py")
        assert r["verdict"] == "merged" and r["written"] == "pkg/mod.py", r
        text = (root / "pkg/mod.py").read_text()
        assert "return 10" in text and "return 20" in text

def test_patch_door_conflict_leaves_target_untouched():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "mod.py").write_text(BASE)
        r = apply_semantic_merge(BASE, BASE.replace("return 1", "return 10"),
                                 BASE.replace("return 1", "return 99"),
                                 root, "mod.py")
        assert r["verdict"] == "conflict" and r["written"] is None
        assert (root / "mod.py").read_text() == BASE

def test_patch_door_garbage_escape_and_cap_write_nothing():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for args in [(None, BASE, BASE, root, "mod.py"),
                     (BASE, BASE, BASE, root, "../escape.py"),
                     (BASE, BASE, BASE, root, "notes.txt"),
                     ("x" * (MAX_SOURCE_CHARS + 1), BASE, BASE, root, "mod.py")]:
            r = apply_semantic_merge(*args)
            assert r["verdict"] == "bad_input" and r["written"] is None, r
        assert not (root / "mod.py").exists()
        assert not (root.parent / "escape.py").exists()
