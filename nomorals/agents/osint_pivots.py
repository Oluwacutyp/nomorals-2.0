"""The keyless pivot organ for /lookup — wa.me, fragment.com,
t.me/s previews, one composite confidence score, and the
node/edge fragment for the identity graph.

Every rung here is public web, no key, no login, no account —
the same shape as the t.me rung in osint_tme.py: an injected
``opener`` for tests, plain urllib otherwise, and a miss reads
as None/{} — never a guessed field.  The dossier names each
rung hit-or-miss in its Sources row.

What is NOT here, deliberately:

- ``id >> 32`` as a registration date.  The pasted pivots
  claimed Telegram encodes the signup Unix time in the upper
  32 bits of every user id.  VERIFIED FALSE against real
  pairs (2026-11-29): Durov id 1 -> shift 0; the owner's
  userbot 5478650254 (2022-era) -> shift 1; Devon main
  8133295902 (2025-era) -> shift 1; the account-age table's
  own last row 8355000000 (Nov 2025) -> shift 1.  Every real
  user id's upper 32 bits are 0, 1 or 2 — never a Unix time.
  (A 2013-2025 Unix time is 1.38e9..1.76e9; ``ts << 32`` would
  be ~6e18, while real user ids are <= ~8.4e9.)  The claim
  confuses MTProto *message* ids — which DO carry time in
  their upper 32 bits — with *user* ids, which are sequential
  counters.  No ``reg_date_from_id`` ships here; the dossier
  keeps the ID-range estimate from social/chat/account_age.py.

- No Telethon *user* session deep pass.  The pasted
  ``NM_TG_API_ID/API_HASH`` + session-file pass is not a new
  dependency and no new user session is created: the deep
  pass stays on the bot-token spine
  (``_lookup_resolve_telegram``).  A field the spine cannot
  return comes back None and the dossier says so.

- No message counts, no group membership, no username
  history without the corpus: genuinely unobtainable
  keylessly, named and never faked.
"""
from __future__ import annotations

import html as _html
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from ..core.errors import ToolError

__all__ = [
    "normalize_number",
    "fetch_wa",
    "fetch_fragment",
    "fetch_tme_preview",
    "score_pivots",
    "pivot_edges",
]

_UA = ("Mozilla/5.0 (Linux; Android 14; SM-S918B) "
       "AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/126.0.0.0 Mobile Safari/537.36")

_OG_IMAGE = re.compile(
    r'<meta\s+property="og:image"\s+content="([^"]*)"',
    re.IGNORECASE)
_TITLE = re.compile(r"<title>([^<]+)</title>", re.IGNORECASE)
#: the message boundary is the exact class token
#: tgme_widget_message — the shared prefix would also match
#: tgme_widget_message_text (and friends), splitting every
#: chunk at its own text div and leaving it empty.
_MSG = re.compile(
    r'<div class="tgme_widget_message(?:\s[^"]*)?"[^>]*>(.*?)'
    r'(?=<div class="tgme_widget_message(?:\s[^"]*)?"|$)', re.S)
_MSG_TEXT = re.compile(
    r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
    re.S)
_MSG_VIEWS = re.compile(
    r'class="tgme_widget_message_views">([^<]+)<')
_MSG_DT = re.compile(r'datetime="([^"]+)"')
_COUNTER = re.compile(
    r'class="counter_value">([^<]+)</span>\s*'
    r'<span class="counter_type">([^<]+)<')
_TAG = re.compile(r"<[^>]+>")

#: dial prefixes for bare national numbers. Short on purpose —
#: a wrong inference is worse than asking.
_DIAL = {"234": "NG", "1": "US", "44": "GB", "233": "GH",
         "254": "KE", "27": "ZA", "91": "IN", "33": "FR",
         "49": "DE", "7": "RU", "55": "BR", "971": "AE",
         "966": "SA"}


def normalize_number(raw: str, *, default_cc: str = "234") -> str:
    """Digits only, E.164 with a leading +.  A bare national
    number gets default_cc; a number that already carries a
    known dial prefix with a full national tail behind it is
    left alone."""
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        raise ToolError("empty number")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) <= 11:
        for prefix in sorted(_DIAL, key=len, reverse=True):
            if digits.startswith(prefix) \
                    and len(digits) > len(prefix) + 8:
                return "+" + digits
        digits = default_cc + digits.lstrip("0")
    return "+" + digits


