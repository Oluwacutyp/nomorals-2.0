"""Wave 76 — WhatsApp Node bridge Baileys currency (6.7.24 -> 7.3.0).

Static legs always run: the exact pin, engines, lockfile
resolution, and the source shapes the upgrade changed
(server-confirmed pairing via upstream requestPairingCode,
biz node via getBizNodeForMessage with the product_list list
type, handshake baileys/node versions, no buttonsMessage).

The node fake leg runs only when bridge/node_modules is
installed: it imports the bridge module (main-guarded, so no
listener/socket), constructs interactive/list payloads through
the bridge's own builders against the installed Baileys, and
asserts the interactiveMessage native_flow shape, the <biz>
node shape, native StickerMessage field 26, and that no
buttonsMessage is produced.  No network, no credentials.
"""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "bridge"


class TestPinAndLock(unittest.TestCase):
    def test_exact_pin_and_engines(self):
        pkg = json.loads((BRIDGE / "package.json").read_text())
        self.assertEqual(
            pkg["dependencies"]["@whiskeysockets/baileys"], "7.3.1")
        self.assertEqual(pkg["engines"]["node"], ">=20")

    def test_lockfile_resolves_pin(self):
        lock = json.loads((BRIDGE / "package-lock.json").read_text())
        entry = lock["packages"]["node_modules/@whiskeysockets/baileys"]
        self.assertEqual(entry["version"], "7.3.1")
        self.assertEqual(entry["engines"]["node"], ">=20.0.0")


class TestSourceShapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = (BRIDGE / "whatsapp-bridge.mjs").read_text()
        cls.wave26 = (BRIDGE / "whatsapp-wave26.mjs").read_text()
        cls.sound = (BRIDGE / "whatsapp-sound-sticker.mjs").read_text()

    def test_no_buttons_message_construction(self):
        for name in ("whatsapp-bridge.mjs", "whatsapp-wave26.mjs",
                     "whatsapp-groups.mjs",
                     "whatsapp-groups-admin.mjs",
                     "whatsapp-sound-sticker.mjs"):
            src = (BRIDGE / name).read_text()
            self.assertNotIn("buttonsMessage:", src, name)
            self.assertNotIn("ButtonsMessage.create", src, name)

    def test_pairing_uses_upstream_confirmed_flow(self):
        self.assertIn("wa.requestPairingCode(PAIRING_NUMBER)",
                      self.node)
        # The hand-rolled companion_hello is gone.
        self.assertNotIn("tag: 'link_code_companion_reg'", self.node)
        self.assertNotIn("printQRInTerminal: false", self.node)

    def test_biz_node_shape(self):
        self.assertIn("getBizNodeForMessage", self.node)
        self.assertIn("type: 'product_list'", self.node)
        self.assertNotIn("type: 'single_select'", self.node)

    def test_handshake_reports_versions(self):
        self.assertIn("baileys_version: baileysVersion", self.node)
        self.assertIn("node_version: process.version", self.node)
        self.assertIn("'@whiskeysockets', 'baileys', 'package.json'",
                      self.node)

    def test_proto_gates_probe_not_fields_array_only(self):
        # protococktail types carry no fieldsArray; the gate
        # must fall through to the encode probe.
        self.assertIn("Type.encode(probe).finish().length > 0",
                      self.wave26)

    def test_sound_sticker_native_probe(self):
        self.assertIn("stickerAudioNative", self.sound)
        self.assertIn("if (stickerAudioNative(proto)) return true;",
                      self.sound)


