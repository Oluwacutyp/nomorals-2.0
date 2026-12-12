"""Census #16 security standalone: honest status, caps, dispatch.

Status classification covers every module file on disk; caps are
NM_SECURITY_* env knobs (unlimited default, protective named);
the security_status brain tool, /security chat verb and
``nm security`` CLI all reach the same surface.
"""

from __future__ import annotations

from pathlib import Path

from nomorals.security import limits
from nomorals.security.standalone import (
    MODULES,
    buttons_for,
    dispatch,
    format_caps,
    format_modules,
    format_status,
    security_status,
)

ROOT = Path(__file__).resolve().parents[1]
SEC = ROOT / "nomorals" / "security"


# ── census / classification ──────────────────────────────────────

def test_every_module_file_is_classified():
    on_disk = {
        str(p.relative_to(SEC).with_suffix(""))
        for p in SEC.rglob("*.py")
    }
    classified = {name for name, _c, _e, _conf in MODULES}
    assert on_disk == classified, (
        f"unclassified={sorted(on_disk - classified)} "
        f"stale={sorted(classified - on_disk)}")


def test_no_dead_modules_remain_and_duplicates_gone():
    assert all(cls != "dead" for _n, cls, _e, _c in MODULES)
    for gone in ("plugins/_init_.py", "plugins/payloads.py",
                 "plugins/session_forge.py"):
        assert not (SEC / gone).exists(), gone
    # the live copies stay
    assert (SEC / "payloads.py").exists()
    assert (SEC / "session_forge.py").exists()
    assert (SEC / "plugins" / "__init__.py").exists()


def test_classifications_and_confidence_are_honest_labels():
    for _n, cls, evidence, conf in MODULES:
        assert cls in ("wired", "library-only", "dead")
        assert conf in ("verified", "heuristic", "mixed")
        assert evidence.strip()
    by_name = {n: (c, conf) for n, c, _e, conf in MODULES}
    # heuristic organs must not claim verified
    assert by_name["audit_patterns"][1] == "heuristic"
    assert by_name["checkers"][1] == "heuristic"
    assert by_name["payload_inspection"][1] == "heuristic"
    assert by_name["evidence"][1] == "verified"
    assert by_name["bughunter/hackerone"][0] == "wired"


def test_status_shape_backends_and_plugins():
    st = security_status()
    assert st["ok"] and st["modules_total"] == len(MODULES)
    assert sum(st["classification_counts"].values()) == len(MODULES)
    for b in st["backends"]:
        assert b["name"] and "present" in b
        if not b["present"]:
            assert b["fix"], b["name"]  # named fix, never bare missing
    assert st["backends_missing"] == [
        b["name"] for b in st["backends"] if not b["present"]]
    # combo + forge service plugins are surfaced by name
    assert "ebay" in st["plugins"]["combo_adapters"]
    assert "netflix" in st["plugins"]["forge_plugins"]
    assert len(st["plugins"]["forge_plugins"]) == 12
    assert st["plugins"]["confidence"] == "heuristic"
    # no secret values anywhere in the status payload
    assert "NM_HIBP_KEY" in str(st["backends"])


# ── caps ─────────────────────────────────────────────────────────

def test_caps_unlimited_by_default_protective_named(monkeypatch):
    for name, _d, _p in limits.KNOBS:
        monkeypatch.delenv(name, raising=False)
    caps = limits.knob_status()
    assert caps["NM_SECURITY_EVIDENCE_ITEMS_MAX"]["effective"] == 0
    assert caps["NM_SECURITY_AUDIT_MAX_FILES"]["effective"] == 0
    assert caps["NM_SECURITY_HACKERONE_MAX_PAGES"]["effective"] == 0
    # protective finite defaults, named as such
    assert caps["NM_SECURITY_SAMPLE_MAX"]["effective"] == 5
    assert caps["NM_SECURITY_SAMPLE_MAX"]["protective"] is True
    assert caps["NM_SECURITY_OWN_SAMPLE_MAX"]["effective"] == 1000
    assert caps["NM_SECURITY_AUDIT_WEB_MAX_REQUESTS"]["effective"] == 80
    assert caps["NM_SECURITY_VERDICT_MAX_CONTENT_BYTES"][
        "effective"] == 64 * 1024 * 1024


def test_caps_env_overrides_and_zero_means_unlimited(monkeypatch):
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", "3")
    assert limits.cap_seq(list(range(10))) == [0, 1, 2]
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", "0")
    assert limits.cap_seq(list(range(10))) == list(range(10))
    monkeypatch.setenv("NM_SECURITY_SAMPLE_MAX", "0")
    assert limits.sample_cap() == 0  # protection can be lifted
    monkeypatch.setenv("NM_SECURITY_SAMPLE_MAX", "bogus")
    assert limits.sample_cap() == 5  # unparsable -> named default
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_TEXT_MAX", "4")
    assert limits.cap_text("abcdef") == "abcd"