def _fetch(url: str, *, opener: Callable[..., Any] | None = None,
           timeout: float = 10.0) -> tuple[int | None, str | None]:
    """One GET.  (status, text), or (None, None) on any failure.
    An HTTP error still returns its status + body — a 404 is a
    real answer for wa.me, not a crash.  Never raises."""
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": _UA})
        if opener is not None:
            response = opener(request)
        else:
            response = urllib.request.urlopen(
                request, timeout=timeout)
        with response as resp:
            status = getattr(resp, "status", 200)
            page = resp.read().decode("utf-8", "replace")
        return status, page
    except urllib.error.HTTPError as exc:
        try:
            page = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - no body, no detail
            page = ""
        return exc.code, page
    except Exception:  # noqa: BLE001 - a dead page reads None
        return None, None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ",
                  _html.unescape(_TAG.sub(" ", text or ""))
                  ).strip()


def _num(text: str) -> int | None:
    cleaned = re.sub(r"[^\d.,KMG]", "",
                     text.replace("\u00a0", " "),
                     flags=re.IGNORECASE).replace(",", ".")
    match = re.match(r"([\d.]+)\s*([KMG])?", cleaned, re.IGNORECASE)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    mult = {"K": 1e3, "M": 1e6, "G": 1e9}.get(
        (match.group(2) or "").upper(), 1)
    return int(value * mult)


# ── WhatsApp ────────────────────────────────────────────────────
def fetch_wa(number: str, *, opener: Callable[..., Any] | None = None,
             timeout: float = 10.0) -> dict[str, Any] | None:
    """Registered check via wa.me — honestly, a weak one.

    Verified live 2026-12-10: ``wa.me/<number>`` 302-redirects to
    ``api.whatsapp.com/send/?phone=<number>`` with HTTP 200 for
    BOTH a real number and a nonsense one, and the send page's
    ``og:image`` is the generic WhatsApp logo, not the user's
    photo.  So wa.me CANNOT tell registered from unregistered,
    and its name/photo/business fields are junk — this function
    no longer claims them.  Returns ``{"registered": None,
    "answered": True}`` when the pages answer (registration
    unconfirmed — use the WhatsApp bridge's ``check_number`` /
    ``contact_info`` for the real answer), ``{"registered":
    False}`` only when wa.me itself says the number is invalid
    (404 / "phone number shared via url is invalid"), or None
    when the pages do not answer at all.  Never raises.
    """
    bare = str(number or "").strip().lstrip("+")
    if not bare or not bare.isdigit():
        return None
    status, body = _fetch(f"https://wa.me/{bare}",
                          opener=opener, timeout=timeout)
    if status is None:
        return None
    out: dict[str, Any] = {"registered": None, "answered": True,
                           "name": "", "photo_url": "",
                           "business": None}
    low = (body or "").lower()
    if status == 404 \
            or "phone number shared via url is invalid" in low:
        out["registered"] = False
        out["answered"] = False
        return out
    # Any other answer — including a 200 send page — proves only
    # that wa.me answered.  The send page is a JS shell: its
    # title is "Share on WhatsApp" and its og:image is the
    # generic logo, so no name/photo/business is read off it.
    return out


# ── Fragment ────────────────────────────────────────────────────
#: the fragment row for one username.  The page is a search
#: listing, so the status must be read off the row whose link
#: is /username/<handle> — never off the whole page: the nav
#: carries "For sale" / "Sold" as filter labels and every
#: other row carries its own status and price.  Rows are not
#: all marked selectable — split on any <tr>.
_FRAG_ROW = re.compile(
    r'<tr[^>]*>(.*?)(?=<tr[^>]*>|</table>)', re.S)
_FRAG_STATUS = re.compile(r'tm-status-\w+">([^<]+)</div>')
_FRAG_PRICE = re.compile(r'icon-ton">([^<]+)</div>')


