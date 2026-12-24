"""Wave 5: CLI lazy parser tree / boot speed.

The full tree remains the census truth; the boot path
(``parse_cli_args``) must be indistinguishable from it — namespace,
help bytes, error bytes, exit codes — while building only the
shallow index or the chosen command's builder.  No command or
capability is removed; the command census is unchanged.
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from nomorals.cmdline import parser as parser_mod
from nomorals.cmdline.parser import _parser, command_index, parse_cli_args

ROOT = Path(__file__).resolve().parents[1]


def _subparsers(parser):
    return next(a for a in parser._actions
                if hasattr(a, "choices") and a.choices)


def _parse(fn, argv):
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            ns = fn(argv)
        return ("ok", vars(ns), out.getvalue(), err.getvalue())
    except SystemExit as exc:
        return ("exit", exc.code, out.getvalue(), err.getvalue())


def test_command_index_syncs_with_full_tree():
    full = _parser()
    sub = _subparsers(full)
    live = []
    for action in sub._choices_actions:
        aliases = tuple(
            k for k, v in sub.choices.items()
            if v is sub.choices[action.dest] and k != action.dest)
        live.append((action.dest, aliases, action.help))
    assert live == list(command_index())
    # Census: 254 canonical commands, 385 choices w/ aliases
    # (ladder + department commands landed after the wave-5 pin).
    assert len(live) == 254
    assert len(sub.choices) == 385


def test_shallow_help_byte_identical_to_full():
    assert parser_mod._shallow_parser().format_help() == \
        _parser().format_help()


def test_lazy_parse_equivalent_to_full_tree():
    samples = [
        ["--help"], ["--version"], ["-h"], [], ["--vers"],
        ["doctor", "--help"], ["dr", "--help"], ["doctor", "--json"],
        ["--json", "doctor"], ["--config", "x.toml", "status"],
        ["--jso", "status"], ["statuss"], ["doctor", "--bogus"],
        ["bench", "--quick", "--json"],
        ["engage", "example.com", "--from", "seed"],
        ["engage", "--help"], ["artist", "list"],
        ["media", "artist", "list"], ["health", "status", "--json"],
        ["health", "--help"], ["power", "status"],
        ["power", "scheduler", "status"], ["pulse"],
        ["studio", "presets"], ["account", "list"], ["apk", "status"],
        ["re", "--help"], ["braineval", "last"], ["sandbox", "--help"],
        ["mocap", "--help"], ["cloudcam", "--help"], ["room", "--help"],
        ["timeline"], ["structure", "--help"], ["money"],
        ["ledger", "status"], ["memory", "list", "--limit", "3"],
        ["--bogus"], ["-x"], ["--", "doctor"], ["help"], ["commands"],
        ["vision", "--help"], ["voice", "--help"],
        ["repair", "run", "--probe", "a", "--probe", "b"],
    ]
    for argv in samples:
        full = _parse(lambda a: _parser().parse_args(a), argv)
        lazy = _parse(parse_cli_args, argv)
        assert lazy == full, f"mismatch for {argv}:\n{lazy}\n{full}"


def test_every_command_help_equivalent():
    # Every canonical command's --help through the lazy path must
    # match the full tree (materialised builder completeness).
    full = _parser()
    sub = _subparsers(full)
    for name, _aliases, _help in command_index():
        expected = sub.choices[name].format_help()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                parse_cli_args([name, "--help"])
            except SystemExit as exc:
                assert exc.code == 0, name
        assert out.getvalue() == expected, name


def test_engage_stages_literal_syncs_with_command_module():
    src = (ROOT / "nomorals/cmdline/commands/engage.py").read_text()
    tree = ast.parse(src)
    stages = next(
        ast.literal_eval(n.value) for n in tree.body
        if isinstance(n, ast.Assign)
        and getattr(n.targets[0], "id", "") == "STAGES")
    assert tuple(stages) == parser_mod._ENGAGE_STAGES


def test_artist_parser_wiring_syncs_with_media_module():
    def function_source(path, name):
        src = Path(path).read_text()
        tree = ast.parse(src)
        node = next(n for n in tree.body
                    if isinstance(n, ast.FunctionDef) and n.name == name)
        return ast.dump(node)

    assert function_source(
        ROOT / "nomorals/cmdline/parser.py",
        "_artist_action_parsers") == function_source(
            ROOT / "nomorals/cmdline/commands/media.py",
            "_artist_action_parsers")


def test_health_parser_wiring_syncs_with_health_module():
    import argparse

    from nomorals.cmdline.commands.health import add_health_parser

    base = argparse.ArgumentParser(prog="nm")
    sub = base.add_subparsers(dest="command")
    add_health_parser(sub, [])
    expected = sub.choices["health"].format_help()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            parse_cli_args(["health", "--help"])
        except SystemExit:
            pass
    # prog differs (nm health vs nm health) — same; compare bodies.
    assert out.getvalue() == expected


def test_lazy_parse_is_much_faster_than_full_build():
    def best(fn, reps=5):
        times = []
        for _ in range(reps):
            started = time.perf_counter()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                try:
                    fn()
                except SystemExit:
                    pass
            times.append(time.perf_counter() - started)
        return min(times)

    full_help = best(lambda: _parser().parse_args(["--help"]))
    lazy_help = best(lambda: parse_cli_args(["--help"]))
    lazy_doctor = best(lambda: parse_cli_args(["doctor", "--help"]))
    assert lazy_help < full_help / 3, (lazy_help, full_help)
    assert lazy_doctor < full_help / 3, (lazy_doctor, full_help)


def test_boot_imports_no_command_modules():
    code = (
        "import sys\n"
        "from nomorals.cmdline.parser import parse_cli_args\n"
        "parse_cli_args(['doctor', '--json'])\n"
        "loaded = [m for m in sys.modules\n"
        "          if m.startswith('nomorals.cmdline.commands.')]\n"
        "assert not loaded, loaded\n"
        "assert 'nomorals.security' not in sys.modules\n"
        "print('clean')\n"
    )
    env = {k: v for k, v in os.environ.items()
           if k in ("HOME", "NM_HOME", "PATH", "PYTHONDONTWRITEBYTECODE")}
    result = subprocess.run([sys.executable, "-c", code],
                            capture_output=True, text=True, env=env,
                            cwd=ROOT, timeout=120)
    assert result.returncode == 0, result.stderr
    assert "clean" in result.stdout


def test_cli_facade_identity_preserved():
    import nomorals.cli as cli
    import nomorals.cmdline as cmdline
    from nomorals.cmdline import dispatch

    assert cli.main is cmdline.main is dispatch.main
    assert cli._parser is cmdline._parser is parser_mod._parser
    assert cli.CLI_ALIASES is parser_mod.CLI_ALIASES


def test_dispatch_main_mock_compat_no_color():
    # Pre-existing contract: main() honors a patched _parser /
    # setup_logging and applies --no-color to the style module.
    import argparse

    from nomorals.cmdline import dispatch, style

    with mock.patch("nomorals.cmdline.dispatch._parser") as mock_parser, \
            mock.patch("nomorals.cmdline.dispatch.setup_logging"), \
            mock.patch("nomorals.cmdline.dispatch._dispatch",
                       return_value=0):
        mock_parser.return_value.parse_args.return_value = \
            argparse.Namespace(no_color=True, log_level="INFO")
        style.set_no_color(False)
        try:
            assert dispatch.main([]) == 0
            assert style.color_enabled() is False
        finally:
            style.set_no_color(False)


def test_main_help_and_version_exit_zero(capsys):
    from nomorals.cli import main

    assert main(["--help"]) == 0
    assert "doctor" in capsys.readouterr().out
    assert main(["--version"]) == 0
    assert main(["statuss"]) == 2
