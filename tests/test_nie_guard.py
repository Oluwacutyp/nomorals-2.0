"""Standing guard for ``raise NotImplementedError`` (slice 10, census #9).

Every real ``raise NotImplementedError`` in ``nomorals/`` must be an
allow-listed abstract-base seam: the enclosing class is a base whose
contract is implemented by at least one real subclass, and the test
re-verifies that implementer still exists. A new raise in a live path
— or a seam whose last implementer was deleted — fails this test.

Rules of the allow list:
* Keys are (relative path, enclosing class, method). A raise outside
  a class/method (module level) can never be allow-listed.
* ``agents/evolution.py`` is deliberately absent: its only match is a
  docstring *mention* of NotImplementedError, not a raise — the scan is
  AST-based, so prose never counts.
* ``voice/vits/text/cleaners.py`` is deliberately absent: its
  ``expand_numbers`` hole was implemented for real in slice 10, so no
  raise remains there. If one reappears, this test fails.
* ``sync/engine.py`` (``SyncPeer.fetch_since_seq`` / ``ping``) and
  ``integrations/home/contract.py`` (``HomeBackend`` subscription
  family) are optional-capability seams: the base documents the
  fallback (the sync engine catches the raise and falls back to
  ``fetch_since``; a backend without eventing refuses by name) and at
  least one subclass implements the method anyway.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PKG = REPO / "nomorals"

# (relpath, class, method) -> (why it is legitimate, [implementer classes])
ALLOW_LIST: dict[tuple[str, str, str], tuple[str, list[str]]] = {
    ("accounts/temp_mail.py", "TempMailProvider", "grab_address"): (
        "seam: 4 providers implement it",
        ["OneSecMailProvider"],
    ),
    ("accounts/temp_mail.py", "TempMailProvider", "get_messages"): (
        "seam: 4 providers implement it",
        ["OneSecMailProvider"],
    ),
    ("accounts/temp_sms.py", "TempSmsProvider", "list_numbers"): (
        "seam: 2 providers implement it",
        ["SimcodesProvider"],
    ),
    ("accounts/temp_sms.py", "TempSmsProvider", "get_messages"): (
        "seam: 2 providers implement it",
        ["SimcodesProvider"],
    ),
    ("agents/autonomy.py", "OutreachStrategy", "evaluate"): (
        "seam: 3 strategies implement it",
        ["SilenceCheckinStrategy"],
    ),
    ("anime/transport.py", "Transport", "request"): (
        "seam: production transport implements it",
        ["_CoreHttpTransport"],
    ),
    ("connectors/_google_oauth.py", "GoogleOAuth", "_google_default_scopes"): (
        "seam: every Google connector implements it",
        ["GmailConnector"],
    ),
    ("core/decoder.py", "Decoder", "attempt"): (
        "seam: 30 decoders implement it; the 3 byte-only decoders "
        "(gzip/bz2/xz) use try_bytes and the dispatcher catches a raise "
        "per decoder, so a str-path call can never kill a run",
        ["_HexDecoder"],
    ),
    ("core/selfheal.py", "RecoveryStrategy", "attempt"): (
        "seam: 4 recovery strategies implement it",
        ["RetryStrategy"],
    ),
    ("craftlibs/ai/secrets.py", "SecretStore", "name"): (
        "seam: 3 stores implement it",
        ["MemoryStore"],
    ),
    ("craftlibs/ai/secrets.py", "SecretStore", "get"): (
        "seam: 3 stores implement it",
        ["MemoryStore"],
    ),
    ("craftlibs/ai/secrets.py", "SecretStore", "set"): (
        "seam: 3 stores implement it",
        ["MemoryStore"],
    ),
    ("craftlibs/ai/secrets.py", "SecretStore", "delete"): (
        "seam: 3 stores implement it",
        ["MemoryStore"],
    ),
    ("games/games/base.py", "MultiGame", "on_move"): (
        "seam: every game implements its own moves",
        ["PokerGame"],
    ),
    ("games/games/easy.py", "GuessSongPartyBridge", "live_tracks"): (
        "seam: default bridge over the community party store",
        ["DefaultGuessSongPartyBridge"],
    ),
    ("games/games/easy.py", "GuessSongPartyBridge", "record_scores"): (
        "seam: default bridge over the community party store",
        ["DefaultGuessSongPartyBridge"],
    ),
    ("godtier/grading.py", "_Specialist", "grade"): (
        "seam: every component specialist grades its own component",
        ["DocumentationSpecialist"],
    ),
    ("hardware/robot/serial.py", "RobotBackend", "fw"): (
        "seam: serial + loopback backends implement it",
        ["LoopbackBackend"],
    ),
    ("hardware/robot/serial.py", "RobotBackend", "battery"): (
        "seam: serial + loopback backends implement it",
        ["LoopbackBackend"],
    ),
    ("hardware/robot/serial.py", "RobotBackend", "mogo"): (
        "seam: serial + loopback backends implement it",
        ["LoopbackBackend"],
    ),
    ("hardware/robot/serial.py", "RobotBackend", "blink"): (
        "seam: serial + loopback backends implement it",
        ["LoopbackBackend"],
    ),
    ("hardware/robot/serial.py", "RobotBackend", "stop"): (
        "seam: serial + loopback backends implement it",
        ["LoopbackBackend"],
    ),
    ("integrations/home/contract.py", "HomeBackend", "subscribe"): (
        "optional capability: Wemo implements it; backends without eventing refuse by name",
        ["WemoBackend"],
    ),
    ("integrations/home/contract.py", "HomeBackend", "unsubscribe"): (
        "optional capability: Wemo implements it; backends without eventing refuse by name",
        ["WemoBackend"],
    ),
    ("integrations/home/contract.py", "HomeBackend", "subscriptions"): (
        "optional capability: Wemo implements it; backends without eventing refuse by name",
        ["WemoBackend"],
    ),
    ("integrations/home/contract.py", "HomeBackend", "subscription_events"): (
        "optional capability: Wemo implements it; backends without eventing refuse by name",
        ["WemoBackend"],
    ),
    ("llm/context_fit.py", "ContextStrategy", "apply"): (
        "seam: 5 context-fitting strategies implement it; the registry "
        "only names subclasses, never the base",
        ["Compact"],
    ),
    ("media/ace_step.py", "_BaseAdapter", "load"): (
        "seam: both music adapters implement it",
        ["_DiffusersAdapter"],
    ),
    ("media/ace_step.py", "_BaseAdapter", "unload"): (
        "seam: both music adapters implement it",
        ["_DiffusersAdapter"],
    ),
    ("media/ace_step.py", "_BaseAdapter", "render"): (
        "seam: both music adapters implement it",
        ["_DiffusersAdapter"],
    ),
    ("media/cad/commands.py", "CommandMachine", "input"): (
        "seam: all 19 command machines implement it",
        ["LineMachine"],
    ),
    ("media/cloudcam/sources.py", "FrameSource", "poll"): (
        "seam: 4 frame sources implement it",
        ["CallableSource"],
    ),
    ("media/mocap/ingest.py", "CaptureSource", "calibration"): (
        "seam: live + file sources implement it",
        ["LiveKinectSource"],
    ),
    ("media/mocap/ingest.py", "CaptureSource", "next_capture"): (
        "seam: live + file sources implement it",
        ["LiveKinectSource"],
    ),
    ("media/show/plugins.py", "ShowPlugin", "build"): (
        "seam: 5 show plugins implement it",
        ["MocapPlugin"],
    ),
    ("media/sources.py", "_JsonApiSource", "search_url"): (
        "seam: 7 keyless JSON sources implement it",
        ["ITunesSource"],
    ),
    ("media/sources.py", "_JsonApiSource", "parse"): (
        "seam: 7 keyless JSON sources implement it",
        ["ITunesSource"],
    ),
    ("media/vector/model.py", "VectorNode", "to_path"): (
        "seam: all 10 node kinds implement it; the bare node is never instantiated",
        ["RectNode"],
    ),
    ("search/base.py", "SourceAdapter", "search"): (
        "seam: 40+ search adapters implement it",
        ["BooksAdapter"],
    ),
    ("search/web.py", "WebSearchSource", "_fetch"): (
        "seam: SearXNG/DuckDuckGo + the 4 keyed sources implement it; "
        "the base is never instantiated",
        ["SearXNGWebSource"],
    ),
    ("security/checkers.py", "ServiceAdapter", "check"): (
        "seam: 4 service adapters implement it",
        ["GoogleAdapter"],
    ),
    ("security/plugins/interface.py", "WebPlugin", "login"): (
        "seam: 12 site plugins implement it",
        ["GmailPlugin"],
    ),
    ("social/chat/base.py", "ChatAdapter", "run"): (
        "seam: 8 chat adapters implement it",
        ["TelegramBotAdapter"],
    ),
    ("sync/engine.py", "SyncPeer", "fetch_since_seq"): (
        "optional capability: the engine catches the raise and falls "
        "back to fetch_since; LocalPeer + HttpSyncPeer implement it",
        ["LocalPeer"],
    ),
    ("sync/engine.py", "SyncPeer", "ping"): (
        "optional capability: the engine treats it as unsupported; "
        "LocalPeer + HttpSyncPeer implement it",
        ["LocalPeer"],
    ),
    ("ta/strategies.py", "BaseStrategy", "generate_signals"): (
        "seam: 16 strategies implement it",
        ["TrendFollow"],
    ),
    ("tools/captcha.py", "CaptchaBackend", "solve"): (
        "seam: 10 backends implement it; the registry only names "
        "implementing backends, never the base",
        ["DetectOnlyBackend"],
    ),
    ("tools/mcp_client.py", "_BaseTransport", "request"): (
        "seam: stdio + streamable-HTTP transports implement it",
        ["_StdioTransport"],
    ),
    ("tools/mcp_client.py", "_BaseTransport", "notify"): (
        "seam: stdio + streamable-HTTP transports implement it",
        ["_StdioTransport"],
    ),
}


def _is_nie_raise(node: ast.Raise) -> bool:
    exc = node.exc
    if exc is None:
        return False
    if isinstance(exc, ast.Name):
        return exc.id == "NotImplementedError"
    if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name):
        return exc.func.id == "NotImplementedError"
    return False


def _visit(
    node: ast.AST, stack: list[tuple[str, str]], path: Path, found: list[tuple[str, str, str, int]]
) -> None:
    if isinstance(node, ast.ClassDef):
        stack.append(("class", node.name))
        for child in ast.iter_child_nodes(node):
            _visit(child, stack, path, found)
        stack.pop()
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        stack.append(("func", node.name))
        for child in ast.iter_child_nodes(node):
            _visit(child, stack, path, found)
        stack.pop()
    else:
        if isinstance(node, ast.Raise) and _is_nie_raise(node):
            classes = [name for kind, name in stack if kind == "class"]
            funcs = [name for kind, name in stack if kind == "func"]
            cls = classes[-1] if classes else ""
            func = funcs[-1] if funcs else ""
            found.append((str(path.relative_to(REPO)), cls, func, node.lineno))
        for child in ast.iter_child_nodes(node):
            _visit(child, stack, path, found)


def _find_raises() -> list[tuple[str, str, str, int]]:
    """Every real raise, as (relpath, class, method, lineno)."""
    found: list[tuple[str, str, str, int]] = []
    for path_str, text in sorted(_file_texts().items()):
        path = Path(path_str)
        if "NotImplementedError" not in text:
            continue
        tree = ast.parse(text)
        # (kind, name): kind in {"class", "func"}
        _visit(tree, [], path, found)
    return found


def _file_texts() -> dict[str, str]:
    """All package sources, read once and cached for the run."""
    if not hasattr(_file_texts, "cache"):
        cache: dict[str, str] = {}
        for path in PKG.rglob("*.py"):
            cache[str(path)] = path.read_text(errors="replace")
        _file_texts.cache = cache  # type: ignore[attr-defined]
    return _file_texts.cache  # type: ignore[attr-defined]


_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _word_index() -> dict[str, set[str]]:
    """word -> files mentioning it, built in a single pass."""
    if not hasattr(_word_index, "cache"):
        index: dict[str, set[str]] = {}
        for path, text in _file_texts().items():
            for word in set(_WORD_RE.findall(text)):
                index.setdefault(word, set()).add(path)
        _word_index.cache = index  # type: ignore[attr-defined]
    return _word_index.cache  # type: ignore[attr-defined]


def _base_names(name: str) -> set[str]:
    return set(_word_index().get(name, ()))


class _ClassIndex:
    """Class -> (bases, methods), built only from files that mention the
    names being resolved, so the scan stays fast."""

    def __init__(self) -> None:
        self.classes: dict[str, list[tuple[list[str], set[str]]]] = {}
        self._parsed: set[str] = set()

    def _parse_file(self, path: str) -> None:
        if path in self._parsed:
            return
        self._parsed.add(path)
        try:
            tree = ast.parse(Path(path).read_text(errors="replace"))
        except SyntaxError:
            return
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = []
            for base in node.bases:
                if isinstance(base, ast.Name):
                    bases.append(base.id)
                elif isinstance(base, ast.Attribute):
                    bases.append(base.attr)
            methods = {
                n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            self.classes.setdefault(node.name, []).append((bases, methods))

    def resolve(self, seed_names: set[str]) -> None:
        """Parse every file mentioning a seed name, then every file
        mentioning a discovered subclass, until fixpoint."""
        wanted = set(seed_names)
        seen: set[str] = set()
        while wanted - seen:
            name = (wanted - seen).pop()
            seen.add(name)
            for path in _base_names(name):
                self._parse_file(path)
            for cls, defs in list(self.classes.items()):
                for bases, _ in defs:
                    if name in bases and cls not in wanted:
                        wanted.add(cls)

    def subclasses_implementing(self, base: str, method: str) -> list[str]:
        found: list[str] = []
        frontier = [base]
        seen = {base}
        while frontier:
            cur = frontier.pop()
            for cls, defs in self.classes.items():
                for bases, methods in defs:
                    if cur in bases and cls not in seen:
                        seen.add(cls)
                        frontier.append(cls)
                        if method in methods:
                            found.append(cls)
        return sorted(set(found))


class TestNotImplementedErrorGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raises = _find_raises()

    def test_every_raise_is_allow_listed(self):
        unknown = [
            r for r in self.raises if (r[0].removeprefix("nomorals/"), r[1], r[2]) not in ALLOW_LIST
        ]
        self.assertEqual(
            unknown,
            [],
            "new raise NotImplementedError in a live (non-abstract) path "
            "without an allow-list entry — implement it, or add an entry "
            "recording why it is a legitimate seam with a real subclass "
            f"implementer: {unknown}",
        )

    def test_allow_list_has_no_stale_entries(self):
        present = {(r[0].removeprefix("nomorals/"), r[1], r[2]) for r in self.raises}
        stale = sorted(set(ALLOW_LIST) - present)
        self.assertEqual(
            stale,
            [],
            "allow-list entries whose raise is gone — the seam was "
            f"implemented or removed; drop the stale entry: {stale}",
        )

    def test_every_seam_still_has_a_live_implementer(self):
        index = _ClassIndex()
        index.resolve({cls for (_, cls, _) in ALLOW_LIST})
        missing: list[str] = []
        for (relpath, cls, method), (why, witnesses) in ALLOW_LIST.items():
            impl = index.subclasses_implementing(cls, method)
            if not impl:
                missing.append(
                    f"{relpath} {cls}.{method}: no subclass implements it any more ({why})"
                )
                continue
            gone = [w for w in witnesses if w not in impl]
            if gone:
                missing.append(
                    f"{relpath} {cls}.{method}: named witness "
                    f"{gone} no longer implements it (live: {impl})"
                )
        self.assertEqual(
            missing,
            [],
            f"abstract seam without a live implementer is a hole, not a seam: {missing}",
        )

    def test_docstring_mentions_do_not_count(self):
        # evolution.py:781 only *mentions* NotImplementedError in prose;
        # an AST scan must not flag it.
        hits = [r for r in self.raises if r[0].endswith("agents/evolution.py")]
        self.assertEqual(hits, [])

    def test_cleaners_expand_numbers_has_no_raise(self):
        hits = [r for r in self.raises if r[0].endswith("voice/vits/text/cleaners.py")]
        self.assertEqual(
            hits,
            [],
            f"expand_numbers must stay implemented (slice 10 hole fix); a raise reappeared: {hits}",
        )


if __name__ == "__main__":
    unittest.main()