def fetch_fragment(username: str, *,
                   opener: Callable[..., Any] | None = None,
                   timeout: float = 10.0) -> dict[str, Any] | None:
    """Fragment lists auctioned/owned premium usernames — a
    sale signal.  Returns {"listed", "for_sale", "sold",
    "price_ton", "status"} or None when the page does not
    answer.  The status is read off the exact username's own
    row: "Unavailable" / "On auction" / "For sale" / "Sold" —
    an auction's price is the minimum bid, never a buy-now
    price.  Never raises."""
    handle = str(username or "").strip().lstrip("@")
    if not handle or not handle.replace("_", "").isalnum():
        return None
    status, body = _fetch(
        f"https://fragment.com/username/{handle}",
        opener=opener, timeout=timeout)
    if status is None or status != 200 or body is None:
        return None
    detail = re.search(
        r'tm-section-header-status[^>]*">([^<]+)<', body)
    if detail:
        # A listed name gets its own detail page: the header
        # carries the status and the bid table carries
        # Highest Bid | Bid Step | Minimum Bid — the price
        # that matters is the minimum bid (what it costs to
        # enter), never the highest bid so far.
        status_text = _clean(detail.group(1))
        low = status_text.lower()
        headers = re.findall(r"<th[^>]*>([^<]+)</th>", body)
        cells = re.findall(r'icon-ton">([^<]+)</div>', body)
        price = ""
        for want in ("Minimum Bid", "Price", "Sold for"):
            if want in headers and len(cells) > headers.index(want):
                price = _clean(cells[headers.index(want)])
                break
        if "sold" in low:
            return {"listed": True, "for_sale": False,
                    "sold": True, "price_ton": price,
                    "status": status_text or "Sold"}
        if "auction" in low or "for sale" in low:
            return {"listed": True, "for_sale": True,
                    "sold": False, "price_ton": price,
                    "status": status_text or "For sale"}
        return {"listed": False, "for_sale": False, "sold": False,
                "price_ton": "",
                "status": status_text or "Unavailable"}
    row = None
    for chunk in _FRAG_ROW.findall(body):
        if re.search(f'href="/username/{re.escape(handle)}"',
                     chunk, re.IGNORECASE):
            row = chunk
            break
    if row is None:
        # The page answered and the name is not in it: not
        # listed, a real answer, not a miss.
        return {"listed": False, "for_sale": False, "sold": False,
                "price_ton": "", "status": "Unavailable"}
    status_match = _FRAG_STATUS.search(row)
    status_text = (_clean(status_match.group(1))
                   if status_match else "")
    low = status_text.lower()
    price_match = _FRAG_PRICE.search(row)
    price = _clean(price_match.group(1)) if price_match else ""
    if "sold" in low:
        return {"listed": True, "for_sale": False, "sold": True,
                "price_ton": price, "status": status_text or "Sold"}
    if "auction" in low or "for sale" in low:
        return {"listed": True, "for_sale": True, "sold": False,
                "price_ton": price,
                "status": status_text or "For sale"}
    return {"listed": False, "for_sale": False, "sold": False,
            "price_ton": "",
            "status": status_text or "Unavailable"}


# ── t.me/s preview (channels/groups only) ───────────────────────
def fetch_tme_preview(slug: str, *,
                      opener: Callable[..., Any] | None = None,
                      timeout: float = 10.0) -> dict[str, Any] | None:
    """The public t.me/s/<slug> preview: recent posts (text +
    views + time, capped at 10) and the counters row.  The
    CALLER decides whether a preview applies — this rung only
    parses the page; a personal account has no preview page
    worth reading and the caller says so.  Returns {"posts",
    "counters"} or None when the page does not answer or
    carries no preview.  Never raises."""
    handle = str(slug or "").strip().lstrip("@")
    if not handle:
        return None
    status, body = _fetch(f"https://t.me/s/{handle}",
                          opener=opener, timeout=timeout)
    if status is None or status != 200 or not body:
        return None
    posts: list[dict[str, Any]] = []
    for chunk in _MSG.findall(body)[:10]:
        text_match = _MSG_TEXT.search(chunk)
        text = _clean(text_match.group(1)) if text_match else ""
        if not text:
            continue
        views_match = _MSG_VIEWS.search(chunk)
        dt_match = _MSG_DT.search(chunk)
        posts.append({
            "text": text[:400],
            "views": _num(views_match.group(1))
                     if views_match else None,
            "at": dt_match.group(1) if dt_match else "",
        })
    counters: dict[str, int | None] = {}
    for value, kind in _COUNTER.findall(body):
        counters[_clean(kind).lower()] = _num(value)
    if not posts and not counters:
        return None
    return {"posts": posts, "counters": counters}


