"""One shared user-mention renderer (lane-tagging-general).

Owner correction 2026-12-02: tagging users is important, and the
earlier fix only applied it to the case he reported. Tagging must
work EVERYWHERE a message is about a user — so every surface renders
its tag through here, never hand-rolls ``@username`` / a plain name
per call site again.

A tag is a REAL platform mention — the user gets notified — never
plain text that looks like a name:

- Telegram: ``@username`` when the username is known; else
  ``<a href="tg://user?id={id}">Name</a>`` (HTML parse mode) when
  the id is numeric. No id and no username → the plain name, flagged
  ``real=False``: an honest name, never a fake tag.
- WhatsApp: ``@<local>`` text PLUS the ``[jid]`` ping list — the
  text alone does not ping (the same shape /tagall uses).
- Discord: ``<@{id}>`` text — Discord renders it as a real mention;
  the Discord adapter declares no ``mentions`` kwarg, so the tag
  lives in the text.

``render_mention`` renders one user; ``tag_text`` prepends the tag
to a message body; ``tag_for_reply`` is the control-reply decision
(tag the sender in groups, nobody in DMs/channels, never double-tag
a reply that already carries authored mentions).
"""
from __future__ import annotations

import html
from dataclasses import dataclass


@dataclass(frozen=True)
class Mention:
    """One rendered mention: the text fragment, the gateway ping
    list, and whether the fragment is a REAL platform mention."""

    text: str
    pings: list[str]
    real: bool


def _platform(value: str) -> str:
    platform = str(value or "").strip().lower()
    if platform in ("wa",):
        return "whatsapp"
    if platform in ("tg", "tgbot", "tgpersonal", "telegram-personal",
                    "telegram-bot"):
        return "telegram"
    return platform


def _name(display_name: str, user_id: str) -> str:
    name = str(display_name or "").strip()
    return name or str(user_id or "").strip() or "there"


def render_mention(platform: str, user_id: str, *,
                   username: str = "",
                   display_name: str = "",
                   allow_html: bool = True) -> Mention:
    """Render the real mention for one user on one platform.

    ``allow_html`` False (a media caption, a Markdown render)
    disables the ``tg://`` anchor -- a Telegram member with no
    username then gets their plain name, honestly not a tag,
    instead of raw HTML the surface cannot parse.
    """
    plat = _platform(platform)
    uid = str(user_id or "").strip()
    handle = str(username or "").strip().lstrip("@")
    name = _name(display_name, uid)
    if plat == "telegram":
        if handle:
            return Mention(f"@{handle}", [], True)
        if uid.isdigit() and allow_html:
            return Mention(
                f'<a href="tg://user?id={uid}">'
                f"{html.escape(name)}</a>", [], True)
        return Mention(name, [], False)
    if plat == "whatsapp":
        if uid:
            local = uid.split("@")[0].strip()
            if local:
                return Mention(f"@{local}", [uid], True)
        return Mention(name, [], False)
    if plat == "discord":
        if uid:
            return Mention(f"<@{uid}>", [], True)
        return Mention(name, [], False)
    return Mention(name, [], False)


def tag_text(platform: str, text: str, user_id: str, *,
             username: str = "", display_name: str = "",
             allow_html: bool = True
             ) -> tuple[str, list[str], bool]:
    """Prepend the user's real mention to ``text``.

    Returns ``(tagged_text, pings, real)``. An empty body becomes
    just the mention. The mention leads — the room sees who the
    message is about before the words.
    """
    mention = render_mention(platform, user_id,
                             username=username,
                             display_name=display_name,
                             allow_html=allow_html)
    body = str(text or "").strip()
    if not mention.text:
        return body, [], False
    if not body:
        return mention.text, list(mention.pings), mention.real
    return f"{mention.text} {body}", list(mention.pings), mention.real


def tag_for_reply(platform: str, kind: str, sender_id: str, *,
                  sender_username: str = "",
                  sender_name: str = "",
                  body: str = "",
                  existing_mentions=None,
                  addressee_id: str = "",
                  addressee_name: str = "",
                  allow_html: bool = True) -> tuple[str, list[str], bool]:
    """The control-reply tagging decision, pure.

    Groups tag their addressee (the sender, or ``addressee_id``
    when the reply is about someone else); DMs and channels tag
    nobody — a DM's sole reader is the addressee, a channel has
    no one user to ping. A reply that already carries authored
    mentions (the claim case) is returned exactly as it is —
    never double-tagged. No sender/addressee id → untagged.
    """
    text = str(body or "")
    if str(kind or "").strip().lower() != "group":
        return text, [], False
    if existing_mentions:
        return text, [str(m) for m in existing_mentions], True
    target = str(addressee_id or "").strip() or str(sender_id or "").strip()
    if not target:
        return text, [], False
    if target == str(sender_id or "").strip():
        username = str(sender_username or "")
        name = str(sender_name or "")
    else:
        username = ""
        name = str(addressee_name or "")
    return tag_text(platform, text, target,
                    username=username, display_name=name,
                    allow_html=allow_html)
