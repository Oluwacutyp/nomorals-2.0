// nomorals.tool/1 helper (Node/TS-family): tool "scan_text" with
// args {text} -> same semantics as nomorals/polyglot/hotpath.py.
// BigInt for exact u64 FNV-1a parity with Python/C.
import { readFileSync } from "node:fs";
const MASK = (1n << 64n) - 1n, OFF = 1469598103934665603n, PRIME = 1099511628211n;
const line = readFileSync(0, "utf8").split("\n").find((l) => l.trim());
let req;
try { req = JSON.parse(line); } catch { process.exit(2); }
const reply = (obj) => console.log(JSON.stringify({ contract: "nomorals.tool/1", id: req.id, impl: { language: "javascript", name: "polyglot-scan" }, ...obj }));
if (req.contract !== "nomorals.tool/1" || req.tool !== "scan_text") {
  reply({ ok: false, error: { code: "unknown_tool", message: String(req.tool) } });
} else {
  const data = Buffer.from(req.args?.text ?? "", "utf8");
  const tokens = data.toString("latin1").match(/[A-Za-z0-9_]+/g) ?? [];
  const hashes = tokens.map((t) => {
    let h = OFF;
    for (const b of Buffer.from(t.toLowerCase(), "latin1")) h = ((h ^ BigInt(b)) * PRIME) & MASK;
    return h;
  });
  const lines = (data.toString("latin1").match(/\n/g) ?? []).length +
    (data.length && data[data.length - 1] !== 10 ? 1 : 0);
  reply({ ok: true, result: {
    tokens: tokens.length,
    unique_tokens: new Set(hashes.map((h) => (h === 0n ? 1n : h).toString())).size,
    checksum: hashes.reduce((a, h) => (a + h) & MASK, 0n).toString(),
    lines, nbytes: data.length,
    max_token_len: Math.max(0, ...tokens.map((t) => t.length)),
  }});
}
