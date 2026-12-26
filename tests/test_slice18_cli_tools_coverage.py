"""Slice 18 — CLI/console + Devon/tools-registry coverage guards.

Census §2.5/§2.6: the CLI is huge and help can drift; the tools
registry is huge and coverage can drift.  These tests pin the
invariants LIVE (built parser, built dispatch table, loaded
registry) instead of scanning source text — a static scan misses
loop-generated subcommands (ledger/commerce/marketing/property are
added by a loop in ``parser.py``) and misses alias-only verbs.

* parser ↔ dispatch ↔ aliases agree in every direction;
* every command (top-level and nested) carries non-empty help, and
  ``nm help <verb>`` resolves for every verb and alias;
* a mistyped verb suggests the right command instead of only
  dumping the 350-choice usage;
* every tool module that defines ``register()`` is either loaded by
  ``register_builtins()`` or on the documented supersede list, and
  every registered tool has a description (the tool-catalog
  self-check) with no module failing to load;
* the console surface cannot drift: its help text is generated
  from its command table, and every handled name is in the table.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import unittest
from contextlib import redirect_stderr
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _builtin_tool_modules() -> set[str]:
    """Module names in the ``for _name in (...)`` tuple of
    ``ToolRegistry.register_builtins`` — extracted from the AST, not
    by regex, so comment text and unrelated string literals cannot
    fake coverage (a naive harvest also picks up ``"native"`` from a
    comment inside the tuple)."""
    tree = ast.parse((REPO / "nomorals/tools/registry.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "register_builtins":
            for sub in ast.walk(node):
                if (isinstance(sub, ast.For)
                        and isinstance(sub.target, ast.Name)
                        and sub.target.id == "_name"
                        and isinstance(sub.iter, ast.Tuple)):
                    return {c.value for c in sub.iter.elts
                            if isinstance(c, ast.Constant)}
    raise AssertionError("register_builtins _name tuple not found")


def _all_subparsers(parser: argparse.ArgumentParser):
    """Yield every subparsers action in the tree, recursively."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            yield action
            for sub in action.choices.values():
                yield from _all_subparsers(sub)


class ParserDispatchParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from nomorals.cmdline.dispatch import _COMMANDS
        from nomorals.cmdline.parser import CLI_ALIASES, _parser

        cls.parser = _parser()
        cls.commands = dict(_COMMANDS)
        cls.aliases = dict(CLI_ALIASES)
        sub = next(a for a in cls.parser._actions
                   if isinstance(a, argparse._SubParsersAction))
        cls.choices = sub.choices
        seen: set[int] = set()
        cls.canonical = set()
        for target in cls.choices.values():
            if id(target) in seen:
                continue
            seen.add(id(target))
            cls.canonical.add(target.prog.split()[-1])

    def test_dispatch_and_parser_agree_both_ways(self):
        self.assertEqual(sorted(self.commands), sorted(self.canonical),
                         "dispatch handlers vs parser verbs differ — "
                         "a verb is unreachable or a handler is dead")

    def test_aliases_cover_parser_and_dispatch(self):
        self.assertEqual(set(self.aliases), self.canonical,
                         "CLI_ALIASES keys must be exactly the parser verbs")
        self.assertEqual(set(self.aliases), set(self.commands))

    def test_every_alias_parses_to_its_canonical(self):
        from nomorals.cmdline.dispatch import _canonical_command

        for canonical, alias_list in self.aliases.items():
            for alias in alias_list:
                with self.subTest(alias=alias):
                    # Same parser object behind the alias as behind the
                    # canonical name, and dispatch canonicalises it.
                    # (Bare parse_args([alias]) is NOT the check: many
                    # verbs need required args/subcommands, so parsing
                    # them bare exits 2 — that is correct argparse
                    # behaviour, not an alias failure.)
                    self.assertIs(self.choices[alias], self.choices[canonical])
                    self.assertEqual(_canonical_command(alias), canonical)

    def test_no_alias_collides_with_a_canonical(self):
        all_aliases = [a for vs in self.aliases.values() for a in vs]
        self.assertEqual(len(all_aliases), len(set(all_aliases)),
                         "an alias is claimed by two commands")
        self.assertFalse(set(all_aliases) & self.canonical,
                         "an alias shadows a canonical verb")

    def test_every_command_has_nonempty_help(self):
        for action in _all_subparsers(self.parser):
            for choice in action._choices_actions:
                with self.subTest(command=choice.dest):
                    self.assertTrue((choice.help or "").strip(),
                                    f"no help text for {choice.dest!r}")

    def test_help_overview_lists_every_command(self):
        from nomorals.cmdline.commands.meta import _cli_overview

        page = _cli_overview()
        for name in self.canonical:
            with self.subTest(command=name):
                self.assertIn(name, page)

    def test_help_resolves_every_verb_and_alias(self):
        from nomorals.cmdline.commands.meta import _cli_command_help

        for name in self.canonical:
            with self.subTest(command=name):
                page = _cli_command_help(name)
                self.assertIsNotNone(page, f"nm help {name} resolves to nothing")
                self.assertIn(name, page)
        for canonical, alias_list in self.aliases.items():
            for alias in alias_list:
                with self.subTest(command=alias):
                    # An alias shows its canonical command's help page —
                    # the page names the canonical verb, not the alias
                    # (`nm help dr` heads "nm doctor").
                    page = _cli_command_help(alias)
                    self.assertIsNotNone(page, f"nm help {alias} resolves to nothing")
                    self.assertIn(canonical, page)

    def test_commands_parity_reports_no_drift(self):
        import argparse
        import io
        from contextlib import redirect_stdout

        from nomorals.cmdline.commands.meta import _commands_parity

        args = argparse.Namespace(parity=True, json=False)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = _commands_parity(args, None)
        self.assertEqual(rc, 0)
        self.assertIn("parser↔dispatch: in sync", out.getvalue())

    def test_mistyped_verb_suggests_instead_of_only_dumping_usage(self):
        from nomorals.cmdline.dispatch import main

        err = io.StringIO()
        with redirect_stderr(err):
            rc = main(["statuss"])
        self.assertEqual(rc, 2)
        self.assertIn("did you mean: status", err.getvalue())

    def test_mistyped_verb_after_flags_still_suggests(self):
        from nomorals.cmdline.dispatch import main

        err = io.StringIO()
        with redirect_stderr(err):
            rc = main(["--json", "ledgerx"])
        self.assertEqual(rc, 2)
        self.assertIn("did you mean: ledger", err.getvalue())

    def test_bad_flag_gets_no_bogus_suggestion(self):
        from nomorals.cmdline.dispatch import main

        err = io.StringIO()
        with redirect_stderr(err):
            rc = main(["--badflag"])
        self.assertEqual(rc, 2)
        self.assertNotIn("did you mean", err.getvalue())