# ── composite confidence ────────────────────────────────────────
#: signal -> (points, missing-label).  One table, not an
#: impression: every point comes from a field the dossier
#: actually observed, and the missing list names what it did
#: not see.  The weights sum to 100.  Rescored 2026-12-02 for
#: the lookup deep-dig: the sweep / message-dig / stories
#: signals joined the table and the old weights were trimmed
#: to keep the sum at 100 (the old full set now scores 81,
#: the new full set scores 100).  Rescored again 2026-12-03
#: for slice 2: breach / carrier / shared-WhatsApp-groups
#: joined (6 / 3 / 2) and the old weights were trimmed
#: (tg_exists 25→22, phone 15→13, wa_registered 8→7, sweep
#: 8→7, message_dig 7→6, common_chats 7→6, fragment 5→4,
#: stories 4→3) to keep the sum at 100 — the slice-1 full
#: set now scores 89, the new full set scores 100.
_SCORE_TABLE: list[tuple[str, int, str]] = [
    ("tg_exists", 22, "Telegram profile"),
    ("phone", 13, "phone"),
    ("verified", 6, "verified badge"),
    ("photo", 5, "profile photo"),
    ("bio", 4, "bio"),
    ("wa_registered", 7, "WhatsApp registration"),
    ("wa_business", 3, "WhatsApp business"),
    ("fragment_for_sale", 4, "Fragment sale flag"),
    ("common_chats", 6, "shared groups"),
    ("preview_posts", 3, "recent posts"),
    ("sweep", 7, "username sweep"),
    ("message_dig", 6, "messages found"),
    ("stories", 3, "live stories"),
    ("breach", 6, "breach exposure"),
    ("carrier", 3, "carrier intel"),
    ("wa_shared", 2, "shared WhatsApp groups"),
]


def score_pivots(signals: dict[str, Any]) -> dict[str, Any]:
    """One 0-100 score + band from the signals actually
    observed.  ``signals`` carries bools, except
    ``common_chats`` which is a count (3 points each, capped
    at its table value) and ``wa_shared`` which is a count
    that earns its full points when non-zero.  Returns
    {"score", "band", "signals", "missing"} — "signals" maps
    each hit to its points, "missing" lists the labels not
    observed."""
    hits: dict[str, int] = {}
    missing: list[str] = []
    total = 0
    for name, points, label in _SCORE_TABLE:
        value = signals.get(name)
        if name == "common_chats":
            earned = min(points, 3 * int(value or 0))
        else:
            earned = points if value else 0
        if earned:
            hits[name] = earned
            total += earned
        else:
            missing.append(label)
    score = min(100, total)
    band = ("comprehensive" if score >= 75 else
            "strong" if score >= 50 else
            "partial" if score >= 25 else "thin")
    return {"score": score, "band": band, "signals": hits,
            "missing": missing}


# ── graph edges (osint_people shape) ────────────────────────────
def pivot_edges(*, query: str, number: str = "",
                username: str = "",
                wa: dict[str, Any] | None = None,
                tg: dict[str, Any] | None = None,
                fragment: dict[str, Any] | None = None,
                common_chats: list[Any] | None = None
                ) -> tuple[list[dict[str, str]],
                           list[dict[str, str]]]:
    """Node/edge fragment in osint_people's shape: nodes
    {"id", "kind", "value"}, edges {"from", "to", "relation"}.
    The root is the query itself; every pivot that answered
    hangs off it.  Nothing is invented — a rung that missed
    contributes no node."""
    nodes: list[dict[str, str]] = []
    edges: list[dict[str, str]] = []

    def node(kind: str, value: str) -> str:
        nid = f"{kind}:{value}"
        if not any(n["id"] == nid for n in nodes):
            nodes.append({"id": nid, "kind": kind, "value": value})
        return nid

    def edge(a: str, b: str, relation: str) -> None:
        edges.append({"from": a, "to": b, "relation": relation})

    root = node("identity", str(query or ""))
    if number:
        phone_node = node("phone", number)
        edge(root, phone_node, "number")
        if (wa or {}).get("registered"):
            wa_node = node("wa", number)
            edge(phone_node, wa_node, "registered on WhatsApp")
            if (wa or {}).get("business"):
                edge(wa_node, node("signal", "business account"),
                     "flag")
    if username:
        handle_node = node("handle", username)
        edge(root, handle_node, "username")
        if tg or common_chats:
            tg_node = node("tg", username)
            if tg:
                edge(handle_node, tg_node, "Telegram profile")
            if (tg or {}).get("phone"):
                edge(tg_node, node("phone", str(tg["phone"])),
                     "public phone")
            for chat in common_chats or []:
                title = chat.get("title") if isinstance(
                    chat, dict) else str(chat)
                if title:
                    edge(tg_node, node("group", str(title)),
                         "shared group")
        if (fragment or {}).get("for_sale"):
            edge(handle_node,
                 node("signal", "fragment: for sale"), "flag")
    return nodes, edges