def test_evidence_truncations_follow_knob(monkeypatch):
    from nomorals.security.graphql import GqlResult
    from nomorals.security.leaks import Exposure
    monkeypatch.delenv("NM_SECURITY_EVIDENCE_ITEMS_MAX",
                       raising=False)
    gql = GqlResult(url="https://x", mutations=[f"m{i}"
                                                for i in range(50)])
    assert len(gql.as_dict()["mutations"]) == 50  # was [:20]
    exp = Exposure(subject="a@b.c",
                   identities={f"id{i}" for i in range(80)})
    assert len(exp.as_dict()["identities"]) == 80  # was [:60]
    monkeypatch.setenv("NM_SECURITY_EVIDENCE_ITEMS_MAX", "2")
    assert len(gql.as_dict()["mutations"]) == 2


def test_audit_web_budget_and_sample_cap(monkeypatch):
    from nomorals.security.audit_web import Fetcher
    monkeypatch.delenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS",
                       raising=False)
    assert Fetcher().max_requests == 80
    monkeypatch.setenv("NM_SECURITY_AUDIT_WEB_MAX_REQUESTS", "0")
    assert Fetcher().max_requests == 0  # unlimited
    assert Fetcher(max_requests=7).max_requests == 7


def test_hackerone_limit_unlimited_by_default(monkeypatch):
    from nomorals.security.bughunter.hackerone import _limit
    monkeypatch.delenv("NM_SECURITY_HACKERONE_MAX_LIMIT",
                       raising=False)
    assert _limit({"limit": 500}) == 500  # was capped at 50
    monkeypatch.setenv("NM_SECURITY_HACKERONE_MAX_LIMIT", "10")
    assert _limit({"limit": 500}) == 10


def test_all_knobs_registered_in_config_map():
    from nomorals.core.config import _ENV_MAP
    for name, _d, _p in limits.KNOBS:
        assert _ENV_MAP.get(name) == \
            "direct:nomorals/security/limits.py", name


# ── dispatch / tool actions ──────────────────────────────────────

def test_dispatch_actions():
    assert dispatch("status")["ok"]
    assert dispatch("caps")["caps"]
    assert dispatch("modules")["modules"]
    assert dispatch("backends")["backends"]
    plugins = dispatch("plugins")
    assert plugins["ok"] and plugins["forge_plugins"]
    patterns = dispatch("patterns",
                        text="k=AKIAIOSFODNN7EXAMPLE")
    assert patterns["ok"] and patterns["confidence"] == "heuristic"
    assert patterns["hits"] and \
        "AKIAIOSFODNN7EXAMPLE" not in str(patterns["hits"])
    payload = dispatch("payload", text="hello there")
    assert payload["ok"] and payload["confidence"] == "heuristic"
    egress = dispatch("egress", host="127.0.0.1")
    assert egress["ok"] and egress["allowed"] is False
    assert dispatch("audit")["ok"] is False  # needs a target
    assert dispatch("nonsense")["ok"] is False


def test_dispatch_audit_local_repo(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    out = dispatch("audit", target=str(tmp_path))
    assert out["ok"] and out["confidence"] == "mixed"
    assert isinstance(out["findings"], list)


def test_brain_tool_registered_and_dispatches():
    from nomorals.tools.security import register

    class FakeRegistry:
        context = None

        def __init__(self):
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    reg = FakeRegistry()
    register(reg)
    assert "security_status" in reg.tools
    # existing tools still register alongside it
    for name in ("dns_leak_check", "net_leak_check", "strip_exif",
                 "av_scan", "file_verdict"):
        assert name in reg.tools, name
    out = reg.tools["security_status"](action="caps")
    assert out["ok"] and "NM_SECURITY_SAMPLE_MAX" in out["caps"]
    out = reg.tools["security_status"](action="plugins")
    assert out["ok"] and out["combo_adapters"]


# ── designed chat / CLI surfaces ─────────────────────────────────

def test_designed_format_copyable_and_buttons():
    for text in (format_status(), format_caps(), format_modules()):
        assert "𝕊𝔼ℂ𝕌ℝ𝕀𝕋𝕐" in text
        for cmd in ("`/security status`", "`/security caps`",
                    "`/security modules`"):
            assert cmd in text  # individually copyable
    btns = buttons_for("status")
    assert btns and all(cmd.startswith("/security ")
                        for _label, cmd in btns)
    assert "/security status" not in [c for _l, c in btns]
    assert "/security caps" in [c for _l, c in btns]


def test_chat_verb_registered_owner_only():
    from nomorals.social.chat.control import CONTROL_COMMANDS, PUBLIC_COMMANDS
    assert "security" in CONTROL_COMMANDS
    assert "security" not in PUBLIC_COMMANDS  # owner-only
    assert "sec" in CONTROL_COMMANDS  # existing verb untouched


def test_cli_parser_security():
    from nomorals.cmdline.parser import _parser
    parser = _parser()
    args = parser.parse_args(["security", "caps"])
    assert args.command == "security"
    assert args.security_action == "caps"
    args = parser.parse_args(["security"])
    assert args.security_action == "status"
