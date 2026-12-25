"""Slice 9 pins: dead-class verification (census item #8).

Per-class verdicts, each verified individually (full-repo reference
search + probe), not by name sampling alone:

DEAD — removed (zero live references; the live mechanism is elsewhere):
* ``_SettleAbort`` (games/engine.py) — never raised, never caught, not
  in ``__all__``; its docstring claimed it was "caught at the top of
  ``_finish_inner``" but that function uses the ``settle_aborted``
  boolean + ``room._settle_aborted`` flag instead (engine.py:2697-2706,
  2743, 3390-3402). Removed.
* ``SetupLayout`` (documents/indd/model.py) — never constructed; the
  setup-chunk layout knowledge lives in ``_setup_layout_of`` (offsets)
  and the parsers build ``DocumentPreferences`` directly. Removed.
* ``BehaviorClass`` (documents/indd/model.py) — two constants that
  duplicated the live ``Chunk.FORM_BEHAVIORS`` / ``Chunk.BEHAVIOR_LABEL``
  members in ``ids.py`` and were never read; the live path is the
  ``_BEHAVIOR_CLASSES`` table + ``Chunk.BEHAVIOR_LABEL``. Removed. (The
  ``ids.py`` members stay — they are the live ones; an earlier draft of
  this slice nearly removed them by misreading which class block held
  them, and the test below pins them.)

WIRED — were name-dead, now live through their real call sites:
* ``ImportOptionsKind`` — the parser returned the literals ``"word"`` /
  ``"excel"`` (model.py ``import_options``) and the writer compared
  against those literals (idml_storylink.py). Both sites now use
  ``ImportOptionsKind.WORD`` / ``.EXCEL``.
* ``FrameGridColor`` — the prefs reader stored the literals ``"rgb"`` /
  ``"charcoal"`` / ``"light_blue"`` and ``idml_xml.frame_grid_color``
  compared against them. Both sites now use the constants.

LIVE — kept, no code change (the live path is not a name reference):
* ``ItemAdmin`` — inside the Django-app template *string* in
  ``app_builder._django``; emitted into every scaffolded Django app's
  ``items/admin.py`` and registered with the admin site. Probe: build
  the stack, ``admin.py`` exists, contains the class, compiles.
* ``BotTest``, ``CliToolTest``, ``RestApiTest``, ``TelegramBotTest``,
  ``WebAppTest`` — template test files under
  ``nomorals/builders/templates/*/tests/``; ``scaffold()`` copytrees
  the whole template tree into the generated project and
  ``ScaffoldResult.test_cmd`` runs ``unittest discover -s tests`` there.
  Probe: scaffold all five kinds and run each generated suite (47
  tests across the five, all green).

Sweep: the full builders + documents dead scan (same verify standard)
found no further 0-reference classes — every other candidate had a real
construction site (sampled: ``TabStop``, ``ContigObject``,
``StyleValues``, ``_Opts``, ``TextState``, ``_OdtFlow``, ``TocStyle``,
``TextRun``, ``ExcelOptions``, ``IndexMarker``). The standing guard at
the bottom fails if any class in those two packages ever has zero
references and no allow-list entry in
``tests/data/dead_code_allowlist.json``.
"""
from __future__ import annotations

import ast
import json
import py_compile
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALLOWLIST = ROOT / "tests" / "data" / "dead_code_allowlist.json"

# Templates are generated-project code shipped by copytree, not system
# code: their classes are live by construction and are pinned by the
# scaffold probes below, not by the reference guard.
GUARD_EXCLUDED = ("nomorals/builders/templates/",)


# ---------------------------------------------------------------- removed
REMOVED_CLASSES = ["_SettleAbort", "SetupLayout", "BehaviorClass"]


def _py_files(*bases):
    from nomorals.core.source_index import python_files

    for base in bases:
        yield from python_files(ROOT / base)


_OCCURRENCE_CACHE: dict | None = None