class ToolCatalogTests(unittest.TestCase):
    # Tool modules whose register() is intentionally NOT called by
    # register_builtins(): a superset elsewhere registers the same
    # tools, and loading the thin module would shadow it.  The reason
    # must stay attached to the name — an unexplained orphan is a bug,
    # a documented supersede is a decision.
    SUPERSEDED = {
        # agents.cipher (vault-backed superset) registers the cipher
        # tools; tools/cipher.py would shadow it.
        "cipher": "nomorals.agents.cipher",
        # agents.decoder (superset) registers decoder_agent.
        "decoder_agent": "nomorals.agents.decoder",
    }

    @classmethod
    def setUpClass(cls):
        from nomorals.tools.registry import ToolRegistry

        cls.registry = ToolRegistry()
        cls.registry.register_builtins()

    def test_no_tool_module_fails_to_register(self):
        self.assertEqual(self.registry.failed_modules(), [],
                         "a tool module failed to load — Devon silently "
                         "loses those tools")

    def test_every_tool_has_a_description(self):
        undescribed = sorted(
            s["name"] for s in self.registry.schemas()
            if not str(s.get("description") or "").strip())
        self.assertEqual(undescribed, [],
                         "tools without a description are invisible to "
                         "the model choosing between them")

    def test_every_register_module_is_loaded_or_documented(self):
        loaded = _builtin_tool_modules()
        orphans = []
        for path in sorted((REPO / "nomorals/tools").glob("*.py")):
            if not re.search(r"^def register\(registry",
                             path.read_text(errors="replace"), re.M):
                continue
            if path.stem not in loaded and path.stem not in self.SUPERSEDED:
                orphans.append(path.stem)
        self.assertEqual(orphans, [],
                         "tool modules with register() that nothing loads")

    def test_superseded_modules_really_are_superseded(self):
        # The allowlist above is only honest while the superset still
        # registers the same tools — if agents.cipher ever stops, the
        # thin module must come back instead of vanishing silently.
        schemas = {s["name"] for s in self.registry.schemas()}
        self.assertIn("cipher", schemas)
        self.assertIn("decoder_agent", schemas)

    def test_builtin_list_names_real_files(self):
        missing = sorted(
            m for m in _builtin_tool_modules()
            if not (REPO / "nomorals/tools" / f"{m}.py").exists())
        self.assertEqual(missing, [],
                         "register_builtins lists a module with no file")


class ConsoleSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from nomorals.console.commands import ConsoleCommands

        cls.cmd = ConsoleCommands(lambda: {"uptime_s": 5})

    def test_help_text_is_generated_from_the_command_table(self):
        from nomorals.console.commands import (
            _COMMANDS,
            _HELP_TEXT,
            _build_help_text,
        )

        self.assertEqual(_HELP_TEXT, _build_help_text())
        for name, (usage, _desc) in _COMMANDS.items():
            with self.subTest(command=name):
                self.assertTrue(
                    usage in _HELP_TEXT or name in _HELP_TEXT,
                    f"{name!r} is in the table but not in the help text")

    def test_every_listed_command_dispatches(self):
        from nomorals.console.commands import _COMMANDS

        for name in _COMMANDS:
            with self.subTest(command=name):
                out = self.cmd.handle(name)
                self.assertIsInstance(out, str,
                                      f"console {name!r} returns nothing")
                self.assertTrue(out.strip(), f"console {name!r} is silent")

    def test_dispatch_aliases_are_in_the_table(self):
        from nomorals.console.commands import _COMMANDS, complete

        # Handled by _dispatch but previously invisible to completion
        # and `help` (slice 18): schedule→jobs, cls→clear.
        for alias in ("schedule", "cls", "dash"):
            self.assertIn(alias, _COMMANDS)
        self.assertIn("schedule", complete("sc"))
        self.assertIn("cls", complete("cl"))

    def test_help_for_alias_names_the_alias(self):
        from nomorals.console.commands import _COMMANDS

        for alias in ("schedule", "cls", "dash"):
            with self.subTest(alias=alias):
                out = self.cmd.handle(f"help {alias}")
                # One line: the canonical usage, then the alias note.
                self.assertEqual(out.splitlines()[0],
                                 _COMMANDS[alias][0])
                self.assertIn("alias", out)

    def test_discovery_reads_the_same_table(self):
        from nomorals.console.commands import _COMMANDS
        from nomorals.console.discovery import CommandRegistry

        reg = CommandRegistry()
        self.assertEqual(reg.load_from_console(), len(_COMMANDS))
        self.assertEqual(set(reg.search("", limit=100)), set(_COMMANDS),
                         "discovery drifted from the console command table")
        for alias in ("schedule", "cls"):
            self.assertIsNotNone(reg.help_for(alias))


if __name__ == "__main__":
    unittest.main()
