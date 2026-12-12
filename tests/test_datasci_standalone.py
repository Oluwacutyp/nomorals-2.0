"""Standalone tests for the datasci organ's new surfaces (census #18).

Covers, end to end on a fixture CSV:
- the ``datasci`` brain tool (load -> describe -> query -> plot,
  with the plot returned as a file she can send),
- the ``/datasci`` chat handler (board / describe / query / plot /
  status, designed replies with buttons + Home),
- the ``nm datasci`` CLI verbs (load / list / describe / query /
  sql / plot --out / status, plus honest failures),
- the caps: NM_DATASCI_QUERY_ROWS / NM_DATASCI_TOP_N are
  env-configurable with unlimited (0) defaults, and the keys are
  registered in the Settings config map.

The organ's own unit tests live in test_datasci.py,
test_datasci_sweep.py and test_datasci_workspace_failures.py; this
file only tests the surfaces that did not exist before this round.
"""
from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.datasci import DataWorkspace

_FIXTURE_ROWS = 25


def _fixture_csv(path: Path) -> Path:
    lines = ["region,product,sales,units"]
    regions = ["north", "south", "east", "west"]
    for i in range(_FIXTURE_ROWS):
        lines.append(
            f"{regions[i % 4]},widget-{i % 3},{100 + i * 7},{1 + i % 5}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _context(tmp: str, db: object = None) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=Path(tmp) / "ws"),
        db=db, router=None)


def _registry(tmp: str):
    from nomorals.tools import datasci as datasci_tool
    from nomorals.tools import registry as tool_registry

    reg = tool_registry.ToolRegistry(_context(tmp))
    datasci_tool.register(reg)
    return reg


def _call(reg, **kw):
    return reg._tools["datasci"].fn(**kw)


class BrainToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-datasci-")
        self.csv = _fixture_csv(Path(self._tmp.name) / "sales.csv")
        self.reg = _registry(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_tool_registers(self):
        self.assertIsNotNone(self.reg.get("datasci"))

    def test_e2e_load_describe_query_plot(self):
        loaded = _call(self.reg, action="load",
                       path=str(self.csv), name="sales")
        self.assertTrue(loaded["ok"], loaded)
        self.assertEqual(loaded["dataset"]["rows"], _FIXTURE_ROWS)

        described = _call(self.reg, action="describe", name="sales")
        self.assertTrue(described["ok"], described)
        self.assertEqual(described["describe"]["rows"], _FIXTURE_ROWS)
        self.assertEqual(described["describe"]["columns"],
                         ["region", "product", "sales", "units"])

        queried = _call(self.reg, action="query", name="sales",
                        expr="sales > 200")
        self.assertTrue(queried["ok"], queried)
        self.assertEqual(queried["rows_total"], 10)
        self.assertEqual(queried["rows_returned"], 10)
        self.assertFalse(queried["truncated"])
        self.assertTrue(all(r["sales"] > 200 for r in queried["rows"]))

        plotted = _call(self.reg, action="plot", name="sales",
                        kind="bar", x="region", y="sales")
        self.assertTrue(plotted["ok"], plotted)
        self.assertGreater(plotted["bytes"], 1000)
        chart = Path(plotted["path"])
        self.assertTrue(chart.is_file())
        self.assertEqual(chart.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        # No db attached in this context: no artifact, but the file
        # copy stands and the reply says so honestly.
        self.assertNotIn("artifact_id", plotted)
        self.assertIn("artifact_note", plotted)

        listed = _call(self.reg, action="list")
        self.assertEqual([d["name"] for d in listed["datasets"]],
                         ["sales"])

    def test_query_sql_aggregate_save(self):
        _call(self.reg, action="load", path=str(self.csv), name="sales")
        saved = _call(self.reg, action="query", name="sales",
                      expr="region == 'north'", as_name="north")
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["dataset"]["rows"], 7)
        sql = _call(self.reg, action="sql", name="sales",
                    statement="SELECT region, SUM(sales) AS total "
                    "FROM dataset GROUP BY region")
        self.assertTrue(sql["ok"], sql)
        self.assertEqual(sql["rows_total"], 4)
        agg = _call(self.reg, action="aggregate", name="sales",
                    by="region", agg="sales:sum")
        self.assertTrue(agg["ok"], agg)
        self.assertEqual(agg["rows_total"], 4)

    def test_status_reports_backends_honestly(self):
        out = _call(self.reg, action="status")
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["ready"])
        self.assertTrue(out["backends"]["pandas"]["present"])
        self.assertIsNotNone(out["backends"]["pandas"]["version"])
        self.assertTrue(out["plot_ready"])
        self.assertEqual(out["limits"]["query_rows"], 0)
        self.assertEqual(out["limits"]["top_n"], 0)

    def test_query_rows_cap_is_env_configurable(self):
        _call(self.reg, action="load", path=str(self.csv), name="sales")
        with mock.patch.dict(os.environ,
                             {"NM_DATASCI_QUERY_ROWS": "2"}):
            out = _call(self.reg, action="query", name="sales",
                        expr="sales > 100")
        self.assertTrue(out["ok"], out)
        # sales = 100 + 7*i: "sales > 100" matches every row but i=0.
        self.assertEqual(out["rows_total"], _FIXTURE_ROWS - 1)
        self.assertEqual(out["rows_returned"], 2)
        self.assertTrue(out["truncated"])

    def test_top_n_cap_is_env_configurable(self):
        _call(self.reg, action="load", path=str(self.csv), name="sales")
        with mock.patch.dict(os.environ, {"NM_DATASCI_TOP_N": "1"}):
            out = _call(self.reg, action="counts", name="sales",
                        column="region")
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["values"]), 1)
        plotted = _call(self.reg, action="plot", name="sales",
                        kind="bar", x="region", y="sales")
        self.assertTrue(plotted["ok"], plotted)

    def test_failures_are_honest_not_raised(self):
        missing = _call(self.reg, action="load",
                        path="/nonexistent/nope.csv", name="nope")
        self.assertFalse(missing["ok"])
        self.assertIn("not a file", missing["error"])
        bad_query = _call(self.reg, action="query", name="ghost",
                          expr="x > 1")
        self.assertFalse(bad_query["ok"])
        unknown = _call(self.reg, action="explode")
        self.assertFalse(unknown["ok"])
        self.assertIn("unknown datasci action", unknown["error"])
        bad_plot = _call(self.reg, action="plot", name="sales",
                         kind="nope")
        self.assertFalse(bad_plot["ok"])
        self.assertIn("unknown plot kind", bad_plot["error"])


class ChatHandlerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-datasci-")
        self.csv = _fixture_csv(Path(self._tmp.name) / "sales.csv")
        self.ws = DataWorkspace(Path(self._tmp.name) / "ws" / "datasci")
        self.ws.load("sales", self.csv)
        from nomorals.agents.partner.runtime_system import (
            RuntimeSystemMixin,
        )

        self.runtime = object.__new__(RuntimeSystemMixin)
        self.runtime._datasci_workspace = lambda: self.ws

    def tearDown(self):
        self._tmp.cleanup()

    @staticmethod
    def _text(out) -> str:
        return getattr(out, "text", out)

    @staticmethod
    def _buttons(out):
        return getattr(out, "buttons", None) or []

    def test_parse_control_kind(self):
        from nomorals.social.chat.control import parse_control

        cmd = parse_control("/datasci describe sales")
        self.assertIsNotNone(cmd)
        self.assertEqual(cmd.kind, "datasci")
        self.assertEqual(cmd.tail, "describe sales")

    def test_board_lists_datasets_with_copyable_commands_and_home(self):
        out = self.runtime._control_datasci("", chat_key="telegram:1")
        text = self._text(out)
        self.assertIn("sales", text)
        self.assertIn("25 rows", text)
        self.assertIn("`/datasci describe sales`", text)
        flat = [b for row in self._buttons(out) for b in row]
        self.assertIn(("🏠 Home", "menu"), flat)
        self.assertIn(("🩺 Status", "datasci status"), flat)

    def test_describe_head_query_validate(self):
        text = self._text(self.runtime._control_datasci(
            "describe sales", chat_key="telegram:1"))
        self.assertIn("25 rows", text)
        self.assertIn("sales", text)
        self.assertIn("`/datasci head sales`", text)

        head = self._text(self.runtime._control_datasci(
            "head sales 3", chat_key="telegram:1"))
        self.assertIn("region", head)
        self.assertIn("north", head)

        queried = self._text(self.runtime._control_datasci(
            "query sales sales > 200", chat_key="telegram:1"))
        self.assertIn("10 rows", queried)

        saved = self._text(self.runtime._control_datasci(
            "query sales sales > 200 as big", chat_key="telegram:1"))
        self.assertIn("saved 10 rows", saved)
        self.assertIn("big", self.ws.list_datasets()[1]["name"])

        valid = self._text(self.runtime._control_datasci(
            "validate sales", chat_key="telegram:1"))
        self.assertIn("data quality", valid)

    def test_plot_returns_media_and_file(self):
        out = self.runtime._control_datasci(
            "plot sales bar region sales", chat_key="telegram:1")
        text = self._text(out)
        self.assertIn("bar chart", text)
        media = getattr(out, "media", None)
        self.assertIsNotNone(media)
        self.assertEqual(media["kind"], "image")
        chart = Path(media["path"])
        self.assertTrue(chart.is_file())
        self.assertGreater(chart.stat().st_size, 1000)

    def test_plot_flags_never_become_columns(self):
        # `--theme dark` after a bare x must not become y="dark".
        out = self.runtime._control_datasci(
            "plot sales hist sales --theme dark", chat_key="telegram:1")
        text = self._text(out)
        self.assertIn("hist chart", text)
        self.assertNotIn("plot failed", text)
        themed = self.runtime._control_datasci(
            "plot sales bar region sales --theme ninja --trend",
            chat_key="telegram:1")
        self.assertIn("bar chart", self._text(themed))
        bad_flag = self._text(self.runtime._control_datasci(
            "plot sales bar region sales --nope", chat_key="telegram:1"))
        self.assertIn("unknown plot flag", bad_flag)

    def test_status_and_unknown_dataset_are_honest(self):
        text = self._text(self.runtime._control_datasci(
            "status", chat_key="telegram:1"))
        self.assertIn("pandas: ok", text)
        missing = self._text(self.runtime._control_datasci(
            "describe ghost", chat_key="telegram:1"))
        self.assertIn("no dataset", missing)
        usage = self._text(self.runtime._control_datasci(
            "explode", chat_key="telegram:1"))
        self.assertIn("usage: /datasci", usage)


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-datasci-")
        self.csv = _fixture_csv(Path(self._tmp.name) / "sales.csv")
        self.ctx = _context(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _args(self, task, **kw):
        base = dict(name="", overwrite=False, rows=0, as_name="",
                    kind="line", x="", y="", title="", theme="light",
                    bins=30, top_n=None, trend=False, out="",
                    format="", json=False)
        base.update(kw)
        return SimpleNamespace(task=task, **base)

    def _run(self, args):
        from nomorals.cmdline.commands.datasci import _cmd_datasci

        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = _cmd_datasci(args, self.ctx)
        return code, buf.getvalue()

    def test_cli_load_list_describe_query_plot_out_status(self):
        code, out = self._run(self._args(
            ["load", str(self.csv)], name="sales"))
        self.assertEqual(code, 0, out)
        self.assertIn("loaded sales: 25 rows", out)

        code, out = self._run(self._args(["list"]))
        self.assertEqual(code, 0, out)
        self.assertIn("sales", out)

        code, out = self._run(self._args(["describe", "sales"]))
        self.assertEqual(code, 0, out)
        self.assertIn("25 rows", out)
        self.assertIn("dtypes:", out)

        code, out = self._run(self._args(
            ["query", "sales", "sales > 200"]))
        self.assertEqual(code, 0, out)
        self.assertIn('"sales": 205', out)

        code, out = self._run(self._args(
            ["sql", "sales",
             "SELECT region FROM dataset WHERE sales > 240"]))
        self.assertEqual(code, 0, out)
        self.assertIn("west", out)

        png_path = Path(self._tmp.name) / "chart.png"
        code, out = self._run(self._args(
            ["plot", "sales"], kind="bar", x="region", y="sales",
            out=str(png_path)))
        self.assertEqual(code, 0, out)
        self.assertIn("chart file:", out)
        self.assertTrue(png_path.is_file())
        self.assertEqual(png_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

        code, out = self._run(self._args(["status"]))
        self.assertEqual(code, 0, out)
        self.assertIn("pandas", out)
        self.assertIn("ok", out)

    def test_cli_all_plot_kinds_accepted(self):
        from nomorals.cmdline.parser import _parser

        parser = _parser()
        for kind in ("line", "bar", "barh", "scatter", "hist", "kde",
                     "box", "violin", "heatmap", "area", "pie"):
            ns = parser.parse_args(
                ["datasci", "plot", "sales", "--kind", kind])
            self.assertEqual(ns.kind, kind)

    def test_cli_query_cap_env_and_honest_failures(self):
        self._run(self._args(["load", str(self.csv)], name="sales"))
        with mock.patch.dict(os.environ,
                             {"NM_DATASCI_QUERY_ROWS": "3"}):
            code, out = self._run(self._args(
                ["query", "sales", "sales > 100"]))
        self.assertEqual(code, 0, out)
        self.assertIn("21 more rows", out)
        code, out = self._run(self._args(["query", "sales", "nope > 1"]))
        self.assertEqual(code, 1, out)
        self.assertIn("query failed", out)
        code, out = self._run(self._args(["plot", "ghost"],
                                         kind="line", x="a", y="b"))
        self.assertEqual(code, 1, out)
        self.assertIn("plot failed", out)
        code, out = self._run(self._args(["explode"]))
        self.assertEqual(code, 2, out)


class ConfigMapTests(unittest.TestCase):
    def test_settings_section_and_env_map(self):
        from nomorals.core.config import _ENV_MAP, load_settings

        self.assertEqual(_ENV_MAP["NM_DATASCI_QUERY_ROWS"],
                         "datasci.query_rows")
        self.assertEqual(_ENV_MAP["NM_DATASCI_TOP_N"], "datasci.top_n")
        self.assertEqual(_ENV_MAP["NM_DATASCI_CHAT_ROWS"],
                         "datasci.chat_rows")
        settings = load_settings(env={"NM_DATASCI_QUERY_ROWS": "7",
                                      "NM_DATASCI_TOP_N": "3",
                                      "NM_HOME": "/tmp/nm-test-datasci-home"},
                                 use_env_file=False)
        self.assertEqual(settings.datasci.query_rows, 7)
        self.assertEqual(settings.datasci.top_n, 3)
        self.assertEqual(settings.datasci.chat_rows, 20)

    def test_limits_default_to_unlimited(self):
        from nomorals.datasci import query_rows_limit, top_n_limit

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DATASCI_QUERY_ROWS", None)
            os.environ.pop("NM_DATASCI_TOP_N", None)
            self.assertEqual(query_rows_limit(), 0)
            self.assertEqual(top_n_limit(), 0)


if __name__ == "__main__":
    unittest.main()