NODE_LEG = r"""
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
// Import smoke: every bridge module resolves against the
// installed Baileys.  whatsapp-bridge.mjs is main-guarded, so
// importing it opens no listener and no WhatsApp socket.
const bridge = await import('./whatsapp-bridge.mjs');
await import('./whatsapp-groups.mjs');
await import('./whatsapp-groups-admin.mjs');
const wave26 = await import('./whatsapp-wave26.mjs');
const sound = await import('./whatsapp-sound-sticker.mjs');
const baileys = await import('@whiskeysockets/baileys');
const { proto } = baileys;

// Installed version is the pin, and the handshake says so.
const installed = JSON.parse(fs.readFileSync(path.join(
  here, 'node_modules', '@whiskeysockets', 'baileys',
  'package.json'), 'utf8')).version;
assert.equal(installed, '7.3.1');
const build = bridge.bridgeBuildBlock();
assert.equal(build.baileys_version, installed);
assert.equal(build.node_version, process.version);

// Interactive payload through the bridge's own builder:
// interactiveMessage with native_flow quick_reply buttons,
// never a buttonsMessage.
const interactive = bridge.buildInteractive(
  'Pick one', [['Yes', 'yes'], ['No', 'no']]);
const content = { interactiveMessage: interactive };
assert.equal(content.buttonsMessage, undefined);
const flow = interactive.nativeFlowMessage;
assert.ok(flow, 'nativeFlowMessage present');
assert.equal(flow.buttons.length, 2);
assert.equal(flow.buttons[0].name, 'quick_reply');
assert.deepEqual(
  JSON.parse(flow.buttons[0].buttonParamsJson),
  { id: 'yes', display_text: 'Yes' });
// The whole content encodes under the 7.3.0 proto.
const encoded = proto.Message.encode(
  proto.Message.create(content)).finish();
assert.ok(encoded.length > 0);

// <biz> node beside it: native_flow v=9 name=mixed, plus the
// bot node in private chats only.
const nodes = bridge.bizNodesFor('123@s.whatsapp.net', content);
assert.equal(nodes[0].tag, 'biz');
assert.equal(nodes[0].content[0].tag, 'interactive');
assert.equal(nodes[0].content[0].attrs.type, 'native_flow');
assert.equal(nodes[0].content[0].attrs.v, '1');
assert.equal(nodes[0].content[0].content[0].tag, 'native_flow');
assert.equal(nodes[0].content[0].content[0].attrs.v, '9');
assert.equal(nodes[0].content[0].content[0].attrs.name, 'mixed');
assert.equal(nodes[1].tag, 'bot');
const groupNodes = bridge.bizNodesFor('123@g.us', content);
assert.equal(groupNodes.length, 1);

// List form: biz > list[type=product_list v=2] (7.3.0's
// correction; single_select is not delivered).
const list = bridge.buildListMessage(
  'Choose', [['One', '1']], 'Actions 1/1');
const listNodes = bridge.bizNodesFor(
  '123@g.us', { listMessage: list });
assert.equal(listNodes[0].content[0].tag, 'list');
assert.equal(listNodes[0].content[0].attrs.type, 'product_list');
assert.equal(listNodes[0].content[0].attrs.v, '2');

// Authored native-flow builder (CTA) also stays interactive.
const cta = bridge.buildNativeFlow('Open', [
  ['cta_url', { display_text: 'Site', url: 'https://x.example',
                merchant_url: 'https://x.example' }],
]);
assert.equal(cta.nativeFlowMessage.buttons[0].name, 'cta_url');

// Sound stickers: field 26 is native in 7.3.0, install is a
// no-op probe, and encode emits the field exactly once.
assert.equal(sound.stickerAudioNative(proto), true);
assert.equal(sound.installStickerAudioPatch(proto), true);
assert.equal(
  proto.Message.StickerMessage.__soundStickerPatched,
  undefined);
const stickerBytes = proto.Message.StickerMessage.encode(
  proto.Message.StickerMessage.create({
    audioMessage: { url: 'probe' },
  })).finish();
const back = proto.Message.StickerMessage.decode(stickerBytes);
assert.equal(back.audioMessage.url, 'probe');

// Wave-26 proto gates see the fields protococktail carries
// (no fieldsArray metadata in 7.3.0).
assert.equal(wave26.protoMessageHasField(
  proto, 'associatedChildMessage'), true);
assert.equal(wave26.protoMessageHasField(
  proto, 'requestPaymentMessage'), true);
assert.equal(wave26.protoMessageHasField(
  proto, 'noSuchFieldXYZ'), false);
// chatThemeSetting is native on ProtocolMessage in 7.3.0:
// the chat_theme verb's gate now passes instead of refusing.
assert.equal(wave26.protoProtocolMessageHasField(
  proto, 'chatThemeSetting'), true);

// Disconnect codes the reconnect policy table keys on.
const DR = baileys.DisconnectReason;
assert.deepEqual(
  [DR.loggedOut, DR.forbidden, DR.timedOut,
   DR.multideviceMismatch, DR.connectionClosed,
   DR.connectionReplaced, DR.badSession,
   DR.unavailableService, DR.restartRequired],
  [401, 403, 408, 411, 428, 440, 500, 503, 515]);

// Contact shape (7.3.1): GroupParticipant = Contact
// {id, lid?, phoneNumber?} — no .jid.  A LID-addressed
// participant must surface its phoneNumber form, and
// group admins/owner likewise (ownerPn), through the real
// group command handlers with a fake socket.
const { default: registerGroups } =
  await import('./whatsapp-groups.mjs');
const fakeMeta = {
  id: '120363@g.us', subject: 'LID group', size: 2,
  owner: '999@lid', ownerPn: '234801@s.whatsapp.net',
  participants: [
    { id: '111@lid', lid: '111@lid',
      phoneNumber: '234802@s.whatsapp.net', admin: 'admin' },
    { id: '222@lid', lid: '222@lid' },
  ],
};
const replies = [];
const handleGroups = registerGroups({
  getSocket: () => ({ groupMetadata: async () => fakeMeta }),
  reply: (sock, id, payload) => replies.push(payload),
  log: () => {},
});
await handleGroups(null,
  { id: 'r1', cmd: 'group_participants', chat: '120363@g.us' });
assert.equal(replies[0].participants[0].jid,
  '234802@s.whatsapp.net');
assert.equal(replies[0].participants[0].role, 'admin');
assert.equal(replies[0].participants[1].jid, '222@lid');
await handleGroups(null,
  { id: 'r2', cmd: 'group_info', chat: '120363@g.us' });
assert.deepEqual(replies[1].group.admins,
  ['234802@s.whatsapp.net']);
assert.equal(replies[1].group.owner, '234801@s.whatsapp.net');

console.log('wave76 node leg ok');
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
@unittest.skipUnless(
    (BRIDGE / "node_modules" / "@whiskeysockets" / "baileys"
     ).is_dir(),
    "bridge/node_modules not installed")
class TestNodeFakeLeg(unittest.TestCase):
    def test_builders_against_installed_baileys(self):
        leg = BRIDGE / ".wave76-leg.mjs"
        leg.write_text(NODE_LEG)
        try:
            out = subprocess.run(
                ["node", str(leg)], cwd=BRIDGE,
                capture_output=True, text=True, timeout=60)
        finally:
            leg.unlink(missing_ok=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("wave76 node leg ok", out.stdout)

    def test_node_check_all_bridge_sources(self):
        for src in sorted(BRIDGE.glob("*.mjs")):
            out = subprocess.run(
                ["node", "--check", str(src)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(
                out.returncode, 0, f"{src.name}: {out.stderr}")


if __name__ == "__main__":
    unittest.main()
