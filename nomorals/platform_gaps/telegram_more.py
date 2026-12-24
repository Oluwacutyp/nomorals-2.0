"""Telegram gap department, wave 32: the remaining feasible rows.

Paid (Stars) media/reactions, collectible gifts, games, MTProto
proxy links, affiliate attribution, fact-check label recognition,
and the AI-editor equivalent — code-side over the shared fake-able
transport, Bot API-shaped where a real Bot API verb exists
(``sendPaidMedia``, ``sendGift``/``getAvailableGifts``,
``sendGame``/``setGameScore``/``getGameHighScores``).

Guard laws, named in the code:

* Money/asset rows are owner-gated.  Paid media refuses until the
  owner enables monetization on the service; sending a gift
  requires an explicit ``owner_approved=True`` per call; gift
  upgrade/transfer refuses outright — no verified Bot API verb is
  claimed for moving a collectible asset.
* Fact-check labels are read-only recognition.  Applying a label
  always refuses; Devon never auto-applies one.
* The affiliate leg is the attribution ledger the catalog remedy
  demands *before* enabling anything; native program enrollment is
  labelled ``False``, never implied.
* The AI editor is the Devon rewrite equivalent (injected LLM
  callable, or a prompt plan when none is bound), labelled vs the
  native composer editor.

Nothing is live-proofed; catalog rows stay ``partial``.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, quote, urlparse

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = ["TelegramExtendedGapService", "ProxyLink",
           "build_proxy_link", "parse_proxy_link",
           "parse_collectible_gift", "parse_fact_check",
           "REWRITE_STYLES", "FakeTransport"]

MAX_STAR_COUNT = 10_000                 # Bot API sendPaidMedia cap
MAX_PAID_MEDIA_ITEMS = 10
_GAME_SHORT_NAME = re.compile(r"^[A-Za-z0-9_]{3,64}$")
_BOT_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
_PROXY_SECRET = re.compile(r"^(dd|ee)?[0-9a-fA-F]{32,}$")
_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$")

REWRITE_STYLES = {
    "formal": "Rewrite formally and politely, keeping every fact.",
    "casual": "Rewrite casually and warmly, keeping every fact.",
    "concise": "Rewrite as concisely as possible without losing facts.",
    "expand": "Expand with helpful detail; invent no new facts.",
    "fix_grammar": "Fix grammar and spelling only; change nothing else.",
    "punchy": "Rewrite short and punchy, keeping every fact.",
}


def _stars(value: Any, name: str = "star_count") -> int:
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 1 <= value <= MAX_STAR_COUNT:
        raise GapError(f"{name} must be an integer in "
                       f"[1, {MAX_STAR_COUNT}] (Stars)")
    return value


# --------------------------------------------------------- MTProto proxy

@dataclass(frozen=True)
class ProxyLink:
    """One MTProto proxy endpoint (mtproto_proxy row).

    The secret is held for link-building only; ``describe()`` and
    repr-adjacent surfaces carry a fingerprint, never the secret.
    """
    server: str
    port: int
    secret: str

    def __post_init__(self) -> None:
        if not _HOST.match(self.server or "") or ".." in self.server:
            raise GapError(f"invalid proxy server {self.server!r}")
        if not 1 <= int(self.port) <= 65535:
            raise GapError("proxy port must be in [1, 65535]")
        if not _PROXY_SECRET.match(self.secret or ""):
            raise GapError("proxy secret must be hex (>=32 chars, "
                           "optional dd/ee prefix)")

    def links(self) -> dict[str, str]:
        q = (f"server={quote(self.server)}&port={self.port}"
             f"&secret={quote(self.secret)}")
        return {"tg": f"tg://proxy?{q}",
                "https": f"https://t.me/proxy?{q}"}

    def describe(self) -> dict[str, Any]:
        return {"server": self.server, "port": self.port,
                "secret_fingerprint": hashlib.sha256(
                    self.secret.encode()).hexdigest()[:16],
                "secret": "<redacted>"}


def build_proxy_link(server: str, port: int, secret: str) -> ProxyLink:
    return ProxyLink(server.strip(), int(port), secret.strip())


def parse_proxy_link(link: str) -> ProxyLink:
    parsed = urlparse(require_text(link, "proxy link", max_len=1024))
    host_ok = (parsed.scheme == "tg" and parsed.netloc == "proxy") or \
        (parsed.scheme == "https" and parsed.netloc == "t.me"
         and parsed.path == "/proxy")
    if not host_ok:
        raise GapError("not an MTProto proxy link "
                       "(tg://proxy or https://t.me/proxy)")
    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    try:
        return ProxyLink(params["server"], int(params["port"]),
                         params["secret"])
    except (KeyError, ValueError):
        raise GapError("proxy link needs server, port and secret") \
            from None


# ----------------------------------------------------- collectible gifts

def parse_collectible_gift(gift: dict[str, Any]) -> dict[str, Any]:
    """Recognize a (possibly unique/collectible) gift object.

    Shape-tolerant read: Bot API ``Gift`` / ``UniqueGift`` fields
    when present, unknown fields preserved under ``raw_keys`` so a
    newer constructor is visible, never silently dropped.
    """
    if not isinstance(gift, dict) or not gift:
        raise GapError("gift must be a non-empty object")
    unique = gift.get("unique_gift") or gift.get("uniqueGift") or {}
    if not isinstance(unique, dict):
        unique = {}
    model = unique.get("model") or {}
    backdrop = unique.get("backdrop") or {}
    symbol = unique.get("symbol") or {}
    return {
        "gift_id": str(gift.get("id") or unique.get("gift_id") or ""),
        "name": str(unique.get("name") or gift.get("name") or ""),
        "number": unique.get("number"),
        "star_count": gift.get("star_count"),
        "upgrade_star_count": gift.get("upgrade_star_count"),
        "is_collectible": bool(unique),
        "model": model.get("name") if isinstance(model, dict) else None,
        "backdrop": backdrop.get("name")
        if isinstance(backdrop, dict) else None,
        "symbol": symbol.get("name")
        if isinstance(symbol, dict) else None,
        "raw_keys": sorted(gift)}


# ------------------------------------------------------------ fact-check

def parse_fact_check(message: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Read a fact-check annotation off a channel post, if present.

    Recognition only (fact_check row): the label is surfaced with
    its text/country exactly as the platform attached it.  Absence
    returns None — an unlabelled post is never labelled by Devon.
    """
    if not isinstance(message, dict):
        return None
    raw = message.get("fact_check") or message.get("factCheck")
    if not isinstance(raw, dict) or not raw:
        return None
    text = str(raw.get("text") or "").strip()
    if not text:
        return None
    return {"text": text,
            "country_code": str(raw.get("country_code")
                                or raw.get("country") or ""),
            "display": f"Fact check: {text}",
            "applied_by_devon": False}