def _occurrences(name):
    """(file, line) hits for ``name`` as a word, repo-wide .py files.

    One cached pass for all removed names (wave 68) instead of a
    full repo re-read per name; this file itself is excluded —
    it names the removed classes in its verdicts.
    """
    global _OCCURRENCE_CACHE
    if _OCCURRENCE_CACHE is None:
        from nomorals.core.source_index import cached_file_facts

        pat = re.compile(
            r"\b(?:" + "|".join(map(re.escape, REMOVED_CLASSES))
            + r")\b")

        def extract(_path, raw):
            hits: dict[str, list[int]] = {}
            text = raw.decode("utf-8", errors="ignore")
            for i, line in enumerate(text.splitlines(), 1):
                for found in pat.findall(line):
                    hits.setdefault(found, []).append(i)
            return hits or None

        paths = [p for p in _py_files("nomorals", "tests", "bridge")
                 if p != Path(__file__)]
        _OCCURRENCE_CACHE = cached_file_facts(
            "slice9-removed-occurrences", ROOT, paths,
            prefilter=re.compile(
                rb"(?:_SettleAbort|SetupLayout|BehaviorClass)"),
            extract=extract)
    return sorted(
        (rel, line)
        for rel, hits in _OCCURRENCE_CACHE.items()
        for line in hits.get(name, []))


class RemovedClassesTests(unittest.TestCase):
    def test_removed_classes_have_no_stale_references(self):
        for name in REMOVED_CLASSES:
            with self.subTest(name=name):
                self.assertEqual(
                    _occurrences(name), [],
                    f"{name} was removed but is still referenced",
                )

    def test_removed_classes_are_not_importable(self):
        from nomorals.documents.indd import model as indd_model
        from nomorals.games import engine as games_engine

        self.assertFalse(hasattr(games_engine, "_SettleAbort"))
        self.assertFalse(hasattr(indd_model, "SetupLayout"))
        self.assertFalse(hasattr(indd_model, "BehaviorClass"))

    def test_ids_chunk_behavior_ids_are_the_live_ones(self):
        from nomorals.documents.indd import ids as indd_ids

        # The Chunk members are the live vocabulary (used by
        # Reader.behavior / Reader.behaviors) and must stay.
        self.assertEqual(indd_ids.Chunk.FORM_BEHAVIORS, 0x15601)
        self.assertEqual(indd_ids.Chunk.BEHAVIOR_LABEL, 0x156E1)


# ---------------------------------------------------------------- wired
class ImportOptionsKindTests(unittest.TestCase):
    def test_kind_constants_are_the_parser_vocabulary(self):
        from nomorals.documents.indd.model import ImportOptionsKind

        self.assertEqual(ImportOptionsKind.WORD, "word")
        self.assertEqual(ImportOptionsKind.EXCEL, "excel")

    def test_story_link_dispatch_uses_the_constants(self):
        from nomorals.documents.indd.idml_storylink import (
            story_link_properties,
        )
        from nomorals.documents.indd.model import (
            ExcelOptions,
            ImportOptionsKind,
        )

        class _X:
            """Minimal Xml-writer fake: records started element tags."""

            def __init__(self):
                self.tags = []

            def start(self, tag):
                self.tags.append(tag)
                return self

            def attr(self, *a):
                return self

            def text(self, *a):
                return self

            def end(self):
                return self

        w = SimpleNamespace(
            doc=SimpleNamespace(version=SimpleNamespace(major=13)),
            warn=lambda msg: None,
        )
        # Word: 19 u32 with valid page-break + clash codes (all zero).
        x = _X()
        story_link_properties(
            w, x,
            SimpleNamespace(
                uid=7,
                settings=SimpleNamespace(linked=SimpleNamespace(
                    import_options=(ImportOptionsKind.WORD, [0] * 19),
                    mapping_prefs=None,
                )),
            ),
        )
        self.assertIn("WordRTFImportPreferences", x.tags)
        # Excel: a real ExcelOptions through the same dispatch.
        x = _X()
        story_link_properties(
            w, x,
            SimpleNamespace(
                uid=7,
                settings=SimpleNamespace(linked=SimpleNamespace(
                    import_options=(ImportOptionsKind.EXCEL, ExcelOptions(
                        table=0, sheet="Sheet1", range="A1", view="")),
                    mapping_prefs=None,
                )),
            ),
        )
        self.assertIn("ExcelImportPreferences", x.tags)


