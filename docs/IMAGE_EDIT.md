# Image editing in chat — `/imgedit`

Edit a photo right in the chat: reply to a photo with `/imgedit …`, or
send a photo with `/imgedit …` as its caption. The edited photo comes
back as a **fresh picture** — WhatsApp cannot edit media in place
(`supports_media_edit=False` in `platform_limits.py`), so there is no
in-place edit to expect; the original is never touched.

## Verbs

| Command | What it does |
|---|---|
| `/imgedit filter <name>` | Studio preset or plain alias: `vintage`, `cinematic`, `noir`, `bw-drama`, `vibrant`, `teal-orange`, `golden-hour`, `cool-matte`, `warm-fade`, `portrait`, `cyberpunk`, `moody`, `pastel-pop`, `street`, `clean-film`, `anime-soft`, plus `grayscale`, `sepia`, `invert`, `blur`, `sharpen`, `duotone` |
| `/imgedit crop [square\|16:9\|4:3\|9:16\|WxH]` | Aspect crop, centre-anchored; bare `/imgedit crop` means square |
| `/imgedit resize <WxH>` · `/imgedit resize <N>` | Exact box, or fit inside NxN |
| `/imgedit rotate <deg>\|left\|right` | e.g. `rotate 90`, `rotate left` |
| `/imgedit flip [h\|v]` | Horizontal by default |
| `/imgedit blur [radius]` · `/imgedit sharpen` · `/imgedit invert` · `/imgedit sepia` · `/imgedit duotone` | One-shot adjustments |
| `/imgedit text [top\|bottom] <words>` | Text overlay, bottom by default |
| `/imgedit watermark <words>` | Semi-transparent text mark, bottom-right; a logo file path instead stamps that logo (`/imgedit watermark /path/to/logo.png`) |
| `/imgedit meme <top> \| <bottom>` | A meme made from **your** photo (`op_meme`). The existing `/meme` only *fetches* a meme — it is untouched |
| `/imgedit <free text>` | Natural language via `parse_instruction`, e.g. `make it black and white and crop square` |

## Examples

```
/imgedit filter vintage          (reply to a photo)
/imgedit crop square
/imgedit resize 800x600
/imgedit meme when the code works | first try
/imgedit text top hello there
/imgedit watermark my name
/imgedit make it black and white and crop square
```

## How it is built

- **No second op library.** Every verb maps to the existing ops in
  `nomorals/media_edit/images.py` (plus `studio.py` filter presets),
  parsed in `nomorals/media_edit/chat.py` (`parse_imgedit_tail` /
  `run_imgedit`) and dispatched in `runtime.py` → `_control_imgedit`
  in `runtime_makers.py`, next to `/removebg`. Delivery reuses the
  makers' media-send path (`_expression_send` → adapter `send_media`),
  plain-text caption, no buttons.
- **Two genuinely missing ops were added** to `images.py` (allowlist +
  `_OP_FUNCS`): `invert` (photographic negative, alpha-preserving)
  and `watermark_text` (semi-transparent text mark — the logo-based
  `op_watermark` needs an image file, so words had no op).
- **Intent-parser fix** (`media_edit/intent.py`): "add a watermark"
  used to parse to `generative_edit`; watermark phrases now resolve
  to `watermark` (logo file) or `watermark_text` (words), a bare
  "add a watermark" to `watermark_text` with empty text — which the
  op refuses honestly ("watermark needs words…") instead of stamping
  a blank mark. `blur`, `invert`, `sepia`, `flip it` / `mirror it`
  and unquoted `text overlay …` were also unparsed and now land on
  mechanical ops. Covered by the phrase table in
  `tests/test_imgedit.py` (24 phrases, watermark included).
- **Brain tool: no duplicate.** The existing `media_edit` tool
  already covers every op — explicit op chains (`ops=[{"op":
  "meme", …}]`) and NL instructions — so no new tool was added.
  `tests/test_imgedit.py::RegistryTests::test_brain_tool_already_covers_meme`
  proves a meme-from-photo through the tool.
- **Honest errors, no silent downgrades.** No photo → "imgedit needs
  a photo…". AI re-imagining ("make a bird sit on the tree") parses
  to `generative_edit`, which the chat path does not wire a backend
  for — refused in plain words instead of failing inside the op
  chain. "Remove the background" goes through `bg_remove_v2` and
  keeps its honest behaviour: without rembg installed it raises the
  segmentation error (`background removal needs rembg: pip install
  rembg …`), never a chroma-key downgrade. An edited file over
  WhatsApp's 16 MB cap is flagged in the caption.
- **WhatsApp-safe reply shape:** plain text + fresh media, ≤3 buttons
  (none are sent — the picture is the deliverable), no HTML.

## Tests

`tests/test_imgedit.py` — 32 tests, no network, no rembg: verb table,
run results (crop square is square, rotate swaps sides, source photo
untouched), NL routing, generative refusal, the honest rembg error,
the intent phrase table, the new ops, the handler with a stubbed send
(no-photo error, fresh-media send, plain caption), and registry
membership. `python3 -m unittest tests.test_imgedit` — 32 tests, OK.

## Still needs the user's box

- Live WhatsApp round-trip with a real photo (bridge binary version,
  3-button/list fallback on the owner's account).
- First `/removebg`-style rembg provisioning on a fresh box (model
  download via the self-provisioning path).
