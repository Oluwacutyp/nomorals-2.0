"""Devon web slash-command autocomplete.

Before: typing ``/`` in either web composer offered nothing —
the owner had to remember one of 1,360 command names or go
read ``/menu`` in another message.

After: typing ``/`` at the start of the composer shows bounded
suggestions from Devon's real command registry (server-provided
via ``GET /console/commands``, owner-seat only, descriptions
from the same ``COMMAND_DETAILS`` ``/help`` renders). Arrows
move, Tab/Enter/click complete into the composer and never
send, Esc dismisses. A space after the command word closes
the suggestions (arguments are free), no match says so and
Enter still sends the unknown slash exactly as typed, and a
failed fetch says suggestions are unavailable while typing
and sending keep working.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import types
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.control import CONTROL_COMMANDS
from nomorals.social.chat.web import WebAdapter, _command_suggestions

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _http(method, url, headers=None):
    req = urllib.request.Request(
        url, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


@unittest.skipUnless(shutil.which("node"), "node required")
class SlashLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* slash:start.*?/\* slash:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure slash block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {slashNameOk, slashQuery, cleanSlashCommands," +
    " slashComplete, slashMove, slashKeyAction};")();
  const info = f.slashQuery("/men", 4);
  const mid = f.slashQuery("/menu please", 3);
  return {
    nameOk: [f.slashNameOk("menu"), f.slashNameOk("grill-me"),
      f.slashNameOk("a b"), f.slashNameOk(""), f.slashNameOk(7),
      f.slashNameOk("x".repeat(41))],
    bare: f.slashQuery("/", 1),
    prefix: info,
    leading: f.slashQuery("  /sta", 6),
    midWord: mid,
    args: f.slashQuery("/menu please", 12),
    plain: f.slashQuery("hello /menu", 11),
    path: f.slashQuery("/home/user", 10),
    caretBefore: f.slashQuery("/menu", 0),
    cleaned: f.cleanSlashCommands([
      {name: "Menu", description: "d".repeat(200),
       usage: "/menu", needs_args: false},
      {name: "menu", description: "dupe"},
      {name: "bad name", description: "x"},
      {name: "status", description: 9, usage: null,
       needs_args: true},
      "junk", null]),
    cleanedBad: f.cleanSlashCommands("nope"),
    complete: f.slashComplete("/men", info, "menu"),
    completeMid: f.slashComplete("/menu please", mid, "menu"),
    completeSuffix: f.slashComplete("/men@bot", info, "menu"),
    completeBad: f.slashComplete("/men", info, "bad name"),
    moves: [f.slashMove(0, 3, 1), f.slashMove(2, 3, 1),
      f.slashMove(0, 3, -1), f.slashMove(-1, 3, 1),
      f.slashMove(-1, 3, -1), f.slashMove(0, 0, 1)],
    keys: [f.slashKeyAction("ArrowDown", true, 3),
      f.slashKeyAction("ArrowUp", true, 3),
      f.slashKeyAction("Tab", true, 3),
      f.slashKeyAction("Enter", true, 3),
      f.slashKeyAction("Escape", true, 3),
      f.slashKeyAction("Enter", true, 0),
      f.slashKeyAction("Escape", true, 0),
      f.slashKeyAction("Enter", false, 3),
      f.slashKeyAction("a", true, 3)]
  };
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        first, second = json.loads(raw.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["nameOk"],
                         [True, True, False, False, False, False])
        self.assertEqual(first["bare"],
                         {"query": "", "start": 0, "end": 1})
        self.assertEqual(first["prefix"],
                         {"query": "men", "start": 0, "end": 4})
        self.assertEqual(first["leading"],
                         {"query": "sta", "start": 2, "end": 6})
        self.assertEqual(first["midWord"],
                         {"query": "menu", "start": 0, "end": 5})
        # Arguments phase, plain text, paths: no suggestions.
        self.assertIsNone(first["args"])
        self.assertIsNone(first["plain"])
        self.assertIsNone(first["path"])
        self.assertIsNone(first["caretBefore"])
        cleaned = first["cleaned"]
        self.assertEqual([c["name"] for c in cleaned],
                         ["menu", "status"])
        self.assertEqual(len(cleaned[0]["description"]), 160)
        self.assertEqual(cleaned[1]["description"], "")
        self.assertTrue(cleaned[1]["needs_args"])
        self.assertEqual(first["cleanedBad"], [])
        self.assertEqual(first["complete"],
                         {"text": "/menu ", "caret": 6})
        self.assertEqual(first["completeMid"],
                         {"text": "/menu please", "caret": 5})
        self.assertEqual(first["completeSuffix"],
                         {"text": "/menu @bot", "caret": 6})
        self.assertIsNone(first["completeBad"])
        self.assertEqual(first["moves"], [1, 0, 2, 0, 2, -1])
        self.assertEqual(first["keys"],
                         ["next", "prev", "complete", "complete",
                          "dismiss", "", "dismiss", "", ""])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            for needle in ("slashQuery(", "slashComplete(",
                           "slashKeyAction(", "cleanSlashCommands(",
                           "/console/commands?q=",
                           "No command matches /",
                           "Enter sends it as typed",
                           "Command suggestions unavailable"):
                self.assertIn(needle, source)
        self.assertIn('id="chat-slash"', HTML)
        self.assertIn(".chat-slash-item", CSS)
        self.assertIn('id="slashbox"', CONSOLE)
        self.assertIn(".slashitem", CONSOLE)
        # Completion never sends: pick only sets value + draft.
        self.assertNotIn("requestSubmit", JS.split(
            "function slashPick")[1].split("function slashUpdate")[0])
        script = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(script)
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script.group(1))
            tmp = fh.name
        raw = subprocess.run(["node", "--check", tmp],
                             capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)


class SlashServerTests(unittest.TestCase):
    def test_registry_suggestions_bounded_and_ranked(self):
        empty = _command_suggestions("", 8)
        self.assertEqual(
            [c["name"] for c in empty["commands"][:6]],
            ["menu", "help", "status", "settings", "list", "ping"])
        self.assertEqual(empty["total"], len(CONTROL_COMMANDS))
        self.assertEqual(empty["registry_total"],
                         len(CONTROL_COMMANDS))
        exact = _command_suggestions("menu", 8)
        self.assertEqual(exact["commands"][0]["name"], "menu")
        prefix = _command_suggestions("/men", 8)
        self.assertEqual(prefix["commands"][0]["name"], "menu")
        self.assertTrue(all("men" in c["name"]
                            for c in prefix["commands"]))
        for cmd in empty["commands"] + prefix["commands"]:
            self.assertIn(cmd["name"], CONTROL_COMMANDS)
            self.assertLessEqual(len(cmd["description"]), 140)
            self.assertLessEqual(len(cmd["usage"]), 120)
        self.assertLessEqual(
            len(_command_suggestions("", 999)["commands"]), 25)
        self.assertEqual(
            _command_suggestions("zzzznope", 8)["commands"], [])
        with self.assertRaises(ValueError):
            _command_suggestions("a b")
        with self.assertRaises(ValueError):
            _command_suggestions("../etc")

    def test_console_endpoint_auth_and_validation(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token="slash-tok")
        self.assertTrue(adapter.start(lambda message: None))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        base = f"http://127.0.0.1:{adapter.port}"
        status, _raw = _http("GET", base + "/console/commands?q=men")
        self.assertEqual(status, 403)
        status, raw = _http(
            "GET", base + "/console/commands?q=men&limit=4",
            {"X-Console-Token": "slash-tok"})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["commands"][0]["name"], "menu")
        self.assertLessEqual(len(payload["commands"]), 4)
        self.assertNotIn("slash-tok", raw.decode())
        status, raw = _http(
            "GET", base + "/console/commands?q=a%20b",
            {"X-Console-Token": "slash-tok"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"],
                         "invalid_command_query")
        status, _raw = _http(
            "GET", base + "/console/commands?token=slash-tok",
            {"X-Console-Token": "slash-tok"})
        self.assertEqual(status, 403)


class _StubConsole(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        type(self).seen.append(self.path)
        body = json.dumps({"ok": True, "commands": [
            {"name": "menu", "description": "d", "usage": "/menu",
             "needs_args": False}], "total": 1}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class SlashBridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_validated(self):
        _StubConsole.seen = []
        stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubConsole)
        threading.Thread(target=stub.serve_forever,
                         daemon=True).start()
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)
        origin = f"http://127.0.0.1:{stub.server_address[1]}"
        api = APIServer(types.SimpleNamespace(), token="owner-tok",
                        console_origin=origin,
                        console_token="console-secret")
        status, payload = api.dispatch(
            "GET", "/console/commands", {},
            {"q": "men", "limit": "4"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["commands"][0]["name"], "menu")
        self.assertEqual(_StubConsole.seen[-1],
                         "/console/commands?q=men&limit=4")
        self.assertNotIn("console-secret", json.dumps(payload))
        # Non-owner refused before upstream; bad q honest 400;
        # credential in query refused even for the owner.
        status, _payload = api.dispatch(
            "GET", "/console/commands", {}, {"q": "men"},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = api.dispatch(
            "GET", "/console/commands", {}, {"q": "a b"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (400, "invalid_command_query"))
        status, payload = api.dispatch(
            "GET", "/console/commands", {},
            {"q": "men", "token": "owner-tok"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (403, "token_in_query"))
        self.assertEqual(len(_StubConsole.seen), 1)


if __name__ == "__main__":
    unittest.main()
