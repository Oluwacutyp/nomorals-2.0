"""Prompt gallery — Devon's consult-only visual prompt library door.

Benchmark idea ported in Devon's own domain language (credit in docs
only): a previewable gallery of image/video prompts beats guessing
from scratch — browse cases, see the effect, adapt a template.
Devon *consults* the public gallery dataset on demand; she does not
clone the 8MB repo, does not load its 382KB README into context,
and never renders its sponsor / account-sale funnel links.

Design rules:

* **Consult, don't install.**  One bounded fetch of the public JSON
  dataset (fixed allowlisted URL), searched locally, top matches
  only.  Nothing is written to disk by this module.
* **Sponsor links stripped.**  Any URL pointing at a sponsor,
  account-sale, or generation funnel is dropped from output; the
  gallery/repo credit links are the only ones rendered.
* **Provenance honest.**  Gallery prompts are third-party work with
  unclear underlying licensing — output says so and frames every
  match as a template to adapt, not a prompt to pass off.
* **Offline fallback is Devon's own.**  When the fetch fails, the
  nine topic doors answer with Devon-native starter templates
  (original wording) and say plainly the gallery was not reached —
  never a fabricated gallery entry.
* **Injectable fetch** for tests; parsing/search/rendering pure.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

__all__ = [
    "GALLERY_URL",
    "TOPICS",
    "GalleryEntry",
    "adapt_slots",
    "consult",
    "parse_dataset",
    "render",
    "search",
]

GALLERY_URL = "https://www.museaigen.com/gallery"
REPO_URL = "https://github.com/museaigen/awesome-muse-prompts"
DATASET_URL = ("https://raw.githubusercontent.com/museaigen/"
               "awesome-muse-prompts/main/data/prompts.json")
MAX_BYTES = 2_500_000
MAX_PROMPT = 1_200
MAX_RESULTS = 5
TIMEOUT = 15

Fetch = Callable[[str], bytes]

#: The gallery's nine topic doors (from its public tree), each with
#: a Devon-native starter template — original wording, used as the
#: offline fallback and as adaptation scaffolding online.
TOPICS: dict[str, str] = {
    "retro": "80s/90s retro video — {subject} in a {place}, warm "
             "practical light, CRT glow, handheld drift, period "
             "props, faded film grain",
    "ancient": "ancient aesthetics — {subject} in flowing layered "
               "garments, ink-wash mountains behind, slow dolly, "
               "muted mineral colours, drifting mist",
    "pov": "first-person POV — camera is the viewer's eyes, "
           "{subject} reacts to camera, natural light, one "
           "continuous take, intimate framing",
    "cinematic": "cinematic drama — {subject} at a turning point, "
                 "anamorphic framing, motivated light, shallow "
                 "depth, restrained colour grade",
    "dance": "dance choreography — {subject} full-body in frame, "
             "locked wide shot then orbit, beat-matched cuts, "
             "clean background, sharp motion",
    "documentary": "documentary landscape — {place} at golden "
                   "hour, slow aerial push, real textures, no "
                   "staged action, ambient sound implied",
    "fashion": "fashion close-up — {subject}, beauty lighting, "
               "slow push-in, fabric and skin detail, editorial "
               "grade, confident stillness",
    "selfie": "selfie vlog — {subject} holding camera at arm's "
              "length, walking and talking, daylight, slight "
              "bounce, background life passing",
    "transition": "outfit transition — {subject} snaps on the "
                  "beat, match-cut wardrobe change, same pose "
                  "and framing, loopable ending",
}

_TOPIC_ALIASES = {
    "80s": "retro", "90s": "retro", "vintage": "retro",
    "chinese": "ancient", "hanfu": "ancient",
    "boyfriend": "pov", "girlfriend": "pov",
    "drama": "cinematic", "film": "cinematic", "movie": "cinematic",
    "kpop": "dance", "choreography": "dance",
    "landscape": "documentary", "nature": "documentary",
    "portrait": "fashion", "closeup": "fashion", "close-up": "fashion",
    "vlog": "selfie",
    "outfit": "transition", "change": "transition",
}

#: Hosts/paths that are commercial funnel, never rendered.
_FUNNEL = re.compile(
    r"(?i)(sponsor|ai2key|buy[-_ ]?(muse|account)|affiliate|"
    r"account[-_ ]?sale|/generate|one[-_ ]?click)")


@dataclass(frozen=True)
class GalleryEntry:
    title: str
    prompt: str
    topic: str = ""
    media_kind: str = ""       # video|image|""
    preview: str = ""          # preview URL, funnel-stripped


def _clean(text: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _safe_preview(url: object) -> str:
    if not isinstance(url, str) or not url.startswith("https://"):
        return ""
    if _FUNNEL.search(url):
        return ""
    host = (urlparse(url).hostname or "").lower()
    if host in ("github.com", "raw.githubusercontent.com") or \
            host.endswith(".githubusercontent.com"):
        return url
    return ""


def _entry(raw: dict) -> GalleryEntry | None:
    title = _clean(raw.get("title") or raw.get("name") or
                   raw.get("slug"), 160)
    prompt = _clean(raw.get("prompt") or raw.get("text") or
                    raw.get("content") or raw.get("description"),
                    MAX_PROMPT)
    if not title and not prompt:
        return None
    topic = _clean(raw.get("topic") or raw.get("category") or
                   " ".join(raw.get("tags") or [])
                   if isinstance(raw.get("tags"), list)
                   else raw.get("topic") or raw.get("category"), 120)
    kind = _clean(raw.get("type") or raw.get("media_type") or
                  raw.get("kind"), 20).lower()
    preview = ""
    for key in ("preview", "thumbnail", "image", "video", "media",
                "url"):
        preview = _safe_preview(raw.get(key))
        if preview:
            break
    return GalleryEntry(title or prompt[:60], prompt, topic,
                        kind if kind in ("video", "image") else "",
                        preview)


def parse_dataset(raw: bytes) -> list[GalleryEntry]:
    """Parse the gallery JSON tolerantly: list, or dict wrapping
    prompts/items/data.  Funnel links never survive parsing."""
    if len(raw) > MAX_BYTES:
        raise ValueError("gallery dataset too large, refused")
    data = json.loads(raw.decode("utf-8", "replace"))
    if isinstance(data, dict):
        for key in ("prompts", "items", "data", "entries"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [v for v in data.values() if isinstance(v, dict)]
    if not isinstance(data, list):
        raise ValueError("gallery dataset had no entry list")
    entries = []
    for item in data[:2_000]:
        if isinstance(item, dict):
            entry = _entry(item)
            if entry:
                entries.append(entry)
    return entries


def _terms(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (query or "").lower())
    expanded = list(words)
    for word in words:
        if word in _TOPIC_ALIASES:
            expanded.append(_TOPIC_ALIASES[word])
    return expanded


def search(entries: list[GalleryEntry], query: str,
           limit: int = MAX_RESULTS) -> list[GalleryEntry]:
    """Rank by term hits in title > topic > prompt.  Empty query
    returns the first entries (browse mode)."""
    terms = _terms(query)
    if not terms:
        return entries[:limit]
    scored = []
    for entry in entries:
        score = 0
        title, topic, prompt = (entry.title.lower(),
                                entry.topic.lower(),
                                entry.prompt.lower())
        for term in terms:
            score += 3 * title.count(term) + 2 * topic.count(term) \
                + prompt.count(term)
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda pair: -pair[0])
    return [entry for _, entry in scored[:limit]]


def adapt_slots(prompt: str) -> list[str]:
    """Name the adaptation slots a template leaves open, so the
    owner adapts instead of copying: explicit {slots} first, then
    the standard craft slots the prompt does not mention."""
    slots = re.findall(r"\{([a-z_ ]+)\}", prompt or "")
    lowered = (prompt or "").lower()
    for slot, hints in (
            ("subject", ("subject", "woman", "man", "girl", "boy",
                         "person", "dancer")),
            ("place", ("place", "room", "street", "city", "beach",
                       "mountain", "cafe")),
            ("camera", ("camera", "shot", "dolly", "tracking",
                        "close-up", "wide")),
            ("light", ("light", "golden", "neon", "daylight",
                       "candle"))):
        if slot not in slots and not any(h in lowered for h in hints):
            slots.append(slot)
    return slots[:6]


def _default_fetch(url: str) -> bytes:
    if url != DATASET_URL:
        raise ValueError("refusing to fetch non-gallery URL")
    req = urllib.request.Request(
        url, headers={"User-Agent": "DevonPromptGallery/1.0 "
                                     "(consult only)",
                      "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read(MAX_BYTES + 1)


def consult(query: str, fetch: Fetch | None = None
            ) -> tuple[list[GalleryEntry], str]:
    """Consult the gallery for ``query``.  Returns (matches, note);
    on any fetch/parse failure matches is empty and the note says
    so plainly — the caller renders Devon-native templates."""
    fetch = fetch or _default_fetch
    try:
        entries = parse_dataset(fetch(DATASET_URL))
    except Exception as exc:
        return [], (f"gallery not reached ({type(exc).__name__}) — "
                    "Devon-native templates below, nothing "
                    "fabricated from the gallery")
    if not entries:
        return [], "gallery dataset parsed empty — templates below"
    matches = search(entries, query)
    note = (f"consulted {len(entries)} gallery prompts on demand "
            "(not cloned, not installed)")
    if not matches:
        note += f"; no match for '{query}' — templates below"
    return matches, note


def render(query: str, matches: list[GalleryEntry], note: str) -> str:
    lines = ["🎨 Prompt gallery consult"]
    if query:
        lines.append(f"Looking for: {query}")
    lines.append(note + ".")
    for i, entry in enumerate(matches, 1):
        head = f"{i}. {entry.title}"
        if entry.media_kind:
            head += f" [{entry.media_kind}]"
        if entry.topic:
            head += f" · {entry.topic}"
        lines.append("")
        lines.append(head)
        if entry.prompt:
            lines.append(entry.prompt)
        slots = adapt_slots(entry.prompt)
        if slots:
            lines.append("Adapt: " + ", ".join(slots) +
                         " — make it yours, don't pass it off.")
        if entry.preview:
            lines.append(f"Preview: {entry.preview}")
    if not matches:
        terms = _terms(query)
        topics = [t for t in TOPICS
                  if not terms or t in terms] or list(TOPICS)
        lines.append("")
        lines.append("Devon-native starters:")
        for topic in topics[:MAX_RESULTS]:
            lines.append(f"• {topic}: {TOPICS[topic]}")
    lines.append("")
    lines.append(f"Gallery: {GALLERY_URL} · Source: {REPO_URL}")
    lines.append("Third-party prompts, licensing unclear — "
                 "templates to adapt. Sponsor/account-sale links "
                 "are stripped by design. Pair with /vidprompt "
                 "for video structure.")
    return "\n".join(lines)
