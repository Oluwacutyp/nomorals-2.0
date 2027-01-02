"""Devon web pairing-account deep-link coherence.

Before: views deep-linked (#/pair) and browser
session cards did, but a pairing account card did
not — no Copy pairing link in either UI, and a
pasted #/pair/account/<platform>~<label> dropped
the extra segments as junk. No link could reopen
Pairing on the same account card.

After: the selected account lives in the hash as
#/pair/account/<platform>~<label>, composed
before any settings segment; each labelled card
carries Copy pairing link (origin + pathname +
hash, query string dropped), loading highlights/
scrolls to the card, names it missing when gone
and ambiguous when platform+label is shared.
Only platform + owner-chosen label ever ride the
link — never the number, identity, account id,
pairing code, login code or any credential — so
unlabelled, phone-shaped or credential-shaped
labels get no link. Junk/duplicate segments are
dropped and named, never echoed. The console has
no Pairing view, so a pairing link there is named
and dropped, preserving chat state. Identical
pure logic both UIs; no server change. Landed
not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
INDEX = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class PairDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "pair-deeplink"),
            _extract(CONSOLE, "pair-deeplink")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {platform: pairDeepLinkPlatform," +
    " label: pairDeepLinkCleanLabel," +
    " key: pairDeepLinkKey," +
    " cleanKey: pairDeepLinkCleanKey," +
    " decode: pairDeepLinkDecode," +
    " match: pairDeepLinkMatch," +
    " parse: pairDeepLinkParse," +
    " segment: pairDeepLinkSegment," +
    " hash: pairDeepLinkHash," +
    " url: pairDeepLinkUrl," +
    " feedback: pairDeepLinkFeedback," +
    " invalid: pairDeepLinkInvalidText," +
    " missing: pairDeepLinkMissingText," +
    " ambiguous: pairDeepLinkAmbiguousText," +
    " consoleText: pairDeepLinkConsoleText};");
  const p = fn();
  const accounts = [
    {platform: "whatsapp", label: "personal",
     identity: "2348012345678", id: "wa-1",
     pairing_code: {code: "ABCD-EFGH"}},
    {platform: "telegram", label: "personal",
     identity: "2348099999999", id: "tg-1"},
    {platform: "whatsapp", label: "",
     identity: "2348077777777", id: "wa-2"}];
  return {
    platformOk: p.platform(" WhatsApp "),
    platformBad: p.platform("signal"),
    platformType: p.platform(null),
    labelPlain: p.label(" personal "),
    labelPhone: p.label("2348012345678"),
    labelPhoneFmt: p.label("+234 801 234 5678"),
    labelCred: p.label("token=<redacted>"),
    labelPairCode: p.label("pairing code=ABCD"),
    labelUrl: p.label("https://example.com"),
    labelSlash: p.label("a/b"),
    labelTilde: p.label("a~b"),
    labelLong: p.label("x".repeat(81)),
    labelType: p.label(null),
    keyWa: p.key(accounts[0]),
    keyUnlabelled: p.key(accounts[2]),
    keyPhoneLabel: p.key({platform: "whatsapp",
      label: "2348012345678"}),
    keyBadPlatform: p.key({platform: "signal",
      label: "personal"}),
    keyType: p.key(null),
    cleanKeyOk: p.cleanKey("telegram~personal"),
    cleanKeyNoTilde: p.cleanKey("personal"),
    cleanKeyCred: p.cleanKey(
      "whatsapp~token=<redacted>"),
    decodeSpace: p.decode("whatsapp~my%20line"),
    decodeBad: p.decode("%E0%A4%A"),
    decodeCred: p.decode(
      "whatsapp~token%3Dabc"),
    matchWa: p.match(accounts, "whatsapp~personal"),
    matchTg: p.match(accounts, "telegram~personal"),
    matchAmbiguous: p.match(
      [accounts[0], accounts[0]],
      "whatsapp~personal"),
    matchMissing: p.match(accounts, "whatsapp~gone"),
    matchType: p.match(null, "whatsapp~personal"),
    parsePair: p.parse(
      "#/pair/account/whatsapp~personal"),
    parseSettings: p.parse(
      "#/pair/account/telegram~personal" +
      "/settings/token"),
    parseChat: p.parse(
      "#/chat/account/whatsapp~personal"),
    parseDup: p.parse(
      "#/pair/account/whatsapp~personal" +
      "/account/telegram~personal"),
    parseCred: p.parse(
      "#/pair/account/whatsapp~token%3Dabc"),
    parsePhone: p.parse(
      "#/pair/account/whatsapp~2348012345678"),
    parseMissing: p.parse("#/pair/account"),
    parseNone: p.parse("#/pair"),
    parseType: p.parse(null),
    segmentOk: p.segment("whatsapp~my line"),
    segmentCred: p.segment("whatsapp~token=<redacted>"),
    hashPair: p.hash("#/pair", "whatsapp~personal"),
    hashSettings: p.hash(
      "#/pair/settings/token", "telegram~personal"),
    hashReplace: p.hash(
      "#/pair/account/whatsapp~personal",
      "telegram~personal"),
    hashClear: p.hash(
      "#/pair/account/whatsapp~personal" +
      "/settings/mode", ""),
    hashChat: p.hash("#/chat", "whatsapp~personal"),
    hashJunkBase: p.hash("#/bogus",
      "whatsapp~personal"),
    hashCredBase: p.hash(
      "#/pair?token=<redacted>", "whatsapp~personal"),
    urlFull: p.url("https://devon.example", "/",
      "#/pair", "whatsapp~personal"),
    urlQuery: p.url("https://devon.example",
      "/?token=<redacted>", "#/pair",
      "whatsapp~personal"),
    urlBadOrigin: p.url("null", "/",
      "#/pair", "whatsapp~personal"),
    feedbackOk: p.feedback(true),
    feedbackBad: p.feedback(false),
    invalid: p.invalid(),
    missing: p.missing(),
    ambiguous: p.ambiguous(),
    consoleText: p.consoleText()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["platformOk"], "whatsapp")
        self.assertEqual(r["platformBad"], "")
        self.assertEqual(r["platformType"], "")
        self.assertEqual(r["labelPlain"], "personal")
        self.assertEqual(r["labelPhone"], "")
        self.assertEqual(r["labelPhoneFmt"], "")
        self.assertEqual(r["labelCred"], "")
        self.assertEqual(r["labelPairCode"], "")
        self.assertEqual(r["labelUrl"], "")
        self.assertEqual(r["labelSlash"], "")
        self.assertEqual(r["labelTilde"], "")
        self.assertEqual(r["labelLong"], "")
        self.assertEqual(r["labelType"], "")
        self.assertEqual(r["keyWa"],
                         "whatsapp~personal")
        self.assertEqual(r["keyUnlabelled"], "")
        self.assertEqual(r["keyPhoneLabel"], "")
        self.assertEqual(r["keyBadPlatform"], "")
        self.assertEqual(r["keyType"], "")
        self.assertEqual(r["cleanKeyOk"],
                         "telegram~personal")
        self.assertEqual(r["cleanKeyNoTilde"], "")
        self.assertEqual(r["cleanKeyCred"], "")
        self.assertEqual(r["decodeSpace"],
                         "whatsapp~my line")
        self.assertEqual(r["decodeBad"], "")
        self.assertEqual(r["decodeCred"], "")
        self.assertEqual(r["matchWa"], 0)
        self.assertEqual(r["matchTg"], 1)
        self.assertEqual(r["matchAmbiguous"], -2)
        self.assertEqual(r["matchMissing"], -1)
        self.assertEqual(r["matchType"], -1)
        self.assertEqual(r["parsePair"]["account"],
                         "whatsapp~personal")
        self.assertEqual(r["parsePair"]["dropped"], 0)
        self.assertEqual(
            r["parseSettings"]["account"],
            "telegram~personal")
        self.assertEqual(
            r["parseSettings"]["dropped"], 0)
        self.assertEqual(r["parseChat"]["account"], "")
        self.assertTrue(r["parseChat"]["pairDropped"])
        self.assertEqual(r["parseDup"]["account"],
                         "whatsapp~personal")
        self.assertTrue(r["parseDup"]["pairDropped"])
        self.assertEqual(r["parseCred"]["account"], "")
        self.assertTrue(r["parseCred"]["pairDropped"])
        self.assertEqual(r["parsePhone"]["account"], "")
        self.assertTrue(r["parsePhone"]["pairDropped"])
        self.assertTrue(
            r["parseMissing"]["pairDropped"])
        self.assertEqual(r["parseNone"]["account"], "")
        self.assertFalse(r["parseNone"]["pairDropped"])
        self.assertEqual(r["parseType"]["account"], "")
        self.assertEqual(
            r["segmentOk"],
            "/account/whatsapp~my%20line")
        self.assertEqual(r["segmentCred"], "")
        self.assertEqual(
            r["hashPair"],
            "#/pair/account/whatsapp~personal")
        self.assertEqual(
            r["hashSettings"],
            "#/pair/account/telegram~personal"
            "/settings/token")
        self.assertEqual(
            r["hashReplace"],
            "#/pair/account/telegram~personal")
        self.assertEqual(r["hashClear"],
                         "#/pair/settings/mode")
        self.assertEqual(r["hashChat"], "#/chat")
        self.assertEqual(
            r["hashJunkBase"],
            "#/pair/account/whatsapp~personal")
        self.assertEqual(
            r["hashCredBase"],
            "#/pair/account/whatsapp~personal")
        self.assertNotIn("abc", r["hashCredBase"])
        self.assertEqual(
            r["urlFull"],
            "https://devon.example"
            "/#/pair/account/whatsapp~personal")
        self.assertEqual(
            r["urlQuery"],
            "https://devon.example"
            "/#/pair/account/whatsapp~personal")
        self.assertNotIn("abc", r["urlQuery"])
        self.assertEqual(
            r["urlBadOrigin"],
            "/#/pair/account/whatsapp~personal")
        self.assertEqual(r["feedbackOk"],
                         "Pairing link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])
        self.assertIn("not in the", r["missing"])
        self.assertIn("neither", r["ambiguous"])
        self.assertIn("only has Chat",
                      r["consoleText"])
        self.assertIn("/pair", r["consoleText"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "pairDeepLinkParse(location.hash",
                source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
            # Existing parsers skip the account pair.
            self.assertIn(
                'parts[i] === "account"', source)
        # Vercel: route applies the account, cards
        # highlight/missing/ambiguous/Copy pairing
        # link, base hash composes account before
        # settings.
        self.assertIn("pairDeepLinkAccount", JS)
        self.assertIn("pairDeepLinkPending", JS)
        self.assertIn("pairDeepLinkMatch(", JS)
        self.assertIn("pairDeepLinkMissingText()",
                      JS)
        self.assertIn("pairDeepLinkAmbiguousText()",
                      JS)
        self.assertIn("pairDeepLinkInvalidText()",
                      JS)
        self.assertIn('"Copy pairing link"', JS)
        self.assertIn("pairDeepLinkUrl(", JS)
        self.assertIn("Copy pairing link", INDEX)
        self.assertIn(".account-card.linked", CSS)
        # Console names/drops the link.
        self.assertIn("pairDeepLinkConsoleText()",
                      CONSOLE)


if __name__ == "__main__":
    unittest.main()
