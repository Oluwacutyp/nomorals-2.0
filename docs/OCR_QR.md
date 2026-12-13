# OCR + QR in chat — `/ocr` and `/qr`

Two makers-round utilities, both local and keyless. `/ocr` is new in
this lane; `/qr` (both directions) already existed and is documented
here so the pair lives in one place. `/qr` read gained an OpenCV
fallback rung in this lane (it used to be pyzbar-only).

## `/ocr` — read the text out of a photo

Reply to a photo with `/ocr`, or send a photo with `/ocr` as its
caption. The reply is the transcription itself, plain text —
WhatsApp renders no HTML and the text is the deliverable.

```
/ocr
/ocr fra
```

- An optional tail names a tesseract language code (`eng` default,
  e.g. `/ocr fra` for French, `/ocr deu` for German). Anything else
  after `/ocr` is a usage line, not a guess.
- The transcription is verbatim — never "cleaned up" by heuristics.
  A low-confidence read (mean word confidence under 50) carries a
  one-line warning to double-check the words.
- Long transcriptions are capped at 4,000 characters with the total
  named, so a dense page doesn't flood the chat.
- No readable text is an honest line ("no readable text in that
  picture — … a sharper, straighter shot reads better"), never an
  invented transcription.

### How it works

`_makers_ocr` (`nomorals/agents/partner/runtime_makers.py`) resolves
the photo the same way `/qr read` and `/removebg` do (the message's
own attachment, then the replied message's bytes), then
`MakerService.ocr` → `makers.ocr_image` → `vision.native.ocr_text`
— the tesseract binary, run once with TSV output. No model, no
network, no key. The brain already had this capability as the
`vision_read_text` tool (native-first); `/ocr` is the chat verb for
it, so no new brain tool was added.

### Dependencies — the honest seam

OCR needs the **tesseract binary** on the box:

| Box | Install |
|---|---|
| Debian / Ubuntu | `apt install tesseract-ocr` |
| Termux (Android) | `pkg install tesseract` |
| Anywhere else | set `NM_OCR_BINARY` to the binary's path |

Without it, `/ocr` answers with the install line verbatim:

> OCR needs the tesseract binary (Termux: pkg install tesseract;
> Debian/Ubuntu: apt install tesseract-ocr; or set NM_OCR_BINARY)

Other languages need their tesseract data files
(`tesseract-ocr-fra` etc.); an unknown/missing language fails
honestly with tesseract's own error, not a guessed read.

## `/qr` — make one, or read one

```
/qr <text or link>          — renders a scannable QR PNG, sent as a fresh picture
/qr read                    — as a reply to a photo: decodes the code in it
```

Examples:

```
/qr https://example.com/join
/qr read
```

- Generate uses the `qrcode` library (the same generator the
  payments and Discord-login paths use), behind the makers'
  self-provisioning rung (`_ensure_package`, one bounded `pip
  install qrcode[pil]` attempt per process). The PNG comes back as
  a fresh media send — WhatsApp can't edit media in place.
- Read uses the vision organ's real decoder
  (`vision.native.read_qr`): **pyzbar (zbar) first** — it also reads
  barcodes — then **OpenCV `QRCodeDetector`** when zbar isn't on the
  box (QR codes only). When neither backend exists the reply names
  both installs instead of pretending no code was found.
- Decoded payloads are untrusted third-party data: the reply prints
  the text and nothing else — never followed, never executed.

### Dependencies

| Rung | Install |
|---|---|
| Generate (`qrcode`) | `pip install qrcode[pil]` (self-provisions on first use) |
| Read, rung 1 (pyzbar + zbar) | `pip install pyzbar` + system zbar (`apt install libzbar0`, Termux: `pkg install zbar`) |
| Read, rung 2 (OpenCV) | `pip install opencv-python-headless` (brings numpy) |

## WhatsApp notes

- Both commands are public chat commands: they ride the shared
  `control.py` registry, so they reach WhatsApp automatically, and
  `whatsapp_menu()` renders `/ocr` with no extra edit.
- Replies are plain text (≤3 buttons rule is moot — neither command
  sends buttons) and the `/qr` picture is a fresh media send.
- The `/ocr` 4,000-character cap keeps replies well inside
  WhatsApp's text limits.

## Tests

`tests/test_ocr_qr.py` (22 tests): QR generate→decode round-trip
with whatever decoder is present, OCR against a rendered-text
image, the no-decoder / no-tesseract honest seams (stubbed +
patched), registry membership, the WhatsApp menu rendering,
handler paths (no photo, bad tail, non-photo, empty text, long-text
cap, low-confidence warning), and the plain-text reply shape. The
round-trip tests skip honestly when their rungs are absent, and
the skip reason names the missing rung.