class FrameGridColorTests(unittest.TestCase):
    def test_color_constants_flow_through_the_writer(self):
        from nomorals.documents.indd.idml_xml import frame_grid_color
        from nomorals.documents.indd.model import FrameGridColor

        self.assertEqual(FrameGridColor.RGB, "rgb")
        self.assertEqual(FrameGridColor.CHARCOAL, "charcoal")
        self.assertEqual(FrameGridColor.LIGHT_BLUE, "light_blue")
        rgb = frame_grid_color((FrameGridColor.RGB, (1.0, 0.0, 0.0)))
        self.assertIsNotNone(rgb)
        self.assertEqual(rgb.tag, "BaselineFrameGridColor")
        charcoal = frame_grid_color((FrameGridColor.CHARCOAL, None))
        self.assertEqual(charcoal.tag, "BaselineFrameGridColor")
        self.assertEqual(charcoal.text, "Charcoal")
        light_blue = frame_grid_color((FrameGridColor.LIGHT_BLUE, None))
        self.assertEqual(light_blue.tag, "BaselineFrameGridColor")
        self.assertEqual(light_blue.text, "LightBlue")
        self.assertIsNone(frame_grid_color(None))
        self.assertIsNone(frame_grid_color(("no-such-kind", None)))


# ---------------------------------------------------------------- live
TEMPLATE_TEST_CLASSES = {
    "bot": ("tests/test_bot.py", "BotTest"),
    "cli_tool": ("tests/test_tool.py", "CliToolTest"),
    "rest_api": ("tests/test_api.py", "RestApiTest"),
    "telegram_bot": ("tests/test_tgbot.py", "TelegramBotTest"),
    "webapp": ("tests/test_app.py", "WebAppTest"),
}