# ---------------------------------------------------------------- service

@dataclass
class _Affiliate:
    ref_code: str
    commission_percent: int
    users: set[str] = field(default_factory=set)
    stars_revenue: int = 0
    stars_commission: int = 0


class TelegramExtendedGapService:
    """Wave-32 Telegram rows over one transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 bot_username: str = "",
                 paid_media_enabled: bool = False,
                 llm: Optional[Callable[[str], str]] = None) -> None:
        self.transport = transport or FakeTransport()
        self.bot_username = bot_username.lstrip("@")
        if self.bot_username and not _BOT_USERNAME.match(
                self.bot_username):
            raise GapError(f"invalid bot username {bot_username!r}")
        # Owner monetization policy gate: off until the owner turns
        # Stars surfaces on.  Never default-on.
        self.paid_media_enabled = paid_media_enabled
        self.llm = llm
        self.paid_reactions: list[dict[str, Any]] = []
        self.game_scores: dict[str, dict[str, int]] = {}
        self.affiliates: dict[str, _Affiliate] = {}
        self._referred_by: dict[str, str] = {}
        self.fact_check_sightings: list[dict[str, Any]] = []

    # ------------------------------------------- paid media / reactions
    def send_paid_media(self, chat_id: Any, media: list[dict[str, Any]],
                        *, star_count: int, payload: str = "",
                        caption: str = "") -> dict[str, Any]:
        if not self.paid_media_enabled:
            raise GapError(
                "paid media is off: owner monetization policy gate "
                "(construct with paid_media_enabled=True to enable)")
        if not media or len(media) > MAX_PAID_MEDIA_ITEMS:
            raise GapError(f"paid media needs 1..{MAX_PAID_MEDIA_ITEMS} "
                           "items")
        items = []
        for item in media:
            kind = str(item.get("type") or "")
            if kind not in ("photo", "video"):
                raise GapError("paid media items are photo|video")
            items.append({"type": kind,
                          "media": require_text(item.get("media"),
                                                "media", max_len=512)})
        body: dict[str, Any] = {
            "chat_id": require_id(chat_id, "chat_id"), "media": items,
            "star_count": _stars(star_count)}
        if payload:
            body["payload"] = require_text(payload, "payload",
                                           max_len=128)
        if caption:
            body["caption"] = caption[:1024]
        resp = self.transport.request("sendPaidMedia", body)
        return {"ok": True, "message_id": response_id(resp),
                "star_count": body["star_count"]}

    def record_paid_reaction(self, update: dict[str, Any]
                             ) -> dict[str, Any]:
        """Intake one paid (Stars) reaction; ledger per message."""
        if not isinstance(update, dict):
            raise GapError("paid reaction update must be a dict")
        chat_id = require_id(update.get("chat_id"), "chat_id")
        message_id = require_id(update.get("message_id"), "message_id")
        user_id = require_id(update.get("user_id"), "user_id")
        stars = _stars(update.get("star_count"))
        entry = {"chat_id": chat_id, "message_id": message_id,
                 "user_id": user_id, "star_count": stars,
                 "at": float(update.get("at") or time.time())}
        self.paid_reactions.append(entry)
        return dict(entry, message_total_stars=self.paid_reaction_total(
            chat_id, message_id))

    def paid_reaction_total(self, chat_id: Any, message_id: Any) -> int:
        return sum(e["star_count"] for e in self.paid_reactions
                   if e["chat_id"] == str(chat_id)
                   and e["message_id"] == str(message_id))

    def top_paid_supporters(self, chat_id: Any,
                            limit: int = 10) -> list[dict[str, Any]]:
        totals: dict[str, int] = {}
        for e in self.paid_reactions:
            if e["chat_id"] == str(chat_id):
                totals[e["user_id"]] = totals.get(e["user_id"], 0) \
                    + e["star_count"]
        return [{"user_id": u, "star_count": s} for u, s in
                sorted(totals.items(), key=lambda kv: -kv[1])[:limit]]

    # ------------------------------------------------------------ gifts
    def available_gifts(self) -> list[dict[str, Any]]:
        resp = self.transport.request("getAvailableGifts", {})
        gifts = (resp.get("result") or {}).get("gifts") \
            if isinstance(resp.get("result"), dict) else resp.get("gifts")
        return [parse_collectible_gift(g) for g in (gifts or [])
                if isinstance(g, dict)]

    def send_gift(self, user_id: Any, gift_id: str, *,
                  text: str = "", pay_for_upgrade: bool = False,
                  owner_approved: bool = False) -> dict[str, Any]:
        """Stars spend: explicit owner approval per call, or refuse."""
        if not owner_approved:
            raise GapError(
                "sending a gift spends Stars: owner_approved=True "
                "required per call (owner-asset guard)")
        body: dict[str, Any] = {
            "user_id": require_id(user_id, "user_id"),
            "gift_id": require_id(gift_id, "gift_id")}
        if text:
            body["text"] = require_text(text, "gift text", max_len=255)
        if pay_for_upgrade:
            body["pay_for_upgrade"] = True
        resp = self.transport.request("sendGift", body)
        return {"ok": True, "message_id": response_id(resp),
                "gift_id": body["gift_id"]}

    def upgrade_or_transfer_gift(self, *args: Any, **kwargs: Any
                                 ) -> dict[str, Any]:
        raise GapError(
            "collectible upgrade/transfer: no verified Bot API verb "
            "claimed and this is an owner-asset move — named seam, "
            "probe MTProto constructors + owner approval flow first")

    # ------------------------------------------------------------ games
    def send_game(self, chat_id: Any, game_short_name: str, *,
                  message_thread_id: Optional[int] = None
                  ) -> dict[str, Any]:
        if not _GAME_SHORT_NAME.match(game_short_name or ""):
            raise GapError("game_short_name must be [A-Za-z0-9_]{3,64} "
                           "(registered with BotFather, never invented)")
        body: dict[str, Any] = {
            "chat_id": require_id(chat_id, "chat_id"),
            "game_short_name": game_short_name}
        if message_thread_id is not None:
            body["message_thread_id"] = int(message_thread_id)
        resp = self.transport.request("sendGame", body)
        return {"ok": True, "message_id": response_id(resp),
                "game_short_name": game_short_name}

    def set_game_score(self, user_id: Any, score: int, *,
                       chat_id: Any = None, message_id: Any = None,
                       inline_message_id: str = "", force: bool = False,
                       disable_edit_message: bool = False,
                       game_short_name: str = "") -> dict[str, Any]:
        if isinstance(score, bool) or not isinstance(score, int) \
                or score < 0:
            raise GapError("game score must be a non-negative integer")
        if inline_message_id:
            if chat_id is not None or message_id is not None:
                raise GapError("inline_message_id excludes "
                               "chat_id/message_id")
            body: dict[str, Any] = {
                "user_id": require_id(user_id, "user_id"),
                "score": score,
                "inline_message_id": inline_message_id}
            board_key = f"inline:{inline_message_id}"
        else:
            if chat_id is None or message_id is None:
                raise GapError("setGameScore needs chat_id+message_id "
                               "or inline_message_id")
            body = {"user_id": require_id(user_id, "user_id"),
                    "score": score,
                    "chat_id": require_id(chat_id, "chat_id"),
                    "message_id": require_id(message_id, "message_id")}
            board_key = f"{chat_id}:{message_id}"
        if force:
            body["force"] = True
        if disable_edit_message:
            body["disable_edit_message"] = True
        resp = self.transport.request("setGameScore", body)
        board = self.game_scores.setdefault(
            game_short_name or board_key, {})
        uid = str(user_id)
        # Local board keeps the best score unless forced, mirroring
        # the platform rule the caller would otherwise trip over.
        if force or score > board.get(uid, -1):
            board[uid] = score
        return {"ok": True, "message_id": response_id(resp),
                "board": self.local_leaderboard(
                    game_short_name or board_key)}

    def game_high_scores(self, user_id: Any, *, chat_id: Any = None,
                         message_id: Any = None,
                         inline_message_id: str = ""
                         ) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"user_id": require_id(user_id, "user_id")}
        if inline_message_id:
            body["inline_message_id"] = inline_message_id
        elif chat_id is not None and message_id is not None:
            body["chat_id"] = require_id(chat_id, "chat_id")
            body["message_id"] = require_id(message_id, "message_id")
        else:
            raise GapError("getGameHighScores needs chat_id+message_id "
                           "or inline_message_id")
        resp = self.transport.request("getGameHighScores", body)
        result = resp.get("result")
        return result if isinstance(result, list) else []

    def local_leaderboard(self, board_key: str,
                          limit: int = 10) -> list[dict[str, Any]]:
        board = self.game_scores.get(board_key, {})
        return [{"user_id": u, "score": s, "position": i + 1}
                for i, (u, s) in enumerate(
                    sorted(board.items(), key=lambda kv: -kv[1])
                    [:limit])]

    @staticmethod
    def parse_game_callback(update: dict[str, Any]) -> Optional[str]:
        callback = (update or {}).get("callback_query") or {}
        name = callback.get("game_short_name")
        return str(name) if name else None

    # --------------------------------------------------------- affiliate
    def register_affiliate(self, ref_code: str, *,
                           commission_percent: int) -> dict[str, Any]:
        """Attribution ledger first (catalog remedy); enrollment in
        Telegram's native affiliate program is NOT claimed."""
        if not re.match(r"^[A-Za-z0-9_-]{2,32}$", ref_code or ""):
            raise GapError("ref_code must be [A-Za-z0-9_-]{2,32}")
        if not 0 <= commission_percent <= 90:
            raise GapError("commission_percent must be in [0, 90]")
        if ref_code in self.affiliates:
            raise GapError(f"affiliate {ref_code!r} already registered")
        self.affiliates[ref_code] = _Affiliate(ref_code,
                                               commission_percent)
        link = ""
        if self.bot_username:
            link = (f"https://t.me/{self.bot_username}"
                    f"?start=aff_{ref_code}")
        return {"ref_code": ref_code,
                "commission_percent": commission_percent,
                "link": link, "native_program_enrolled": False}

    def record_referral(self, ref_code: str, user_id: Any
                        ) -> dict[str, Any]:
        affiliate = self.affiliates.get(ref_code)
        if affiliate is None:
            raise GapError(f"unknown affiliate {ref_code!r}")
        uid = require_id(user_id, "user_id")
        if uid in self._referred_by:
            return {"user_id": uid,
                    "ref_code": self._referred_by[uid],
                    "duplicate": True}   # first-touch wins
        self._referred_by[uid] = ref_code
        affiliate.users.add(uid)
        return {"user_id": uid, "ref_code": ref_code,
                "duplicate": False}

    def record_stars_revenue(self, user_id: Any, stars: int
                             ) -> dict[str, Any]:
        """Attribute Stars revenue; commission floors, never rounds up
        money the program has not earned."""
        stars = _stars(stars, "stars")
        ref = self._referred_by.get(str(user_id))
        if ref is None:
            return {"attributed": False, "stars": stars,
                    "commission_stars": 0}
        affiliate = self.affiliates[ref]
        commission = stars * affiliate.commission_percent // 100
        affiliate.stars_revenue += stars
        affiliate.stars_commission += commission
        return {"attributed": True, "ref_code": ref, "stars": stars,
                "commission_stars": commission,
                "native_program_enrolled": False}

    def affiliate_report(self) -> list[dict[str, Any]]:
        return [{"ref_code": a.ref_code,
                 "commission_percent": a.commission_percent,
                 "users": len(a.users),
                 "stars_revenue": a.stars_revenue,
                 "stars_commission": a.stars_commission}
                for a in sorted(self.affiliates.values(),
                                key=lambda a: a.ref_code)]

    # --------------------------------------------------------- fact-check
    def record_fact_check(self, message: dict[str, Any]
                          ) -> Optional[dict[str, Any]]:
        label = parse_fact_check(message)
        if label is None:
            return None
        sighting = dict(label,
                        chat_id=str(message.get("chat_id") or ""),
                        message_id=str(message.get("message_id") or ""),
                        at=time.time())
        self.fact_check_sightings.append(sighting)
        return sighting

    def apply_fact_check(self, *args: Any, **kwargs: Any) -> None:
        raise GapError("Devon never applies fact-check labels; "
                       "recognition/display only")

    # ---------------------------------------------------------- AI editor
    def rewrite_prompt(self, text: str, style: str) -> str:
        text = require_text(text, "text", max_len=4096)
        if style.startswith("translate:"):
            lang = require_text(style.split(":", 1)[1], "language",
                                max_len=40)
            instruction = f"Translate into {lang}, keeping tone/facts."
        elif style in REWRITE_STYLES:
            instruction = REWRITE_STYLES[style]
        else:
            raise GapError(f"unknown rewrite style {style!r} "
                           f"(have: {', '.join(sorted(REWRITE_STYLES))}, "
                           "translate:<lang>)")
        return (f"{instruction}\nPreserve every @mention, URL, number "
                f"and {{placeholder}} exactly.\n\n{text}")

    def rewrite(self, text: str, style: str = "fix_grammar"
                ) -> dict[str, Any]:
        """Devon AI-editor equivalent, labelled vs native composer."""
        prompt = self.rewrite_prompt(text, style)
        if self.llm is None:
            return {"rewritten": None, "prompt": prompt,
                    "native_ai_editor": False,
                    "label": "prompt plan only — no LLM bound"}
        out = require_text(self.llm(prompt), "rewrite output",
                           max_len=8192)
        preserved = all(token in out for token in
                        re.findall(r"@\w+|https?://\S+|\{\w+\}", text))
        return {"rewritten": out, "style": style,
                "tokens_preserved": preserved,
                "native_ai_editor": False}

    def snapshot(self) -> dict[str, Any]:
        return {"paid_reactions": list(self.paid_reactions),
                "game_scores": {k: dict(v) for k, v in
                                self.game_scores.items()},
                "affiliates": self.affiliate_report(),
                "fact_check_sightings": len(self.fact_check_sightings)}