class TemplateLiveTests(unittest.TestCase):
    def test_template_test_classes_ship_and_pass(self):
        from nomorals.builders.scaffold import scaffold

        tmp = tempfile.mkdtemp(prefix="slice9-scaffold-")
        for kind, (rel, cls) in TEMPLATE_TEST_CLASSES.items():
            with self.subTest(kind=kind):
                result = scaffold(kind, f"slice9-{kind}", tmp)
                test_file = Path(result.project_dir) / rel
                self.assertTrue(test_file.is_file(), f"{kind}: {rel} missing")
                self.assertIn(
                    f"class {cls}(unittest.TestCase):",
                    test_file.read_text(),
                    f"{kind}: {cls} not in generated {rel}",
                )
                self.assertIn(rel, result.files)
                proc = subprocess.run(
                    result.test_cmd, cwd=str(result.project_dir),
                    capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(
                    proc.returncode, 0,
                    f"{kind}: generated suite failed:\n{proc.stdout}\n{proc.stderr}",
                )
                self.assertIn("OK", proc.stderr + proc.stdout)

    def test_django_template_admin_ships(self):
        from nomorals.builders import AppBuilder

        class _Settings:
            def __init__(self, ws):
                self.workspace_dir = ws

        class _Context:
            def __init__(self, ws):
                self.settings = _Settings(ws)

        tmp = tempfile.mkdtemp(prefix="slice9-django-")
        res = AppBuilder(_Context(tmp)).build(
            {"name": "slice9-shop", "stack": "django", "title": "Shop",
             "description": "slice 9 probe", "features": []},
            verify=False,
        )
        admin = Path(res["dir"]) / "items" / "admin.py"
        self.assertTrue(admin.is_file())
        text = admin.read_text()
        self.assertIn("@admin.register(Item)", text)
        self.assertIn("class ItemAdmin(admin.ModelAdmin):", text)
        py_compile.compile(str(admin), doraise=True)


# ---------------------------------------------------------------- guard
def _guard_scan():
    """{class name: (def file, non-def reference count)} for builders +
    documents (templates excluded: generated-project code).

    Two cached phases (wave 68) instead of word-counting every
    identifier in the repo per run: class names defined in the
    guarded packages, then occurrence counts of just those names
    repo-wide.  Later definitions overwrite earlier ones in
    sorted-path/walk order, exactly as the uncached scan did.
    """
    from nomorals.core.source_index import (
        cached_file_facts, cached_word_counts, python_files)

    def extract_classes(_path, raw):
        try:
            tree = ast.parse(raw.decode("utf-8", errors="ignore"))
        except SyntaxError:
            return None
        names = [node.name for node in ast.walk(tree)
                 if isinstance(node, ast.ClassDef)]
        return names or None

    guarded = []
    for pkg in ("nomorals/builders", "nomorals/documents"):
        guarded.extend(
            p for p in python_files(ROOT / pkg)
            if not any(ex in p.relative_to(ROOT).as_posix()
                       for ex in GUARD_EXCLUDED))
    definitions = cached_file_facts(
        "slice9-guard-classes", ROOT, sorted(guarded),
        prefilter=re.compile(rb"class\s"), extract=extract_classes)
    # cached_file_facts keys by relative path; restore the
    # sorted-path order the overwrite rule depends on.
    ordered = [(rel, definitions[rel]) for rel in sorted(definitions)]
    candidates = {name for _rel, names in ordered for name in names}
    repo_paths = [
        p for p in _py_files("nomorals", "tests", "bridge")
        if not any(ex in p.relative_to(ROOT).as_posix()
                   for ex in GUARD_EXCLUDED)]
    counts: dict[str, int] = {}
    for per_file in cached_word_counts(
            "slice9-guard", ROOT, repo_paths, candidates).values():
        for word, count in per_file.items():
            counts[word] = counts.get(word, 0) + count
    found = {}
    for rel, names in ordered:
        for name in names:
            # one occurrence is the definition line itself
            refs = counts.get(name, 0) - 1
            found[name] = (rel, max(refs, 0))
    return found


class DeadCodeGuardTests(unittest.TestCase):
    def test_no_unreferenced_classes_in_builders_or_documents(self):
        found = _guard_scan()
        allowed = {}
        if ALLOWLIST.exists():
            allowed = json.loads(ALLOWLIST.read_text())
        dead = sorted(
            name for name, (_, refs) in found.items()
            if refs == 0 and name not in allowed
        )
        self.assertEqual(
            dead, [],
            "class(es) with zero references and no allow-list entry: "
            + ", ".join(
                f"{name} ({found[name][0]})" for name in dead
            )
            + ". Verify individually (dynamic use? template? library-only?) "
            "then wire it, delete it, or add an entry to "
            "tests/data/dead_code_allowlist.json with a verdict + reason.",
        )

    def test_allowlist_entries_are_honest(self):
        if not ALLOWLIST.exists():
            self.skipTest("no dead-code allow-list yet")
        allowed = json.loads(ALLOWLIST.read_text())
        found = _guard_scan()
        for name, entry in allowed.items():
            with self.subTest(name=name):
                self.assertIn(
                    entry.get("verdict"),
                    ("library-only", "dynamic", "template", "kept"),
                    f"{name}: allow-list verdict missing/unknown",
                )
                self.assertTrue(entry.get("reason"), f"{name}: no reason")
                self.assertIn(
                    name, found,
                    f"{name}: allow-listed but no longer defined — remove it",
                )


if __name__ == "__main__":
    unittest.main()
