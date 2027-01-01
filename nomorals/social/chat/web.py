"""Web console adapter: the companion, in your browser.

Inbound never flows from a network peer — the console server below
pushes owner messages into the partner runtime directly, and her
replies land here as captured parts. That split is what makes the
console a *view* of the same partner who lives on the social
platforms: same brain, same mood, same memory, same commands — only
the wire is different.

The console server runs in the bot process, inside :meth:`WebAdapter.run`
(the API server is a separate process with no runtime handle, so it
cannot host the console — the same reason the webhook adapter serves
its own HTTP in-process). Endpoints, all JSON:

* ``POST /console/message {"text": ..., "attachments": [{...}]}`` — one
  owner message into the runtime, optionally carrying up to ten
  attachments (photo/file/voice note each:
  ``{name, mime, data_b64, voice?}``, per-file and total bounds,
  type-validated, stored under opaque ids in the media registry so
  the synced transcript re-fetches them on other devices, delivered
  as one ``ChatMessage`` with multiple ``MediaRef`` entries — the
  shape Telegram/WhatsApp inbound media takes; the legacy singular
  ``attachment`` field still works). The batch is atomic: every
  attachment is validated before anything is stored, recorded or
  delivered, and one bad file refuses the whole message naming that
  file — never a silent drop. Replies are captured, not returned
  inline (the browser poll loop drains them — see
  :meth:`WebAdapter.take_parts`). Text may be empty when attachments
  ride (it is the caption). Voice notes can also be recorded
  in-browser (MediaRecorder in both UIs, preview before send,
  5:00 / upload-cap bounds) and ride the same path flagged voice,
  alongside picked files.
* ``GET /console/parts?session_id=...`` — reply parts for that browser
  session (oldest first). Capture is a bounded per-chat log and every
  session drains from its own cursor, so two tabs polling at once each
  receive the complete reply stream instead of splitting parts between
  them. A session first seen on ``POST /console/message`` is registered
  before delivery, so its reply is never behind its cursor; a brand-new
  session starts at the end of the log (no replay into a fresh tab).
  Parts that expire from the bounded log before a session reads them
  are reported as ``dropped``, never silently lost. No ``session_id``
  keeps the legacy shared-cursor drain for old clients.
* ``GET /console/typing?session_id=...`` — whether a typing indicator
  should render (conversation-level state; the session id only keeps
  that session's cursor registration alive).
* ``GET /console/media?id=...`` — the bytes behind a media reply part.
  ``send_media`` captures a structured part (opaque id, kind, mime,
  display name, size, caption — never the server path); the browser
  fetches the bytes with its token in a header (never the URL) and
  renders image/audio/video inline or a download link for documents.
  Media streams: the adapter serves byte ranges from disk in chunks
  (never whole-file in memory), and the console page registers a
  secret-free service worker (``GET /console/media-sw.js``) that adds
  the token header to the media element's own range requests, so
  audio/video play progressively and seek natively with no
  credential in any URL; without a controlling worker the page
  falls back to the header-authenticated blob fetch.
  The registry is bounded (items, bytes, TTL) and, when a media
  store directory is configured, persisted there (bytes copied under
  the opaque id, atomic index, no original path or credential on
  disk) so a bot restart inside the TTL does not kill transcript
  media; expired or vanished media answers an honest 410, never a
  silent blank.
  A send may carry ``client_id`` (the offline outbox's
  exactly-once key): the first delivery records it, and a retry
  with the same id answers the original entry (``duplicate:
  true``) without recording or delivering again — so a browser
  that queued offline, or lost the response, can retry safely.
  Dedupe records are bounded and persist with the transcript.
* ``GET /console/transcript?after=<seq>&limit=<n>`` — the synced
  transcript also carries ``timezone`` (the configured chat
  timezone, ``NM_OWNER_TZ`` / ``NM_PULSE_TIMEZONE``, validated;
  empty when none is configured, so clients render browser-local
  times and say so) for per-entry timestamps and date dividers.
  owner-seat transcript: every owner message and reply part this
  adapter records, bounded and (when a transcript directory is
  configured) persisted across bot restarts, so opening Devon on
  another device or browser shows the same conversation instead of
  that browser's local history only. Entries carry a stable id and
  a monotonic ``seq``; clients merge by id (no duplication, reply
  parts still drain per session — sync never steals a part).
  ``POST /console/transcript/import`` merges a browser's pre-sync
  local history once, deduped by client entry id, sanitized the
  same way the UIs validate local entries (media descriptors only,
  never a path or credential; undelivered sends are refused —
  they never reached Devon, so they stay local-only, labelled).
  ``POST /console/transcript/clear`` clears the synced transcript
  everywhere (epoch bump; synced devices drop their synced copy on
  next sync). Clearing one browser stays a local-only act with a
  local floor, so sync does not resurrect what that browser
  cleared. Devon's memory and session are untouched either way.
  A message may carry ``reply_to: <transcript entry id>`` to quote
  an earlier entry: the client sends only the id, never quoted
  words — the adapter resolves the snapshot (role + capped text)
  from its own synced transcript, stamps the runtime message the
  way Telegram/WhatsApp inbound replies are stamped
  (``ChatMessage.reply_to`` plus ``meta["quoted_text"]`` /
  ``meta["reply_to_text"]`` / ``meta["reply_to_sender"]``), and
  records the server-built quote on the synced entry so other
  devices render it. An id that does not resolve (forged, cleared
  everywhere, or trimmed from the retained window) refuses the
  whole message in words — nothing stored, recorded or delivered
  — instead of fabricating a quote from a client claim.
  whole message in words — nothing stored, recorded or delivered
  — instead of fabricating a quote from a client claim.
  ``POST /console/transcript/edit {"id", "text",
  "device"}`` and
  ``POST /console/transcript/delete {"id", "device"}``
  edit/delete your own synced entries (role ``you`` only —
  Devon's entries, forged ids and already-deleted edits
  refuse in words). A delete leaves a wordless tombstone
  (text and media descriptors gone) keeping only the
  random deleting-device tag; an edit marks the entry
  ``edited`` and keeps only the random origin-device tag
  (claimed names never ride; rows compose the
  owner-chosen presence label, a re-edit re-origins, an
  already-deleted re-delete keeps the first deleter, junk
  strips). Both allocate a fresh
  update seq and ride ``GET /console/transcript`` as ``updates``
  past the client's cursor, so a device that already synced the
  original still honours the change; quote snapshots pointing at
  the entry are rewritten honestly (edited text marked edited,
  deleted target becomes a wordless deleted quote) and each
  changed quoting entry rides sync as its own update past the
  cursor, and replying
  to a deleted entry refuses. Clear-everywhere wipes entries and
  updates together under the epoch bump. Editing the transcript
  never rewrites what Devon already received or remembers — it
  is the shared record both UIs show, labelled as edited.
  ``POST /console/transcript/pin {"id", "pinned",
  "device"}`` pins or
  unpins any synced entry (either role; bounded count with an
  honest cap refusal, forged ids refuse, a deleted entry
  cannot be newly pinned). Pins are held server-side as entry
  ids plus the random origin-device tag only
  (claimed names never ride; rows compose the
  owner-chosen presence label) and ride every ``GET /console/transcript`` as
  ``pins`` snapshots rebuilt from the current entry, so pins
  sync across devices, an edited pin shows current words
  marked edited, and a deleted or aged-out pin shows no words
  at all — never stale text. Clear-everywhere wipes pins with
  the entries; a this-browser clear hides pins at/under its
  local floor in that browser only.
* ``POST /console/transcript/save {"id", "saved",
  "device"}`` saves or
  unsaves any synced entry (either role; larger bounded
  count than pins with an honest cap refusal, forged ids
  refuse, a deleted entry cannot be newly saved). Saved
  messages are held server-side as entry ids plus
  the random origin-device tag only and ride
  every ``GET /console/transcript`` as ``saved`` snapshots
  rebuilt from the current entry, newest saved first, so
  they sync across devices, an edited saved message shows
  current words marked edited, and a deleted or aged-out
  one shows no words at all — never stale text. The saved
  list sits behind a toggle in both UIs (pins stay the few
  always-shown highlights). Clear-everywhere wipes saved
  with the entries; a this-browser clear hides saved
  at/under its local floor in that browser only.
* ``POST /console/favourites {"hash", "pinned"}``
  pins or unpins one favourite place. Places are
  held server-side as canonical hashes only
  (bounded at twelve, honest cap refusal; the
  exact deep-link grammar is re-validated
  server-side, so search words, claimed labels
  or credential-shaped segments refuse and are
  never stored) and ride every
  ``GET /console/transcript`` as ``favourites``
  hashes, labels rebuilt per device — the same
  pinned list on every device. Clear-everywhere
  keeps favourites: they are places, not
  messages.
* ``POST /console/recents {"hash", "clear"}``
  records one recent-place visit (most recent
  first, bounded at eight, oldest evicted) or,
  with ``clear``, forgets every other recent
  place everywhere. Held server-side as
  canonical hashes only under the same
  re-validated grammar and ride every
  ``GET /console/transcript`` as ``recents``
  hashes, labels rebuilt per device — the same
  recent list on every device. Clear-everywhere
  keeps recents: they are places, not messages.
* ``POST /console/current-place {"hash",
  "device"}`` records where the owner currently
  is (canonical search-free hash + random
  per-browser device tag + arrival time) and
  rides every ``GET /console/transcript`` as
  ``current_place``, so another device can show
  it as Elsewhere with its age — never an
  automatic jump. Search state never syncs:
  search words stay in one tab, unstored.
  Clear-everywhere keeps the current place: it
  is a place, not a message.
* ``POST /console/presence {"device", "ui",
  "label"?}`` is one device heartbeat: the
  random per-browser tag, a whitelisted UI
  kind (``web``/``console``) and optionally
  a short owner-chosen device label (bounded,
  never an address or long number; empty
  clears it, absent keeps it) so two devices
  of the same kind are distinguishable — no
  browser, location or address is accepted
  or stored. The registry (cap
  twelve, least-recently-seen evicted, rows
  older than thirty days dropped) rides every
  ``GET /console/transcript`` as ``presence``
  with server last-seen times, so every
  device shows which are online (heartbeat
  inside ninety seconds) and when each was
  last seen. Clear-everywhere keeps presence:
  devices are not messages.
* ``POST /console/owner-typing {"device",
  "ui", "typing"}`` is one composer-activity
  beat: random tag, whitelisted UI kind and
  a boolean only — never composer words,
  length or quote. It rides every transcript
  sync as ``owner_typing`` with a twelve-
  second server expiry, in memory only, so
  every other device shows typing now and
  a closed tab expires honestly.
* ``POST /console/owner-recording
  {"device", "ui", "recording"}`` is one
  voice-recording activity beat: random
  tag, whitelisted UI kind and a boolean
  only — never audio, duration, size or
  transcript. It rides every transcript
  sync as ``owner_recording`` with a
  twelve-second server expiry, in memory
  only, so every other device shows
  recording now and a closed tab expires
  honestly.
* ``POST /console/owner-dictating
  {"device", "ui", "dictating"}`` is one
  dictation activity beat: random tag,
  whitelisted UI kind and a boolean only
  — never words, transcript, language or
  duration. It rides every transcript
  sync as ``owner_dictating`` with a
  twelve-second server expiry, in memory
  only, so every other device shows
  dictating now and a closed tab expires
  honestly.
* ``POST /console/emoji-recents {"emoji"}``
  records one recent-emoji pick (most recent
  first, bounded at sixteen, oldest evicted).
  Only catalog emoji are held server-side —
  anything else, or a claimed name, refuses
  and is never stored — and the list rides
  every ``GET /console/transcript`` as
  ``emoji_recents``, so the picker shows the
  same recent row on every device.
  Clear-everywhere keeps recent emoji: they
  are picks, not messages.
* ``POST /console/preferences`` records a
  partial theme / text-size / audio-speed
  choice (``{"theme"}``, ``{"text_size"}``
  and/or ``{"audio_speed"}``). Only
  whitelisted choices are held server-side —
  anything else refuses atomically and is
  never stored or echoed — and the choice
  rides every ``GET /console/transcript`` as
  ``preferences`` (``null`` while unset, so a
  browser that never chose cannot overwrite
  another device's choices), so every device
  shows the same theme, text size and speed.
  Clear-everywhere keeps preferences: they
  are choices, not messages.
* ``POST /console/notify-preference
  {"notify"}`` records the synced
  notification want (a boolean only —
  anything else refuses and is never stored
  or echoed). The want rides every
  ``GET /console/transcript`` as
  ``notify_want`` (``null`` while unset, so a
  browser that never chose cannot turn
  another device off), so ticking on one
  device wants notifications everywhere and
  unticking turns them off everywhere.
  Browser permission itself never syncs: it
  is per-browser, granted only from an
  explicit tap there, and a device that has
  not allowed it says so instead of
  claiming to notify. Clear-everywhere
  keeps the want: it is a choice, not a
  message.
* ``POST /console/read-state {"read_seq"}``
  records how far the owner has read (a
  whole number only, never past the latest
  synced seq — anything else refuses and is
  never stored or echoed). The read seq
  rides every ``GET /console/transcript``
  as ``read_seq`` (``null`` while unset),
  so reading on one device clears the
  unread count on every device. It only
  ever moves forward (max-merge): a stale
  device can never make a read message
  unread again, and clear-everywhere keeps
  it because seq keeps climbing, so no new
  message can be wrongly read. Clearing in
  one browser only never records a read.
* ``POST /console/draft {"draft",
  "base_rev", "device"?}`` records the
  composer draft (text + pending reply
  quote + attachment count only — files
  and recordings are never stored, and
  only the random per-browser device tag
  rides so another device can name where
  it was written from the presence label;
  claimed names never ride, junk strips)
  under a
  server revision. An edit only lands
  on the revision it was based on: a
  stale device gets a 409 with the
  current draft and can never silently
  overwrite a newer one. The draft
  rides every ``GET /console/transcript``
  as ``composer_draft`` (``rev`` 0 with
  a null draft while unset), so a
  half-written message follows the
  owner across devices — applied only
  over an empty composer or one still
  showing the previous synced draft;
  divergent typing is kept and named,
  never clobbered, and a draft never
  sends itself on any device. Junk
  refuses and is never stored or
  echoed. Clear-everywhere keeps the
  draft: it is unsent words, not a
  message (its quote may then refuse
  honestly at send).
* ``POST /console/outbox {"action", "client_id",
  "item"?}`` syncs a preview of each queued
  offline send (capped words + attachment
  descriptors only — payload bytes never leave
  the browser that queued it, and the send
  retries only there). ``register`` upserts the
  preview, ``remove`` drops it when the origin
  device delivered or finally failed it,
  ``cancel`` from any device drops it and
  leaves a tombstone the message intake
  refuses, so a late retry cannot deliver a
  cancelled send, and ``ack`` lets the origin
  device clear its tombstone. The list rides
  every ``GET /console/transcript`` as
  ``outbox_items`` + ``outbox_cancelled``, so
  another device sees what is still queued and
  can cancel it. Delivery stays exactly-once
  through the ``client_id`` dedupe; cancelling
  an already-delivered send refuses in words.
  Clear-everywhere keeps the registry: queued
  sends are not messages yet.
* ``POST /console/undelivered {"action", "client_id",
  "item"?}`` syncs a finally-failed send's words
  (capped text + attachment descriptors only — bytes
  were never kept), so another device can resend or
  dismiss it. ``register`` upserts, ``resolve`` drops
  it and leaves a tombstone so a stale device cannot
  resurrect a dismissed/resent send, and ``ack``
  clears a tombstone the origin device honoured.
  The list rides every ``GET /console/transcript``
  as ``undelivered_items`` + ``undelivered_resolved``.
  Clear-everywhere keeps the registry: undelivered
  sends never reached Devon, so they are not
  transcript messages.
* ``POST /console/reminders {"id", "remind_at"}`` sets a
  remind-me on any synced entry (either role; bounded count
  with an honest cap refusal, forged ids refuse, a deleted
  entry cannot be newly reminded about, past/too-far times
  refuse in words), ``POST /console/reminders/cancel {"id"}``
  cancels one by reminder id,
  ``POST /console/reminders/snooze {"id", "remind_at"}``
  moves one pending reminder to a new due time (same
  past/too-far refusals, forged ids refuse, a duplicate
  entry+time refuses, nothing changes on refusal), and
  ``GET /console/reminders``
  lists pending ones. Reminders are held server-side as
  entry ids + due times only (persisted beside the
  transcript) and ride every ``GET /console/transcript`` as
  ``reminders`` snapshots rebuilt from the current entry,
  soonest first, so they sync across devices and never
  carry stale words. When due, Devon surfaces a Devon-side
  transcript entry quoting the original honestly (edited
  marked, deleted/aged-out wordless, late labelled) exactly
  once across restart. Clear-everywhere wipes pending
  reminders with the entries; a this-browser clear hides
  reminders at/under its local floor in that browser only.
* ``POST /console/transcript/react {"id", "emoji", "device"}``
  places the
  owner seat's one reaction on any synced entry from a bounded
  emoji set (empty emoji, or the same emoji again, clears it;
  another emoji replaces it). Reactions are held server-side
  and ride every ``GET /console/transcript`` as ``reactions``,
  so they sync across devices; forged ids and emoji outside
  the set refuse, deleted entries cannot be newly reacted to,
  and Devon receives the same ``meta.service == "reaction"``
  shape a Telegram group reaction takes. Clear-everywhere
  wipes reactions with the entries; a this-browser clear hides
  reactions at/under its local floor.
* ``GET /console/commands?q=<prefix>&limit=<n>`` — slash-command
  suggestions for the composer, from Devon's real command
  registry (``CONTROL_COMMANDS`` + ``COMMAND_DETAILS`` in
  ``control.py`` — the same source ``/help`` and ``/menu``
  render): exact/prefix/substring ranked, bounded (limit
  clamped to 25), each with a capped description and usage.
  Owner-seat only (same header auth); an empty ``q`` leads
  with the front-door commands, then alphabetical. Nothing
  here is invented client-side — a command the registry does
  not carry is never suggested, and an unknown slash typed
  anyway still sends as an ordinary message.
* ``GET /health`` — ``{"ok": true, "platform": "web"}``.
* ``GET /`` and ``GET /console`` — the console page itself (static,
  secret-free; the page sends the token in the ``X-Console-Token``
  header from tab storage, never in the URL). Its transcript persists
  in browser local storage (text plus opaque media descriptors only —
  never the token, never a server path), so a reload or a new tab
  restores the conversation and re-fetches media inside its TTL,
  matching the Vercel UI; expired media and undelivered sends render
  honestly instead of vanishing. The page also syncs the
  server-side transcript (above), merging by entry id; clearing
  offers this-browser-only and everywhere as distinct acts.

Authentication is header-only: the ``X-Console-Token`` header must
match ``chat.web_console_token`` when one is configured. The legacy
``?token=`` query shape is refused outright (code
``token_in_query``), even alongside a valid header — credentials in
URLs leak into logs, history and referrers, so the refusal names the
migration instead of silently accepting. No token configured means
localhost-only binding plus a warning at bind — the same stance as
the API server's no-token warning.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ...core.limits import register_cap
from ...core.logging_setup import get_logger
from .base import ChatAdapter, ChatKind, ChatMessage, ChatRef, IncomingHandler, MediaRef, SendResult

__all__ = ["WebAdapter"]

_CONSOLE_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devon — Web Console</title>
<script data-theme-boot>(function(){try{var c=localStorage.getItem("devon.theme.v1");if(c!=="light"&&c!=="dark")c="auto";var d=c==="dark"||(c==="auto"&&window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.dataset.theme=d?"dark":"light";document.documentElement.style.colorScheme=d?"dark":"light";var ts=localStorage.getItem("devon.textsize.v1");var sc={small:"0.9",default:"1",large:"1.15",xlarge:"1.3"};if(!sc[ts])ts="default";document.documentElement.dataset.textsize=ts;document.documentElement.style.setProperty("--text-scale",sc[ts]);}catch(e){document.documentElement.dataset.theme="dark";document.documentElement.dataset.textsize="default";}})();</script>
<style>
:root{--text-scale:1;--bg:#101418;--panel:#1d2630;--panel2:#161e27;--text:#e8edf2;--muted:#9fb0c0;--line:#33404e;--accent:#6ea8fe;--accent-soft:rgba(110,168,254,.12);--you:#2456a6;--quote-text:#c7d5e4;--warn:#e0a458;--warn-soft:rgba(224,164,88,.12);--queued:#7aa7e0;--err:#e06c5c;--mark:#ffe08a;--mark-text:#101418;color-scheme:dark}
:root[data-theme="light"]{--bg:#f4f5f8;--panel:#ffffff;--panel2:#eceef3;--text:#171a21;--muted:#4c5566;--line:#c3cad6;--accent:#1f5fd0;--accent-soft:rgba(31,95,208,.12);--you:#c9dcfb;--quote-text:#2c3a4d;--warn:#b97a1a;--warn-soft:rgba(185,122,26,.14);--queued:#2f6db3;--err:#c22f27;--mark:#ffe08a;--mark-text:#171a21;color-scheme:light}
body{font-family:system-ui,sans-serif;font-size:calc(16px*var(--text-scale,1));line-height:1.5;margin:0;background:var(--bg);color:var(--text)}
#text,#search,textarea.editbox{font:inherit}
.textsize{display:inline-flex;gap:4px;align-items:center;margin-bottom:8px;vertical-align:top}
.textsize button{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 10px}
.textsize button:disabled{opacity:.4;cursor:default}
#themebtn{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 12px;margin-bottom:8px}
textarea,input,select{background:var(--panel);color:var(--text);border:1px solid var(--line)}
button{background:var(--panel2);color:var(--text);border:1px solid var(--line)}
main{max-width:820px;margin:0 auto;padding:20px}
#log{display:flex;flex-direction:column;gap:10px;min-height:50vh}
.row{max-width:85%;padding:10px 14px;border-radius:14px;white-space:pre-wrap;word-break:break-word}
.you{align-self:flex-end;background:var(--you)}.devon{align-self:flex-start;background:var(--panel)}
form{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;align-items:center}textarea{flex:1;min-height:48px;border-radius:10px;padding:10px}
#attachname{color:var(--muted);font-size:.9em}form.dragover{outline:2px dashed var(--accent);outline-offset:4px;border-radius:10px}label.voice{color:var(--muted);font-size:.9em}
#recstate{color:var(--muted);font-size:.9em}#recpreview{display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap}
#recpreview[hidden]{display:none}#recaudio{height:36px;max-width:260px}
#record[aria-pressed="true"]{color:var(--err)}
button{border-radius:10px;padding:0 18px;cursor:pointer}#meta{color:var(--muted);min-height:1.4em;margin-top:8px}
input[type=password]{width:100%;padding:10px;border-radius:10px;margin:8px 0}
.row img,.row video{max-width:100%;border-radius:10px;display:block}
.row audio{width:100%}.row a{color:var(--accent)}
.row.undelivered{outline:1px dashed var(--warn)}
.row.queued{outline:1px dashed var(--queued)}
.quote{border-left:3px solid var(--accent);padding:2px 8px;margin-bottom:6px;
color:var(--quote-text);background:var(--accent-soft);border-radius:6px;font-size:.92em}
button.reply,button.copybtn,button.listenbtn,button.editbtn,button.deletebtn,button.pinbtn,button.savebtn,button.reactbtn{background:none;
border:1px solid var(--line);color:var(--muted);padding:2px 10px;
margin-top:6px;margin-right:6px;font-size:.85em}
.row.deleted{opacity:.65;font-style:italic}
.editedmark{color:var(--muted);font-size:.85em;margin-top:4px}
.datedivider{align-self:center;color:var(--muted);font-size:.8em;
padding:2px 10px;border-radius:999px;background:var(--panel);margin:4px 0}
.stamp{color:var(--muted);font-size:.78em;margin-top:4px;text-align:right}
textarea.editbox{width:100%;min-height:56px;border-radius:8px;
padding:8px;margin-top:6px}
#replybar{display:flex;gap:8px;align-items:center;margin-top:10px;color:var(--quote-text)}
#replybar[hidden]{display:none}#replycancel{padding:2px 10px}
#searchbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0}
#search{flex:1;min-width:220px;padding:10px;border-radius:10px}
#searchstatus{color:var(--muted);font-size:.9em}
mark.searchmark{background:var(--mark);color:var(--mark-text);border-radius:3px;padding:0 1px}
.codeblock{margin:6px 0;border-radius:8px;background:rgba(0,0,0,.3);overflow:hidden}
.codeblockhead{display:flex;justify-content:space-between;align-items:center;padding:4px 10px;font-size:.8em;opacity:.85}
.codeblocklang{font-family:ui-monospace,monospace;text-transform:lowercase}
.codeblockcopy{background:none;border:1px solid currentColor;border-radius:6px;color:inherit;padding:2px 10px;cursor:pointer}
.codeblockpre{margin:0;padding:10px 12px;overflow-x:auto;white-space:pre;word-break:normal;font-family:ui-monospace,Menlo,monospace;font-size:.88em;line-height:1.45}
.inlinecode{font-family:ui-monospace,Menlo,monospace;font-size:.92em;background:rgba(0,0,0,.25);border-radius:4px;padding:0 4px}
.richparagraph{margin:.35em 0}
.richparagraph:first-child{margin-top:0}
.richparagraph:last-child{margin-bottom:0}
.richheading{margin:.5em 0 .3em;line-height:1.3}
h1.richheading{font-size:1.35em}
h2.richheading{font-size:1.22em}
h3.richheading{font-size:1.12em}
h4.richheading,h5.richheading,h6.richheading{font-size:1.02em}
.richquote{margin:.4em 0;padding:2px 10px;border-left:3px solid var(--accent);opacity:.92}
.richlist{margin:.35em 0;padding-left:1.5em}
.richli{margin:.15em 0}
.richli-1{margin-left:1.2em}
.richli-2{margin-left:2.4em}
.richli-3{margin-left:3.6em}
.richlink{color:var(--accent);text-decoration:underline;word-break:break-all}
.richrule{border:none;border-top:1px solid currentColor;opacity:.35;margin:.6em 0}
.richtable-wrap{overflow-x:auto;margin:.4em 0}
.richtable{border-collapse:collapse}
.richth,.richtd{border:1px solid currentColor;padding:4px 8px;text-align:left;vertical-align:top}
.richth{font-weight:700;background:rgba(127,127,127,.18)}
.searchline{margin-top:6px;font-size:.92em}
.row.searchcurrent{outline:2px solid var(--accent);outline-offset:2px}
#pinbar{display:flex;flex-direction:column;gap:6px;margin:10px 0}
#pinbar[hidden]{display:none}
.pinitem{display:flex;gap:8px;align-items:center;border-left:3px solid var(--warn);padding:4px 8px;background:var(--warn-soft);border-radius:6px}
.pinjump{background:none;border:none;color:var(--text);text-align:left;flex:1;padding:2px 4px}
.pinunpin{background:none;border:1px solid var(--line);color:var(--muted);padding:2px 10px;font-size:.85em}
.row.pincurrent{outline:2px solid var(--warn);outline-offset:2px}
.row.msgcurrent{outline:2px solid var(--accent);outline-offset:2px}
#savedtoggle{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 12px;margin:10px 0 0}
#savedbar{display:flex;flex-direction:column;gap:6px;margin:10px 0;max-height:40vh;overflow-y:auto}
#savedbar[hidden]{display:none}
.saveditem{display:flex;gap:8px;align-items:center;border-left:3px solid var(--accent);padding:4px 8px;background:var(--accent-soft);border-radius:6px}
.savedjump{background:none;border:none;color:var(--text);text-align:left;flex:1;padding:2px 4px}
.savedunsave{background:none;border:1px solid var(--line);color:var(--muted);padding:2px 10px;font-size:.85em}
.savedempty{color:var(--muted);font-size:.9em;padding:4px 8px}
.row.savedcurrent{outline:2px solid var(--accent);outline-offset:2px}
#remindtoggle{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 12px;margin:10px 0 0}
#remindbar{display:flex;flex-direction:column;gap:6px;margin:10px 0;max-height:40vh;overflow-y:auto}
#remindbar[hidden]{display:none}
.reminditem{display:flex;gap:8px;align-items:center;border-left:3px solid var(--warn);padding:4px 8px;background:var(--warn-soft);border-radius:6px}
.remindjump{background:none;border:none;color:var(--text);text-align:left;flex:1;padding:2px 4px}
.remindcancel{background:none;border:1px solid var(--line);color:var(--muted);padding:2px 10px;font-size:.85em}
.remindempty{color:var(--muted);font-size:.9em;padding:4px 8px}
#remindchooser{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0;padding:8px;border:1px solid var(--line);border-radius:6px}
#remindchooser[hidden]{display:none}
#threadbar{display:flex;flex-direction:column;gap:6px;margin:10px 0;max-height:40vh;overflow-y:auto}
#threadbar[hidden]{display:none}
.threadhead{display:flex;gap:8px;align-items:center}
.threadtitle{flex:1;font-weight:600}
.threadclose{background:none;border:1px solid var(--line);color:var(--muted);padding:2px 10px;font-size:.85em}
.threaditem{display:flex;gap:8px;align-items:center;border-left:3px solid var(--warn);padding:4px 8px;background:var(--warn-soft);border-radius:6px}
.threaditem.threadfocus{outline:2px solid var(--accent);outline-offset:1px}
.threadjump{background:none;border:none;color:var(--text);text-align:left;flex:1;padding:2px 4px}
.threadmissing,.threadempty{color:var(--muted);font-size:.9em;padding:4px 8px}
.reactbar{display:flex;gap:4px;flex-wrap:wrap;margin-top:6px}
button.reactbtn{padding:2px 8px;margin-top:0;margin-right:0}
button.reactbtn.on{border-color:var(--warn);background:var(--warn-soft);color:var(--text)}
#clear,#clearall,#exportmd,#exportjson,#importlabel{margin-top:10px;background:none;color:var(--muted);border:1px solid var(--line);padding:6px 12px}
#jumpnew{position:sticky;bottom:12px;margin-top:10px;background:var(--you);color:var(--text);border:none;padding:8px 16px}
#jumpnew[hidden]{display:none}
#notifystatus{color:var(--muted);font-size:.9em}
button.mediaopen{background:none;border:none;padding:0;cursor:zoom-in;display:block;max-width:100%}
button.mediaopen:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
#lightbox{position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.92);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:16px;box-sizing:border-box}
#lightbox[hidden]{display:none}
#lightboximg{max-width:100%;max-height:78vh;object-fit:contain;border-radius:8px}
#lightboxstatus{color:#e8edf2}
#lightboxcaption{color:#e8edf2;text-align:center;white-space:pre-wrap;word-break:break-word;max-width:90vw}
#lightboxbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;justify-content:center}
.lightboxbtn{background:none;color:#e8edf2;border:1px solid var(--line);border-radius:8px;padding:6px 14px;cursor:pointer;text-decoration:none}
.lightboxbtn:disabled{opacity:.4;cursor:default}
#lightboxcounter{color:#9fb0c0}
#slashbox{display:flex;flex-direction:column;gap:2px;margin-top:10px;
border:1px solid var(--line);border-radius:10px;padding:6px;background:var(--panel2)}
#slashbox[hidden]{display:none}
.slashitem{display:flex;gap:10px;align-items:baseline;text-align:left;
background:none;border:none;color:var(--text);padding:6px 8px;border-radius:6px;
cursor:pointer;width:100%}
.slashitem.active{background:var(--accent-soft)}
.slashname{font-family:ui-monospace,monospace;color:var(--accent);white-space:nowrap}
.slashdesc{color:var(--muted);font-size:.9em;overflow:hidden;
text-overflow:ellipsis;white-space:nowrap}
.slashnote{color:var(--muted);font-size:.9em;padding:6px 8px}
#emojibox{display:flex;flex-direction:column;gap:6px;margin-top:10px;
border:1px solid var(--line);border-radius:10px;padding:8px;background:var(--panel2)}
#emojibox[hidden]{display:none}
#emojisearch{padding:8px 10px;border-radius:8px}
#emojirecent{display:flex;flex-wrap:wrap;gap:2px;align-items:center}
.emojirecentlabel{color:var(--muted);font-size:.85em;margin-right:4px}
#emojigrid{display:grid;gap:2px;grid-template-columns:repeat(8,1fr);
max-height:240px;overflow-y:auto}
button.emojiitem{background:none;border:none;cursor:pointer;
font-size:1.35em;line-height:1.2;padding:6px 0;border-radius:8px}
button.emojiitem:hover,button.emojiitem:focus-visible{
background:var(--accent-soft);outline:none}
#emojinote{color:var(--muted);font-size:.9em}
#audiospeedbtn{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 12px;margin-bottom:8px}
button.audiospeedbtn{background:none;border:1px solid var(--line);color:var(--muted);padding:2px 10px;margin-top:6px;font-size:.85em}
.audiowrap{display:block}
#shortcutsbtn{background:none;border:1px solid var(--line);color:var(--muted);padding:6px 12px;margin-bottom:8px}
#shortcutsmodal{position:fixed;inset:0;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;z-index:60}
#shortcutsmodal[hidden]{display:none}
.shortcutscard{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:12px;padding:20px;max-width:560px;width:calc(100% - 40px);max-height:85vh;overflow-y:auto}
#shortcutslist{display:grid;grid-template-columns:auto 1fr;gap:8px 16px}
#shortcutslist dt{white-space:nowrap}
#shortcutslist dd{margin:0;color:var(--muted)}
#shortcutslist kbd{font-family:ui-monospace,monospace;background:var(--panel2);border:1px solid var(--line);border-radius:6px;padding:2px 8px;color:var(--text)}
#breadcrumbs{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0;font-size:.9em}
#breadcrumbs[hidden]{display:none}
.breadcrumb-link{color:var(--muted);text-decoration:none}
.breadcrumb-link:hover,.breadcrumb-link:focus-visible{color:var(--text);text-decoration:underline}
.breadcrumb-current{color:var(--text);font-weight:600}
.breadcrumb-sep{color:var(--muted)}
#recents{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#recents[hidden]{display:none}
#elsewhere{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#elsewhere[hidden]{display:none}
#presence{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#presence[hidden]{display:none}
#owner-typing{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#owner-typing[hidden]{display:none}
#owner-recording{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#owner-recording[hidden]{display:none}
#owner-dictating{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
#owner-dictating[hidden]{display:none}
.recent-title{color:var(--muted);font-weight:600}
.recent-link{color:var(--muted);text-decoration:none}
.recent-link:hover,.recent-link:focus-visible{color:var(--text);text-decoration:underline}
.recent-current{color:var(--text);font-weight:600}
.recent-clear{color:var(--muted);background:none;border:none;cursor:pointer;font:inherit;padding:0}
.recent-clear:hover,.recent-clear:focus-visible{color:var(--text);text-decoration:underline}
#favourites{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0 8px;font-size:.9em}
.favourite-title{color:var(--muted);font-weight:600}
.favourite-link{color:var(--muted);text-decoration:none}
.favourite-link:hover,.favourite-link:focus-visible{color:var(--text);text-decoration:underline}
.favourite-current{color:var(--text);font-weight:600}
.favourite-toggle,.favourite-drop{color:var(--muted);background:none;border:none;cursor:pointer;font:inherit;padding:0}
.favourite-toggle:hover,.favourite-toggle:focus-visible,.favourite-drop:hover,.favourite-drop:focus-visible{color:var(--text);text-decoration:underline}
.favourite-toggle:disabled{cursor:default;opacity:.6;text-decoration:none}
.favourite-full{color:var(--muted)}
</style></head><body><main>
<h1>Devon</h1>
<button id="themebtn" type="button" aria-label="Theme: Auto. Activate to change theme">Theme: Auto</button>
<span class="textsize" role="group" aria-label="Text size"><button id="textsizedown" type="button" aria-label="Smaller text" title="Smaller text">A−</button><button id="textsizereset" type="button" aria-label="Text: Default (100%). Activate to reset text size" title="Reset text size">Text: Default</button><button id="textsizeup" type="button" aria-label="Larger text" title="Larger text">A+</button></span>
<button id="audiospeedbtn" type="button" data-audio-speed="1" aria-label="Speed: 1× (normal). Activate to change audio playback speed" title="Audio playback speed — activate to change">Speed: 1× (normal)</button>
<button id="shortcutsbtn" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="shortcutsmodal" title="Keyboard shortcuts (Ctrl/Cmd + /)">Shortcuts</button>
<p>Real Devon console — same runtime, memory, settings and commands as chat.
Try <code>/menu</code> or <code>/settings</code>.</p>
<nav id="breadcrumbs" aria-label="Breadcrumb" hidden></nav>
<nav id="recents" aria-label="Recent places" hidden></nav>
<nav id="elsewhere" aria-label="Current place on another device" hidden></nav>
<nav id="presence" aria-label="Devices online and last seen" hidden></nav>
<nav id="owner-typing" aria-label="Typing activity on another device" hidden></nav>
<nav id="owner-recording" aria-label="Voice recording activity on another device" hidden></nav>
<nav id="owner-dictating" aria-label="Dictation activity on another device" hidden></nav>
<nav id="favourites" aria-label="Favourite places"></nav>
<div id="tokenbox" hidden><label>Console token
<input id="token" type="password" autocomplete="current-password"></label>
<button id="savetoken" type="button">Save for this tab</button></div>
<div id="searchbar"><input id="search" type="search"
placeholder="Search this transcript — text, captions, file names"
aria-label="Search transcript" autocomplete="off">
<button id="searchprev" type="button">Prev</button>
<button id="searchnext" type="button">Next</button>
<button id="searchclear" type="button">Clear search</button>
<button id="searchlink" type="button">Copy search link</button>
<span id="searchvisibility">Search stays in this tab — search words never sync or store. Copy search link shares it only when you choose.</span>
<label>From <select id="searchrole" aria-label="Filter search by sender"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label>
<label><input id="searchmedia" type="checkbox"> With media</label>
<label><input id="searchsaved" type="checkbox"> Saved only</label>
<label><input id="searchpinned" type="checkbox"> Pinned only</label>
<label>When <select id="searchdate" aria-label="Filter search by date"><option value="all">Any time</option><option value="today">Today</option><option value="yesterday">Yesterday</option><option value="week">Last 7 days</option><option value="custom">Custom range</option></select></label>
<label><input id="searchfrom" type="date" aria-label="Search from date" hidden></label>
<label><input id="searchto" type="date" aria-label="Search to date" hidden></label>
<span id="searchstatus" role="status"></span></div>
<div id="pinfilters" hidden><input id="pinsearch" type="search" placeholder="Search pinned messages" aria-label="Search pinned messages"><label>From <select id="pinrole" aria-label="Filter pinned by sender"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><label>Media <select id="pinmedia" aria-label="Filter pinned by media"><option value="all">All</option><option value="with">With media</option><option value="without">Without media</option></select></label><span id="pinstatus" role="status"></span></div>
<div id="pinbar" hidden aria-label="Pinned messages"></div>
<button id="savedtoggle" type="button" aria-expanded="false" aria-controls="savedbar">Saved (0) — show</button>
<div id="savedfilters" hidden><input id="savedsearch" type="search" placeholder="Search saved messages" aria-label="Search saved messages"><label>From <select id="savedrole" aria-label="Filter saved by sender"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><label>Media <select id="savedmedia" aria-label="Filter saved by media"><option value="all">All</option><option value="with">With media</option><option value="without">Without media</option></select></label><span id="savedstatus" role="status"></span></div>
<div id="savedbar" hidden aria-label="Saved messages"></div>
<button id="remindtoggle" type="button" aria-expanded="false" aria-controls="remindbar">Reminders (0) — show</button>
<div id="remindfilters" hidden><input id="remindsearch" type="search" placeholder="Search pending reminders" aria-label="Search pending reminders"><label>From <select id="remindrole" aria-label="Filter reminders by sender"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><label>Media <select id="remindmedia" aria-label="Filter reminders by media"><option value="all">All</option><option value="with">With media</option><option value="without">Without media</option></select></label><span id="remindstatus" role="status"></span></div>
<div id="remindbar" hidden aria-label="Pending reminders"></div>
<div id="remindchooser" hidden role="group" aria-label="Remind me about this message"><span id="remindchooserlabel"></span><button id="remind1h" type="button">In 1 hour</button><button id="remindtomorrow" type="button">Tomorrow 9am</button><label>Custom <input id="remindcustom" type="datetime-local" aria-label="Custom reminder time"></label><button id="remindcustomset" type="button">Set reminder</button><button id="remindchoosercancel" type="button">Cancel</button></div>
<div id="threadbar" hidden aria-label="Reply thread"></div>
<div id="log" aria-live="polite"></div>
<button id="jumpnew" type="button" hidden>New messages</button>
<div id="meta" role="status"></div>
<button id="clear" type="button">Clear this browser</button>
<button id="clearall" type="button">Clear everywhere</button>
<button id="exportmd" type="button">Export Markdown</button>
<button id="exportjson" type="button">Export JSON</button>
<button id="gallerytoggle" type="button" aria-expanded="false" aria-controls="gallerybar">Gallery</button>
<button id="linkstoggle" type="button" aria-expanded="false" aria-controls="linksbar">Links</button>
<button id="codetoggle" type="button" aria-expanded="false" aria-controls="codebar">Code</button>
<button id="reactionstoggle" type="button" aria-expanded="false" aria-controls="reactionsbar">Reactions</button>
<button id="threadstoggle" type="button" aria-expanded="false" aria-controls="threadsbar">Threads</button><button id="outboxtoggle" type="button" aria-expanded="false" aria-controls="outboxbar">Outbox</button><button id="undeliveredtoggle" type="button" aria-expanded="false" aria-controls="undeliveredbar">Undelivered</button><button id="editedtoggle" type="button" aria-expanded="false" aria-controls="editedbar">Edited &amp; deleted</button><button id="quotedtoggle" type="button" aria-expanded="false" aria-controls="quotedbar">Quoted</button><button id="voicetoggle" type="button" aria-expanded="false" aria-controls="voicebar">Voice</button><button id="documentstoggle" type="button" aria-expanded="false" aria-controls="documentsbar">Documents</button><button id="imagestoggle" type="button" aria-expanded="false" aria-controls="imagesbar">Images</button><button id="videotoggle" type="button" aria-expanded="false" aria-controls="videobar">Video</button><button id="hometoggle" type="button" aria-expanded="false" aria-controls="homebar">Home</button><button id="attachmentstoggle" type="button" aria-expanded="false" aria-controls="attachmentsbar">Attachments</button><button id="activitytoggle" type="button" aria-expanded="false" aria-controls="activitybar">Activity</button><button id="pendingtoggle" type="button" aria-expanded="false" aria-controls="pendingbar">Pending</button><button id="markstoggle" type="button" aria-expanded="false" aria-controls="marksbar">Marks</button><button id="conversationtoggle" type="button" aria-expanded="false" aria-controls="conversationbar">Conversation</button><button id="contenttoggle" type="button" aria-expanded="false" aria-controls="contentbar">Content</button>
<button id="statstoggle" type="button" aria-expanded="false" aria-controls="statsbar">Stats</button><button id="panelcloseall" type="button" disabled title="No panels open">Close panels</button>
<label id="importlabel">Import preview<input id="importfile" type="file" accept=".json,application/json" hidden></label>
<div id="gallerybar" hidden aria-label="Media gallery"><div id="galleryhead" role="status"></div><label>Show <select id="galleryfilter" aria-label="Gallery kind filter"><option value="all">All media</option><option value="image">Images</option><option value="audio">Audio</option><option value="video">Video</option><option value="document">Documents</option></select></label><div id="gallerygrid"></div><div id="gallerylist"></div><button id="galleryclose" type="button">Close gallery</button></div>
<div id="linksbar" hidden aria-label="Links panel"><div id="linkshead" role="status"></div><input id="linkssearch" type="search" placeholder="Search links in this window" aria-label="Search links"><div id="linkslist"></div><button id="linksclose" type="button">Close links</button></div>
<div id="codebar" hidden aria-label="Code snippets panel"><div id="codehead" role="status"></div><input id="codesearch" type="search" placeholder="Search code in this window" aria-label="Search code snippets"><div id="codelist"></div><button id="codeclose" type="button">Close code</button></div>
<div id="reactionsbar" hidden aria-label="Reactions panel"><div id="reactionshead" role="status"></div><input id="reactionssearch" type="search" placeholder="Search reacted messages in this window" aria-label="Search reacted messages"><div id="reactionslist"></div><button id="reactionsclose" type="button">Close reactions</button></div>
<div id="threadsbar" hidden aria-label="Threads panel"><div id="threadshead" role="status"></div><input id="threadssearch" type="search" placeholder="Search reply threads in this window" aria-label="Search reply threads"><div id="threadslist"></div><button id="threadsclose" type="button">Close threads</button></div>
<div id="outboxbar" hidden aria-label="Outbox panel"><div id="outboxhead" role="status"></div><input id="outboxsearch" type="search" placeholder="Search queued messages in this browser" aria-label="Search queued messages"><button id="outboxretry" type="button">Retry now</button><div id="outboxlist"></div><button id="outboxclose" type="button">Close outbox</button></div><div id="undeliveredbar" hidden aria-label="Undelivered panel"><div id="undeliveredhead" role="status"></div><input id="undeliveredsearch" type="search" placeholder="Search undelivered messages" aria-label="Search undelivered messages"><div id="undeliveredlist"></div><button id="undeliveredclose" type="button">Close undelivered</button></div><div id="editedbar" hidden aria-label="Edited and deleted panel"><div id="editedhead" role="status"></div><input id="editedsearch" type="search" placeholder="Search edited and deleted messages in this window" aria-label="Search edited and deleted messages"><label>Show <select id="editedfilter" aria-label="Edited or deleted filter"><option value="all">Edited and deleted</option><option value="edited">Edited only</option><option value="deleted">Deleted only</option></select></label><div id="editedlist"></div><button id="editedclose" type="button">Close edited &amp; deleted</button></div><div id="quotedbar" hidden aria-label="Quoted panel"><div id="quotedhead" role="status"></div><input id="quotedsearch" type="search" placeholder="Search quoted replies in this window" aria-label="Search quoted replies"><label>Show <select id="quotedfilter" aria-label="Quoted parent filter"><option value="all">All quoted</option><option value="in-window">Quoted in this window</option><option value="outside">Quoted not in this window</option></select></label><div id="quotedlist"></div><button id="quotedclose" type="button">Close quoted</button></div><div id="voicebar" hidden aria-label="Voice panel"><div id="voicehead" role="status"></div><input id="voicesearch" type="search" placeholder="Search voice and audio in this window" aria-label="Search voice and audio"><label>Show <select id="voicefilter" aria-label="Voice filter"><option value="all">All voice and audio</option><option value="voice">Voice notes</option><option value="audio">Other audio</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="voicelist"></div><button id="voiceclose" type="button">Close voice</button></div><div id="documentsbar" hidden aria-label="Documents panel"><div id="documentshead" role="status"></div><input id="documentssearch" type="search" placeholder="Search documents in this window" aria-label="Search documents"><label>Show <select id="documentsfilter" aria-label="Documents filter"><option value="all">All documents</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="documentslist"></div><button id="documentsclose" type="button">Close documents</button></div><div id="imagesbar" hidden aria-label="Images panel"><div id="imageshead" role="status"></div><input id="imagessearch" type="search" placeholder="Search images in this window" aria-label="Search images"><label>Show <select id="imagesfilter" aria-label="Images filter"><option value="all">All images</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="imageslist"></div><button id="imagesclose" type="button">Close images</button></div><div id="videobar" hidden aria-label="Video panel"><div id="videohead" role="status"></div><input id="videosearch" type="search" placeholder="Search videos in this window" aria-label="Search videos"><label>Show <select id="videofilter" aria-label="Video filter"><option value="all">All videos</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="videolist"></div><button id="videoclose" type="button">Close video</button></div><div id="attachmentsbar" hidden aria-label="Attachments overview"><div id="attachmentshead" role="status"></div><div id="attachmentslatest"></div><input id="attachmentssearch" type="search" placeholder="Search all attachments in this window" aria-label="Search attachments"><label>Kind <select id="attachmentskind" aria-label="Attachment kind filter"><option value="all">All kinds</option><option value="image">Images</option><option value="audio">Audio</option><option value="voice">Voice notes</option><option value="video">Video</option><option value="document">Documents</option></select></label><label>From <select id="attachmentssender" aria-label="Attachment sender filter"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="attachmentslist"></div><button id="attachmentsclose" type="button">Close attachments</button></div><div id="activitybar" hidden aria-label="Activity overview"><div id="activityhead" role="status"></div><div id="activitylatest"></div><input id="activitysearch" type="search" placeholder="Search recent activity in this window" aria-label="Search activity"><label>Day <select id="activityday" aria-label="Activity day filter"><option value="all">All days</option><option value="today">Today</option><option value="yesterday">Yesterday</option><option value="earlier">Earlier</option><option value="future">Future-dated</option><option value="notime">No recorded time</option></select></label><label>From <select id="activitysender" aria-label="Activity sender filter"><option value="all">Everyone</option><option value="you">Mine</option><option value="devon">Devon's</option></select></label><div id="activitylist"></div><button id="activityclose" type="button">Close activity</button></div><div id="pendingbar" hidden aria-label="Pending overview"><div id="pendinghead" role="status"></div><input id="pendingsearch" type="search" placeholder="Search everything pending" aria-label="Search pending"><label>Kind <select id="pendingkind" aria-label="Pending kind filter"><option value="all">All pending</option><option value="scheduled">Scheduled</option><option value="reminder">Reminders</option><option value="queued">Queued</option><option value="undelivered">Undelivered</option></select></label><div id="pendinglist"></div><button id="pendingclose" type="button">Close pending</button></div><div id="marksbar" hidden aria-label="Marks overview"><div id="markshead" role="status"></div><input id="markssearch" type="search" placeholder="Search saved, pinned and reacted messages" aria-label="Search marks"><label>Kind <select id="markskind" aria-label="Marks kind filter"><option value="all">All marks</option><option value="saved">Saved</option><option value="pinned">Pinned</option><option value="reaction">Reactions</option></select></label><div id="markslist"></div><button id="marksclose" type="button">Close marks</button></div><div id="conversationbar" hidden aria-label="Conversation overview"><div id="conversationhead" role="status"></div><input id="conversationsearch" type="search" placeholder="Search threads, quoted replies and edited messages" aria-label="Search conversation"><label>Kind <select id="conversationkind" aria-label="Conversation kind filter"><option value="all">All conversation</option><option value="thread">Threads</option><option value="quoted">Quoted replies</option><option value="edited">Edited</option><option value="deleted">Deleted</option></select></label><div id="conversationlist"></div><button id="conversationclose" type="button">Close conversation</button></div><div id="contentbar" hidden aria-label="Content overview"><div id="contenthead" role="status"></div><input id="contentsearch" type="search" placeholder="Search links, code and media" aria-label="Search content"><label>Kind <select id="contentkind" aria-label="Content kind filter"><option value="all">All content</option><option value="link">Links</option><option value="code">Code</option><option value="media">Media</option></select></label><div id="contentlist"></div><button id="contentclose" type="button">Close content</button></div><div id="homebar" hidden aria-label="Home overview"><div id="homehead" role="status"></div><input id="homesearch" type="search" placeholder="Search home cards" aria-label="Search home"><label>Scope <select id="homescope" aria-label="Home scope filter"><option value="all">All cards</option><option value="attention">Needs attention</option><option value="synced">Synced</option><option value="retained">Retained window</option><option value="browser">This browser</option></select></label><div id="homelist"></div><button id="homeclose" type="button">Close home</button></div><div id="statsbar" hidden aria-label="Transcript stats"><div id="statslist" role="status"></div><button id="statsclose" type="button">Close stats</button></div>
<div id="importbar" hidden aria-label="Imported transcript preview"><div id="importstatus" role="status"></div><input id="importsearch" type="search" placeholder="Search within this preview" aria-label="Search within imported preview"><button id="importclose" type="button">Close preview</button><div id="importlist"></div></div>
<label class="voice"><input id="notify" type="checkbox"> Notify me of new Devon messages while this tab is hidden</label>
<span id="notifystatus" role="status"></span>
<button id="notifyallow" type="button" hidden>Allow in this browser</button>
<div id="replybar" hidden><span id="replytext"></span>
<button id="replycancel" type="button">Cancel reply</button></div>
<div id="slashbox" hidden role="listbox" aria-label="Command suggestions"></div>
<div id="emojibox" hidden role="dialog" aria-label="Emoji picker">
<input id="emojisearch" type="search" placeholder="Search emoji by name — try fire, love, party" aria-label="Search emoji" autocomplete="off">
<div id="emojirecent" aria-label="Recent emoji"></div>
<div id="emojigrid" role="group" aria-label="Emoji"></div>
<div id="emojinote" role="status"></div></div>
<form id="f"><textarea id="text" placeholder="Say something to Devon… (attach, paste or drop photos, files or voice notes too)" aria-label="Message to Devon"></textarea>
<button id="emojibtn" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="emojibox" title="Insert emoji">😊 Emoji</button>
<label id="attachlabel">Attach<input id="attach" type="file" multiple hidden></label>
<span id="attachname"></span><span id="attachlist"></span>
<label class="voice" id="voicelabel" hidden><input id="voice" type="checkbox"> voice note</label>
<button id="dictate" type="button" aria-pressed="false">Dictate</button>
<span id="dictstate" role="status"></span>
<button id="record" type="button" aria-pressed="false">Record voice</button>
<span id="recstate" role="status"></span>
<span id="recpreview" hidden><audio id="recaudio" controls preload="metadata"></audio>
<button id="recdiscard" type="button">Discard</button>
<button id="recagain" type="button">Re-record</button></span>
<button id="send" type="submit">Send</button>
<span id="draftstatus" role="status"></span>
<div id="schedbox"><label>Send later
<input id="schedwhen" type="datetime-local"></label>
<button id="schedbtn" type="button">Schedule</button>
<span id="schedstate" role="status"></span>
<div id="schedfilters" hidden><input id="schedsearch" type="search" placeholder="Search pending scheduled messages" aria-label="Search pending scheduled messages"><label>When <select id="schedwhenfilter" aria-label="Filter scheduled messages by time"><option value="all">Any time</option><option value="overdue">Overdue</option><option value="today">Today</option><option value="tomorrow">Tomorrow</option><option value="week">This week</option><option value="later">Later</option></select></label><span id="schedstatus" role="status"></span></div><div id="schedlist" aria-label="Scheduled messages"></div></div></form>
<div id="shortcutsmodal" hidden>
<div class="shortcutscard" role="dialog" aria-modal="true" aria-labelledby="shortcutstitle">
<h2 id="shortcutstitle">Keyboard shortcuts</h2>
<dl id="shortcutslist"></dl>
<p>Ctrl/Cmd+K and Ctrl/Cmd+/ work while typing; plain ? only
works outside text fields. Nothing fires while an input
method composition is in progress.</p>
<button id="shortcutsclose" type="button">Close</button>
</div></div>
</main><script>
"use strict";
var log=document.getElementById("log"),meta=document.getElementById("meta");
var sid=sessionStorage.getItem("devon.console.session");
if(!sid){sid="web-"+Math.random().toString(36).slice(2)+Date.now().toString(36);
sessionStorage.setItem("devon.console.session",sid);}
function tok(){return sessionStorage.getItem("devon.console.token")||"";}
/* Transcript parity with the Vercel UI: history lives in
   localStorage (survives reload and new tabs) as validated entries
   {role,text,media?,undelivered?}. Only the opaque media descriptor
   is kept -- never the token (tab sessionStorage only), never a
   server path -- so a reload re-fetches media bytes header-only
   while they are inside the server TTL and says so honestly after. */
var TKEY="devon.console.transcript.v1",transcript=[],lockedMedia=[];
var EKEY="devon.console.transcript.epoch",FKEY="devon.console.transcript.floor";
var CKEY="devon.console.transcript.cursor";
var DKEY="devon.console.draft.v1";
var TZKEY="devon.console.chat.timezone";
var tzName="";try{tzName=cleanTimezone(
localStorage.getItem(TZKEY)||"");}catch(e){}
var lastStampDay="";
var syncEpoch=0,syncFloor=0,syncCursor=0,syncBusy=false,pollCount=0;
try{syncEpoch=parseInt(localStorage.getItem(EKEY)||"0",10)||0;
syncFloor=parseInt(localStorage.getItem(FKEY)||"0",10)||0;
syncCursor=parseInt(localStorage.getItem(CKEY)||"0",10)||0;}catch(e){}
function cleanMedia(m){if(!m||typeof m!=="object"||typeof m.id!=="string"||
!/^[A-Za-z0-9_-]{1,128}$/.test(m.id))return null;
var d={id:m.id,kind:["image","audio","video","document"].indexOf(m.kind)>=0?m.kind:"document",
name:String(m.name||"file").slice(0,200),caption:String(m.caption||"").slice(0,2000).replace(/[\\uD800-\\uDBFF]$/, ""),
mime:String(m.mime||"").slice(0,100)};var cap=String(m.caption||"");
if(cap.length>2000||(cap.length===2000&&m.caption_truncated===true))
d.caption_truncated=true;
if(m.voice===true&&d.kind==="audio")d.voice=true;return d;}
function cleanMediaList(raw){if(!Array.isArray(raw))return[];var out=[],seen={};
raw.slice(0,10).forEach(function(m){var d=cleanMedia(m);
if(d&&!seen[d.id]){seen[d.id]=true;out.push(d);}});return out;}
/* reply-quote:start — pure quote logic, node-tested by extraction.
 * A quote snapshot is {id,role,text} resolved by the server from
 * its synced transcript, or {id,unresolved:true} when the target
 * could not be resolved; anything else is dropped, never repaired
 * into a plausible quote. Sending carries only the entry id. */
function cleanQuote(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  if (raw.unresolved === true) {
    return { id: raw.id, unresolved: true };
  }
  if (raw.deleted === true) {
    return { id: raw.id, deleted: true };
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  var out = { id: raw.id, role: role,
    text: raw.text.slice(0, 1000).replace(/[\\uD800-\\uDBFF]$/, "") };
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    out.text_truncated = true;
  }
  if (raw.edited === true) out.edited = true;
  /* Only the random sending-device tag rides a quote of
   * an owner entry; claimed names never ride, junk
   * strips, Devon/deleted/unresolved quotes name none. */
  if (role === "you" && typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
    out.device = raw.device;
  }
  return out;
}
function quoteLabel(quote, presenceRaw) {
  var q = cleanQuote(quote);
  if (!q) return "";
  if (q.unresolved) {
    return "Replying to a message that is no longer in the " +
      "synced transcript.";
  }
  if (q.deleted) {
    return "Replying to a message that was deleted.";
  }
  var who = q.role === "devon" ? "Devon" : "you";
  var deviceName = (q.device &&
      typeof deviceLabelFor === "function")
    ? deviceLabelFor(q.device, presenceRaw) : "";
  var text = q.text.length > 140 ? q.text.slice(0, 140) + "…" : q.text;
  return "Replying to " + who +
    (deviceName ? " (sent on " + deviceName + ")" : "") +
    ": " + text + (q.edited ? " (edited)" : "") +
    (q.text_truncated ? " (first 1000 characters kept)" : "");
}
function canReply(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
/* reply-quote:end */
/* draft:start — pure draft logic, node-tested by extraction.
 * A draft is composer text plus the pending reply quote and a
 * count of attachments that were picked (count only -- files
 * and recordings are never stored, so a restored draft says
 * they must be attached again). Anything else smuggled into
 * storage is dropped. A draft never sends itself. */
function cleanDraft(raw) {
  if (!raw || typeof raw !== "object") return null;
  var text = typeof raw.text === "string"
    ? raw.text.slice(0, 20000).replace(/[\\uD800-\\uDBFF]$/, "") : "";
  var quote = cleanQuote(raw.quote);
  var attach = typeof raw.attach === "number" &&
    isFinite(raw.attach)
    ? Math.max(0, Math.min(10, Math.floor(raw.attach))) : 0;
  if (!text && !quote && !attach) return null;
  var out = { text: text, attach: attach };
  if (quote) out.quote = quote;
  if (typeof raw.ts === "number" && isFinite(raw.ts) &&
      raw.ts > 0 && raw.ts < 4102444800)
    out.ts = Math.floor(raw.ts);
  if (raw.truncated === true ||
      (typeof raw.text === "string" &&
       raw.text.length > 20000)) out.truncated = true;
  return out;
}
function buildDraft(text, quote, attach, ts) {
  return cleanDraft({ text: text, quote: quote,
    attach: attach, ts: ts });
}
function parseDraft(raw) {
  if (typeof raw !== "string" || !raw) return null;
  try { return cleanDraft(JSON.parse(raw)); }
  catch (e) { return null; }
}
function draftNotice(draft) {
  var d = cleanDraft(draft);
  if (!d) return "";
  var parts = ["Draft restored from this browser - it has " +
    "not been sent."];
  if (d.quote) parts.push("Its reply quote came back too.");
  if (d.attach) parts.push(d.attach + " attachment(s) were " +
    "picked with it but files are not saved in drafts - " +
    "attach them again before sending.");
  if (d.truncated) parts.push("Only the first 20000 " +
    "characters were kept.");
  return parts.join(" ");
}
function draftSavedNote(draft) {
  var d = cleanDraft(draft);
  if (!d) return "";
  var note = "Draft saved in this browser.";
  if (d.attach) note += " Attachments are not saved - " +
    "re-attach after a reload.";
  if (d.truncated) note += " Only the first 20000 " +
    "characters are kept.";
  return note;
}
/* draft:end */
/* draftsync:start — pure draft sync
 * logic, node-tested by extraction. The
 * composer draft syncs through Devon
 * under a server revision: an edit only
 * lands on the revision it was based on,
 * so a stale device can never silently
 * overwrite a newer draft, and a synced
 * draft is only applied over a composer
 * that is empty or still showing the
 * previous synced draft untouched.
 * Divergent typing is kept here and
 * named, never clobbered. A draft never
 * sends itself, on any device. */
function cleanDraftRev(raw) {
  return typeof raw === "number" &&
    isFinite(raw) && raw >= 0 &&
    Math.floor(raw) === raw ? raw : null;
}
function cleanDraftDevice(raw) {
  /* Only the random per-browser tag rides
   * the draft, so another device can name
   * where it was written from the label
   * already synced with presence. Claimed
   * names never ride; junk strips. */
  return typeof raw === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw)
    ? raw : "";
}
function cleanDraftDeviceName(raw) {
  /* Same label grammar as presence: bounded,
   * never markup, address, URL, long digit
   * run or single long token. */
  if (typeof raw !== "string") return "";
  var label = raw.replace(/\s+/g, " ").trim();
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function cleanSyncedDraft(raw) {
  if (!raw || typeof raw !== "object")
    return null;
  var rev = cleanDraftRev(raw.rev);
  if (rev === null) return null;
  var device = cleanDraftDevice(raw.device);
  if (raw.draft === null ||
      raw.draft === undefined)
    return device
      ? { rev: rev, draft: null,
          device: device }
      : { rev: rev, draft: null };
  var draft = cleanDraft(raw.draft);
  if (!draft) return null;
  return device
    ? { rev: rev, draft: draft,
        device: device }
    : { rev: rev, draft: draft };
}
function draftEqual(a, b) {
  var da = a ? cleanDraft(a) : null;
  var db = b ? cleanDraft(b) : null;
  if (!da || !db) return da === db;
  if (da.text !== db.text ||
      da.attach !== db.attach ||
      !!da.truncated !== !!db.truncated)
    return false;
  var qa = da.quote || null;
  var qb = db.quote || null;
  if (!qa || !qb) return qa === qb;
  return qa.id === qb.id &&
    qa.role === qb.role &&
    qa.text === qb.text &&
    !!qa.edited === !!qb.edited &&
    !!qa.deleted === !!qb.deleted &&
    !!qa.unresolved === !!qb.unresolved;
}
function cleanDraftOps(raw) {
  /* Only the latest queued edit matters:
   * earlier keystrokes are superseded by
   * the composer state that followed. */
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        !("draft" in op)) return;
    var baseRev = cleanDraftRev(op.base_rev);
    if (baseRev === null) return;
    var draft = op.draft === null
      ? null : cleanDraft(op.draft);
    if (op.draft !== null && !draft) return;
    var opOut = { draft: draft,
      base_rev: baseRev };
    var device = cleanDraftDevice(op.device);
    if (device) opOut.device = device;
    out = [opOut];
  });
  return out;
}
function draftOpsAfterFlush(current, sent,
                             newRev) {
  var ops = cleanDraftOps(current);
  if (!ops.length) return [];
  if (draftEqual(ops[0].draft, sent.draft) &&
      ops[0].base_rev === sent.base_rev)
    return [];
  /* Typed further while the flush was in
   * flight on this device: the newer edit
   * is based on the revision just landed. */
  var rev = cleanDraftRev(newRev);
  var rest = { draft: ops[0].draft,
    base_rev: rev === null
      ? ops[0].base_rev : rev };
  if (ops[0].device) rest.device = ops[0].device;
  return [rest];
}
function draftSeedPlan(synced, local, device) {
  var clean = cleanSyncedDraft(synced);
  var draft = local ? cleanDraft(local) : null;
  if (!clean || clean.rev !== 0 ||
      clean.draft || !draft) return [];
  var op = { draft: draft, base_rev: 0 };
  var tag = cleanDraftDevice(device);
  if (tag) op.device = tag;
  return [op];
}
function draftAdoptPlan(composer, base,
                        syncedDraft) {
  if (draftEqual(composer, syncedDraft))
    return "same";
  if (!composer ||
      (base !== undefined &&
       draftEqual(composer, base)))
    return "apply";
  return "conflict";
}
function draftSyncNotice(draft, deviceName) {
  var d = cleanDraft(draft);
  var name = cleanDraftDeviceName(deviceName);
  if (!d) return name
    ? "Draft cleared on " + name +
      " - nothing was sent."
    : "Draft cleared on your " +
      "other device - nothing was sent.";
  var parts = [name
    ? "Draft restored from " + name +
      " - it has not been sent."
    : "Draft restored from your " +
      "other device - it has not been sent."];
  if (d.quote) parts.push(
    "Its reply quote came back too.");
  if (d.attach) parts.push(d.attach +
    " attachment(s) were picked with it " +
    "but files are not saved in drafts - " +
    "attach them again before sending.");
  if (d.truncated) parts.push(
    "Only the first 20000 characters " +
    "were kept.");
  return parts.join(" ");
}
function draftConflictNote(deviceName) {
  var name = cleanDraftDeviceName(deviceName);
  return "A different draft is saved on " +
    (name || "your other device") +
    " - yours is kept " +
    "here and has not been sent. Keep " +
    "typing to make yours the synced " +
    "draft.";
}
/* draftsync:end */
/* timestamps:start — pure timestamp logic, node-tested by
 * extraction. Every entry shows the time it was recorded;
 * date dividers group the transcript by day. Times render in
 * the chat timezone the server reports (NM_OWNER_TZ /
 * NM_PULSE_TIMEZONE) when one is configured, else this
 * browser's own timezone — and the title says which. An entry
 * with no recorded time (pre-sync legacy history) is labelled
 * "Time not recorded"; a time is never invented for it.
 * Queued/undelivered stamps name the queue/attempt time, not
 * a send time; an edited entry keeps its original time and
 * says the edit time is not recorded. */
function cleanTimezone(raw) {
  if (typeof raw !== "string") return "";
  var zone = raw.trim();
  if (!zone || zone.length > 80) return "";
  var ok = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" +
    "abcdefghijklmnopqrstuvwxyz0123456789_+-/";
  for (var i = 0; i < zone.length; i++) {
    if (ok.indexOf(zone[i]) < 0) return "";
  }
  try { new Intl.DateTimeFormat("en", { timeZone: zone }); }
  catch (e) { return ""; }
  return zone;
}
function stampTs(raw) {
  return (typeof raw === "number" && isFinite(raw) &&
    raw > 0 && raw < 4102444800) ? raw : 0;
}
function stampZone(tz) {
  var zone = cleanTimezone(tz);
  if (zone) return zone;
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ||
      "local time";
  } catch (e) { return "local time"; }
}
function stampParts(ts, tz) {
  var t = stampTs(ts);
  if (!t) return null;
  var zone = cleanTimezone(tz);
  var opts = { year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit",
    hourCycle: "h23" };
  if (zone) opts.timeZone = zone;
  var parts = {};
  try {
    new Intl.DateTimeFormat("en-GB", opts)
      .formatToParts(new Date(t * 1000))
      .forEach(function (p) { parts[p.type] = p.value; });
  } catch (e) { return null; }
  if (!parts.year || !parts.month || !parts.day ||
      !parts.hour || !parts.minute) return null;
  return { day: parts.year + "-" + parts.month + "-" +
      parts.day,
    time: (parts.hour === "24" ? "00" : parts.hour) + ":" +
      parts.minute,
    zone: stampZone(tz), serverZone: !!zone };
}
function stampDayLabel(day, today) {
  if (day === today) return "Today";
  var t = today ? new Date(today + "T00:00:00Z") : null;
  if (t && !isNaN(t.getTime())) {
    var y = new Date(t.getTime() - 86400000)
      .toISOString().slice(0, 10);
    if (day === y) return "Yesterday";
  }
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime())) return day;
  return new Intl.DateTimeFormat("en-GB",
    { weekday: "short", day: "numeric", month: "short",
      year: "numeric", timeZone: "UTC" }).format(d);
}
function stampDivider(prevDay, entry, tz, nowTs) {
  var p = stampParts(entry && entry.ts, tz);
  if (!p) {
    if (prevDay === "unknown") {
      return { day: "unknown", label: "" };
    }
    return { day: "unknown", label: prevDay
      ? "Time not recorded"
      : "Earlier \\u2014 time not recorded" };
  }
  if (p.day === prevDay) return { day: p.day, label: "" };
  var today = stampParts(nowTs, tz);
  return { day: p.day,
    label: stampDayLabel(p.day, today ? today.day : "") };
}
function entryStamp(entry, tz, deviceName) {
  var e = entry || {};
  var sentName = (typeof deviceName === "string" &&
    deviceName.length >= 1 && deviceName.length <= 24 &&
    deviceName.indexOf("@") < 0 &&
    deviceName.indexOf("<") < 0 &&
    deviceName.indexOf(">") < 0 &&
    !e.queued && !e.undelivered && !e.deleted)
    ? deviceName : "";
  var state = e.queued ? "Queued"
    : (e.undelivered ? "Undelivered" : "");
  var trunc = e.text_truncated === true &&
    !e.queued && !e.undelivered && !e.deleted;
  var p = stampParts(e.ts, tz);
  if (!p) {
    return { text: (state ? state + " \\u00b7 " : "") +
        "Time not recorded" +
        (trunc ? " \\u00b7 first 20000 characters kept" : ""),
      title: "No time was recorded for this message, " +
        "so none is shown." +
        (trunc ? " Only the first 20000 characters are " +
          "kept in this transcript record." : "") };
  }
  var title = (state === "Queued" ? "Queued at "
      : state === "Undelivered" ? "Last tried at " : "Sent ") +
    p.day + " " + p.time + " (" + p.zone +
    (p.serverZone ? "" : " \\u2014 this browser's timezone") +
    ").";
  if (e.edited && !e.deleted) {
    title += " Edited since; the edit time is not recorded.";
  }
  if (e.deleted) {
    title += " Deleted since; the deletion time is not " +
      "recorded.";
  }
  if (sentName) title += " Sent on " + sentName + ".";
  if (trunc) {
    title += " Only the first 20000 characters are kept " +
      "in this transcript record.";
  }
  return { text: (state ? state + " \\u00b7 " : "") + p.time +
      (sentName ? " \\u00b7 sent on " + sentName : "") +
      (trunc ? " \\u00b7 first 20000 characters kept" : ""),
    title: title };
}
function timezoneNote(tz) {
  var zone = cleanTimezone(tz);
  return zone ? "Times in " + zone
    : "Times in this browser's timezone (" + stampZone(tz) +
      ")";
}
/* timestamps:end */
/* slash:start — pure slash-command autocomplete logic,
 * node-tested by extraction. Typing / at the start of the
 * composer offers Devon's real commands (server-provided from
 * the command registry, bounded, with descriptions); arrows
 * move, Tab/Enter/click complete into the composer and never
 * send, Esc dismisses. Once a space follows the command word
 * the suggestions close — arguments are typed freely, and an
 * unknown slash still sends exactly as typed. */
function slashNameOk(name) {
  if (typeof name !== "string" || !name.length ||
      name.length > 40) return false;
  var ok = "abcdefghijklmnopqrstuvwxyz" +
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-";
  for (var i = 0; i < name.length; i++) {
    if (ok.indexOf(name[i]) < 0) return false;
  }
  return true;
}
function slashQuery(text, caret) {
  if (typeof text !== "string") return null;
  var at = (typeof caret === "number" && isFinite(caret))
    ? Math.max(0, Math.min(text.length, Math.floor(caret)))
    : text.length;
  var start = 0;
  while (start < at && (text[start] === " " ||
      text[start] === "\\t" || text[start] === "\\n")) start++;
  if (text[start] !== "/" || at <= start) return null;
  var end = at;
  while (end < text.length &&
      slashNameOk(text.slice(start + 1, end + 1))) end++;
  var query = text.slice(start + 1, end);
  if (query && !slashNameOk(query)) return null;
  return { query: query.toLowerCase(), start: start, end: end };
}
function cleanSlashCommands(raw) {
  var out = [], seen = Object.create(null);
  if (!Array.isArray(raw)) return out;
  for (var i = 0; i < raw.length && out.length < 25; i++) {
    var item = raw[i];
    if (!item || typeof item !== "object") continue;
    var name = typeof item.name === "string"
      ? item.name.toLowerCase() : "";
    if (!slashNameOk(name) || seen[name]) continue;
    seen[name] = true;
    out.push({
      name: name,
      description: typeof item.description === "string"
        ? item.description.slice(0, 160) : "",
      usage: typeof item.usage === "string"
        ? item.usage.slice(0, 140) : "",
      needs_args: item.needs_args === true
    });
  }
  return out;
}
function slashComplete(text, info, name) {
  if (typeof text !== "string" || !info ||
      !slashNameOk(name)) return null;
  var suffix = text.slice(info.end);
  var sep = (!suffix || (suffix[0] !== " " &&
    suffix[0] !== "\\t" && suffix[0] !== "\\n")) ? " " : "";
  var head = text.slice(0, info.start) + "/" + name + sep;
  return { text: head + suffix, caret: head.length };
}
function slashMove(index, count, delta) {
  if (!(count > 0)) return -1;
  if (index < 0) return delta < 0 ? count - 1 : 0;
  return ((index + delta) % count + count) % count;
}
function slashKeyAction(key, open, count) {
  if (!open) return "";
  if (key === "Escape") return "dismiss";
  if (!(count > 0)) return "";
  if (key === "ArrowDown") return "next";
  if (key === "ArrowUp") return "prev";
  if (key === "Tab" || key === "Enter") return "complete";
  return "";
}
/* slash:end */
/* emoji:start — pure emoji-picker logic, node-tested by
 * extraction. Identical in both UIs. The curated catalog
 * ships in-page: no external assets and no fetch. Only
 * catalog emoji can be inserted or remembered as recent;
 * search matches names and keywords. */
var EMOJI_CATALOG = [
["😀", "grinning face", "smile happy grin"],
["😁", "beaming face", "smile grin happy teeth"],
["😂", "face with tears of joy", "laugh lol funny cry"],
["🤣", "rolling on the floor laughing", "laugh lol rofl funny"],
["😊", "smiling face with smiling eyes", "smile blush happy"],
["😍", "smiling face with heart-eyes", "love adore hearts"],
["😘", "face blowing a kiss", "kiss love"],
["😎", "smiling face with sunglasses", "cool shades"],
["🤩", "star-struck", "wow amazed star"],
["🥳", "partying face", "party celebrate birthday"],
["😏", "smirking face", "smirk sly"],
["😌", "relieved face", "calm content"],
["😴", "sleepy face", "sleep tired zzz"],
["🤔", "thinking face", "think hmm question"],
["🤨", "face with raised eyebrow", "skeptical doubt"],
["😐", "neutral face", "meh blank"],
["😑", "expressionless face", "blank meh"],
["🙄", "face with rolling eyes", "eyeroll whatever"],
["😬", "grimacing face", "awkward cringe teeth"],
["🤐", "zipper-mouth face", "secret quiet zip"],
["🤫", "shushing face", "quiet shh secret"],
["🫡", "saluting face", "salute respect yes sir"],
["🤯", "exploding head", "mind blown shock wow"],
["🥺", "pleading face", "please puppy eyes beg"],
["😢", "crying face", "cry sad tear"],
["😭", "loudly crying face", "cry sob sad tears"],
["😱", "face screaming in fear", "scream shock scared"],
["😤", "face with steam from nose", "angry huff determined"],
["😡", "enraged face", "angry mad rage"],
["🤬", "face with symbols on mouth", "swearing angry curse"],
["😈", "smiling face with horns", "devil evil mischief"],
["💀", "skull", "dead death skeleton"],
["💩", "pile of poo", "poop shit crap"],
["🤡", "clown face", "clown joke"],
["👻", "ghost", "boo halloween spirit"],
["👽", "alien", "ufo space extraterrestrial"],
["🤖", "robot", "bot machine ai"],
["🎃", "jack-o-lantern", "pumpkin halloween"],
["😺", "grinning cat", "cat smile"],
["🙈", "see-no-evil monkey", "monkey hide embarrassed"],
["🙉", "hear-no-evil monkey", "monkey ears"],
["🙊", "speak-no-evil monkey", "monkey mouth"],
["👍", "thumbs up", "like approve yes good"],
["👎", "thumbs down", "dislike no bad"],
["👏", "clapping hands", "clap applause bravo"],
["🙌", "raising hands", "celebrate praise hooray"],
["🙏", "folded hands", "please thanks pray hope"],
["🤝", "handshake", "deal agree partnership"],
["💪", "flexed biceps", "strong muscle power gym"],
["👌", "ok hand", "okay perfect fine"],
["✌️", "victory hand", "peace victory two"],
["🤞", "crossed fingers", "luck hope wish"],
["🤙", "call me hand", "call shaka hang loose"],
["👀", "eyes", "look watching see"],
["🧠", "brain", "mind think smart"],
["❤️", "red heart", "love heart"],
["🧡", "orange heart", "love heart"],
["💛", "yellow heart", "love heart"],
["💚", "green heart", "love heart"],
["💙", "blue heart", "love heart"],
["💜", "purple heart", "love heart"],
["🖤", "black heart", "love heart dark"],
["💔", "broken heart", "heartbreak sad love"],
["💯", "hundred points", "100 perfect score keep it real"],
["💥", "collision", "boom explosion bang"],
["💫", "dizzy", "star swirl sparkle"],
["💦", "sweat droplets", "water splash drops"],
["🔥", "fire", "hot flame lit"],
["✨", "sparkles", "shine magic stars"],
["⭐", "star", "favorite rating"],
["🌟", "glowing star", "shine bright"],
["⚡", "high voltage", "lightning zap electric fast"],
["☀️", "sun", "sunny weather day"],
["🌙", "crescent moon", "night sleep"],
["🌈", "rainbow", "colors pride weather"],
["❄️", "snowflake", "snow cold winter"],
["🌊", "water wave", "ocean sea surf"],
["🍎", "red apple", "fruit food"],
["🍌", "banana", "fruit food"],
["🍇", "grapes", "fruit food wine"],
["🍓", "strawberry", "fruit berry food"],
["🍕", "pizza", "food slice cheese"],
["🍔", "hamburger", "burger food"],
["🌮", "taco", "food mexican"],
["🍣", "sushi", "food japanese fish"],
["🍰", "shortcake", "cake dessert birthday sweet"],
["☕", "hot beverage", "coffee tea drink"],
["🍺", "beer mug", "beer drink alcohol cheers"],
["🥂", "clinking glasses", "cheers celebrate champagne toast"],
["⚽", "soccer ball", "football sport"],
["🏀", "basketball", "sport ball hoop"],
["🎮", "video game", "game controller gaming"],
["🎲", "game die", "dice random game"],
["🎯", "bullseye", "target goal dart"],
["🏆", "trophy", "win champion award"],
["🥇", "first place medal", "gold win champion"],
["🎉", "party popper", "celebrate party congrats tada"],
["🎊", "confetti ball", "party celebrate"],
["🎁", "wrapped gift", "present birthday gift"],
["🎂", "birthday cake", "birthday celebrate cake"],
["🎵", "musical note", "music song note"],
["🎧", "headphone", "music listen audio"],
["🎤", "microphone", "sing mic voice karaoke"],
["📸", "camera with flash", "photo picture snapshot"],
["📱", "mobile phone", "phone smartphone cell"],
["💻", "laptop", "computer work code"],
["⌨️", "keyboard", "type computer keys"],
["🖥️", "desktop computer", "monitor pc screen"],
["🔧", "wrench", "tool fix repair"],
["🔨", "hammer", "tool build fix"],
["⚙️", "gear", "settings config cog"],
["🔒", "locked", "lock secure private"],
["🔓", "unlocked", "unlock open"],
["🔑", "key", "password access unlock"],
["💡", "light bulb", "idea bright light"],
["📌", "pushpin", "pin note mark"],
["📎", "paperclip", "attach clip"],
["✂️", "scissors", "cut trim"],
["📚", "books", "read study library"],
["✏️", "pencil", "write edit draw"],
["📝", "memo", "note write document"],
["💰", "money bag", "money cash rich dollars"],
["💸", "money with wings", "money spend flying cash"],
["📈", "chart increasing", "growth stocks up graph"],
["📉", "chart decreasing", "loss stocks down graph"],
["🚀", "rocket", "launch space ship fast"],
["✈️", "airplane", "flight travel plane fly"],
["🚗", "automobile", "car drive vehicle"],
["🏠", "house", "home building"],
["🌍", "globe showing europe-africa", "earth world planet"],
["🐶", "dog face", "dog puppy pet"],
["🐱", "cat face", "cat kitten pet"],
["🦁", "lion", "animal king"],
["🐸", "frog", "animal toad"],
["🦋", "butterfly", "insect pretty"],
["🌸", "cherry blossom", "flower spring pink"],
["🌹", "rose", "flower love red"],
["🌻", "sunflower", "flower yellow"],
["🍀", "four leaf clover", "luck lucky clover"],
["✅", "check mark button", "done yes correct tick"],
["❌", "cross mark", "no wrong delete x"],
["⚠️", "warning", "alert caution danger"],
["❓", "red question mark", "question help unknown"],
["❗", "red exclamation mark", "important alert wow"],
["💤", "zzz", "sleep tired snore"],
["👋", "waving hand", "hello hi bye wave"],
["🫶", "heart hands", "love heart hands"],
["🤷", "person shrugging", "shrug dunno whatever"],
["🤦", "person facepalming", "facepalm doh embarrassed"],
["🏃", "person running", "run exercise fast"],
["🧘", "person in lotus position", "yoga meditate calm"],
["👑", "crown", "king queen royal"],
["💎", "gem stone", "diamond jewel rich"],
["🛡️", "shield", "protect security defense"],
["⚔️", "crossed swords", "battle fight war"],
["🎭", "performing arts", "theatre drama masks acting"],
["🃏", "joker", "card wild game"]
];
function emojiKnown(e) {
  if (typeof e !== "string" || !e) return false;
  for (var i = 0; i < EMOJI_CATALOG.length; i++)
    if (EMOJI_CATALOG[i][0] === e) return true;
  return false;
}
function emojiName(e) {
  for (var i = 0; i < EMOJI_CATALOG.length; i++)
    if (EMOJI_CATALOG[i][0] === e) return EMOJI_CATALOG[i][1];
  return "";
}
function cleanEmojiRecents(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  for (var i = 0; i < raw.length && out.length < 16; i++) {
    var e = raw[i];
    if (emojiKnown(e) && out.indexOf(e) < 0) out.push(e);
  }
  return out;
}
function emojiNextRecents(recents, e) {
  var clean = cleanEmojiRecents(recents);
  if (!emojiKnown(e)) return clean;
  var out = [e];
  for (var i = 0; i < clean.length && out.length < 16; i++)
    if (clean[i] !== e) out.push(clean[i]);
  return out;
}
function cleanEmojiOps(raw) {
  /* Pending picks queued while Devon is
   * unreachable; only catalog emoji survive,
   * a repeat pick keeps only its last place. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        !emojiKnown(op.emoji)) return;
    out = out.filter(function (kept) {
      return kept.emoji !== op.emoji;
    });
    out.push({emoji: op.emoji});
  });
  return out.slice(-32);
}
function applyEmojiOps(list, ops) {
  var out = cleanEmojiRecents(list);
  cleanEmojiOps(ops).forEach(function (op) {
    out = emojiNextRecents(out, op.emoji);
  });
  return out;
}
function emojiSeedPlan(synced, local) {
  /* First sync: seed an empty synced list
   * from this browser's picks, oldest first
   * so the latest pick ends first. A synced
   * list with picks is adopted as-is — a
   * stale browser never evicts another
   * device's recent emoji. */
  if (cleanEmojiRecents(synced).length) return [];
  return cleanEmojiRecents(local).slice().reverse()
    .map(function (e) { return {emoji: e}; });
}
function emojiRecentsNoteText() {
  return "Recent emoji synced through Devon " +
    "— the same list on every device. Picks " +
    "made while Devon is unreachable stay in " +
    "this browser and sync when it answers.";
}
function emojiSearch(query, limit) {
  var cap = typeof limit === "number" && isFinite(limit)
    ? Math.max(1, Math.min(192, Math.floor(limit))) : 96;
  var q = typeof query === "string"
    ? query.toLowerCase().trim() : "";
  var terms = q ? q.split(" ").filter(function (t) {
    return t.length > 0; }) : [];
  var prefix = [], rest = [];
  for (var i = 0; i < EMOJI_CATALOG.length; i++) {
    var entry = EMOJI_CATALOG[i];
    var hay = entry[1] + " " + entry[2];
    var ok = true;
    for (var j = 0; j < terms.length; j++)
      if (hay.indexOf(terms[j]) < 0) { ok = false; break; }
    if (!ok) continue;
    var item = { e: entry[0], name: entry[1] };
    if (terms.length && entry[1].indexOf(terms[0]) === 0)
      prefix.push(item);
    else rest.push(item);
  }
  return prefix.concat(rest).slice(0, cap);
}
function emojiInsert(text, start, end, e) {
  if (typeof text !== "string" || !emojiKnown(e)) return null;
  function clamp(v) {
    if (typeof v !== "number" || !isFinite(v))
      return text.length;
    return Math.max(0, Math.min(text.length, Math.floor(v)));
  }
  var a = clamp(start), b = clamp(end);
  if (b < a) { var t = a; a = b; b = t; }
  return { text: text.slice(0, a) + e + text.slice(b),
    caret: a + e.length };
}
function emojiMove(index, count, delta) {
  if (!count || count < 1) return -1;
  if (typeof index !== "number" || index < 0)
    return delta < 0 ? count - 1 : 0;
  return ((index + delta) % count + count) % count;
}
/* emoji:end */
/* edit-delete:start — pure edit/delete logic, node-tested by
 * extraction. Only your own synced entries can be edited or
 * deleted; Devon's entries, undelivered local notes and
 * tombstones get no affordance. The server re-checks ownership
 * — these gates only decide what the UI offers. Updates replace
 * an entry by id in place (same seq/order), so a tombstone or
 * edited text arriving past a device's cursor still honours. */
function canEditEntry(entry) {
  return !!(entry && (entry.role === "you" ||
    entry.role === "user") &&
    typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function canDeleteEntry(entry) { return canEditEntry(entry); }
function deletedEntryText() {
  return "This message was deleted.";
}
function applyTranscriptUpdate(entries, update) {
  if (!Array.isArray(entries) || !update ||
      typeof update.id !== "string") return entries;
  var found = false;
  var out = entries.map(function (e) {
    if (e && e.id === update.id) { found = true; return update; }
    return e;
  });
  if (!found) out.push(update);
  out.sort(function (a, b) {
    return ((a && a.seq) || 1e15) - ((b && b.seq) || 1e15);
  });
  return out;
}
/* edit-delete:end */
/* message-copy:start — pure copy logic, node-tested by
 * extraction, identical in both UIs. Copy carries the entry's
 * raw words only: never the quote block, stamp, edited/queued/
 * undelivered labels, attachment descriptors (id/mime/path),
 * or any credential. Deleted and attachment-only entries have
 * nothing to copy and say so in words instead of copying the
 * tombstone or a synthetic "[image: name]" label. */
function copyAttachments(entry) {
  var raw = [];
  if (entry && Array.isArray(entry.attachments)) {
    raw = entry.attachments.slice(0, 10);
  } else if (entry && entry.media) {
    raw = [entry.media];
  }
  var out = [];
  raw.forEach(function (m) {
    if (!m || typeof m !== "object") return;
    var kind = ["image", "audio", "video", "document"]
      .indexOf(m.kind) >= 0 ? m.kind : "document";
    var cap = String(m.caption || "");
    var item = { kind: kind,
      name: String(m.name || "file").slice(0, 200),
      caption: cap.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "") };
    if (cap.length > 2000 ||
        (cap.length === 2000 &&
         m.caption_truncated === true)) {
      item.caption_truncated = true;
    }
    out.push(item);
  });
  /* An edited owner entry's first caption mirrors its
   * edited words; a stale descriptor caption must not
   * resurrect edited-out words as copyable text. */
  var role = entry && entry.role === "user"
    ? "you" : entry && entry.role;
  if (entry && entry.edited === true && role === "you" &&
      out.length) {
    var text = typeof entry.text === "string"
      ? entry.text : "";
    var label = "[" + out[0].kind + ": " +
      out[0].name + "]";
    if (text === label) text = "";
    else if (text.length > label.length &&
        text.slice(text.length - label.length - 1) ===
          " " + label) {
      text = text.slice(0, text.length - label.length - 1);
    }
    out[0].caption = text.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "");
    if (text.length > 2000) {
      out[0].caption_truncated = true;
    } else {
      delete out[0].caption_truncated;
    }
  }
  return out;
}
function copySyntheticOnly(text) {
  var rest = String(text || "").trim();
  if (!rest || rest.charAt(0) !== "[") return false;
  while (rest) {
    if (rest.charAt(rest.length - 1) !== "]") return false;
    var open = rest.lastIndexOf("[");
    if (open < 0) return false;
    var inner = rest.slice(open + 1, rest.length - 1);
    var colon = inner.indexOf(": ");
    if (colon < 0) return false;
    var kind = inner.slice(0, colon);
    if (["image", "audio", "video", "document"]
        .indexOf(kind) < 0) return false;
    rest = rest.slice(0, open).trim();
  }
  return true;
}
function copyEntryText(entry) {
  if (!entry || typeof entry !== "object") {
    return { ok: false, text: "",
      note: "Nothing to copy — this entry has no text." };
  }
  if (entry.deleted === true) {
    return { ok: false, text: "",
      note: "This message was deleted — " +
        "there is no text to copy." };
  }
  var atts = copyAttachments(entry);
  var text = typeof entry.text === "string"
    ? entry.text.slice(0, 20000) : "";
  /* Local media entries may carry a synthetic
   * "caption [kind: name]" label as their text; the label is a
   * descriptor, not words, so strip it and keep the caption. */
  atts.forEach(function (a) {
    var label = "[" + a.kind + ": " + a.name + "]";
    if (text === label) text = "";
    else if (text.length > label.length &&
        text.slice(text.length - label.length - 1) ===
          " " + label) {
      text = text.slice(0, text.length - label.length - 1);
    }
  });
  if (text.trim() && !copySyntheticOnly(text)) {
    return { ok: true, text: text, note: "" };
  }
  var captions = [];
  atts.forEach(function (a) {
    if (a.caption.trim() &&
        captions.indexOf(a.caption) < 0) {
      captions.push(a.caption);
    }
  });
  if (captions.length) {
    return { ok: true,
      text: captions.join(String.fromCharCode(10)), note: "" };
  }
  if (atts.length || copySyntheticOnly(text)) {
    return { ok: false, text: "",
      note: "This message is attachment-only — " +
        "there is no text to copy." };
  }
  return { ok: false, text: "",
    note: "This message has no text to copy." };
}
function messageCopyFeedbackText(ok) {
  return ok ? "Copied"
    : "Copy failed — select the message text " +
      "and copy it manually";
}
/* message-copy:end */
/* read-aloud:start — pure read-aloud logic, node-tested by
 * extraction, identical in both UIs. Only Devon's own words
 * are spoken: the raw entry text via copyEntryText (never the
 * quote, stamp, labels, attachment descriptors, or any
 * credential), with markdown stripped for the ear. Fenced
 * code is announced and skipped, never read out; deleted and
 * attachment-only entries have nothing to listen to and say
 * so in words. Long replies are chunked at sentence bounds
 * so one entry speaks as one chain, not one huge utterance
 * browsers truncate. */
function readAloudSpeechText(raw) {
  var text = String(raw || "").slice(0, 20000);
  text = text.replace(/```[\s\S]*?(```|$)/g,
    " Code block skipped. ");
  text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g,
    function (m, alt) {
      return alt.trim() ? " Image: " + alt.trim() + ". "
        : " Image skipped. ";
    });
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
  text = text.replace(/https?:\/\/[^\s)]+/g, "link");
  text = text.replace(/`([^`]+)`/g, "$1");
  text = text.replace(/<[^>]+>/g, " ");
  text = text.replace(/&amp;/g, " and ")
    .replace(/&lt;/g, " less than ")
    .replace(/&gt;/g, " greater than ")
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'");
  var lines = text.split(String.fromCharCode(10)).map(
    function (line) {
      var s = line.trim();
      if (/^(-\s*){3,}$|^(\*\s*){3,}$|^(_\s*){3,}$/.test(s)) return "";
      if (s.indexOf("|") >= 0 &&
          /^\|?[\s:|-]+$/.test(s) &&
          s.indexOf("-") >= 0) return "";
      s = s.replace(/^#{1,6}\s+/, "");
      s = s.replace(/^>\s?/, "");
      s = s.replace(/^[-*+]\s+\[[ xX]\]\s+/, "");
      s = s.replace(/^[-*+]\s+/, "");
      s = s.replace(/^\d+[.)]\s+/, "");
      s = s.replace(/\|/g, ", ");
      return s;
    });
  text = lines.join(". ");
  text = text.replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1")
    .replace(/~~([^~]+)~~/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1");
  text = text.replace(/\s+/g, " ")
    .replace(/\s+([,.!?;:])/g, "$1")
    .replace(/([,.!?;:])+/g, "$1")
    .replace(/,\s*,/g, ",")
    .trim();
  return text;
}
function readAloudChunks(text, maxLen) {
  var max = typeof maxLen === "number" && maxLen >= 40
    ? Math.floor(maxLen) : 240;
  var clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean) return [];
  var sentences = clean.match(
    /[^.!?]+[.!?]+["')\]]*\s*|[^.!?]+$/g) || [clean];
  var chunks = [];
  var cur = "";
  function pushCur() {
    if (cur.trim()) chunks.push(cur.trim());
    cur = "";
  }
  sentences.forEach(function (sentence) {
    var s = sentence.trim();
    while (s.length > max) {
      var cut = s.lastIndexOf(" ", max);
      if (cut < 40) cut = max;
      if (cur) pushCur();
      chunks.push(s.slice(0, cut).trim());
      s = s.slice(cut).trim();
    }
    if (!s) return;
    if (cur && (cur.length + 1 + s.length) > max) pushCur();
    cur = cur ? cur + " " + s : s;
  });
  pushCur();
  return chunks;
}
function readAloudPlan(entry) {
  if (!entry || typeof entry !== "object" ||
      entry.role !== "devon") {
    return { ok: false, text: "", chunks: [],
      note: "Read aloud is only for Devon's messages." };
  }
  if (entry.deleted === true) {
    return { ok: false, text: "", chunks: [],
      note: "This message was deleted — " +
        "there is nothing to listen to." };
  }
  var copy = copyEntryText(entry);
  if (!copy.ok) {
    return { ok: false, text: "", chunks: [],
      note: copy.note.replace("to copy", "to listen to")
        .replace("no text", "no text") };
  }
  var speech = readAloudSpeechText(copy.text);
  if (!speech) {
    return { ok: false, text: "", chunks: [],
      note: "This message has no text to listen to." };
  }
  return { ok: true, text: speech,
    chunks: readAloudChunks(speech), note: "" };
}
function readAloudSupported(win) {
  return !!(win && win.speechSynthesis &&
    typeof win.speechSynthesis.speak === "function" &&
    typeof win.speechSynthesis.cancel === "function" &&
    typeof win.SpeechSynthesisUtterance === "function");
}
function readAloudButtonLabel(speaking, supported) {
  if (!supported) return "Listen unavailable";
  return speaking ? "Stop" : "Listen";
}
/* read-aloud:end */
/* dictation:start — pure dictation logic, node-tested by
 * extraction, identical in both UIs. SpeechRecognition
 * results are composed into the composer at the caret anchor
 * captured when dictation started: interim words show live
 * and final words replace them in place, so nothing is ever
 * duplicated or auto-sent. Unsupported browsers and denied
 * microphone permission are said in words. */
function dictationCtor(win) {
  if (!win) return null;
  var ctor = win.SpeechRecognition ||
    win.webkitSpeechRecognition || null;
  return typeof ctor === "function" ? ctor : null;
}
function dictationSupported(win) {
  return dictationCtor(win) !== null;
}
function dictationLabel(listening, supported) {
  if (!supported) return "Dictate unavailable";
  return listening ? "Stop dictating" : "Dictate";
}
function dictationClean(text) {
  return String(text || "").replace(/\s+/g, " ").trim()
    .slice(0, 20000);
}
function dictationResultText(results) {
  var finalText = "", interimText = "";
  if (!results || typeof results.length !== "number") {
    return { finalText: "", interimText: "" };
  }
  for (var i = 0; i < results.length; i++) {
    var result = results[i];
    var alt = result && result[0];
    var words = dictationClean(alt && alt.transcript);
    if (!words) continue;
    if (result.isFinal) {
      finalText = finalText ? finalText + " " + words : words;
    } else {
      interimText = interimText ?
        interimText + " " + words : words;
    }
  }
  return { finalText: dictationClean(finalText),
    interimText: dictationClean(interimText) };
}
function dictationCompose(base, start, end, finalText,
    interimText) {
  var text = String(base || "");
  var from = typeof start === "number" &&
    isFinite(start) ? Math.floor(start) : text.length;
  var to = typeof end === "number" && isFinite(end) ?
    Math.floor(end) : from;
  from = Math.max(0, Math.min(from, text.length));
  to = Math.max(from, Math.min(to, text.length));
  var spoken = dictationClean(
    [dictationClean(finalText), dictationClean(interimText)]
      .filter(function (part) { return !!part; }).join(" "));
  if (!spoken) {
    return { text: text, caret: from, spoken: "" };
  }
  var before = text.slice(0, from);
  var after = text.slice(to);
  var lead = "";
  if (before && !/\s/.test(before.charAt(before.length - 1)) &&
      !/^[,.!?;:%]/.test(spoken)) lead = " ";
  var trail = "";
  if (after && !/\s/.test(after.charAt(0)) &&
      !/\s/.test(spoken.charAt(spoken.length - 1))) {
    trail = " ";
  }
  var composed = before + lead + spoken + trail + after;
  return { text: composed,
    caret: before.length + lead.length + spoken.length,
    spoken: spoken };
}
function dictationErrorNote(error) {
  var code = String(error || "");
  if (code === "not-allowed" ||
      code === "service-not-allowed") {
    return "Microphone permission was denied - allow it " +
      "in the browser to dictate, or type instead.";
  }
  if (code === "audio-capture") {
    return "No microphone was found on this device - " +
      "type instead.";
  }
  if (code === "no-speech") {
    return "Dictation heard no speech - tap Dictate " +
      "and try again, or type instead.";
  }
  if (code === "network") {
    return "Dictation needs a network connection in this " +
      "browser and it failed - type instead.";
  }
  if (code === "language-not-supported") {
    return "Dictation does not support this browser " +
      "language - type instead.";
  }
  if (code === "aborted") return "";
  return "Dictation failed in this browser - type instead.";
}
/* dictation:end */
/* scheduled:start — pure scheduled-send logic, node-tested by
 * extraction; identical in both UIs. Validation and labels
 * only: the server store is the truth, this never sends. */
var SCHEDULED_MAX_AHEAD_MS = 366 * 24 * 3600 * 1000;
function scheduledValidate(text, sendAtMs, nowMs, attachCount) {
  if (attachCount > 0) return { ok: false, error:
    "Scheduled send is text-only for now - remove the " +
    "attachments (or the voice recording) and schedule the " +
    "words, or Send now with them attached. Nothing was " +
    "scheduled." };
  if (!text || !String(text).trim()) return { ok: false,
    error: "Write the message first, then schedule it. " +
    "Nothing was scheduled." };
  if (String(text).length > 20000) return { ok: false,
    error: "That message is over 20000 characters - " +
    "shorten it or send it now in parts. Nothing was " +
    "scheduled." };
  if (typeof sendAtMs !== "number" || !isFinite(sendAtMs))
    return { ok: false, error:
      "Pick a date and time for the scheduled send. " +
      "Nothing was scheduled." };
  if (sendAtMs <= nowMs + 4000) return { ok: false, error:
    "That time is in the past (or too close to now) - " +
    "pick a future time, or just Send. Nothing was " +
    "scheduled." };
  if (sendAtMs > nowMs + SCHEDULED_MAX_AHEAD_MS)
    return { ok: false, error:
      "That is more than a year ahead - pick a time " +
      "within the next year. Nothing was scheduled." };
  return { ok: true, error: "" };
}
function scheduledWhenText(sendAtMs, nowMs) {
  var diff = sendAtMs - nowMs;
  if (diff <= 0) return "overdue - sends as soon as " +
    "Devon is running";
  if (diff < 60000) return "in under a minute";
  var mins = Math.round(diff / 60000);
  if (mins < 60) return "in " + mins + (mins === 1 ?
    " minute" : " minutes");
  var hours = Math.round(diff / 3600000);
  if (hours < 24) return "in " + hours + (hours === 1 ?
    " hour" : " hours");
  var days = Math.round(diff / 86400000);
  return "in " + days + (days === 1 ? " day" : " days");
}
function scheduledCleanList(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  for (var i = 0; i < raw.length && out.length < 50; i++) {
    var item = raw[i];
    if (!item || typeof item !== "object") continue;
    if (typeof item.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(item.id) ||
        seen[item.id]) continue;
    if (typeof item.text !== "string" || !item.text.trim())
      continue;
    if (typeof item.send_at !== "number" ||
        !isFinite(item.send_at) || item.send_at <= 0 ||
        item.send_at >= 4102444800) continue;
    seen[item.id] = true;
    var clean = { id: item.id,
      text: item.text.slice(0, 20000).replace(/[\\uD800-\\uDBFF]$/, ""),
      send_at: item.send_at };
    if (typeof item.device === "string" &&
        /^[A-Za-z0-9_-]{8,64}$/.test(item.device)) {
      clean.device = item.device;
    }
    if (item.quote && typeof item.quote === "object" &&
        typeof item.quote.text === "string" &&
        item.quote.text.trim()) {
      clean.quote_text = item.quote.text.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "");
    }
    out.push(clean);
  }
  out.sort(function (a, b) { return a.send_at - b.send_at; });
  return out;
}
function scheduledLabel(item, nowMs, presenceRaw) {
  var words = String(item.text || "").replace(/\s+/g, " ");
  if (words.length > 80) words = words.slice(0, 80) + "...";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(item.device, presenceRaw) : "";
  return scheduledWhenText(item.send_at * 1000, nowMs) +
    " - " + words +
    (deviceName ? " · set on " + deviceName : "");
}
function scheduledDayStartMs(ms) {
  var d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}
function scheduledWhenBucket(sendAtMs, nowMs) {
  if (typeof sendAtMs !== "number" || !isFinite(sendAtMs) ||
      typeof nowMs !== "number" || !isFinite(nowMs)) {
    return "unknown";
  }
  if (sendAtMs <= nowMs) return "overdue";
  var today = scheduledDayStartMs(nowMs);
  var tomorrow = scheduledDayStartMs(today + 86400000);
  var dayAfter = scheduledDayStartMs(tomorrow + 86400000);
  if (sendAtMs < tomorrow) return "today";
  if (sendAtMs < dayAfter) return "tomorrow";
  if (sendAtMs < today + 7 * 86400000) return "week";
  return "later";
}
function filterScheduled(items, query, when, nowMs,
    presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var want = when;
  if (want !== "overdue" && want !== "today" &&
      want !== "tomorrow" && want !== "week" &&
      want !== "later") {
    want = "all";
  }
  var shown = scheduledCleanList(items);
  var matched = shown.filter(function (item) {
    var bucket = scheduledWhenBucket(
      item.send_at * 1000, nowMs);
    if (want !== "all" && bucket !== want) return false;
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "";
      var hay = [item.text, item.quote_text || "",
        bucket, deviceName,
        scheduledWhenText(item.send_at * 1000,
          nowMs)].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    return true;
  });
  return { items: matched, total: shown.length,
    matching: matched.length, query: q, when: want };
}
function scheduledSearchHeader(panel) {
  var p = panel || {};
  var head = "Pending scheduled messages held by Devon: " +
    (p.total || 0) + " pending — search covers their " +
    "words (and any quoted words), not Devon's memory " +
    "or full history. Reschedule +1h pushes the send " +
    "time an hour later; reschedule tomorrow 9am sets " +
    "that time.";
  if (!p.total) {
    return head + " Nothing scheduled yet — write a " +
      "message, pick a date and time, and Schedule.";
  }
  var filters = [];
  if (p.query) {
    filters.push('matching "' + p.query + '"');
  }
  if (p.when && p.when !== "all") {
    filters.push(p.when === "week" ? "this week"
      : p.when);
  }
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pending scheduled message matches " +
        "those filters.";
    }
  }
  return head;
}
function rescheduleScheduledAt(kind, item, nowMs) {
  var clean = scheduledCleanList([item]);
  if (!clean.length || typeof nowMs !== "number" ||
      !isFinite(nowMs)) return NaN;
  if (kind === "1h") {
    return Math.max(clean[0].send_at * 1000, nowMs) +
      3600000;
  }
  if (kind === "tomorrow") {
    var d = new Date(nowMs);
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime();
  }
  return NaN;
}
/* scheduled:end */
/* prefsync:start — pure preferences-sync logic,
 * node-tested by extraction, identical in both
 * UIs. Theme, text size and audio speed sync
 * through Devon as whitelisted choices only;
 * unset (null) is distinct from an explicit
 * choice of the defaults, so a browser that
 * never chose cannot overwrite another
 * device's choices on first sync. */
var PREFERENCE_THEMES = ["auto", "light", "dark"];
var PREFERENCE_TEXT_SIZES =
  ["small", "default", "large", "xlarge"];
var PREFERENCE_AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2];
function preferenceDefaults() {
  return {theme: "auto", text_size: "default",
    audio_speed: 1};
}
function cleanPreferencePartial(raw) {
  /* One partial update, or null: every field
   * present must be a whitelisted choice, so
   * junk or credential-shaped text never
   * queues, crosses or is echoed. */
  if (!raw || typeof raw !== "object" ||
      Array.isArray(raw)) return null;
  var out = {};
  if ("theme" in raw) {
    if (PREFERENCE_THEMES.indexOf(raw.theme) < 0)
      return null;
    out.theme = raw.theme;
  }
  if ("text_size" in raw) {
    if (PREFERENCE_TEXT_SIZES.indexOf(
        raw.text_size) < 0) return null;
    out.text_size = raw.text_size;
  }
  if ("audio_speed" in raw) {
    if (typeof raw.audio_speed !== "number" ||
        PREFERENCE_AUDIO_SPEEDS.indexOf(
          raw.audio_speed) < 0) return null;
    out.audio_speed = raw.audio_speed;
  }
  return Object.keys(out).length ? out : null;
}
function cleanPreferences(raw) {
  /* A full synced choice, or null for unset /
   * anything malformed — never a guess. */
  if (raw === null || raw === undefined)
    return null;
  var partial = cleanPreferencePartial(raw);
  if (!partial || !("theme" in partial) ||
      !("text_size" in partial) ||
      !("audio_speed" in partial)) return null;
  return partial;
}
function cleanPreferenceOps(raw) {
  /* Pending changes queued while Devon is
   * unreachable, merged last-wins per field
   * into at most one atomic update. */
  var merged = {};
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    var clean = cleanPreferencePartial(op);
    if (!clean) return;
    Object.keys(clean).forEach(function (key) {
      merged[key] = clean[key];
    });
  });
  return Object.keys(merged).length ? [merged] : [];
}
function applyPreferenceOps(base, ops) {
  var out = cleanPreferences(base) ||
    preferenceDefaults();
  cleanPreferenceOps(ops).forEach(function (op) {
    Object.keys(op).forEach(function (key) {
      out[key] = op[key];
    });
  });
  return out;
}
function preferenceOpsAfterFlush(ops, sent) {
  /* Drop only fields the flush actually
   * carried; a newer change made while the
   * request was in flight stays queued. */
  var current = cleanPreferenceOps(ops)[0] || {};
  var carried = cleanPreferencePartial(sent) || {};
  var out = {};
  Object.keys(current).forEach(function (key) {
    if (current[key] !== carried[key])
      out[key] = current[key];
  });
  return Object.keys(out).length ? [out] : [];
}
function preferenceSeedPlan(synced, local) {
  /* First sync: seed an unset synced choice
   * from this browser only when it holds a
   * non-default choice (defaults alone prove
   * no choice was made). A synced choice is
   * adopted as-is — a stale browser never
   * overwrites another device's. */
  if (cleanPreferences(synced)) return [];
  var mine = cleanPreferences(local);
  if (!mine) return [];
  var d = preferenceDefaults();
  if (mine.theme === d.theme &&
      mine.text_size === d.text_size &&
      mine.audio_speed === d.audio_speed)
    return [];
  return [mine];
}
function preferencesNoteText() {
  return "Theme, text size and audio speed " +
    "synced through Devon — the same choices " +
    "on every device. Changes made while " +
    "Devon is unreachable stay in this " +
    "browser and sync when it answers.";
}
/* prefsync:end */
/* notifysync:start — pure notification-want
 * sync logic, node-tested by extraction,
 * identical in both UIs. The want (notify me)
 * syncs through Devon; browser permission
 * never does — it is per-browser and can only
 * be granted here, from an explicit tap.
 * Unset (null) is distinct from an explicit
 * off, so a browser that never chose cannot
 * turn another device off. */
function cleanNotifyWant(raw) {
  return raw === true || raw === false
    ? raw : null;
}
function cleanNotifyOps(raw) {
  /* Pending changes queued while Devon is
   * unreachable, merged last-wins into at
   * most one update; junk never queues. */
  var merged = null;
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    if (op && typeof op === "object" &&
        (op.notify === true ||
         op.notify === false))
      merged = {notify: op.notify};
  });
  return merged ? [merged] : [];
}
function applyNotifyOps(base, ops) {
  var clean = cleanNotifyOps(ops);
  return clean.length ? clean[0].notify
    : cleanNotifyWant(base);
}
function notifyOpsAfterFlush(ops, sent) {
  /* Drop only what the flush carried; a newer
   * change made in flight stays queued. */
  var current = cleanNotifyOps(ops);
  if (!current.length || !sent ||
      current[0].notify === sent.notify)
    return [];
  return current;
}
function notifySeedPlan(synced, legacyOn) {
  /* First sync: seed an unset synced want
   * only from a browser that had it on (off
   * or absent proves no choice — a denied
   * prompt also wrote off). A synced want is
   * adopted as-is. */
  if (cleanNotifyWant(synced) !== null)
    return [];
  return legacyOn ? [{notify: true}] : [];
}
function notifySyncStatus(want, supported,
                          permission) {
  if (!supported) {
    return want
      ? "Wanted on your devices, but " +
        "browser notifications are not " +
        "supported in this browser — the " +
        "unread count and tab title still " +
        "work here. Untick to turn off " +
        "everywhere."
      : "Browser notifications are not " +
        "supported in this browser — " +
        "ticking still syncs the choice " +
        "to your other devices. The " +
        "unread count and tab title " +
        "still work.";
  }
  if (permission === "denied") {
    return want
      ? "Wanted on your devices, but " +
        "notifications are blocked for " +
        "this site in this browser — " +
        "allow them in site settings to " +
        "use this here. Untick to turn " +
        "off everywhere."
      : "Notifications are blocked for " +
        "this site in this browser — " +
        "ticking still syncs the choice " +
        "to your other devices; allow " +
        "them in site settings to use " +
        "this here.";
  }
  if (want && permission === "granted") {
    return "On — Devon notifies only " +
      "while this tab is hidden. The " +
      "choice is synced to your other " +
      "devices; each browser still " +
      "needs its own permission.";
  }
  if (want) {
    return "Wanted on your devices — " +
      "this browser has not allowed " +
      "notifications yet. Allow in " +
      "this browser to be notified " +
      "here; untick to turn off " +
      "everywhere.";
  }
  return "Off everywhere — turn on to " +
    "be notified while this tab is " +
    "hidden. The choice syncs to your " +
    "other devices; each browser " +
    "still needs its own permission.";
}
/* notifysync:end */
/* readsync:start — pure read-state sync
 * logic, node-tested by extraction,
 * identical in both UIs. The read seq (the
 * newest synced entry this owner has seen)
 * syncs through Devon as a number only, so
 * reading on one device clears the unread
 * count on every device. It only ever moves
 * forward (max-merge): a stale device can
 * never make a read message unread again.
 * Unset (null) is distinct from 0 (nothing
 * read yet is not a choice to sync). */
function cleanReadSeq(raw) {
  return typeof raw === "number" &&
    isFinite(raw) && Math.floor(raw) === raw &&
    raw >= 0 && raw <= 9007199254740991
    ? raw : null;
}
function cleanReadOps(raw) {
  /* Pending advances queued while Devon is
   * unreachable, merged to the furthest
   * read; junk never queues, and 0 (nothing
   * read) is not an advance. */
  var merged = null;
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    if (op && typeof op === "object") {
      var seq = cleanReadSeq(op.read_seq);
      if (seq !== null && seq > 0 &&
          (merged === null || seq > merged))
        merged = seq;
    }
  });
  return merged === null ? []
    : [{read_seq: merged}];
}
function applyReadOps(base, ops) {
  var clean = cleanReadOps(ops);
  var seq = cleanReadSeq(base) || 0;
  if (clean.length && clean[0].read_seq > seq)
    seq = clean[0].read_seq;
  return seq;
}
function readOpsAfterFlush(ops, sent) {
  /* Drop only what the flush carried; a
   * further advance made in flight stays
   * queued. */
  var current = cleanReadOps(ops);
  if (!current.length || !sent ||
      current[0].read_seq <=
        (cleanReadSeq(sent.read_seq) || 0))
    return [];
  return current;
}
function readSeedPlan(synced, legacy) {
  /* First sync: this browser's pre-sync
   * read seq seeds an unset synced seq, and
   * a further legacy read merges forward
   * over a lower synced seq — reading more
   * here is never lost, and a lower legacy
   * value never pulls the synced seq back. */
  var base = cleanReadSeq(synced) || 0;
  var local = cleanReadSeq(legacy) || 0;
  return local > base ? [{read_seq: local}] : [];
}
/* readsync:end */
/* theme:start — pure theme logic, node-tested by extraction,
 * identical in both UIs. The choice is auto/light/dark; auto
 * follows the operating system (prefers-color-scheme) live.
 * Anything stored that is not one of those three reads as
 * auto, never as a guessed theme. */
function themeChoice(raw) {
  return raw === "light" || raw === "dark" || raw === "auto"
    ? raw : "auto";
}
function themeResolve(choice, systemDark) {
  var c = themeChoice(choice);
  return c === "auto" ? (systemDark ? "dark" : "light") : c;
}
function themeNext(choice) {
  var c = themeChoice(choice);
  return c === "auto" ? "light" : c === "light" ? "dark" : "auto";
}
function themeLabel(choice, systemDark) {
  var c = themeChoice(choice);
  if (c === "auto") {
    return "Theme: Auto (" + themeResolve(c, systemDark) + ")";
  }
  return "Theme: " + (c === "light" ? "Light" : "Dark");
}
/* theme:end */
/* shortcuts:start — pure keyboard-shortcut logic, node-tested
 * by extraction, identical in both UIs. Only the documented
 * bindings below fire: Ctrl/Cmd+K and Ctrl/Cmd+/ work while
 * typing (that is their point); plain "?" never fires while
 * typing in an input, textarea, select or editable element;
 * nothing fires during IME composition or with Alt held.
 * Escape is reported here and layered by the DOM wiring,
 * which closes only the topmost open layer. */
var SHORTCUT_BINDINGS = [
  ["Ctrl/Cmd + K", "Focus transcript search"],
  ["Ctrl/Cmd + /  or  ?", "Show or hide this shortcuts list"],
  ["Esc", "Close the topmost open layer (this list, settings, " +
    "image viewer, emoji picker, slash suggestions, open " +
    "panel), cancel " +
    "a pending reply, or clear search"],
  ["Enter", "Send the message (in the composer)"],
  ["Shift + Enter", "New line in the composer"],
  ["Enter / Shift + Enter", "Next / previous search match " +
    "(in the search box)"],
  ["/", "Slash-command suggestions (at the start of the " +
    "composer); arrow keys move, Tab or Enter completes " +
    "without sending"],
  ["Arrow keys", "Move in the emoji grid; previous / next " +
    "image in the image viewer"]
];
function shortcutAction(ev, ctx) {
  if (!ev || typeof ev.key !== "string") return null;
  var c = ctx || {};
  if (c.composing || ev.isComposing) return null;
  if (ev.altKey) return null;
  var mod = !!(ev.ctrlKey || ev.metaKey);
  if (ev.key === "Escape" && !mod) return "escape";
  if (mod && !ev.shiftKey &&
      (ev.key === "k" || ev.key === "K")) {
    return c.overlay ? null : "search";
  }
  if (mod && (ev.key === "/" || ev.key === "?")) {
    return c.blocked ? null : "help";
  }
  if (!mod && ev.key === "?" && !c.typing && !c.overlay) {
    return "help";
  }
  return null;
}
function shortcutTypingTarget(tag, editable) {
  if (editable) return true;
  var t = String(tag || "").toUpperCase();
  return t === "INPUT" || t === "TEXTAREA" || t === "SELECT";
}
/* shortcuts:end */
/* panel-nav:start — pure panel-navigation logic, node-tested
 * by extraction, identical in both UIs. Panels stack in the
 * order they were opened; Escape closes the panel holding
 * focus, else the topmost open panel, and never yanks focus
 * out of the composer or transcript search while typing
 * outside a panel. Opening a panel moves focus into it;
 * closing the panel that held focus returns focus to its
 * toggle. Unknown or duplicate keys never enter the stack. */
var PANEL_NAV_KEYS = ["saved", "remind", "gallery", "links",
  "code", "reactions", "threads", "outbox", "undelivered",
  "edited", "quoted", "voice", "documents", "images",
  "video", "home", "attachments", "activity", "pending",
  "marks", "conversation", "content", "stats"];
var PANEL_NAV_TITLES = {saved: "Saved", remind: "Reminders",
  gallery: "Gallery", links: "Links", code: "Code",
  reactions: "Reactions", threads: "Threads",
  outbox: "Outbox", undelivered: "Undelivered",
  edited: "Edited & deleted", quoted: "Quoted",
  voice: "Voice", documents: "Documents", images: "Images",
  video: "Video", home: "Home", attachments: "Attachments",
  activity: "Activity", pending: "Pending", marks: "Marks",
  conversation: "Conversation", content: "Content",
  stats: "Stats"};
function panelNavClean(stack) {
  var out = [];
  if (!Array.isArray(stack)) return out;
  stack.forEach(function (key) {
    if (PANEL_NAV_KEYS.indexOf(key) >= 0 &&
        out.indexOf(key) < 0) out.push(key);
  });
  return out.slice(0, PANEL_NAV_KEYS.length);
}
function panelNavSync(stack, openKeys) {
  var open = panelNavClean(openKeys);
  var out = panelNavClean(stack).filter(function (key) {
    return open.indexOf(key) >= 0;
  });
  open.forEach(function (key) {
    if (out.indexOf(key) < 0) out.push(key);
  });
  return out;
}
function panelNavReconcile(stack, openKeys, focusKey) {
  var before = panelNavClean(stack);
  var after = panelNavSync(before, openKeys);
  var opened = after.filter(function (key) {
    return before.indexOf(key) < 0;
  });
  var closed = before.filter(function (key) {
    return after.indexOf(key) < 0;
  });
  var focus = null;
  if (opened.length) {
    focus = "panel:" + opened[opened.length - 1];
  } else if (focusKey && closed.indexOf(focusKey) >= 0) {
    focus = "toggle:" + focusKey;
  }
  return {stack: after, opened: opened, closed: closed,
    focus: focus};
}
function panelNavEscapeTarget(stack, ctx) {
  var s = panelNavClean(stack);
  if (!s.length) return null;
  var c = ctx || {};
  var focusKey = PANEL_NAV_KEYS.indexOf(c.focusKey) >= 0
    ? c.focusKey : null;
  if (c.typing && !focusKey) return null;
  var key = focusKey && s.indexOf(focusKey) >= 0
    ? focusKey : s[s.length - 1];
  return {key: key,
    stack: s.filter(function (k) { return k !== key; }),
    focus: "toggle:" + key};
}
function panelNavLabel(stack) {
  var s = panelNavClean(stack);
  if (!s.length) return "No panels open";
  var top = PANEL_NAV_TITLES[s[s.length - 1]];
  return s.length + (s.length === 1 ? " panel" : " panels") +
    " open — Esc closes " + top +
    (s.length === 1 ? "" : " (topmost)");
}
/* panel-nav:end */
/* panel-deeplink:start — pure panel deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * The open panel stack lives in the hash as
 * #/chat/panel/<key>,<key> in open order (plain
 * #/chat when none), so a copied or bookmarked link
 * reopens the same panels. Only known panel keys
 * ever enter or leave the hash — no message words,
 * search text, descriptors or credentials — and
 * unknown, duplicate or junk segments are dropped
 * and counted, never guessed at. Panels belong to
 * the chat view only; other views carry none. */
function panelDeepLinkHash(stack) {
  var s = panelNavClean(stack);
  return s.length ? "#/chat/panel/" + s.join(",")
    : "#/chat";
}
function panelDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var panels = [];
  var dropped = 0;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel") {
      var keys = typeof parts[i + 1] === "string" &&
        parts[i + 1] ? parts[i + 1].split(",") : [];
      if (view === "chat" && !panels.length) {
        panels = panelNavClean(keys);
        dropped += keys.length - panels.length;
      } else {
        dropped++;
      }
      i++;
      continue;
    }
    if (parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i]) dropped++;
  }
  return {view: view, panels: panels, dropped: dropped};
}
function panelDeepLinkSame(a, b) {
  var x = panelNavClean(a);
  var y = panelNavClean(b);
  if (x.length !== y.length) return false;
  for (var i = 0; i < x.length; i++) {
    if (x[i] !== y[i]) return false;
  }
  return true;
}
/* panel-deeplink:end */
/* msg-deeplink:start — pure message deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * A synced message lives in the hash as
 * #/chat/msg/<entry-id>, composed after any open
 * panels (#/chat/panel/home/msg/<entry-id>) so panel
 * and message links never clobber each other. Only a
 * clean entry id (the same shape the transcript
 * cleaner keeps) ever enters or leaves the hash — no
 * message words, descriptors or credentials — and
 * junk, duplicate or credential-shaped segments are
 * dropped and counted, never echoed. The link only
 * jumps within the retained transcript window; an
 * older or cleared message is named as missing, not
 * invented. */
function msgDeepLinkCleanId(id) {
  return typeof id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(id) ? id : "";
}
function msgDeepLinkEntryId(entry) {
  if (!entry || entry.deleted === true ||
      entry.queued === true ||
      entry.undelivered === true) return "";
  return msgDeepLinkCleanId(entry.id);
}
function msgDeepLinkHash(stack, id) {
  var base = panelDeepLinkHash(stack);
  var clean = msgDeepLinkCleanId(id);
  return clean ? base + "/msg/" + clean : base;
}
function msgDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var msg = "";
  var dropped = 0;
  var msgDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "msg") {
      var clean = msgDeepLinkCleanId(parts[i + 1]);
      if (view === "chat" && clean && !msg) {
        msg = clean;
      } else {
        dropped++;
        msgDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, msg: msg, dropped: dropped,
    msgDropped: msgDropped};
}
function msgDeepLinkUrl(origin, pathname, stack, id) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + msgDeepLinkHash(stack, id);
}
function msgDeepLinkFeedback(ok) {
  return ok ? "Link copied" :
    "Copy failed — copy the address bar link";
}
function msgDeepLinkMissingText() {
  return "That message is not in this browser's " +
    "retained transcript window yet — if it syncs " +
    "here, this link will jump to it; older or " +
    "cleared messages will not appear.";
}
function msgDeepLinkInvalidText() {
  return "That message link was not valid, so it " +
    "was dropped from the address.";
}
/* msg-deeplink:end */
/* thread-deeplink:start — pure thread deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. An open reply thread lives in the hash
 * as #/chat/thread/<focus-id>, composed after any
 * open panels and message
 * (#/chat/panel/home/msg/<id>/thread/<id>) so panel,
 * message and thread links never clobber each other.
 * Only a clean focus id (the same shape the
 * transcript cleaner keeps) ever enters or leaves
 * the hash — no message words, descriptors or
 * credentials — and junk, duplicate or
 * credential-shaped segments are dropped and
 * counted, never echoed. The link only opens within
 * the retained transcript window; an older or
 * cleared focus is named as missing, not invented. */
function threadDeepLinkCleanId(id) {
  return msgDeepLinkCleanId(id);
}
function threadDeepLinkEntryId(entry) {
  if (!entry || entry.queued === true ||
      entry.undelivered === true) return "";
  return threadDeepLinkCleanId(entry.id);
}
function threadDeepLinkHash(stack, msgId, threadId) {
  var base = msgDeepLinkHash(stack, msgId);
  var clean = threadDeepLinkCleanId(threadId);
  return clean ? base + "/thread/" + clean : base;
}
function threadDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var thread = "";
  var dropped = 0;
  var threadDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") {
      i++;
      continue;
    }
    if (parts[i] === "thread") {
      var clean = threadDeepLinkCleanId(parts[i + 1]);
      if (view === "chat" && clean && !thread) {
        thread = clean;
      } else {
        dropped++;
        threadDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, thread: thread,
    dropped: dropped, threadDropped: threadDropped};
}
function threadDeepLinkUrl(origin, pathname, stack,
    msgId, threadId) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    threadDeepLinkHash(stack, msgId, threadId);
}
function threadDeepLinkFeedback(ok) {
  return ok ? "Thread link copied" :
    "Copy failed — copy the address bar link";
}
function threadDeepLinkMissingText() {
  return "That thread's message is not in this " +
    "browser's retained transcript window yet — if " +
    "it syncs here, this link will open its thread; " +
    "older or cleared messages will not appear.";
}
function threadDeepLinkInvalidText() {
  return "That thread link was not valid, so it " +
    "was dropped from the address.";
}
/* thread-deeplink:end */
/* search-deeplink:start — pure search deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. The transcript search lives in the hash
 * as #/chat/search/<encoded-query> with optional
 * whitelisted filter tokens after a tilde
 * (role-you, media, saved, pinned, date-week,
 * date-custom, from-YYYY-MM-DD, to-YYYY-MM-DD),
 * composed after any open panels, message and
 * thread so no deep link clobbers another. The
 * query is the owner's own search words, encoded;
 * a credential-shaped query (token=, password:,
 * secret=, api key=, bearer= and kin) or one with
 * control characters never enters or leaves the
 * hash — it is dropped and named, never echoed.
 * Unknown filter tokens are dropped and counted.
 * The link only searches the retained transcript
 * window; it never claims older or cleared
 * messages. */
function searchDeepLinkCleanQuery(raw) {
  if (typeof raw !== "string") return "";
  var q = raw.trim().slice(0, 200);
  for (var i = 0; i < q.length; i++) {
    var c = q.charCodeAt(i);
    if (c < 32 || c === 127) return "";
  }
  if (/(token|password|passwd|secret|api[-_ ]?key|authorization|bearer|cookie|session)\s*[:=]/i
      .test(q)) return "";
  return q;
}
function searchDeepLinkCleanDay(raw) {
  if (typeof raw !== "string") return "";
  var day = raw.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return "";
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime()) ||
      d.toISOString().slice(0, 10) !== day) return "";
  return day;
}
function searchDeepLinkCleanFilters(raw) {
  var f = { role: "all", media: false, saved: false,
    pinned: false, date: "all", from: "", to: "" };
  if (!raw || typeof raw !== "object") return f;
  if (raw.role === "you" || raw.role === "devon") {
    f.role = raw.role;
  }
  f.media = raw.media === true;
  f.saved = raw.saved === true;
  f.pinned = raw.pinned === true;
  if (raw.date === "today" || raw.date === "yesterday" ||
      raw.date === "week" || raw.date === "custom") {
    f.date = raw.date;
  }
  f.from = searchDeepLinkCleanDay(raw.from);
  f.to = searchDeepLinkCleanDay(raw.to);
  if (f.from && f.to && f.from > f.to) {
    var swap = f.from; f.from = f.to; f.to = swap;
  }
  if (f.date !== "custom") { f.from = ""; f.to = ""; }
  return f;
}
function searchDeepLinkFiltersActive(raw) {
  var f = searchDeepLinkCleanFilters(raw);
  return f.role !== "all" || f.media || f.saved ||
    f.pinned || (f.date === "custom"
      ? !!(f.from || f.to) : f.date !== "all");
}
function searchDeepLinkActive(query, filters) {
  return !!searchDeepLinkCleanQuery(query) ||
    searchDeepLinkFiltersActive(filters);
}
function searchDeepLinkTokens(raw) {
  var f = searchDeepLinkCleanFilters(raw);
  var out = [];
  if (f.role !== "all") out.push("role-" + f.role);
  if (f.media) out.push("media");
  if (f.saved) out.push("saved");
  if (f.pinned) out.push("pinned");
  if (f.date === "custom") {
    if (f.from || f.to) {
      out.push("date-custom");
      if (f.from) out.push("from-" + f.from);
      if (f.to) out.push("to-" + f.to);
    }
  } else if (f.date !== "all") {
    out.push("date-" + f.date);
  }
  return out;
}
function searchDeepLinkSegment(query, filters) {
  var q = searchDeepLinkCleanQuery(query);
  var tokens = searchDeepLinkTokens(filters);
  if (!q && !tokens.length) return "";
  var enc = encodeURIComponent(q)
    .replace(/~/g, "%7E");
  return "/search/" + enc +
    (tokens.length ? "~" + tokens.join(",") : "");
}
function searchDeepLinkHash(stack, msgId, threadId,
    query, filters) {
  return threadDeepLinkHash(stack, msgId, threadId) +
    searchDeepLinkSegment(query, filters);
}
function searchDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var query = "";
  var filters = searchDeepLinkCleanFilters(null);
  var seen = false;
  var dropped = 0;
  var searchDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "search") {
      var seg = typeof parts[i + 1] === "string"
        ? parts[i + 1] : "";
      if (view !== "chat" || seen || !seg) {
        dropped++;
        searchDropped = true;
        i++;
        continue;
      }
      seen = true;
      var tilde = seg.indexOf("~");
      var enc = tilde >= 0 ? seg.slice(0, tilde) : seg;
      var tokenText = tilde >= 0
        ? seg.slice(tilde + 1) : "";
      var decoded = "";
      try {
        decoded = decodeURIComponent(enc);
      } catch (e) {
        dropped++;
        searchDropped = true;
      }
      if (decoded) {
        query = searchDeepLinkCleanQuery(decoded);
        if (!query) {
          dropped++;
          searchDropped = true;
        }
      }
      var f = { role: "all", media: false,
        saved: false, pinned: false, date: "all",
        from: "", to: "" };
      if (tokenText) {
        tokenText.split(",").forEach(function (tok) {
          if (tok === "role-you" ||
              tok === "role-devon") {
            f.role = tok.slice(5);
          } else if (tok === "media" ||
              tok === "saved" || tok === "pinned") {
            f[tok] = true;
          } else if (tok === "date-today" ||
              tok === "date-yesterday" ||
              tok === "date-week" ||
              tok === "date-custom") {
            f.date = tok.slice(5);
          } else if (tok.indexOf("from-") === 0 &&
              searchDeepLinkCleanDay(tok.slice(5))) {
            f.from = tok.slice(5);
            f.date = "custom";
          } else if (tok.indexOf("to-") === 0 &&
              searchDeepLinkCleanDay(tok.slice(3))) {
            f.to = tok.slice(3);
            f.date = "custom";
          } else if (tok) {
            dropped++;
            searchDropped = true;
          }
        });
      }
      filters = searchDeepLinkCleanFilters(f);
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return { view: view, query: query, filters: filters,
    active: searchDeepLinkActive(query, filters),
    dropped: dropped, searchDropped: searchDropped };
}
function searchDeepLinkSame(query, filters,
    otherQuery, otherFilters) {
  if (searchDeepLinkCleanQuery(query) !==
      searchDeepLinkCleanQuery(otherQuery)) {
    return false;
  }
  return searchDeepLinkTokens(filters).join(",") ===
    searchDeepLinkTokens(otherFilters).join(",");
}
function searchDeepLinkUrl(origin, pathname, stack,
    msgId, threadId, query, filters) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + searchDeepLinkHash(stack,
    msgId, threadId, query, filters);
}
function searchDeepLinkFeedback(ok, excluded) {
  if (!ok) {
    return "Copy failed — copy the address bar link";
  }
  return excluded
    ? "Search link copied without the query — " +
      "credential-shaped searches never ride a link"
    : "Search link copied";
}
function searchDeepLinkInvalidText() {
  return "Part of that search link was not valid, " +
    "so it was dropped from the address.";
}
/* search-deeplink:end */
/* view-deeplink:start — pure view deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * The current view lives in the hash as #/chat,
 * #/status, #/browser or #/pair (chat composes its
 * panel/message/thread/search segments after it), so
 * a copied or bookmarked link reopens the same view.
 * Only those four names ever enter or leave the hash
 * — case is normalised, an unknown or
 * credential-shaped view is dropped and named, never
 * echoed, and extra segments on a non-chat view are
 * dropped and counted. The console UI has only the
 * chat view, so a non-chat view link there is named
 * and dropped, preserving the chat state. */
var VIEW_DEEP_LINK_VIEWS =
  ["chat", "status", "browser", "pair"];
var VIEW_DEEP_LINK_TITLES = {chat: "Chat",
  status: "Status", browser: "Browser",
  pair: "Pairing"};
function viewDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var view = raw.trim().toLowerCase();
  return VIEW_DEEP_LINK_VIEWS.indexOf(view) >= 0
    ? view : "";
}
function viewDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  if (!raw || raw === "#" || raw === "#/") {
    return {view: "chat", dropped: 0,
      viewDropped: false, extra: 0, canonical: false};
  }
  var parts = raw.replace(/^#\/?/, "").split("/");
  var first = parts[0] || "";
  var clean = viewDeepLinkClean(first);
  var view = clean || "chat";
  var viewDropped = !clean;
  var dropped = viewDropped ? 1 : 0;
  var extra = 0;
  for (var i = 1; i < parts.length; i++) {
    if (!parts[i]) continue;
    if (parts[i] === "settings") { i++; continue; }
    if (parts[i] === "session" &&
        view === "browser" && !viewDropped) {
      i++; continue;
    }
    if (parts[i] === "account" &&
        view === "pair" && !viewDropped) {
      i++; continue;
    }
    if (parts[i] === "part" &&
        view === "status" && !viewDropped) {
      i++; continue;
    }
    if (view === "chat" && !viewDropped &&
        (parts[i] === "panel" || parts[i] === "msg" ||
         parts[i] === "thread" ||
         parts[i] === "search")) { i++; continue; }
    extra++;
    dropped++;
  }
  return {view: view, dropped: dropped,
    viewDropped: viewDropped, extra: extra,
    canonical: first === view && !extra &&
      !viewDropped};
}
function viewDeepLinkHash(view) {
  return "#/" + (viewDeepLinkClean(view) || "chat");
}
function viewDeepLinkTitle(view) {
  return VIEW_DEEP_LINK_TITLES[
    viewDeepLinkClean(view) || "chat"] + " — Devon";
}
function viewDeepLinkUrl(origin, pathname, view) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + viewDeepLinkHash(view);
}
function viewDeepLinkFeedback(ok) {
  return ok ? "View link copied" :
    "Copy failed — copy the address bar link";
}
function viewDeepLinkInvalidText() {
  return "That view link was not valid, so it " +
    "was dropped from the address.";
}
function viewDeepLinkExtraText() {
  return "Extra parts of that view link were " +
    "dropped from the address.";
}
function viewDeepLinkConsoleText() {
  return "That view is not in this console — it " +
    "only has Chat, so the view link was dropped " +
    "from the address.";
}
/* view-deeplink:end */
/* settings-deeplink:start — pure settings deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. The open Settings section lives in the
 * hash as #/<view>/settings/<section>, composed
 * after any panel/message/thread/search segments
 * in chat, so a copied or bookmarked link reopens
 * Settings on the same section (connection, token
 * or mode). Only those three section names ever
 * enter or leave the hash — never the API address,
 * never the token value, never any field content —
 * and a junk, duplicate or credential-shaped
 * section is dropped and named, never echoed. The
 * console UI has no Settings modal, so a settings
 * link there is named and dropped, preserving the
 * chat state. */
var SETTINGS_DEEP_LINK_SECTIONS =
  ["connection", "token", "mode"];
var SETTINGS_DEEP_LINK_FOCUS = {
  connection: "set-api-base", token: "set-token",
  mode: "set-mode"};
function settingsDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var section = raw.trim().toLowerCase();
  return SETTINGS_DEEP_LINK_SECTIONS
    .indexOf(section) >= 0 ? section : "";
}
function settingsDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var section = "";
  var dropped = 0;
  var settingsDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "settings") {
      var clean = settingsDeepLinkClean(parts[i + 1]);
      if (clean && !section) {
        section = clean;
      } else {
        dropped++;
        settingsDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, section: section,
    dropped: dropped,
    settingsDropped: settingsDropped};
}
function settingsDeepLinkSegment(section) {
  var clean = settingsDeepLinkClean(section);
  return clean ? "/settings/" + clean : "";
}
function settingsDeepLinkHash(baseHash, section) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/chat";
  base = base.replace(/\/settings\/[^/]*/g, "");
  return base + settingsDeepLinkSegment(section);
}
function settingsDeepLinkUrl(origin, pathname,
    baseHash, section) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    settingsDeepLinkHash(baseHash, section);
}
function settingsDeepLinkFocusId(section) {
  var clean = settingsDeepLinkClean(section);
  return clean ? SETTINGS_DEEP_LINK_FOCUS[clean] : "";
}
function settingsDeepLinkFeedback(ok) {
  return ok ? "Settings link copied" :
    "Copy failed — copy the address bar link";
}
function settingsDeepLinkInvalidText() {
  return "That settings link was not valid, so it " +
    "was dropped from the address.";
}
function settingsDeepLinkConsoleText() {
  return "Settings is not in this console — it " +
    "only has Chat, so the settings link was " +
    "dropped from the address. Try /settings.";
}
/* settings-deeplink:end */
/* browser-deeplink:start — pure browser-session
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A live browser session
 * card lives in the hash as
 * #/browser/session/<display-name>, composed
 * before any settings segment, so a copied or
 * bookmarked link reopens Browser on the same
 * card while it is live. Only the session display
 * name ever rides the link — never the page URL,
 * title, tab id or any credential — and junk,
 * duplicate or credential-shaped names are dropped
 * and named, never echoed. A session that is no
 * longer live is named as missing, not invented.
 * The console UI has no Browser view, so a browser
 * link there is named and dropped, preserving the
 * chat state. */
function browserDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var key = raw.trim();
  if (!key || key.length > 120) return "";
  for (var i = 0; i < key.length; i++) {
    var code = key.charCodeAt(i);
    if (code <= 31 || code === 127 ||
        "/?#".indexOf(key.charAt(i)) >= 0 ||
        code === 92) return "";
  }
  if (key.indexOf("://") >= 0) return "";
  if (/(token|password|passwd|secret|api[_ -]?key|bearer|authorization|cookie)\s*[:=]/i
      .test(key)) return "";
  return key;
}
function browserDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 360) return "";
  try {
    return browserDeepLinkClean(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function browserDeepLinkKey(sess) {
  if (!sess || typeof sess !== "object") return "";
  return browserDeepLinkClean(
    typeof sess.display === "string" && sess.display
      ? sess.display : sess.session);
}
function browserDeepLinkMatch(sessions, raw) {
  var key = browserDeepLinkClean(raw);
  if (!key || !Array.isArray(sessions)) return -1;
  var exact = -1;
  var fallback = -1;
  var fallbackCount = 0;
  for (var i = 0; i < sessions.length; i++) {
    var sess = sessions[i];
    if (!sess || typeof sess !== "object") continue;
    if (browserDeepLinkClean(sess.display) === key) {
      if (exact >= 0) return -2;
      exact = i;
    } else if (
        browserDeepLinkClean(sess.session) === key ||
        browserDeepLinkClean(sess.tab_id) === key) {
      fallback = i;
      fallbackCount++;
    }
  }
  if (exact >= 0) return exact;
  return fallbackCount === 1 ? fallback : -1;
}
function browserDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var session = "";
  var dropped = 0;
  var browserDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "account" ||
        parts[i] === "part" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "session") {
      var clean = browserDeepLinkDecode(parts[i + 1]);
      if (view === "browser" && clean && !session) {
        session = clean;
      } else {
        dropped++;
        browserDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, session: session,
    dropped: dropped,
    browserDropped: browserDropped};
}
function browserDeepLinkSegment(raw) {
  var clean = browserDeepLinkClean(raw);
  return clean
    ? "/session/" + encodeURIComponent(clean) : "";
}
function browserDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/browser";
  base = base.replace(/\/session\/[^/]*/g, "");
  var segment = browserDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/browser") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function browserDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    browserDeepLinkHash(baseHash, raw);
}
function browserDeepLinkFeedback(ok) {
  return ok ? "Browser link copied" :
    "Copy failed — copy the address bar link";
}
function browserDeepLinkInvalidText() {
  return "That browser link was not valid, so it " +
    "was dropped from the address.";
}
function browserDeepLinkMissingText() {
  return "That browser session is not live right " +
    "now — the link stays in the address, and " +
    "Refresh will show it if it comes back.";
}
function browserDeepLinkConsoleText() {
  return "Browser is not in this console — it " +
    "only has Chat, so the browser link was " +
    "dropped from the address. Try /browser watch.";
}
/* browser-deeplink:end */
/* pair-deeplink:start — pure pairing-account
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A pairing account card
 * lives in the hash as
 * #/pair/account/<platform>~<label>, composed
 * before any settings segment, so a copied or
 * bookmarked link reopens Pairing on the same
 * account card. Only the platform and the
 * owner-chosen label ever ride the link — never
 * the number, identity, account id, pairing code,
 * login code or any credential — so an account
 * with no label, or a phone-shaped or
 * credential-shaped label, gets no link at all.
 * Junk, duplicate or credential-shaped segments
 * are dropped and named, never echoed; a card
 * that is gone is named missing, and two cards
 * sharing platform+label match neither. The
 * console UI has no Pairing view, so a pairing
 * link there is named and dropped, preserving
 * the chat state. */
var PAIR_DEEP_LINK_PLATFORMS =
  ["whatsapp", "telegram"];
function pairDeepLinkPlatform(raw) {
  if (typeof raw !== "string") return "";
  var platform = raw.trim().toLowerCase();
  return PAIR_DEEP_LINK_PLATFORMS
    .indexOf(platform) >= 0 ? platform : "";
}
function pairDeepLinkCleanLabel(raw) {
  if (typeof raw !== "string") return "";
  var label = raw.trim();
  if (!label || label.length > 80) return "";
  for (var i = 0; i < label.length; i++) {
    var code = label.charCodeAt(i);
    if (code <= 31 || code === 127 ||
        "/?#~".indexOf(label.charAt(i)) >= 0 ||
        code === 92) return "";
  }
  if (label.indexOf("://") >= 0) return "";
  if (/^[+0-9][0-9 .()-]{6,}$/.test(label)) {
    return "";
  }
  if (/(token|password|passwd|secret|api[_ -]?key|bearer|authorization|cookie|pairing[_ -]?code|login[_ -]?code)\s*[:=]/i
      .test(label)) return "";
  return label;
}
function pairDeepLinkKey(account) {
  if (!account || typeof account !== "object") {
    return "";
  }
  var platform =
    pairDeepLinkPlatform(account.platform);
  var label = pairDeepLinkCleanLabel(account.label);
  return platform && label
    ? platform + "~" + label : "";
}
function pairDeepLinkCleanKey(raw) {
  if (typeof raw !== "string") return "";
  var at = raw.indexOf("~");
  if (at < 0) return "";
  var platform =
    pairDeepLinkPlatform(raw.slice(0, at));
  var label =
    pairDeepLinkCleanLabel(raw.slice(at + 1));
  return platform && label
    ? platform + "~" + label : "";
}
function pairDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 300) return "";
  try {
    return pairDeepLinkCleanKey(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function pairDeepLinkMatch(accounts, raw) {
  var key = pairDeepLinkCleanKey(raw);
  if (!key || !Array.isArray(accounts)) return -1;
  var exact = -1;
  for (var i = 0; i < accounts.length; i++) {
    if (pairDeepLinkKey(accounts[i]) === key) {
      if (exact >= 0) return -2;
      exact = i;
    }
  }
  return exact;
}
function pairDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var account = "";
  var dropped = 0;
  var pairDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "part" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "account") {
      var clean = pairDeepLinkDecode(parts[i + 1]);
      if (view === "pair" && clean && !account) {
        account = clean;
      } else {
        dropped++;
        pairDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, account: account,
    dropped: dropped, pairDropped: pairDropped};
}
function pairDeepLinkSegment(raw) {
  var clean = pairDeepLinkCleanKey(raw);
  if (!clean) return "";
  var at = clean.indexOf("~");
  return "/account/" + clean.slice(0, at) + "~" +
    encodeURIComponent(clean.slice(at + 1));
}
function pairDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/pair";
  base = base.replace(/\/account\/[^/]*/g, "");
  var segment = pairDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/pair") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function pairDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    pairDeepLinkHash(baseHash, raw);
}
function pairDeepLinkFeedback(ok) {
  return ok ? "Pairing link copied" :
    "Copy failed — copy the address bar link";
}
function pairDeepLinkInvalidText() {
  return "That pairing link was not valid, so it " +
    "was dropped from the address.";
}
function pairDeepLinkMissingText() {
  return "That pairing account is not in the " +
    "pool right now — the link stays in the " +
    "address, and Refresh will show it if it " +
    "comes back.";
}
function pairDeepLinkAmbiguousText() {
  return "More than one pairing account shares " +
    "that platform and label, so the link " +
    "highlights neither — rename one to link " +
    "it exactly.";
}
function pairDeepLinkConsoleText() {
  return "Pairing is not in this console — it " +
    "only has Chat, so the pairing link was " +
    "dropped from the address. Try /pair.";
}
/* pair-deeplink:end */
/* status-deeplink:start — pure status-section
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A Status section lives
 * in the hash as #/status/part/<section>,
 * composed before any settings segment, so a
 * copied or bookmarked link reopens Status on
 * the same section (health, database, activity,
 * tools or pages). Only the fixed section name
 * ever rides the link — never a version, process
 * id, provider, event, tool name, page address
 * or any credential. Junk, duplicate or
 * credential-shaped segments are dropped and
 * named, never echoed. The console UI has no
 * Status view, so a status link there is named
 * and dropped, preserving the chat state. */
var STATUS_DEEP_LINK_PARTS =
  ["health", "database", "activity", "tools",
   "pages"];
function statusDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var part = raw.trim().toLowerCase();
  return STATUS_DEEP_LINK_PARTS.indexOf(part) >= 0
    ? part : "";
}
function statusDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 80) return "";
  try {
    return statusDeepLinkClean(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function statusDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var part = "";
  var dropped = 0;
  var statusDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "part") {
      var clean = statusDeepLinkDecode(parts[i + 1]);
      if (view === "status" && clean && !part) {
        part = clean;
      } else {
        dropped++;
        statusDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, part: part,
    dropped: dropped, statusDropped: statusDropped};
}
function statusDeepLinkSegment(raw) {
  var clean = statusDeepLinkClean(raw);
  return clean ? "/part/" + clean : "";
}
function statusDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/status";
  base = base.replace(/\/part\/[^/]*/g, "");
  var segment = statusDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/status") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function statusDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    statusDeepLinkHash(baseHash, raw);
}
function statusDeepLinkFeedback(ok) {
  return ok ? "Status link copied" :
    "Copy failed — copy the address bar link";
}
function statusDeepLinkInvalidText() {
  return "That status link was not valid, so it " +
    "was dropped from the address.";
}
function statusDeepLinkConsoleText() {
  return "Status is not in this console — it " +
    "only has Chat, so the status link was " +
    "dropped from the address.";
}
/* status-deeplink:end */
/* hash-history:start — pure hash-history
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Discrete navigation
 * (opening/closing a panel, thread or Settings,
 * jumping to a message, selecting a browser
 * session, pairing account or Status section)
 * pushes a history entry, so Back and Forward
 * step through it. Transient mirroring (search
 * typing and filters, tabbing between Settings
 * fields), junk normalisation, and applying a
 * Back/Forward/pasted hash only replace the
 * current entry — applying must never push, or
 * it would truncate the Forward stack. A hash
 * that is unchanged, malformed or credential-
 * shaped is never written, and the query string
 * is always dropped, so no credential can ride
 * a history entry or a copied link. */
function hashHistoryCleanHash(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 4000) return "";
  if (!/^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(raw)) return "";
  if (raw.indexOf("//") >= 0 ||
      raw.charAt(raw.length - 1) === "/") return "";
  if (/(token|password|passwd|secret|api[-_]?key|authorization|bearer|cookie|session)(%3d|%3a)/i
      .test(raw)) return "";
  return raw;
}
function hashHistoryMode(raw) {
  return raw === "navigate" ? "navigate" : "replace";
}
function hashHistoryAction(current, want, mode,
    applying) {
  var cleanWant = hashHistoryCleanHash(want);
  if (!cleanWant || cleanWant === current) {
    return "none";
  }
  if (applying === true ||
      hashHistoryMode(mode) !== "navigate" ||
      !hashHistoryCleanHash(current)) {
    return "replace";
  }
  return "push";
}
function hashHistoryUrl(pathname, want) {
  var cleanWant = hashHistoryCleanHash(want);
  if (!cleanWant) return "";
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  return path + cleanWant;
}
function hashHistoryNoteText() {
  return "Back and Forward step through views, " +
    "panels, threads, Settings and selections. " +
    "Search typing updates the current entry " +
    "instead of adding one per keystroke.";
}
/* hash-history:end */
/* breadcrumbs:start — pure breadcrumb
 * coherence logic, node-tested by extraction,
 * identical in both UIs. The composed hash is
 * the address; the breadcrumb trail is that
 * address in words — view, then each open panel
 * in stack order, then message, thread, search
 * and Settings (or the Status section, browser
 * session or pairing account, then Settings).
 * Every crumb but the last links to the hash
 * trimmed to that level, so going back up closes
 * exactly the deeper state and nothing else;
 * the last crumb is the current place, marked
 * aria-current, never a link to itself. Labels
 * come only from the same whitelists and
 * cleaners the deep links use — panel and view
 * titles, fixed section names, the session
 * display name and account label already in the
 * link. Search words, message words, ids,
 * numbers, codes and credentials never appear
 * as a label; junk segments earn no crumb. */
var BREADCRUMB_SETTINGS_TITLES = {
  connection: "Connection", token: "Token",
  mode: "Mode"};
var BREADCRUMB_PLATFORM_TITLES = {
  whatsapp: "WhatsApp", telegram: "Telegram"};
function breadcrumbTitle(raw) {
  var s = typeof raw === "string" ? raw : "";
  return s ? s.charAt(0).toUpperCase() + s.slice(1)
    : "";
}
function breadcrumbTrail(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var view = viewDeepLinkParse(raw).view;
  var crumbs = [{label: VIEW_DEEP_LINK_TITLES[view],
    hash: "#/" + view, current: false}];
  var base = "#/" + view;
  if (view === "chat") {
    var panels = panelDeepLinkParse(raw).panels;
    panels.forEach(function (key, i) {
      crumbs.push({label: PANEL_NAV_TITLES[key],
        hash: panelDeepLinkHash(
          panels.slice(0, i + 1)),
        current: false});
    });
    var msg = msgDeepLinkParse(raw).msg;
    var thread = threadDeepLinkParse(raw).thread;
    if (msg) {
      crumbs.push({label: "Message",
        hash: msgDeepLinkHash(panels, msg),
        current: false});
    }
    if (thread) {
      crumbs.push({label: "Thread",
        hash: threadDeepLinkHash(panels, msg,
          thread),
        current: false});
    }
    var search = searchDeepLinkParse(raw);
    if (searchDeepLinkActive(search.query,
        search.filters)) {
      crumbs.push({label: "Search",
        hash: searchDeepLinkHash(panels, msg,
          thread, search.query, search.filters),
        current: false});
    }
    base = crumbs[crumbs.length - 1].hash;
  } else if (view === "status") {
    var part = statusDeepLinkParse(raw).part;
    if (part) {
      base = statusDeepLinkHash(base, part);
      crumbs.push({label: breadcrumbTitle(part),
        hash: base, current: false});
    }
  } else if (view === "browser") {
    var session = browserDeepLinkParse(raw).session;
    if (session) {
      base = browserDeepLinkHash(base, session);
      crumbs.push({label: session, hash: base,
        current: false});
    }
  } else if (view === "pair") {
    var account = pairDeepLinkParse(raw).account;
    if (account) {
      base = pairDeepLinkHash(base, account);
      var at = account.indexOf("~");
      var platform = at >= 0
        ? account.slice(0, at) : "";
      var label = at >= 0
        ? account.slice(at + 1) : account;
      crumbs.push({label:
        (BREADCRUMB_PLATFORM_TITLES[platform] ||
          breadcrumbTitle(platform)) + ": " + label,
        hash: base, current: false});
    }
  }
  var section = settingsDeepLinkParse(raw).section;
  if (section) {
    crumbs.push({label: "Settings: " +
      (BREADCRUMB_SETTINGS_TITLES[section] ||
        breadcrumbTitle(section)),
      hash: settingsDeepLinkHash(base, section),
      current: false});
  }
  crumbs[crumbs.length - 1].current = true;
  return crumbs;
}
function breadcrumbNoteText() {
  return "Breadcrumbs show where you are — " +
    "choose one to go back up to that level.";
}
/* breadcrumbs:end */
/* recents:start — pure recent-places
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Breadcrumbs say where
 * you are and Back steps where you were, but
 * nothing listed the places you visited lately
 * to jump straight back to one. A recent place
 * is the canonical composed hash rebuilt from
 * the breadcrumb trail — never the raw address,
 * so junk and credential-shaped segments cannot
 * be stored — with the Search crumb left out:
 * search words are never persisted, and the
 * label never claims a search the link does not
 * restore. Settings on top of a search is kept
 * by rebuilding it on the pre-search base.
 * Stored entries are revalidated against this
 * same rebuild; anything forged, stale-shaped
 * or search-carrying is dropped, never echoed.
 * Most recent first, duplicates move to the
 * front, capped. The list syncs through Devon
 * as hashes only (labels rebuilt per device);
 * visits and Clear made offline queue in this
 * browser and flush when Devon answers, and a
 * first-sync seed never evicts another
 * device's recents. */
var RECENTS_CAP = 8;
function recentEntry(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var trail = breadcrumbTrail(raw);
  var view = viewDeepLinkParse(raw).view;
  var search = searchDeepLinkParse(raw);
  var hasSearch = view === "chat" &&
    searchDeepLinkActive(search.query,
      search.filters);
  var section = settingsDeepLinkParse(raw).section;
  var labels = [];
  var base = trail[0].hash;
  trail.forEach(function (crumb, i) {
    if (hasSearch && crumb.label === "Search") return;
    if (section && i === trail.length - 1) return;
    labels.push(crumb.label);
    base = crumb.hash;
  });
  if (section) {
    labels.push("Settings: " +
      (BREADCRUMB_SETTINGS_TITLES[section] ||
        breadcrumbTitle(section)));
    base = settingsDeepLinkHash(base, section);
  }
  return {label: labels.join(" › "), hash: base};
}
function cleanRecents(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object" ||
        typeof entry.label !== "string" ||
        typeof entry.hash !== "string") return;
    var rebuilt = recentEntry(entry.hash);
    if (rebuilt.hash !== entry.hash ||
        rebuilt.label !== entry.label) return;
    if (out.some(function (kept) {
      return kept.hash === entry.hash;
    })) return;
    out.push({label: entry.label, hash: entry.hash});
  });
  return out.slice(0, RECENTS_CAP);
}
function nextRecents(recents, hash) {
  var entry = recentEntry(hash);
  var rest = cleanRecents(recents).filter(
    function (kept) {
      return kept.hash !== entry.hash;
    });
  return [entry].concat(rest).slice(0, RECENTS_CAP);
}
function cleanRecentHashes(raw) {
  /* The synced list crosses devices as hashes
   * only; labels are rebuilt here from the
   * breadcrumb trail, so a claimed label, search
   * words or junk can never ride along. A hash
   * whose rebuild differs is dropped. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (hash) {
    if (typeof hash !== "string") return;
    var entry = recentEntry(hash);
    if (entry.hash !== hash) return;
    if (out.some(function (kept) {
      return kept.hash === hash;
    })) return;
    out.push(entry);
  });
  return out.slice(0, RECENTS_CAP);
}
function cleanRecentOps(raw) {
  /* Pending visit/clear ops queued while Devon
   * is unreachable; revalidated like stored
   * entries. A clear forgets every earlier op;
   * a repeat visit keeps only its last place in
   * the queue. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        typeof op.hash !== "string" ||
        typeof op.clear !== "boolean") return;
    if (recentEntry(op.hash).hash !== op.hash) {
      return;
    }
    if (op.clear) {
      out = [{hash: op.hash, clear: true}];
      return;
    }
    out = out.filter(function (kept) {
      return kept.clear || kept.hash !== op.hash;
    });
    out.push({hash: op.hash, clear: false});
  });
  return out.slice(-RECENTS_CAP * 2);
}
function applyRecentOps(list, ops) {
  var out = cleanRecents(list);
  cleanRecentOps(ops).forEach(function (op) {
    out = op.clear ? [recentEntry(op.hash)]
      : nextRecents(out, op.hash);
  });
  return out;
}
function recentSeedPlan(synced, local) {
  /* First sync on a browser that visited places
   * locally: seed an empty synced list oldest
   * first (so the most recent visit ends
   * first). A synced list that already has
   * places is adopted as-is — a stale browser
   * never evicts another device's recents;
   * where you are now is recorded either way. */
  if (cleanRecents(synced).length) return [];
  return cleanRecents(local).slice().reverse()
    .map(function (entry) {
      return {hash: entry.hash, clear: false};
    });
}
function recentsNoteText() {
  return "Recent places synced through Devon " +
    "— the same list on every device, search " +
    "words are never stored. Clear forgets " +
    "the others everywhere; where you are " +
    "now starts the list again. Visits made " +
    "while Devon is unreachable stay in this " +
    "browser and sync when it answers.";
}
/* recents:end */
/* placevisibility:start — pure current-place
 * visibility logic, node-tested by extraction,
 * identical in both UIs. Panels, an open thread,
 * a message, a view or a Settings section lived
 * only in one tab's address: another device
 * could see the place in Recents but never knew
 * it was where the owner currently is, or how
 * fresh that was. The current place now syncs
 * through Devon as the same canonical,
 * search-free hash recents store, plus a random
 * per-browser device tag and the time it was
 * arrived at — labels rebuild per device, so
 * claimed words never ride. Another device
 * shows it as Elsewhere with its age and an
 * Open link; nothing ever navigates by itself.
 * Your own device, the place you are already
 * in, junk and stale places show nothing.
 * Search state deliberately does not sync:
 * search words stay in this tab and are never
 * stored; Copy search link shares a search
 * only when the owner chooses. */
var PLACE_FRESH_SECONDS = 7 * 24 * 3600;
function cleanPlaceDevice(raw) {
  return typeof raw === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw) ? raw : "";
}
function cleanCurrentPlace(raw) {
  if (!raw || typeof raw !== "object") return null;
  var device = cleanPlaceDevice(raw.device);
  if (!device || typeof raw.hash !== "string") {
    return null;
  }
  var entry = recentEntry(raw.hash);
  if (entry.hash !== raw.hash) return null;
  var ts = typeof raw.ts === "number" &&
    isFinite(raw.ts) ? raw.ts : 0;
  if (ts <= 0 || ts >= 4102444800) return null;
  return {hash: entry.hash, label: entry.label,
    device: device, ts: ts};
}
function deviceLabelFor(device, presenceRaw) {
  /* The chosen label already syncs with
   * presence; activity and Elsewhere bars
   * compose from it by the same random tag,
   * so no new words ride anywhere. Same
   * label grammar as presence: bounded,
   * never markup, address, URL, long digit
   * run or single long token; the freshest
   * labelled row wins. */
  var tag = cleanPlaceDevice(device);
  if (!tag || !Array.isArray(presenceRaw))
    return "";
  var best = null;
  presenceRaw.forEach(function (entry) {
    if (!entry || typeof entry !== "object")
      return;
    if (cleanPlaceDevice(entry.device) !== tag)
      return;
    if (typeof entry.label !== "string") return;
    var label = entry.label;
    [9, 10, 13].forEach(function (code) {
      label = label.split(
        String.fromCharCode(code)).join(" ");
    });
    label = label.trim();
    while (label.indexOf("  ") !== -1)
      label = label.split("  ").join(" ");
    if (!label || label.length > 24 ||
        label.indexOf("://") !== -1 ||
        (label.length >= 20 &&
         label.indexOf(" ") === -1)) return;
    var bad = "<>&@" + String.fromCharCode(92);
    for (var i = 0; i < bad.length; i++) {
      if (label.indexOf(bad.charAt(i)) !== -1)
        return;
    }
    var digits = 0;
    for (var j = 0; j < label.length; j++) {
      var ch = label.charAt(j);
      digits = ch >= "0" && ch <= "9"
        ? digits + 1 : 0;
      if (digits >= 7) return;
    }
    var ts = typeof entry.last_seen === "number" &&
      isFinite(entry.last_seen)
      ? entry.last_seen : 0;
    if (!best || ts >= best.ts)
      best = {label: label, ts: ts};
  });
  return best ? best.label : "";
}
function placeAgeText(ts, now) {
  var age = Math.max(0, now - ts);
  if (age < 60) return "just now";
  if (age < 3600) {
    return Math.floor(age / 60) + "m ago";
  }
  if (age < 86400) {
    return Math.floor(age / 3600) + "h ago";
  }
  return Math.floor(age / 86400) + "d ago";
}
function elsewherePlace(raw, ownDevice, ownHash,
    now, presenceRaw) {
  var place = cleanCurrentPlace(raw);
  if (!place) return null;
  if (place.device ===
      cleanPlaceDevice(ownDevice)) return null;
  if (place.hash ===
      recentEntry(ownHash || "").hash) return null;
  if (now - place.ts > PLACE_FRESH_SECONDS ||
      place.ts - now > 300) return null;
  return {hash: place.hash, label: place.label,
    device: place.device,
    deviceName: deviceLabelFor(place.device,
      presenceRaw),
    age: placeAgeText(place.ts, now)};
}
function placeShouldRecord(raw, ownDevice, hash) {
  /* Merely opening a plain view on this device
   * must not claim the current place away from
   * the device actually in a panel or thread.
   * A plain place records only when nothing is
   * synced yet or this device is the one that
   * was elsewhere and has come back up. */
  var entry = recentEntry(hash || "");
  if (!/^#\/(chat|status|browser|pair)$/
      .test(entry.hash)) return true;
  var place = cleanCurrentPlace(raw);
  if (!place) return true;
  return place.device ===
    cleanPlaceDevice(ownDevice);
}
function placeVisibilityNoteText() {
  return "Elsewhere is where you currently " +
    "are on another device — panels, thread, " +
    "message and view included, search words " +
    "never stored. Open it here only if you " +
    "choose; this device never jumps by " +
    "itself.";
}
function searchVisibilityNoteText() {
  return "Search stays in this tab — search " +
    "words never sync or store. Copy search " +
    "link shares it only when you choose.";
}
/* placevisibility:end */
/* presence:start — pure multi-device
 * presence logic, node-tested by extraction,
 * identical in both UIs. Current place said
 * where the owner last arrived on ONE device;
 * nothing said which devices are online now
 * or when each was last seen, and its age
 * was arrival, not heartbeat — a device
 * still open read as hours stale, a closed
 * one read as current. Presence is a random
 * per-browser tag (the current-place tag)
 * plus a whitelisted UI kind and the server
 * time of its last heartbeat. Every device
 * read as just Web or Console, so two of
 * the same kind were indistinguishable;
 * now the owner may name a device and that
 * short chosen label (bounded, never an
 * address or number) rides its beat —
 * browser, location and address never do.
 * Online means a
 * heartbeat inside the window, last seen
 * is the honest age past it, and rows older
 * than the fresh window drop. */
var PRESENCE_ONLINE_SECONDS = 90;
var PRESENCE_FRESH_SECONDS = 30 * 24 * 3600;
var PRESENCE_CAP = 12;
var DEVICE_LABEL_MAX = 24;
function cleanDeviceLabel(raw) {
  if (typeof raw !== "string") return "";
  var label = raw.replace(/\s+/g, " ").trim();
  if (!label || label.length > DEVICE_LABEL_MAX)
    return "";
  if (/[<>&@\\\\]/.test(label) ||
      label.indexOf("://") !== -1 ||
      /\d{7,}/.test(label) ||
      /^\S{20,}$/.test(label)) return "";
  return label;
}
function cleanPresence(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var ts = typeof entry.last_seen === "number" &&
      isFinite(entry.last_seen)
      ? entry.last_seen : 0;
    if (ts <= 0) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    var label = cleanDeviceLabel(entry.label);
    if (kept) {
      if (ts > kept.last_seen) {
        kept.last_seen = ts;
        kept.ui = entry.ui;
        if (label) kept.label = label;
      } else if (label && !kept.label) {
        kept.label = label;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      last_seen: ts, label: label});
  });
  out.sort(function (a, b) {
    return b.last_seen - a.last_seen;
  });
  return out.slice(0, PRESENCE_CAP);
}
function presenceRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanPresence(raw).filter(
    function (row) {
      return now - row.last_seen <=
          PRESENCE_FRESH_SECONDS &&
        row.last_seen - now <= 300;
    }).map(function (row) {
      var online = now - row.last_seen <=
        PRESENCE_ONLINE_SECONDS;
      return {device: row.device, ui: row.ui,
        label: row.label || "",
        own: !!own && row.device === own,
        online: online,
        age: placeAgeText(row.last_seen, now),
        last_seen: row.last_seen};
    });
}
function presenceSummaryText(raw, ownDevice,
    now) {
  var rows = presenceRows(raw, ownDevice, now);
  if (!rows.length) return "";
  var parts = rows.map(function (row) {
    var kind = row.ui === "web" ? "Web"
      : "Console";
    var name = row.own
      ? "This device" + (row.label
          ? " (" + row.label + ")" : "")
      : row.label
        ? row.label + " (" + kind + ")"
        : kind;
    return name + (row.online ? " online"
      : " last seen " + row.age);
  });
  var others = rows.some(function (row) {
    return !row.own;
  });
  return parts.join(" · ") + (others ? ""
    : " — no other device seen yet");
}
function deviceActivityName(row, presenceRaw) {
  var kind = row.ui === "web" ? "Web"
    : "Console";
  var label = deviceLabelFor(row.device,
    presenceRaw);
  return label ? label + " (" + kind + ")"
    : kind;
}
function presenceNoteText() {
  return "Devices shows a random tag per " +
    "browser, which Devon page it uses and " +
    "when it last checked in — online means " +
    "a check-in in the last 90 seconds. Only " +
    "a short name you choose for a device is " +
    "stored; no browser, location or " +
    "address is stored or shown.";
}
/* presence:end */
/* ownertyping:start — pure multi-device
 * owner-typing logic, node-tested by
 * extraction, identical in both UIs.
 * Presence said which devices are online;
 * nothing said the owner is typing on
 * another device right now, so a second
 * device could start a competing draft
 * blind. Typing activity is only the
 * random per-browser tag, a whitelisted
 * UI kind and a short server expiry —
 * never composer words, length or quote.
 * It expires in seconds and is never
 * persisted, so a closed tab can never
 * read as typing for long. */
var OWNER_TYPING_CAP = 12;
function cleanOwnerTyping(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_TYPING_CAP);
}
function ownerTypingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerTyping(raw).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerTypingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerTypingRows(raw, ownDevice, now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Typing on " + names.join(" and ") +
    " now";
}
function ownerTypingNoteText() {
  return "Typing shows only that the composer " +
    "on another device is active right now. " +
    "No words, length or quote ever ride, " +
    "and it expires in seconds.";
}
/* ownertyping:end */
/* ownerrecording:start — pure multi-device
 * owner-recording logic, node-tested by
 * extraction, identical in both UIs.
 * Typing said the composer on another
 * device is active; nothing said the
 * owner is recording a voice note there
 * right now, so a second device could
 * start its own recording blind and the
 * two notes would collide on send.
 * Recording activity is only the random
 * per-browser tag, a whitelisted UI kind
 * and a short server expiry — never
 * audio, duration, size or transcript.
 * It expires in seconds and is never
 * persisted, so a closed tab can never
 * read as recording for long. */
var OWNER_RECORDING_CAP = 12;
function cleanOwnerRecording(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_RECORDING_CAP);
}
function ownerRecordingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerRecording(raw).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerRecordingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerRecordingRows(raw, ownDevice,
    now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Recording a voice note on " +
    names.join(" and ") + " now";
}
function ownerRecordingNoteText() {
  return "Recording shows only that a voice " +
    "note is being recorded on another " +
    "device right now. No audio, duration, " +
    "size or transcript ever ride, and it " +
    "expires in seconds.";
}
/* ownerrecording:end */
/* ownerdictating:start — pure multi-device
 * owner-dictation logic, node-tested by
 * extraction, identical in both UIs.
 * Recording said a voice note is being
 * captured on another device; nothing
 * said the owner is dictating into the
 * composer there right now, so a second
 * device could start competing dictation
 * or typing blind and the drafts would
 * collide. Dictation activity is only
 * the random per-browser tag, a
 * whitelisted UI kind and a short server
 * expiry — never words, transcript,
 * language or duration. It expires in
 * seconds and is never persisted, so a
 * closed tab can never read as dictating
 * for long. */
var OWNER_DICTATING_CAP = 12;
function cleanOwnerDictating(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_DICTATING_CAP);
}
function ownerDictatingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerDictating(raw).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerDictatingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerDictatingRows(raw, ownDevice,
    now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Dictating on " +
    names.join(" and ") + " now";
}
function ownerDictatingNoteText() {
  return "Dictation shows only that speech " +
    "is being turned into composer words " +
    "on another device right now. No " +
    "words, transcript, language or " +
    "duration ever ride, and it expires " +
    "in seconds.";
}
/* ownerdictating:end */
/* favourites:start — pure pinned-places
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Recents list where
 * you have been lately, but they evict past
 * eight and Clear forgets them, so a place
 * you return to daily could not be kept.
 * A favourite is the same canonical place
 * recents store — rebuilt from the breadcrumb
 * trail, never the raw address, search words
 * never persisted — pinned until unpinned.
 * Pinning past the cap is refused in words,
 * never by silently evicting a pinned place.
 * Stored entries are revalidated against the
 * same rebuild; forged, junk or
 * search-carrying entries are dropped, never
 * echoed. Most recently pinned first. The
 * list syncs through Devon as hashes only
 * (labels rebuilt per device); pins made
 * offline queue in this browser and flush
 * when Devon answers, and a first-sync merge
 * never evicts a synced pin. */
var FAVOURITES_CAP = 12;
function cleanFavourites(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object" ||
        typeof entry.label !== "string" ||
        typeof entry.hash !== "string") return;
    var rebuilt = recentEntry(entry.hash);
    if (rebuilt.hash !== entry.hash ||
        rebuilt.label !== entry.label) return;
    if (out.some(function (kept) {
      return kept.hash === entry.hash;
    })) return;
    out.push({label: entry.label, hash: entry.hash});
  });
  return out.slice(0, FAVOURITES_CAP);
}
function isFavourite(favourites, hash) {
  var entry = recentEntry(hash);
  return cleanFavourites(favourites).some(
    function (kept) {
      return kept.hash === entry.hash;
    });
}
function toggleFavourite(favourites, hash) {
  var entry = recentEntry(hash);
  var list = cleanFavourites(favourites);
  if (list.some(function (kept) {
    return kept.hash === entry.hash;
  })) {
    return {pinned: false, full: false,
      list: list.filter(function (kept) {
        return kept.hash !== entry.hash;
      })};
  }
  if (list.length >= FAVOURITES_CAP) {
    return {pinned: false, full: true, list: list};
  }
  return {pinned: true, full: false,
    list: [entry].concat(list)};
}
function cleanFavouriteHashes(raw) {
  /* The synced list crosses devices as hashes
   * only; labels are rebuilt here from the
   * breadcrumb trail, so a claimed label, search
   * words or junk can never ride along. A hash
   * whose rebuild differs is dropped. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (hash) {
    if (typeof hash !== "string") return;
    var entry = recentEntry(hash);
    if (entry.hash !== hash) return;
    if (out.some(function (kept) {
      return kept.hash === hash;
    })) return;
    out.push(entry);
  });
  return out.slice(0, FAVOURITES_CAP);
}
function cleanFavouriteOps(raw) {
  /* Pending pin/unpin ops queued while Devon is
   * unreachable; revalidated like stored
   * entries, last op per place wins. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        typeof op.hash !== "string" ||
        typeof op.pinned !== "boolean") return;
    if (recentEntry(op.hash).hash !== op.hash) {
      return;
    }
    out = out.filter(function (kept) {
      return kept.hash !== op.hash;
    });
    out.push({hash: op.hash, pinned: op.pinned});
  });
  return out.slice(-FAVOURITES_CAP * 2);
}
function applyFavouriteOps(list, ops) {
  var out = cleanFavourites(list);
  cleanFavouriteOps(ops).forEach(function (op) {
    out = out.filter(function (kept) {
      return kept.hash !== op.hash;
    });
    if (op.pinned) {
      out = [recentEntry(op.hash)].concat(out);
    }
  });
  return out.slice(0, FAVOURITES_CAP);
}
function favouriteMergePlan(synced, local) {
  /* First sync on a browser that pinned places
   * locally: queue the missing ones oldest
   * first (so most-recently pinned ends first),
   * and whatever the synced cap cannot hold
   * stays in this browser, named as such —
   * never silently dropped or evicting a
   * synced pin. */
  var base = cleanFavourites(synced);
  var missing = cleanFavourites(local).filter(
    function (entry) {
      return !base.some(function (kept) {
        return kept.hash === entry.hash;
      });
    });
  var room = Math.max(0,
    FAVOURITES_CAP - base.length);
  return {
    queue: missing.slice(0, room).reverse()
      .map(function (entry) {
        return {hash: entry.hash, pinned: true};
      }),
    localOnly: missing.slice(room)};
}
function favouritesNoteText() {
  return "Pinned places synced through Devon " +
    "— the same list on every device, kept " +
    "until you unpin them, search words are " +
    "never stored. At most " +
    FAVOURITES_CAP + "; a full list refuses " +
    "new pins instead of dropping one. Pins " +
    "made while Devon is unreachable stay in " +
    "this browser and sync when it answers.";
}
/* favourites:end */
var FAVOURITES_KEY = "devon.web.favourites.v1";
var FAVOURITES_OPS_KEY =
  "devon.web.favourites.ops.v1";
var FAVOURITES_LOCAL_KEY =
  "devon.web.favourites.local.v1";
var FAVOURITES_MERGED_KEY =
  "devon.web.favourites.merged.v1";
var favouritesBase = null;
var favouritesPost = null;
var favouritesFlushing = false;
var favouritesSyncError = "";
function favouritesRead(key, fallback) {
  try {
    var raw = localStorage.getItem(key);
    return raw === null ? fallback
      : JSON.parse(raw);
  } catch (e) { return fallback; }
}
function favouritesWrite(key, value) {
  try {
    localStorage.setItem(key,
      JSON.stringify(value));
  } catch (e) { /* favourites are best-effort */ }
}
function favouritesStored() {
  return cleanFavourites(
    favouritesRead(FAVOURITES_KEY, []));
}
function favouritesLocalOnly() {
  return cleanFavourites(
    favouritesRead(FAVOURITES_LOCAL_KEY, []));
}
function favouritesOps() {
  return cleanFavouriteOps(
    favouritesRead(FAVOURITES_OPS_KEY, []));
}
function favouritesList() {
  var base = favouritesBase === null
    ? favouritesStored() : favouritesBase;
  var synced = applyFavouriteOps(
    base, favouritesOps());
  var local = favouritesLocalOnly().filter(
    function (entry) {
      return !synced.some(function (kept) {
        return kept.hash === entry.hash;
      });
    });
  return {synced: synced, local: local,
    all: synced.concat(local)};
}
function favouritesQueue(op) {
  var ops = favouritesOps().filter(
    function (kept) {
      return kept.hash !== op.hash;
    });
  ops.push(op);
  favouritesWrite(FAVOURITES_OPS_KEY, ops);
}
function favouritesToggle(hash) {
  var entry = recentEntry(hash);
  var list = favouritesList();
  if (list.local.some(function (kept) {
    return kept.hash === entry.hash;
  })) {
    favouritesWrite(FAVOURITES_LOCAL_KEY,
      favouritesLocalOnly().filter(
        function (kept) {
          return kept.hash !== entry.hash;
        }));
    favouritesRender();
    return;
  }
  var pinned = list.synced.some(
    function (kept) {
      return kept.hash === entry.hash;
    });
  if (!pinned &&
      list.all.length >= FAVOURITES_CAP) return;
  favouritesQueue(
    {hash: entry.hash, pinned: !pinned});
  favouritesSyncError = "";
  favouritesRender();
  favouritesFlush();
}
function favouritesFlush() {
  if (favouritesFlushing || !favouritesPost) {
    return;
  }
  var ops = favouritesOps();
  if (!ops.length) return;
  var op = ops[0];
  favouritesFlushing = true;
  var ok = false;
  favouritesPost(op).then(function (d) {
    ok = true;
    favouritesWrite(FAVOURITES_OPS_KEY,
      favouritesOps().filter(function (kept) {
        return kept.hash !== op.hash ||
          kept.pinned !== op.pinned;
      }));
    if (d && Array.isArray(d.favourites)) {
      favouritesBase =
        cleanFavouriteHashes(d.favourites);
      favouritesWrite(FAVOURITES_KEY,
        favouritesBase);
    }
    favouritesSyncError = "";
  }).catch(function (err) {
    if (err && err.status === 409 && op.pinned) {
      favouritesWrite(FAVOURITES_OPS_KEY,
        favouritesOps().filter(function (kept) {
          return kept.hash !== op.hash;
        }));
      var local = favouritesLocalOnly();
      if (!local.some(function (kept) {
        return kept.hash === op.hash;
      })) {
        favouritesWrite(FAVOURITES_LOCAL_KEY,
          local.concat([recentEntry(op.hash)]));
      }
      favouritesSyncError = "The synced list " +
        "is full — that pin stays in this " +
        "browser until a synced pin is removed.";
    } else {
      favouritesSyncError = "Not synced yet " +
        "— kept in this browser until Devon " +
        "is reachable.";
    }
  }).then(function () {
    favouritesFlushing = false;
    favouritesRender();
    if (ok) favouritesFlush();
  });
}
function favouritesNoteSync(rawHashes) {
  if (!Array.isArray(rawHashes)) return;
  var synced = cleanFavouriteHashes(rawHashes);
  var merged = false;
  try {
    merged = localStorage.getItem(
      FAVOURITES_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    var plan = favouriteMergePlan(
      synced, favouritesStored());
    plan.queue.forEach(favouritesQueue);
    if (plan.localOnly.length) {
      favouritesWrite(FAVOURITES_LOCAL_KEY,
        plan.localOnly);
    }
    try {
      localStorage.setItem(
        FAVOURITES_MERGED_KEY, "1");
    } catch (e) { /* merge may re-queue; ops dedupe */ }
  }
  favouritesBase = synced;
  favouritesWrite(FAVOURITES_KEY, synced);
  favouritesRender();
  favouritesFlush();
}
function favouritesRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("favourites");
  if (!nav) return;
  var list = favouritesList();
  var current = recentEntry(location.hash || "");
  var pinned = list.all.some(function (entry) {
    return entry.hash === current.hash;
  });
  var full = !pinned &&
    list.all.length >= FAVOURITES_CAP;
  nav.textContent = "";
  var title = document.createElement("span");
  title.className = "favourite-title";
  title.textContent = "Favourites";
  title.title = favouritesNoteText();
  nav.appendChild(title);
  list.synced.forEach(function (entry) {
    favouritesEntry(nav, entry, current, false);
  });
  list.local.forEach(function (entry) {
    favouritesEntry(nav, entry, current, true);
  });
  var toggle = document.createElement("button");
  toggle.className = "favourite-toggle";
  toggle.type = "button";
  toggle.textContent = pinned ?
    "Unpin this place" : "Pin this place";
  toggle.title = favouritesNoteText();
  toggle.disabled = full;
  toggle.addEventListener("click", function () {
    favouritesToggle(location.hash || "");
  });
  nav.appendChild(toggle);
  if (full) {
    var note = document.createElement("span");
    note.className = "favourite-full";
    note.textContent = "Full (" +
      FAVOURITES_CAP + ") — unpin one first.";
    nav.appendChild(note);
  }
  if (favouritesSyncError) {
    var err = document.createElement("span");
    err.className = "favourite-full";
    err.textContent = favouritesSyncError;
    nav.appendChild(err);
  }
  nav.hidden = false;
}
function favouritesEntry(nav, entry, current,
    localOnly) {
  var label = entry.label +
    (localOnly ? " (this browser)" : "");
  if (entry.hash === current.hash) {
    var cur = document.createElement("span");
    cur.className = "favourite-current";
    cur.setAttribute("aria-current", "page");
    cur.textContent = label;
    nav.appendChild(cur);
  } else {
    var a = document.createElement("a");
    a.className = "favourite-link";
    a.href = entry.hash;
    a.textContent = label;
    a.title = "Go to " + entry.label;
    nav.appendChild(a);
  }
  var drop = document.createElement("button");
  drop.className = "favourite-drop";
  drop.type = "button";
  drop.textContent = "×";
  drop.title = "Unpin " + entry.label;
  drop.setAttribute("aria-label",
    "Unpin " + entry.label);
  drop.addEventListener("click", function () {
    favouritesToggle(entry.hash);
  });
  nav.appendChild(drop);
}
var RECENTS_KEY = "devon.web.recents.v1";
var RECENTS_OPS_KEY = "devon.web.recents.ops.v1";
var RECENTS_MERGED_KEY =
  "devon.web.recents.merged.v1";
var recentsBase = null;
var recentsPost = null;
var recentsFlushing = false;
var recentsSyncError = "";
var recentsRecorded = "";
function recentsStored() {
  return cleanRecents(
    favouritesRead(RECENTS_KEY, []));
}
function recentsOps() {
  return cleanRecentOps(
    favouritesRead(RECENTS_OPS_KEY, []));
}
function recentsList() {
  var base = recentsBase === null
    ? recentsStored() : recentsBase;
  return applyRecentOps(base, recentsOps());
}
function recentsQueue(op) {
  var ops = op.clear ? [op]
    : recentsOps().filter(function (kept) {
        return kept.clear ||
          kept.hash !== op.hash;
      }).concat([op]);
  favouritesWrite(RECENTS_OPS_KEY, ops);
}
function recentsRecord(hash) {
  /* Record a visit only when the place changed
   * in this tab, so adopting another device's
   * list on sync never starts a flip-flop of
   * recordings between idle devices. */
  var entry = recentEntry(hash);
  if (recentsRecorded === entry.hash) return;
  recentsRecorded = entry.hash;
  var list = recentsList();
  if (list.length &&
      list[0].hash === entry.hash) return;
  recentsQueue({hash: entry.hash, clear: false});
  recentsSyncError = "";
  recentsFlush();
}
function recentsFlush() {
  if (recentsFlushing || !recentsPost) return;
  var ops = recentsOps();
  if (!ops.length) return;
  var op = ops[0];
  recentsFlushing = true;
  var ok = false;
  recentsPost(op).then(function (d) {
    ok = true;
    favouritesWrite(RECENTS_OPS_KEY,
      recentsOps().filter(function (kept) {
        return kept.hash !== op.hash ||
          kept.clear !== op.clear;
      }));
    if (d && Array.isArray(d.recents)) {
      recentsBase = cleanRecentHashes(d.recents);
      favouritesWrite(RECENTS_KEY, recentsBase);
    }
    recentsSyncError = "";
  }).catch(function () {
    recentsSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    recentsFlushing = false;
    recentsRender();
    if (ok) recentsFlush();
  });
}
function recentsNoteSync(rawHashes) {
  if (!Array.isArray(rawHashes)) return;
  var synced = cleanRecentHashes(rawHashes);
  var merged = false;
  try {
    merged = localStorage.getItem(
      RECENTS_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    recentSeedPlan(synced, recentsStored())
      .forEach(recentsQueue);
    try {
      localStorage.setItem(
        RECENTS_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops dedupe */ }
  }
  recentsBase = synced;
  favouritesWrite(RECENTS_KEY, synced);
  recentsRender();
  recentsFlush();
}
function recentsRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("recents");
  if (!nav) return;
  recentsRecord(location.hash || "");
  var current = recentEntry(location.hash || "");
  var list = recentsList();
  favouritesWrite(RECENTS_KEY, list);
  nav.textContent = "";
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Recent";
  title.title = recentsNoteText();
  nav.appendChild(title);
  list.forEach(function (entry) {
    if (entry.hash === current.hash) {
      var cur = document.createElement("span");
      cur.className = "recent-current";
      cur.setAttribute("aria-current", "page");
      cur.textContent = entry.label;
      nav.appendChild(cur);
    } else {
      var a = document.createElement("a");
      a.className = "recent-link";
      a.href = entry.hash;
      a.textContent = entry.label;
      a.title = "Go to " + entry.label;
      nav.appendChild(a);
    }
  });
  var clear = document.createElement("button");
  clear.className = "recent-clear";
  clear.type = "button";
  clear.textContent = "Clear";
  clear.title = recentsNoteText();
  clear.addEventListener("click", recentsClear);
  nav.appendChild(clear);
  if (recentsSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = recentsSyncError;
    nav.appendChild(err);
  }
  nav.hidden = list.length < 2 && !recentsSyncError;
  if (typeof placeVisibilitySync === "function") {
    placeVisibilitySync();
  }
}
function recentsClear() {
  var entry = recentEntry(
    typeof location === "undefined" ? ""
      : location.hash || "");
  recentsRecorded = entry.hash;
  recentsQueue({hash: entry.hash, clear: true});
  recentsSyncError = "";
  recentsRender();
  recentsFlush();
}
var PLACE_DEVICE_KEY =
  "devon.web.place.device.v1";
var PLACE_OP_KEY = "devon.web.place.op.v1";
var placeDeviceId = "";
var placePost = null;
var placeFlushing = false;
var placeSynced = undefined;
var placeRecorded = "";
var placeSyncError = "";
function placeDevice() {
  if (placeDeviceId) return placeDeviceId;
  var stored = "";
  try {
    stored = localStorage.getItem(
      PLACE_DEVICE_KEY) || "";
  } catch (e) { /* mint below */ }
  if (cleanPlaceDevice(stored)) {
    placeDeviceId = stored;
    return placeDeviceId;
  }
  placeDeviceId = "d" +
    Date.now().toString(36) +
    Math.floor(Math.random() * 1e9).toString(36) +
    Math.floor(Math.random() * 1e9).toString(36);
  try {
    localStorage.setItem(PLACE_DEVICE_KEY,
      placeDeviceId);
  } catch (e) { /* tag lives for this tab */ }
  return placeDeviceId;
}
var DEVICE_LABEL_KEY =
  "devon.web.device.label.v1";
function deviceLabel() {
  try {
    return cleanDeviceLabel(localStorage.getItem(
      DEVICE_LABEL_KEY) || "");
  } catch (e) { return ""; }
}
function setDeviceLabel(label) {
  try {
    if (label) {
      localStorage.setItem(DEVICE_LABEL_KEY,
        label);
    } else {
      localStorage.removeItem(DEVICE_LABEL_KEY);
    }
  } catch (e) { /* label lives for this tab */ }
}
function placeFlush() {
  /* No flush before the first sync reporting
   * the current place: an older Devon keeps
   * the op in this browser, honestly unsynced,
   * instead of refusing it away. Latest op
   * only — where you are now is the state. */
  if (placeFlushing || !placePost ||
      placeSynced === undefined) return;
  var op = favouritesRead(PLACE_OP_KEY, null);
  if (!op || typeof op !== "object" ||
      recentEntry(op.hash || "").hash !==
        op.hash ||
      !cleanPlaceDevice(op.device)) return;
  placeFlushing = true;
  var ok = false;
  placePost(op).then(function (d) {
    ok = true;
    var kept = favouritesRead(PLACE_OP_KEY, null);
    if (kept && kept.hash === op.hash &&
        kept.device === op.device) {
      try {
        localStorage.removeItem(PLACE_OP_KEY);
      } catch (e) { /* repost is idempotent */ }
    }
    if (d && d.current_place !== undefined) {
      placeSynced = d.current_place;
    }
    placeSyncError = "";
  }).catch(function () {
    placeSyncError = "Current place not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    placeFlushing = false;
    placeRender();
    if (ok) placeFlush();
  });
}
function placeNoteSync(raw) {
  if (raw === undefined) return;
  placeSynced = raw;
  placeRender();
  placeFlush();
}
function placeVisibilitySync() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var entry = recentEntry(location.hash || "");
  if (placeRecorded !== entry.hash) {
    placeRecorded = entry.hash;
    if (placeShouldRecord(placeSynced,
        placeDevice(), entry.hash)) {
      favouritesWrite(PLACE_OP_KEY, {
        hash: entry.hash, device: placeDevice()});
      placeSyncError = "";
    }
  }
  placeFlush();
  placeRender();
}
function placeRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("elsewhere");
  if (!nav) return;
  var other = elsewherePlace(placeSynced,
    placeDevice(), location.hash || "",
    Date.now() / 1000, presenceSynced);
  nav.textContent = "";
  if (!other && !placeSyncError) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = other && other.deviceName
    ? "Elsewhere on " + other.deviceName
    : "Elsewhere";
  title.title = placeVisibilityNoteText();
  nav.appendChild(title);
  if (other) {
    var a = document.createElement("a");
    a.className = "recent-link";
    a.href = other.hash;
    a.textContent = other.label + " · " +
      other.age;
    a.title = "Open " + other.label +
      " here — " + placeVisibilityNoteText();
    nav.appendChild(a);
  }
  if (placeSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = placeSyncError;
    nav.appendChild(err);
  }
  nav.hidden = false;
}
var presencePost = null;
var presenceSynced = undefined;
var presenceLastBeat = 0;
var presenceBeating = false;
var presenceSyncError = "";
var presenceNameError = "";
function presenceRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById("presence");
  if (!nav) return;
  var text = presenceSynced === undefined ? ""
    : presenceSummaryText(presenceSynced,
        placeDevice(), Date.now() / 1000);
  var prior = document.getElementById(
    "devicename");
  var typed = prior ? prior.value : null;
  var focused = prior &&
    document.activeElement === prior;
  nav.textContent = "";
  if (presenceSynced === undefined &&
      !presenceSyncError) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Devices";
  title.title = presenceNoteText();
  nav.appendChild(title);
  if (text) {
    var span = document.createElement("span");
    span.textContent = text;
    span.title = presenceNoteText();
    nav.appendChild(span);
  }
  if (presenceSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = presenceSyncError;
    nav.appendChild(err);
  }
  var input = document.createElement("input");
  input.id = "devicename";
  input.type = "text";
  input.maxLength = DEVICE_LABEL_MAX;
  input.placeholder = "Name this device";
  input.setAttribute("aria-label",
    "Name this device");
  input.value = typed !== null ? typed
    : deviceLabel();
  nav.appendChild(input);
  var save = document.createElement("button");
  save.type = "button";
  save.className = "recent-clear";
  save.textContent = "Save name";
  save.addEventListener("click", function () {
    var wanted = input.value.replace(
      /\s+/g, " ").trim();
    var clean = cleanDeviceLabel(wanted);
    if (wanted && !clean) {
      presenceNameError = "Use a short name " +
        "(up to 24 characters, no address " +
        "or long number) — nothing saved.";
      presenceRender();
      return;
    }
    presenceNameError = "";
    setDeviceLabel(clean);
    presenceLastBeat = 0;
    presenceBeat();
    presenceRender();
  });
  nav.appendChild(save);
  if (deviceLabel()) {
    var clear = document.createElement("button");
    clear.type = "button";
    clear.className = "recent-clear";
    clear.textContent = "Clear name";
    clear.addEventListener("click", function () {
      presenceNameError = "";
      setDeviceLabel("");
      input.value = "";
      presenceLastBeat = 0;
      presenceBeat();
      presenceRender();
    });
    nav.appendChild(clear);
  }
  if (presenceNameError) {
    var nameErr = document.createElement("span");
    nameErr.className = "recent-clear";
    nameErr.textContent = presenceNameError;
    nav.appendChild(nameErr);
  }
  nav.hidden = false;
  if (focused) {
    input.focus();
    input.setSelectionRange(input.value.length,
      input.value.length);
  }
}
function presenceBeat() {
  /* Heartbeat piggybacks transcript sync:
   * at most one check-in per 30s from this
   * tab, only after a sync reporting
   * presence (an older Devon keeps us
   * honestly unseen instead of refusing).
   * No queue — a missed beat is just an
   * older last-seen, never a fake online. */
  if (presenceBeating || !presencePost ||
      presenceSynced === undefined) return;
  var now = Date.now() / 1000;
  if (now - presenceLastBeat < 30) return;
  presenceLastBeat = now;
  presenceBeating = true;
  presencePost({device: placeDevice(),
      label: deviceLabel()})
    .then(function (d) {
      if (d && d.presence !== undefined) {
        presenceSynced = d.presence;
      }
      presenceSyncError = "";
    }).catch(function () {
      presenceSyncError = "This device not " +
        "checked in yet — Devon unreachable, " +
        "so other devices see an older " +
        "last-seen.";
      presenceLastBeat = 0;
    }).then(function () {
      presenceBeating = false;
      presenceRender();
    });
}
function presenceNoteSync(raw) {
  if (raw === undefined) return;
  presenceSynced = raw;
  presenceRender();
  placeRender();
  ownerTypingRender();
  ownerRecordingRender();
  ownerDictatingRender();
  /* A label arriving on sync renames the
   * other-device outbox/undelivered rows and
   * the scheduled/reminder origin rows. */
  if (typeof outboxSyncRender === "function")
    outboxSyncRender();
  if (typeof undeliveredSyncRender === "function")
    undeliveredSyncRender();
  if (typeof scheduledNameRender === "function" &&
      scheduledNameRender)
    scheduledNameRender();
  if (typeof reminderNameRender === "function" &&
      reminderNameRender)
    reminderNameRender();
  if (typeof savedNameRender === "function" &&
      savedNameRender)
    savedNameRender();
  if (typeof pinNameRender === "function" &&
      pinNameRender)
    pinNameRender();
  if (typeof reactionNameRender === "function" &&
      reactionNameRender)
    reactionNameRender();
  if (typeof editedNameRender === "function" &&
      editedNameRender)
    editedNameRender();
  if (typeof draftNameRender === "function" &&
      draftNameRender)
    draftNameRender();
  if (typeof sentNameRender === "function" &&
      sentNameRender)
    sentNameRender();
  presenceBeat();
}
var ownerTypingPost = null;
var ownerTypingSynced = undefined;
var ownerTypingLastBeat = 0;
var ownerTypingLocal = false;
function ownerTypingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById("owner-typing");
  if (!nav) return;
  var text = ownerTypingSynced === undefined ? ""
    : ownerTypingSummaryText(ownerTypingSynced,
        placeDevice(), Date.now() / 1000,
        presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerTypingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerTypingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerTypingActivity(active) {
  /* Composer activity beats at most every
   * 4s while words are present, and stops
   * at once when cleared or sent. Only
   * after a sync reporting owner_typing
   * (an older Devon keeps us honestly
   * unseen). No queue: a missed beat just
   * expires, never a fake typing. */
  if (!ownerTypingPost ||
      ownerTypingSynced === undefined) return;
  var now = Date.now() / 1000;
  if (!active) {
    if (!ownerTypingLocal) return;
    ownerTypingLocal = false;
    ownerTypingLastBeat = 0;
    ownerTypingPost({device: placeDevice(),
      typing: false}).then(function (d) {
      if (d && d.owner_typing !== undefined) {
        ownerTypingSynced = d.owner_typing;
      }
      ownerTypingRender();
    }).catch(function () {});
    return;
  }
  if (ownerTypingLocal &&
      now - ownerTypingLastBeat < 4) return;
  ownerTypingLocal = true;
  ownerTypingLastBeat = now;
  ownerTypingPost({device: placeDevice(),
    typing: true}).then(function (d) {
    if (d && d.owner_typing !== undefined) {
      ownerTypingSynced = d.owner_typing;
    }
    ownerTypingRender();
  }).catch(function () {
    ownerTypingLastBeat = 0;
  });
}
function ownerTypingNoteSync(raw) {
  if (raw === undefined) return;
  ownerTypingSynced = raw;
  ownerTypingRender();
}
var ownerRecordingPost = null;
var ownerRecordingSynced = undefined;
var ownerRecordingLocal = false;
var ownerRecordingTimer = null;
function ownerRecordingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById(
    "owner-recording");
  if (!nav) return;
  var text = ownerRecordingSynced === undefined
    ? "" : ownerRecordingSummaryText(
        ownerRecordingSynced, placeDevice(),
        Date.now() / 1000, presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerRecordingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerRecordingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerRecordingBeat(active) {
  ownerRecordingPost({device: placeDevice(),
    recording: active}).then(function (d) {
    if (d && d.owner_recording !== undefined) {
      ownerRecordingSynced = d.owner_recording;
    }
    ownerRecordingRender();
  }).catch(function () {});
}
function ownerRecordingActivity(active) {
  /* Recording beats at once on start and
   * every 4s while the microphone is live
   * (a note can run five minutes), and
   * stops at once on stop, discard or
   * error. Only after a sync reporting
   * owner_recording (an older Devon keeps
   * us honestly unseen). No queue: a
   * missed beat just expires, never a
   * fake recording. */
  if (!ownerRecordingPost ||
      ownerRecordingSynced === undefined) return;
  if (!active) {
    if (ownerRecordingTimer) {
      clearInterval(ownerRecordingTimer);
      ownerRecordingTimer = null;
    }
    if (!ownerRecordingLocal) return;
    ownerRecordingLocal = false;
    ownerRecordingBeat(false);
    return;
  }
  if (ownerRecordingLocal) return;
  ownerRecordingLocal = true;
  ownerRecordingBeat(true);
  ownerRecordingTimer = setInterval(
    function () {
      if (ownerRecordingLocal) {
        ownerRecordingBeat(true);
      }
    }, 4000);
}
function ownerRecordingNoteSync(raw) {
  if (raw === undefined) return;
  ownerRecordingSynced = raw;
  ownerRecordingRender();
}
var ownerDictatingPost = null;
var ownerDictatingSynced = undefined;
var ownerDictatingLocal = false;
var ownerDictatingTimer = null;
function ownerDictatingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById(
    "owner-dictating");
  if (!nav) return;
  var text = ownerDictatingSynced === undefined
    ? "" : ownerDictatingSummaryText(
        ownerDictatingSynced, placeDevice(),
        Date.now() / 1000, presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerDictatingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerDictatingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerDictatingBeat(active) {
  ownerDictatingPost({device: placeDevice(),
    dictating: active}).then(function (d) {
    if (d && d.owner_dictating !== undefined) {
      ownerDictatingSynced = d.owner_dictating;
    }
    ownerDictatingRender();
  }).catch(function () {});
}
function ownerDictatingActivity(active) {
  /* Dictation beats at once on
   * SpeechRecognition start and every 4s
   * while listening, and stops at once on
   * stop, end or start error. Only after
   * a sync reporting owner_dictating (an
   * older Devon keeps us honestly unseen).
   * No queue: a missed beat just expires,
   * never fake dictation. */
  if (!ownerDictatingPost ||
      ownerDictatingSynced === undefined) return;
  if (!active) {
    if (ownerDictatingTimer) {
      clearInterval(ownerDictatingTimer);
      ownerDictatingTimer = null;
    }
    if (!ownerDictatingLocal) return;
    ownerDictatingLocal = false;
    ownerDictatingBeat(false);
    return;
  }
  if (ownerDictatingLocal) return;
  ownerDictatingLocal = true;
  ownerDictatingBeat(true);
  ownerDictatingTimer = setInterval(
    function () {
      if (ownerDictatingLocal) {
        ownerDictatingBeat(true);
      }
    }, 4000);
}
function ownerDictatingNoteSync(raw) {
  if (raw === undefined) return;
  ownerDictatingSynced = raw;
  ownerDictatingRender();
}
var EMOJI_RECENTS_KEY =
  "devon.web.emoji.recents.v1";
var EMOJI_RECENTS_OPS_KEY =
  "devon.web.emoji.recents.ops.v1";
var EMOJI_RECENTS_MERGED_KEY =
  "devon.web.emoji.recents.merged.v1";
var emojiRecentsBase = null;
var emojiRecentsPost = null;
var emojiRecentsFlushing = false;
var emojiRecentsSyncError = "";
function emojiRecentsLegacy() {
  /* Pre-sync picks lived under a per-UI key;
   * either may hold this browser's list. */
  var web = cleanEmojiRecents(favouritesRead(
    "devon.web.emoji.recent.v1", []));
  var consoleList = cleanEmojiRecents(
    favouritesRead(
      "devon.console.emoji.recent.v1", []));
  return cleanEmojiRecents(web.concat(consoleList));
}
function emojiRecentsStored() {
  var cached = favouritesRead(
    EMOJI_RECENTS_KEY, null);
  return Array.isArray(cached)
    ? cleanEmojiRecents(cached)
    : emojiRecentsLegacy();
}
function emojiRecentsOps() {
  return cleanEmojiOps(favouritesRead(
    EMOJI_RECENTS_OPS_KEY, []));
}
function emojiRecentsList() {
  var base = emojiRecentsBase === null
    ? emojiRecentsStored() : emojiRecentsBase;
  return applyEmojiOps(base, emojiRecentsOps());
}
function emojiRecentsQueue(op) {
  var ops = emojiRecentsOps().filter(
    function (kept) {
      return kept.emoji !== op.emoji;
    }).concat([op]).slice(-32);
  favouritesWrite(EMOJI_RECENTS_OPS_KEY, ops);
}
function emojiRecentsRender() {
  if (typeof emojiState === "undefined" ||
      typeof emojiRender !== "function") return;
  emojiState.recents = emojiRecentsList();
  if (emojiState.open) emojiRender();
}
function emojiRecentsRecord(e) {
  if (!emojiKnown(e)) return;
  if (emojiRecentsList()[0] === e &&
      !emojiRecentsOps().length) return;
  emojiRecentsQueue({emoji: e});
  emojiRecentsSyncError = "";
  emojiRecentsRender();
  emojiRecentsFlush();
}
function emojiRecentsFlush() {
  if (emojiRecentsFlushing ||
      !emojiRecentsPost) return;
  var ops = emojiRecentsOps();
  if (!ops.length) return;
  var op = ops[0];
  emojiRecentsFlushing = true;
  var ok = false;
  emojiRecentsPost(op).then(function (d) {
    ok = true;
    favouritesWrite(EMOJI_RECENTS_OPS_KEY,
      emojiRecentsOps().filter(function (kept) {
        return kept.emoji !== op.emoji;
      }));
    if (d && Array.isArray(d.emoji_recents)) {
      emojiRecentsBase =
        cleanEmojiRecents(d.emoji_recents);
      favouritesWrite(EMOJI_RECENTS_KEY,
        emojiRecentsBase);
    }
    emojiRecentsSyncError = "";
  }).catch(function () {
    emojiRecentsSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    emojiRecentsFlushing = false;
    emojiRecentsRender();
    if (ok) emojiRecentsFlush();
  });
}
function emojiRecentsNoteSync(raw) {
  if (!Array.isArray(raw)) return;
  var synced = cleanEmojiRecents(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      EMOJI_RECENTS_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    emojiSeedPlan(synced, emojiRecentsLegacy())
      .forEach(emojiRecentsQueue);
    try {
      localStorage.setItem(
        EMOJI_RECENTS_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops dedupe */ }
  }
  emojiRecentsBase = synced;
  favouritesWrite(EMOJI_RECENTS_KEY, synced);
  emojiRecentsRender();
  emojiRecentsFlush();
}
var PREFERENCES_KEY =
  "devon.web.preferences.v1";
var PREFERENCES_OPS_KEY =
  "devon.web.preferences.ops.v1";
var PREFERENCES_MERGED_KEY =
  "devon.web.preferences.merged.v1";
var preferencesBase = (function () {
  var cached = favouritesRead(
    PREFERENCES_KEY, undefined);
  return cached === undefined ? undefined
    : cleanPreferences(cached);
})();
var preferencesPost = null;
var preferencesFlushing = false;
var preferencesSyncError = "";
var preferencesAppliers = [];
function preferencesLocal() {
  /* Pre-sync choices live under the legacy
   * per-choice keys shared by both UIs. */
  var theme = "auto", textSize = "default",
    speed = 1;
  try {
    theme = localStorage.getItem(
      "devon.theme.v1") || "auto";
    textSize = localStorage.getItem(
      "devon.textsize.v1") || "default";
    speed = parseFloat(localStorage.getItem(
      "devon.audiospeed.v1") || "1");
  } catch (e) { /* defaults stand */ }
  return applyPreferenceOps(null, [{
    theme: PREFERENCE_THEMES.indexOf(theme) >= 0
      ? theme : "auto",
    text_size: PREFERENCE_TEXT_SIZES.indexOf(
      textSize) >= 0 ? textSize : "default",
    audio_speed: PREFERENCE_AUDIO_SPEEDS.indexOf(
      speed) >= 0 ? speed : 1}]);
}
function preferencesWriteLocal(prefs) {
  /* Keep the legacy keys (and the boot
   * script that reads them before first
   * paint) in step with the synced choice. */
  var clean = cleanPreferences(prefs);
  if (!clean) return;
  try {
    localStorage.setItem(
      "devon.theme.v1", clean.theme);
    localStorage.setItem(
      "devon.textsize.v1", clean.text_size);
    localStorage.setItem(
      "devon.audiospeed.v1",
      String(clean.audio_speed));
  } catch (e) { /* applies for this tab */ }
}
function preferencesOps() {
  return cleanPreferenceOps(favouritesRead(
    PREFERENCES_OPS_KEY, []));
}
function preferencesCurrent() {
  var base = preferencesBase === undefined
    ? cleanPreferences(favouritesRead(
        PREFERENCES_KEY, null))
    : preferencesBase;
  if (!base)
    return applyPreferenceOps(
      preferencesLocal(), preferencesOps());
  return applyPreferenceOps(base, preferencesOps());
}
function preferencesApplyAll() {
  var current = preferencesCurrent();
  preferencesAppliers.forEach(function (fn) {
    fn(current);
  });
  return current;
}
function preferencesQueue(op) {
  var clean = cleanPreferencePartial(op);
  if (!clean) return;
  favouritesWrite(PREFERENCES_OPS_KEY,
    cleanPreferenceOps(
      preferencesOps().concat([clean])));
}
function preferencesRecord(op) {
  var clean = cleanPreferencePartial(op);
  if (!clean) return;
  /* While the synced choice is unknown or
   * unset, queue the full local choice so a
   * partial update cannot fill the other
   * fields with defaults over this browser's
   * choices; once synced, partial updates
   * preserve another device's concurrent
   * change to a different field. */
  preferencesQueue(cleanPreferences(preferencesBase)
    ? clean
    : applyPreferenceOps(preferencesLocal(),
        [clean]));
  preferencesSyncError = "";
  preferencesWriteLocal(preferencesCurrent());
  preferencesFlush();
}
function preferencesFlush() {
  /* Never flush before the first sync that
   * reports preferences: a stale browser must
   * adopt a synced choice, not overwrite it. */
  if (preferencesFlushing ||
      !preferencesPost ||
      preferencesBase === undefined) return;
  var ops = preferencesOps();
  if (!ops.length) return;
  var op = ops[0];
  preferencesFlushing = true;
  var ok = false;
  preferencesPost(op).then(function (d) {
    ok = true;
    favouritesWrite(PREFERENCES_OPS_KEY,
      preferenceOpsAfterFlush(
        preferencesOps(), op));
    if (d && "preferences" in d) {
      preferencesBase =
        cleanPreferences(d.preferences);
      favouritesWrite(PREFERENCES_KEY,
        preferencesBase);
    }
    preferencesSyncError = "";
  }).catch(function () {
    preferencesSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    preferencesFlushing = false;
    preferencesWriteLocal(preferencesCurrent());
    preferencesApplyAll();
    if (ok) preferencesFlush();
  });
}
function preferencesNoteSync(raw) {
  /* Undefined means the server said nothing
   * about preferences (older Devon): keep
   * local choices, seed nothing. Null is
   * unset; an object is the synced choice. */
  if (raw === undefined) {
    if (preferencesOps().length) {
      preferencesSyncError = "Not synced yet " +
        "— Devon did not report preferences.";
      preferencesApplyAll();
    }
    return;
  }
  var synced = cleanPreferences(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      PREFERENCES_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    preferenceSeedPlan(synced, preferencesLocal())
      .forEach(preferencesQueue);
    try {
      localStorage.setItem(
        PREFERENCES_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops merge */ }
  }
  preferencesBase = synced;
  favouritesWrite(PREFERENCES_KEY, synced);
  if (synced || preferencesOps().length)
    preferencesWriteLocal(preferencesCurrent());
  preferencesApplyAll();
  preferencesFlush();
}
var NOTIFY_WANT_KEY =
  "devon.web.notify.want.v1";
var NOTIFY_WANT_OPS_KEY =
  "devon.web.notify.want.ops.v1";
var NOTIFY_WANT_MERGED_KEY =
  "devon.web.notify.want.merged.v1";
var notifyWantBase = (function () {
  var cached = favouritesRead(
    NOTIFY_WANT_KEY, undefined);
  return cached === undefined ? undefined
    : cleanNotifyWant(cached);
})();
var notifyWantPost = null;
var notifyWantFlushing = false;
var notifyWantSyncError = "";
var notifyWantAppliers = [];
function notifyWantLegacyOn() {
  /* Pre-sync the want lived under a per-UI
   * key; either may hold this browser's. */
  try {
    return localStorage.getItem(
      "devon.web.chat.notify") === "1" ||
      localStorage.getItem(
        "devon.console.chat.notify") === "1";
  } catch (e) { return false; }
}
function notifyWantOps() {
  return cleanNotifyOps(favouritesRead(
    NOTIFY_WANT_OPS_KEY, []));
}
function notifyWantCurrent() {
  var ops = notifyWantOps();
  if (ops.length) return ops[0].notify;
  if (notifyWantBase === true ||
      notifyWantBase === false)
    return notifyWantBase;
  if (notifyWantBase === undefined &&
      notifyWantLegacyOn()) return true;
  return null;
}
function notifyWantApply() {
  var want = notifyWantCurrent();
  if (want === true || want === false) {
    /* Keep both legacy keys in step so a
     * reload (either UI) starts from the
     * synced want, never a stale one. */
    try {
      localStorage.setItem(
        "devon.web.chat.notify",
        want ? "1" : "0");
      localStorage.setItem(
        "devon.console.chat.notify",
        want ? "1" : "0");
    } catch (e) { /* applies this tab */ }
  }
  notifyWantAppliers.forEach(function (fn) {
    fn(want === true);
  });
  return want;
}
function notifyWantQueue(want) {
  favouritesWrite(NOTIFY_WANT_OPS_KEY,
    cleanNotifyOps([{notify: want}]));
}
function notifyWantRecord(want) {
  if (want !== true && want !== false)
    return;
  notifyWantQueue(want);
  notifyWantSyncError = "";
  notifyWantApply();
  notifyWantFlush();
}
function notifyWantFlush() {
  /* Never flush before the first sync that
   * reports the want: a stale browser must
   * adopt a synced want, not overwrite it
   * with a queued change from before. */
  if (notifyWantFlushing || !notifyWantPost ||
      notifyWantBase === undefined) return;
  var ops = notifyWantOps();
  if (!ops.length) return;
  var op = ops[0];
  notifyWantFlushing = true;
  var ok = false;
  notifyWantPost(op).then(function (d) {
    ok = true;
    favouritesWrite(NOTIFY_WANT_OPS_KEY,
      notifyOpsAfterFlush(
        notifyWantOps(), op));
    if (d && "notify_want" in d) {
      notifyWantBase =
        cleanNotifyWant(d.notify_want);
      favouritesWrite(NOTIFY_WANT_KEY,
        notifyWantBase);
    }
    notifyWantSyncError = "";
  }).catch(function () {
    notifyWantSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    notifyWantFlushing = false;
    notifyWantApply();
    if (ok) notifyWantFlush();
  });
}
function notifyWantNoteSync(raw) {
  /* Undefined means the server said nothing
   * about the want (older Devon): keep the
   * local choice, seed nothing. Null is
   * unset; a boolean is the synced want. */
  if (raw === undefined) {
    if (notifyWantOps().length) {
      notifyWantSyncError = "Not synced " +
        "yet — Devon did not report the " +
        "notification choice.";
      notifyWantApply();
    }
    return;
  }
  var synced = cleanNotifyWant(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      NOTIFY_WANT_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    if (!notifyWantOps().length) {
      notifySeedPlan(
        synced, notifyWantLegacyOn())
        .forEach(function (op) {
          notifyWantQueue(op.notify);
        });
    }
    try {
      localStorage.setItem(
        NOTIFY_WANT_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  notifyWantBase = synced;
  favouritesWrite(NOTIFY_WANT_KEY, synced);
  notifyWantApply();
  notifyWantFlush();
}
var READ_SEQ_KEY =
  "devon.web.read.seq.v1";
var READ_SEQ_OPS_KEY =
  "devon.web.read.seq.ops.v1";
var READ_SEQ_MERGED_KEY =
  "devon.web.read.seq.merged.v1";
var readSeqBase = (function () {
  var cached = favouritesRead(
    READ_SEQ_KEY, undefined);
  return cached === undefined ? undefined
    : cleanReadSeq(cached);
})();
var readSeqPost = null;
var readSeqFlushing = false;
var readSeqSyncError = "";
var readSeqAppliers = [];
function readSeqLegacy() {
  /* Pre-sync the read seq lived under a
   * per-UI key; either may hold this
   * browser's furthest read. */
  var best = 0;
  ["devon.web.chat.readseq",
   "devon.console.chat.readseq"]
    .forEach(function (key) {
      try {
        var seq = cleanReadSeq(parseInt(
          localStorage.getItem(key) || "0",
          10));
        if (seq !== null && seq > best)
          best = seq;
      } catch (e) { /* unreadable: no seed */ }
    });
  return best;
}
function readSeqOps() {
  return cleanReadOps(favouritesRead(
    READ_SEQ_OPS_KEY, []));
}
function readSeqCurrent() {
  var seq = applyReadOps(
    readSeqBase === undefined ? null
      : readSeqBase, readSeqOps());
  if (readSeqBase === undefined) {
    var legacy = readSeqLegacy();
    if (legacy > seq) seq = legacy;
  }
  return seq;
}
function readSeqApply() {
  var seq = readSeqCurrent();
  if (seq > 0) {
    /* Keep both legacy keys at least this
     * far so a reload (either UI) starts
     * from the synced read, never behind
     * it; never lower a key a this-browser
     * clear advanced locally. */
    ["devon.web.chat.readseq",
     "devon.console.chat.readseq"]
      .forEach(function (key) {
        try {
          var held = parseInt(
            localStorage.getItem(key) || "0",
            10) || 0;
          if (seq > held)
            localStorage.setItem(
              key, String(seq));
        } catch (e) { /* applies this tab */ }
      });
  }
  readSeqAppliers.forEach(function (fn) {
    fn(seq);
  });
  return seq;
}
function readSeqQueue(seq) {
  favouritesWrite(READ_SEQ_OPS_KEY,
    cleanReadOps(readSeqOps().concat(
      [{read_seq: seq}])));
}
function readSeqRecord(seq) {
  var clean = cleanReadSeq(seq);
  if (!clean || clean <= readSeqCurrent())
    return;
  readSeqQueue(clean);
  readSeqSyncError = "";
  readSeqApply();
  readSeqFlush();
}
function readSeqFlush() {
  /* Never flush before the first sync that
   * reports the read seq: a stale browser
   * must merge with the synced seq first.
   * The server max-merges too, so a queued
   * advance can never pull another device
   * back to unread. */
  if (readSeqFlushing || !readSeqPost ||
      readSeqBase === undefined) return;
  var ops = readSeqOps();
  if (!ops.length) return;
  var op = ops[0];
  readSeqFlushing = true;
  var ok = false;
  readSeqPost(op).then(function (d) {
    ok = true;
    favouritesWrite(READ_SEQ_OPS_KEY,
      readOpsAfterFlush(readSeqOps(), op));
    if (d && "read_seq" in d) {
      readSeqBase = cleanReadSeq(d.read_seq);
      favouritesWrite(
        READ_SEQ_KEY, readSeqBase);
    }
    readSeqSyncError = "";
  }).catch(function () {
    readSeqSyncError = "Read state not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    readSeqFlushing = false;
    readSeqApply();
    if (ok) readSeqFlush();
  });
}
function readSeqNoteSync(raw) {
  /* Undefined means the server said nothing
   * about the read seq (older Devon): keep
   * the local read, seed nothing. Null is
   * unset; a number is the synced seq. */
  if (raw === undefined) {
    if (readSeqOps().length) {
      readSeqSyncError = "Read state not " +
        "synced yet — Devon did not report " +
        "the read state.";
      readSeqApply();
    }
    return;
  }
  var synced = cleanReadSeq(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      READ_SEQ_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    readSeedPlan(synced, readSeqLegacy())
      .forEach(function (op) {
        readSeqQueue(op.read_seq);
      });
    try {
      localStorage.setItem(
        READ_SEQ_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  readSeqBase = synced;
  favouritesWrite(READ_SEQ_KEY, synced);
  readSeqApply();
  readSeqFlush();
}
var DRAFT_SYNC_KEY =
  "devon.draft.sync.v1";
var DRAFT_SYNC_OPS_KEY =
  "devon.draft.sync.ops.v1";
var DRAFT_SYNC_MERGED_KEY =
  "devon.draft.sync.merged.v1";
var draftSyncBase = (function () {
  var cached = favouritesRead(
    DRAFT_SYNC_KEY, undefined);
  return cached === undefined ? undefined
    : cleanSyncedDraft(cached) || undefined;
})();
var draftSyncPost = null;
var draftSyncFlushing = false;
var draftSyncError = "";
var draftSyncAppliers = [];
var draftSyncComposer = null;
var draftSyncTimer = null;
function draftSyncLegacy() {
  /* Pre-sync the draft lived under a
   * per-UI key; either may hold this
   * browser's newest draft. */
  var best = null;
  ["devon.web.draft.v1",
   "devon.console.draft.v1"]
    .forEach(function (key) {
      try {
        var draft = parseDraft(
          localStorage.getItem(key));
        if (draft && (!best ||
            (draft.ts || 0) >=
              (best.ts || 0)))
          best = draft;
      } catch (e) { /* unreadable: no seed */ }
    });
  return best;
}
function draftSyncOps() {
  return cleanDraftOps(favouritesRead(
    DRAFT_SYNC_OPS_KEY, []));
}
function draftSyncQueue(draft, baseRev,
                        device) {
  favouritesWrite(DRAFT_SYNC_OPS_KEY,
    cleanDraftOps([{ draft: draft,
      base_rev: baseRev,
      device: device }]));
}
function draftSyncRecord(draft) {
  var clean = draft ? cleanDraft(draft)
    : null;
  var ops = draftSyncOps();
  if (!clean && draftSyncBase ===
        undefined && !ops.length)
    return;
  if (draftSyncBase !== undefined &&
      draftEqual(clean,
        draftSyncBase.draft) &&
      !ops.length &&
      (!draftSyncBase.device ||
       draftSyncBase.device ===
         (typeof placeDevice === "function"
           ? placeDevice() : "")))
    return;
  draftSyncQueue(clean, draftSyncBase
    ? draftSyncBase.rev : 0,
    typeof placeDevice === "function"
      ? placeDevice() : "");
  draftSyncError = "";
  draftSyncSchedule(!clean);
}
function draftSyncSchedule(immediate) {
  if (draftSyncTimer)
    clearTimeout(draftSyncTimer);
  draftSyncTimer = setTimeout(
    draftSyncFlush, immediate ? 0 : 700);
}
function draftSyncApplySynced(prevBase,
                              synced) {
  if (synced.rev === 0) return;
  var composer = draftSyncComposer
    ? draftSyncComposer() : null;
  var plan = draftAdoptPlan(composer,
    prevBase ? prevBase.draft : undefined,
    synced.draft);
  if (plan === "same") return;
  draftSyncAppliers.forEach(function (fn) {
    fn(plan, synced.draft, synced.device);
  });
}
function draftSyncFlush() {
  /* Never flush before the first sync
   * that reports the draft: a stale
   * browser must merge first. The server
   * revision guard refuses a stale base,
   * so nothing is silently overwritten. */
  if (draftSyncFlushing || !draftSyncPost ||
      draftSyncBase === undefined) return;
  var ops = draftSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  draftSyncFlushing = true;
  var ok = false;
  draftSyncPost(op).then(function (d) {
    ok = true;
    var synced = d
      ? cleanSyncedDraft(d.composer_draft)
      : null;
    if (synced) {
      var prevBase = draftSyncBase;
      draftSyncBase = synced;
      favouritesWrite(
        DRAFT_SYNC_KEY, synced);
      favouritesWrite(DRAFT_SYNC_OPS_KEY,
        draftOpsAfterFlush(
          draftSyncOps(), op, synced.rev));
      if (!draftSyncOps().length &&
          draftEqual(
            draftSyncComposer
              ? draftSyncComposer() : null,
            synced.draft))
        draftSyncAppliers.forEach(
          function (fn) {
            fn("saved", synced.draft);
          });
      else if (prevBase &&
          prevBase.rev !== synced.rev &&
          !draftSyncOps().length)
        draftSyncApplySynced(
          prevBase, synced);
    }
    draftSyncError = "";
  }).catch(function (err) {
    var synced = err && err.data
      ? cleanSyncedDraft(
          err.data.composer_draft)
      : null;
    if (err && err.status === 409 &&
        synced) {
      /* Another device landed first: drop
       * the stale edit, keep this composer
       * exactly as typed, and name it. The
       * next keystroke records against the
       * new revision. */
      var prevBase = draftSyncBase;
      draftSyncBase = synced;
      favouritesWrite(
        DRAFT_SYNC_KEY, synced);
      favouritesWrite(
        DRAFT_SYNC_OPS_KEY, []);
      draftSyncError = "";
      draftSyncApplySynced(
        prevBase, synced);
      return;
    }
    draftSyncError = "Draft not synced " +
      "yet — kept in this browser until " +
      "Devon is reachable.";
    draftSyncAppliers.forEach(function (fn) {
      fn("error", null);
    });
  }).then(function () {
    draftSyncFlushing = false;
    if (ok && draftSyncOps().length)
      draftSyncFlush();
  });
}
function draftSyncNoteSync(raw) {
  /* Undefined means the server said
   * nothing about the draft (older
   * Devon): keep the local draft, seed
   * nothing, flush nothing blind. */
  if (raw === undefined) {
    if (draftSyncOps().length) {
      draftSyncError = "Draft not synced " +
        "yet — Devon did not report " +
        "the draft.";
      draftSyncAppliers.forEach(
        function (fn) {
          fn("error", null);
        });
    }
    return;
  }
  var synced = cleanSyncedDraft(raw);
  if (!synced) return;
  var prevBase = draftSyncBase;
  var merged = false;
  try {
    merged = localStorage.getItem(
      DRAFT_SYNC_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    draftSeedPlan(synced,
        draftSyncLegacy(),
        typeof placeDevice === "function"
          ? placeDevice() : "")
      .forEach(function (op) {
        draftSyncQueue(op.draft,
          op.base_rev, op.device);
      });
    try {
      localStorage.setItem(
        DRAFT_SYNC_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  draftSyncBase = synced;
  favouritesWrite(DRAFT_SYNC_KEY, synced);
  var ops = draftSyncOps();
  if (ops.length) {
    if (synced.rev === 0 ||
        ops[0].base_rev === synced.rev) {
      draftSyncFlush();
      return;
    }
    favouritesWrite(DRAFT_SYNC_OPS_KEY, []);
    if (draftEqual(ops[0].draft,
        synced.draft))
      return;
  }
  draftSyncApplySynced(prevBase, synced);
}
if (typeof document !== "undefined" &&
    document.addEventListener) {
  document.addEventListener(
    "visibilitychange", function () {
      if (document.hidden)
        draftSyncFlush();
    });
}
if (typeof window !== "undefined" &&
    window.addEventListener) {
  window.addEventListener(
    "pagehide", function () {
      draftSyncFlush();
    });
}
var OUTBOX_SYNC_OPS_KEY =
  "devon.outbox.sync.ops.v1";
var outboxSyncBase = undefined;
var outboxSyncPost = null;
var outboxSyncFlushing = false;
var outboxSyncError = "";
var outboxSyncLocal = null;
var outboxSyncDrop = null;
var outboxSyncRender = null;
var scheduledNameRender = null;
var reminderNameRender = null;
var savedNameRender = null;
var pinNameRender = null;
var reactionNameRender = null;
var editedNameRender = null;
var draftNameRender = null;
function outboxSyncOps() {
  return cleanOutboxOps(favouritesRead(
    OUTBOX_SYNC_OPS_KEY, []));
}
function outboxSyncQueue(op) {
  favouritesWrite(OUTBOX_SYNC_OPS_KEY,
    outboxOpsQueue(outboxSyncOps(), op));
}
function outboxSyncRecord(action, itemOrId) {
  var op = action === "register"
    ? { action: action,
        client_id: itemOrId &&
          itemOrId.client_id,
        item: outboxMetadata(itemOrId,
          placeDevice()) }
    : { action: action, client_id: itemOrId };
  if (!cleanOutboxOp(op)) return;
  outboxSyncQueue(op);
  outboxSyncError = "";
  outboxSyncFlush();
}
function outboxSyncItems() {
  return outboxSyncBase
    ? outboxSyncBase.items : undefined;
}
function outboxSyncFlush() {
  /* Never flush before the first sync
   * that reports the outbox: a stale
   * browser must merge (and honour
   * cancels) first. */
  if (outboxSyncFlushing || !outboxSyncPost ||
      outboxSyncBase === undefined) return;
  var ops = outboxSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  outboxSyncFlushing = true;
  var ok = false;
  outboxSyncPost(op).then(function (d) {
    ok = true;
    if (d && Array.isArray(d.outbox_items)) {
      outboxSyncBase = {
        items: cleanSyncedOutbox(d.outbox_items),
        cancelled: cleanOutboxCancelled(
          d.outbox_cancelled) };
    }
    favouritesWrite(OUTBOX_SYNC_OPS_KEY,
      outboxSyncOps().filter(function (o) {
        return JSON.stringify(o) !==
          JSON.stringify(op);
      }));
    outboxSyncError = "";
  }).catch(function (err) {
    var code = err && err.data && err.data.code;
    if (err && err.status === 409 &&
        (code === "outbox_already_delivered" ||
         code === "outbox_cancelled" ||
         code === "outbox_limit")) {
      if (err.data &&
          Array.isArray(err.data.outbox_items)) {
        outboxSyncBase = {
          items: cleanSyncedOutbox(
            err.data.outbox_items),
          cancelled: cleanOutboxCancelled(
            err.data.outbox_cancelled) };
      }
      favouritesWrite(OUTBOX_SYNC_OPS_KEY,
        outboxSyncOps().filter(function (o) {
          return JSON.stringify(o) !==
            JSON.stringify(op);
        }));
      outboxSyncError = err.message || "";
      ok = true;
      return;
    }
    outboxSyncError = "Queued preview not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    outboxSyncFlushing = false;
    if (outboxSyncRender) outboxSyncRender();
    if (ok && outboxSyncOps().length)
      outboxSyncFlush();
  });
}
function outboxSyncNoteSync(itemsRaw,
                            cancelledRaw) {
  /* Undefined means the server said
   * nothing about the outbox (older
   * Devon): keep the local queue, flush
   * nothing blind. */
  if (itemsRaw === undefined) {
    if (outboxSyncOps().length)
      outboxSyncError = "Queued preview " +
        "not synced yet — Devon did not " +
        "report the outbox.";
    return;
  }
  outboxSyncBase = {
    items: cleanSyncedOutbox(itemsRaw),
    cancelled: cleanOutboxCancelled(
      cancelledRaw) };
  var local = outboxSyncLocal
    ? outboxSyncLocal() : [];
  var plan = outboxSyncPlan(local,
    outboxSyncBase.items,
    outboxSyncBase.cancelled, placeDevice());
  if (plan.drop.length && outboxSyncDrop)
    outboxSyncDrop(plan.drop);
  plan.register.forEach(function (meta) {
    outboxSyncQueue({ action: "register",
      client_id: meta.client_id, item: meta });
  });
  plan.ack.forEach(function (id) {
    outboxSyncQueue({ action: "ack",
      client_id: id });
  });
  if (outboxSyncRender) outboxSyncRender();
  outboxSyncFlush();
}
var UNDELIVERED_SYNC_OPS_KEY =
  "devon.undelivered.sync.ops.v1";
var undeliveredSyncBase = undefined;
var undeliveredSyncPost = null;
var undeliveredSyncFlushing = false;
var undeliveredSyncError = "";
var undeliveredSyncLocal = null;
var undeliveredSyncDrop = null;
var undeliveredSyncRender = null;
function undeliveredSyncOps() {
  return cleanUndeliveredOps(favouritesRead(
    UNDELIVERED_SYNC_OPS_KEY, []));
}
function undeliveredSyncQueue(op) {
  favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
    undeliveredOpsQueue(undeliveredSyncOps(), op));
}
function undeliveredSyncRecord(action, entryOrId) {
  var op = action === "register"
    ? { action: action,
        client_id: entryOrId && entryOrId.client_id,
        item: undeliveredMetadata(entryOrId,
          placeDevice()) }
    : { action: action, client_id: entryOrId };
  if (!cleanUndeliveredOp(op)) return;
  undeliveredSyncQueue(op);
  undeliveredSyncError = "";
  undeliveredSyncFlush();
}
function undeliveredSyncItems() {
  return undeliveredSyncBase
    ? undeliveredSyncBase.items : undefined;
}
function undeliveredSyncFlush() {
  if (undeliveredSyncFlushing ||
      !undeliveredSyncPost ||
      undeliveredSyncBase === undefined) return;
  var ops = undeliveredSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  undeliveredSyncFlushing = true;
  var ok = false;
  undeliveredSyncPost(op).then(function (d) {
    ok = true;
    if (d && Array.isArray(d.undelivered_items)) {
      undeliveredSyncBase = {
        items: cleanSyncedUndelivered(
          d.undelivered_items),
        resolved: cleanUndeliveredResolved(
          d.undelivered_resolved) };
    }
    favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
      undeliveredSyncOps().filter(function (o) {
        return JSON.stringify(o) !==
          JSON.stringify(op);
      }));
    undeliveredSyncError = "";
  }).catch(function (err) {
    var code = err && err.data && err.data.code;
    if (err && err.status === 409 &&
        (code === "undelivered_resolved" ||
         code === "undelivered_already_delivered" ||
         code === "undelivered_limit")) {
      if (err.data &&
          Array.isArray(err.data.undelivered_items)) {
        undeliveredSyncBase = {
          items: cleanSyncedUndelivered(
            err.data.undelivered_items),
          resolved: cleanUndeliveredResolved(
            err.data.undelivered_resolved) };
      }
      favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
        undeliveredSyncOps().filter(function (o) {
          return JSON.stringify(o) !==
            JSON.stringify(op);
        }));
      undeliveredSyncError = err.message || "";
      ok = true;
      return;
    }
    undeliveredSyncError = "Undelivered words " +
      "not synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    undeliveredSyncFlushing = false;
    if (undeliveredSyncRender)
      undeliveredSyncRender();
    if (ok && undeliveredSyncOps().length)
      undeliveredSyncFlush();
  });
}
function undeliveredSyncNoteSync(itemsRaw, resolvedRaw) {
  if (itemsRaw === undefined) {
    if (undeliveredSyncOps().length)
      undeliveredSyncError = "Undelivered words " +
        "not synced yet — Devon did not report them.";
    return;
  }
  undeliveredSyncBase = {
    items: cleanSyncedUndelivered(itemsRaw),
    resolved: cleanUndeliveredResolved(resolvedRaw) };
  var local = undeliveredSyncLocal
    ? undeliveredSyncLocal() : [];
  var plan = undeliveredSyncPlan(local,
    undeliveredSyncBase.items,
    undeliveredSyncBase.resolved, placeDevice());
  if (plan.drop.length && undeliveredSyncDrop)
    undeliveredSyncDrop(plan.drop);
  plan.register.forEach(function (meta) {
    undeliveredSyncQueue({ action: "register",
      client_id: meta.client_id, item: meta });
  });
  plan.ack.forEach(function (id) {
    undeliveredSyncQueue({ action: "ack",
      client_id: id });
  });
  if (undeliveredSyncRender)
    undeliveredSyncRender();
  undeliveredSyncFlush();
}
function breadcrumbRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("breadcrumbs");
  if (!nav) return;
  var trail = breadcrumbTrail(location.hash || "");
  nav.textContent = "";
  trail.forEach(function (crumb, i) {
    if (i) {
      var sep = document.createElement("span");
      sep.className = "breadcrumb-sep";
      sep.setAttribute("aria-hidden", "true");
      sep.textContent = "\u203a";
      nav.appendChild(sep);
    }
    if (crumb.current) {
      var cur = document.createElement("span");
      cur.className = "breadcrumb-current";
      cur.setAttribute("aria-current", "page");
      cur.textContent = crumb.label;
      nav.appendChild(cur);
    } else {
      var a = document.createElement("a");
      a.className = "breadcrumb-link";
      a.href = crumb.hash;
      a.textContent = crumb.label;
      a.title = "Go back up to " + crumb.label;
      nav.appendChild(a);
    }
  });
  nav.hidden = trail.length < 2;
  recentsRender();
  favouritesRender();
}
var hashHistoryApplying = false;
function hashHistoryWrite(want, mode) {
  if (typeof location === "undefined" ||
      typeof history === "undefined") return "none";
  var action = hashHistoryAction(location.hash || "",
    want, mode, hashHistoryApplying);
  if (action === "none") {
    breadcrumbRender();
    return action;
  }
  try {
    history[action + "State"](null, "",
      hashHistoryUrl(location.pathname, want));
  } catch (e) { /* file:// etc: link just lags */ }
  breadcrumbRender();
  return action;
}
/* textsize:start — pure text-size logic, node-tested by
 * extraction, identical in both UIs. Four stepped sizes scale
 * the transcript and composer via one CSS variable; anything
 * stored that is not a known step reads as Default, never as
 * a guessed size, and stepping clamps at both ends instead
 * of wrapping or running away. */
var TEXT_SIZES = [
  ["small", "Small", 0.9],
  ["default", "Default", 1],
  ["large", "Large", 1.15],
  ["xlarge", "Extra large", 1.3]
];
function textSizeChoice(raw) {
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === raw) return raw;
  }
  return "default";
}
function textSizeEntry(choice) {
  var c = textSizeChoice(choice);
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === c) return TEXT_SIZES[i];
  }
  return TEXT_SIZES[1];
}
function textSizeScale(choice) {
  return textSizeEntry(choice)[2];
}
function textSizeStep(choice, dir) {
  var c = textSizeChoice(choice);
  var idx = 1;
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === c) idx = i;
  }
  idx += dir < 0 ? -1 : 1;
  if (idx < 0) idx = 0;
  if (idx > TEXT_SIZES.length - 1) idx = TEXT_SIZES.length - 1;
  return TEXT_SIZES[idx][0];
}
function textSizeLabel(choice) {
  var e = textSizeEntry(choice);
  return "Text: " + e[1] + " (" +
    Math.round(e[2] * 100) + "%)";
}
/* textsize:end */
/* audiospeed:start — pure audio playback-speed logic,
 * node-tested by extraction, identical in both UIs. One
 * shared speed (0.75/1/1.25/1.5/2x) applies to every audio
 * and voice player, current and future; anything stored
 * that is not a known speed reads as 1x, never a guessed
 * rate, and pitch is preserved where the browser supports
 * it. */
var AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2];
function audioSpeedChoice(raw) {
  var n = typeof raw === "number" ? raw : parseFloat(raw);
  for (var i = 0; i < AUDIO_SPEEDS.length; i++) {
    if (AUDIO_SPEEDS[i] === n) return n;
  }
  return 1;
}
function audioSpeedNext(raw) {
  var c = audioSpeedChoice(raw);
  var idx = AUDIO_SPEEDS.indexOf(c);
  return AUDIO_SPEEDS[(idx + 1) % AUDIO_SPEEDS.length];
}
function audioSpeedLabel(raw) {
  var c = audioSpeedChoice(raw);
  return "Speed: " + c + "\\u00d7" +
    (c === 1 ? " (normal)" : "");
}
function applyAudioSpeed(node, raw) {
  if (!node) return false;
  var c = audioSpeedChoice(raw);
  try {
    node.playbackRate = c;
    node.defaultPlaybackRate = c;
    if ("preservesPitch" in node) node.preservesPitch = true;
    if ("mozPreservesPitch" in node) {
      node.mozPreservesPitch = true;
    }
    if ("webkitPreservesPitch" in node) {
      node.webkitPreservesPitch = true;
    }
  } catch (e) { return false; }
  return true;
}
/* audiospeed:end */
/* pins:start — pure pin logic, node-tested by extraction.
 * Pins are server-held entry ids (bounded); the snapshot shown
 * is rebuilt server-side from the current entry on every sync,
 * so an edited pin shows current words marked edited and a
 * deleted/aged-out pin shows no words at all — never stale.
 * The client only ever sends the entry id. */
function cleanPin(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var device = (typeof raw.device === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    ? raw.device : "";
  if (raw.deleted === true) {
    var gone = { id: raw.id, deleted: true };
    if (seq) gone.seq = seq;
    if (device) gone.device = device;
    return gone;
  }
  if (raw.unavailable === true) {
    var aged = { id: raw.id, unavailable: true };
    if (seq) aged.seq = seq;
    if (device) aged.device = device;
    return aged;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  var out = { id: raw.id, role: role,
    text: raw.text.slice(0, 1000).replace(/[\\uD800-\\uDBFF]$/, "") };
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    out.text_truncated = true;
  }
  if (raw.edited === true) out.edited = true;
  if (seq) out.seq = seq;
  if (device) out.device = device;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    out.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    out.attachment_kind = raw.attachment_kind;
  }
  if ((out.attachment_kind || out.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    out.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return out;
}
function cleanPins(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.slice(0, 20).forEach(function (item) {
    var pin = cleanPin(item);
    if (pin && !seen[pin.id]) {
      seen[pin.id] = true;
      out.push(pin);
    }
  });
  return out;
}
function pinLabel(pin, presenceRaw) {
  var p = cleanPin(pin);
  if (!p) return "";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var origin = deviceName
    ? " · pinned on " + deviceName : "";
  if (p.deleted) {
    return "Pinned message was deleted." + origin;
  }
  if (p.unavailable) {
    return "Pinned message is no longer in the " +
      "synced transcript." + origin;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.length > 140
    ? p.text.slice(0, 140) + "…" : p.text;
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "Pinned · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + origin;
}
function canPinEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function isPinned(pins, id) {
  return cleanPins(pins).some(function (p) {
    return p.id === id;
  });
}
function visiblePins(pins, floor) {
  /* A this-browser clear sets a floor: pins at or under it
   * stay hidden here (their words were cleared from this
   * browser) even though the server still holds them for
   * other devices. */
  return cleanPins(pins).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function pinHasMedia(pin) {
  var p = cleanPin(pin);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterPins(pins, floor, query, role, media,
    retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null);
  (Array.isArray(retainedIds) ? retainedIds : [])
    .slice(0, 500).forEach(function (id) {
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id)) {
        retained[id] = true;
      }
    });
  var shown = visiblePins(pins, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (pin) {
    var isRetained = !!retained[pin.id];
    if (isRetained) retainedTotal++;
    var gone = pin.deleted === true ||
      pin.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || pin.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !pinHasMedia(pin)) return;
      if (wantMedia === "without" &&
          pinHasMedia(pin)) return;
    }
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(pin.device, presenceRaw) : "";
      var hay = [
        gone ? pinLabel(pin, presenceRaw)
          : (pin.role === "devon" ? "devon" : "you"),
        gone ? "" : pin.text,
        gone ? "" : (pin.attachment_name || ""),
        gone ? "" : (pin.attachment_kind || ""),
        pin.edited === true ? "edited" : "",
        deviceName,
        isRetained ? "retained" : "outside retained",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(pin).forEach(function (k) {
      copy[k] = pin[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function pinnedSearchHeader(panel) {
  var p = panel || {};
  var head = "Pinned messages synced from Devon: " +
    (p.total || 0) + " pinned here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still pinned; jumping to one may need a device " +
    "that kept it).";
  if (!p.total) {
    return head + " Nothing pinned yet — Pin on any " +
      "message keeps it in this list on every synced " +
      "device.";
  }
  var filters = [];
  if (p.query) filters.push("matching \\"" + p.query + "\\"");
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pinned message matches those filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out pinned messages have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* pins:end */
/* saved:start — pure saved-message logic, node-tested by
 * extraction; identical in both UIs. Saved messages are
 * server-held entry ids (bounded, newest saved first); the
 * snapshot shown is rebuilt server-side from the current
 * entry on every sync, so an edited saved message shows
 * current words marked edited and a deleted/aged-out one
 * shows no words at all — never stale. The client only
 * ever sends the entry id. Distinct from pins: pins are
 * the few always-shown highlights; saved is the larger
 * keep-for-later list behind its toggle. */
function cleanSavedItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var savedTs = (typeof raw.saved_ts === "number" &&
    isFinite(raw.saved_ts) && raw.saved_ts > 0 &&
    raw.saved_ts < 4102444800)
    ? raw.saved_ts : 0;
  var device = (typeof raw.device === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    ? raw.device : "";
  if (raw.deleted === true) {
    var gone = { id: raw.id, deleted: true };
    if (seq) gone.seq = seq;
    if (savedTs) gone.saved_ts = savedTs;
    if (device) gone.device = device;
    return gone;
  }
  if (raw.unavailable === true) {
    var aged = { id: raw.id, unavailable: true };
    if (seq) aged.seq = seq;
    if (savedTs) aged.saved_ts = savedTs;
    if (device) aged.device = device;
    return aged;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  var out = { id: raw.id, role: role,
    text: raw.text.slice(0, 1000).replace(/[\\uD800-\\uDBFF]$/, "") };
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    out.text_truncated = true;
  }
  if (raw.edited === true) out.edited = true;
  if (seq) out.seq = seq;
  if (savedTs) out.saved_ts = savedTs;
  if (device) out.device = device;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    out.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    out.attachment_kind = raw.attachment_kind;
  }
  if ((out.attachment_kind || out.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    out.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return out;
}
function cleanSaved(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.slice(0, 200).forEach(function (item) {
    var saved = cleanSavedItem(item);
    if (saved && !seen[saved.id]) {
      seen[saved.id] = true;
      out.push(saved);
    }
  });
  return out;
}
function savedLabel(item, presenceRaw) {
  var p = cleanSavedItem(item);
  if (!p) return "";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var origin = deviceName
    ? " · saved on " + deviceName : "";
  if (p.deleted) {
    return "Saved message was deleted." + origin;
  }
  if (p.unavailable) {
    return "Saved message is no longer in the " +
      "synced transcript." + origin;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.split(String.fromCharCode(10))
    .join(" ");
  if (text.length > 140) text = text.slice(0, 140) + "…";
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "Saved · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + origin;
}
function canSaveEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true &&
    entry.queued !== true);
}
function isSaved(saved, id) {
  return cleanSaved(saved).some(function (p) {
    return p.id === id;
  });
}
function visibleSaved(saved, floor) {
  /* A this-browser clear sets a floor: saved entries at or
   * under it stay hidden here (their words were cleared
   * from this browser) even though the server still holds
   * them for other devices. */
  return cleanSaved(saved).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function savedToggleLabel(count, open) {
  return "Saved (" + count + ")" +
    (open ? " — hide" : " — show");
}
function savedHasMedia(item) {
  var p = cleanSavedItem(item);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterSaved(saved, floor, query, role, media,
    retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null);
  (Array.isArray(retainedIds) ? retainedIds : [])
    .slice(0, 500).forEach(function (id) {
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id)) {
        retained[id] = true;
      }
    });
  var shown = visibleSaved(saved, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (item) {
    var isRetained = !!retained[item.id];
    if (isRetained) retainedTotal++;
    var gone = item.deleted === true ||
      item.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || item.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !savedHasMedia(item)) return;
      if (wantMedia === "without" &&
          savedHasMedia(item)) return;
    }
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "";
      var hay = [
        gone ? savedLabel(item, presenceRaw)
          : (item.role === "devon" ? "devon" : "you"),
        gone ? "" : item.text,
        gone ? "" : (item.attachment_name || ""),
        gone ? "" : (item.attachment_kind || ""),
        item.edited === true ? "edited" : "",
        deviceName,
        isRetained ? "retained" : "outside retained",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(item).forEach(function (k) {
      copy[k] = item[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function savedSearchHeader(panel) {
  var p = panel || {};
  var head = "Saved messages synced from Devon: " +
    (p.total || 0) + " saved here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still saved; jumping to one may need a device " +
    "that kept it).";
  if (!p.total) {
    return head + " Nothing saved yet — Save on any " +
      "message keeps it in this list on every synced " +
      "device.";
  }
  var filters = [];
  if (p.query) filters.push("matching \\"" + p.query + "\\"");
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No saved message matches those filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out saved messages have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* saved:end */
/* remind:start — pure remind-me logic, node-tested by
 * extraction; identical in both UIs. A reminder is a
 * server-held entry id + due time (bounded, soonest
 * first); the snapshot shown is rebuilt server-side from
 * the current entry on every sync, so an edited target
 * shows current words marked edited and a deleted or
 * aged-out one shows no words at all — never stale. When
 * due, Devon surfaces a transcript entry quoting the
 * original honestly. The client only ever sends the
 * entry id + chosen time. */
function cleanReminderItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.reminder_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.reminder_id) ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id) ||
      typeof raw.remind_at !== "number" ||
      !isFinite(raw.remind_at) || raw.remind_at <= 0 ||
      raw.remind_at >= 4102444800)
    return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var base = { reminder_id: raw.reminder_id, id: raw.id,
    remind_at: raw.remind_at };
  if (seq) base.seq = seq;
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
    base.device = raw.device;
  }
  if (raw.deleted === true) {
    base.deleted = true;
    return base;
  }
  if (raw.unavailable === true) {
    base.unavailable = true;
    return base;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  base.role = role;
  base.text = raw.text.slice(0, 1000).replace(/[\\uD800-\\uDBFF]$/, "");
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    base.text_truncated = true;
  }
  if (raw.edited === true) base.edited = true;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    base.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    base.attachment_kind = raw.attachment_kind;
  }
  if ((base.attachment_kind || base.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    base.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return base;
}
function cleanReminders(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.slice(0, 50).forEach(function (item) {
    var reminder = cleanReminderItem(item);
    if (reminder && !seen[reminder.reminder_id]) {
      seen[reminder.reminder_id] = true;
      out.push(reminder);
    }
  });
  out.sort(function (a, b) {
    return a.remind_at - b.remind_at;
  });
  return out;
}
function reminderWhenText(remindAtMs, nowMs) {
  var diff = remindAtMs - nowMs;
  if (diff <= 0) return "due — Devon surfaces it as " +
    "soon as it is running";
  if (diff < 60000) return "in under a minute";
  var mins = Math.round(diff / 60000);
  if (mins < 60) return "in " + mins + (mins === 1 ?
    " minute" : " minutes");
  var hours = Math.round(diff / 3600000);
  if (hours < 24) return "in " + hours + (hours === 1 ?
    " hour" : " hours");
  var days = Math.round(diff / 86400000);
  return "in " + days + (days === 1 ? " day" : " days");
}
function reminderLabel(item, nowMs, presenceRaw) {
  var p = cleanReminderItem(item);
  if (!p) return "";
  var when = reminderWhenText(p.remind_at * 1000, nowMs);
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var setOn = deviceName
    ? " · set on " + deviceName : "";
  if (p.deleted) {
    return "⏰ " + when + " · message was deleted" + setOn;
  }
  if (p.unavailable) {
    return "⏰ " + when + " · message is no longer in " +
      "the synced transcript" + setOn;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.split(String.fromCharCode(10))
    .join(" ");
  if (text.length > 120) text = text.slice(0, 120) + "…";
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "⏰ " + when + " · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + setOn;
}
function remindValidate(remindAtMs, nowMs) {
  if (typeof remindAtMs !== "number" ||
      !isFinite(remindAtMs))
    return { ok: false, error:
      "Pick a date and time for the reminder. " +
      "Nothing was set." };
  if (remindAtMs <= nowMs + 4000) return { ok: false,
    error: "That time is in the past (or too close " +
      "to now) - pick a future time. Nothing was set." };
  if (remindAtMs > nowMs + 366 * 24 * 3600 * 1000)
    return { ok: false, error:
      "That is more than a year ahead - pick a time " +
      "within the next year. Nothing was set." };
  return { ok: true, error: "" };
}
function remindPresetAt(kind, nowMs) {
  if (kind === "1h") return nowMs + 3600000;
  if (kind === "tomorrow") {
    var d = new Date(nowMs);
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime();
  }
  return NaN;
}
function canRemindEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true &&
    entry.queued !== true);
}
function visibleReminders(reminders, floor) {
  /* A this-browser clear sets a floor: reminders about
   * entries at or under it stay hidden here (their words
   * were cleared from this browser) even though the
   * server still holds them for other devices. */
  return cleanReminders(reminders).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function reminderToggleLabel(count, open) {
  return "Reminders (" + count + ")" +
    (open ? " — hide" : " — show");
}
function snoozeReminderAt(kind, item, nowMs) {
  var p = cleanReminderItem(item);
  if (!p || typeof nowMs !== "number" ||
      !isFinite(nowMs)) return NaN;
  if (kind === "1h") {
    return Math.max(p.remind_at * 1000, nowMs) + 3600000;
  }
  if (kind === "tomorrow") {
    return remindPresetAt("tomorrow", nowMs);
  }
  return NaN;
}
function reminderHasMedia(item) {
  var p = cleanReminderItem(item);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterReminders(reminders, floor, query, role,
    media, retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null);
  (Array.isArray(retainedIds) ? retainedIds : [])
    .slice(0, 500).forEach(function (id) {
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id)) {
        retained[id] = true;
      }
    });
  var shown = visibleReminders(reminders, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (item) {
    var isRetained = !!retained[item.id];
    if (isRetained) retainedTotal++;
    var gone = item.deleted === true ||
      item.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || item.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !reminderHasMedia(item)) return;
      if (wantMedia === "without" &&
          reminderHasMedia(item)) return;
    }
    if (q) {
      var hay = [
        gone ? reminderLabel(item, 0)
          : (item.role === "devon" ? "devon" : "you"),
        gone ? "" : item.text,
        gone ? "" : (item.attachment_name || ""),
        gone ? "" : (item.attachment_kind || ""),
        item.edited === true ? "edited" : "",
        isRetained ? "retained" : "outside retained",
        (typeof deviceLabelFor === "function")
          ? deviceLabelFor(item.device, presenceRaw)
          : "",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(item).forEach(function (k) {
      copy[k] = item[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function reminderSearchHeader(panel) {
  var p = panel || {};
  var head = "Pending reminders synced from Devon: " +
    (p.total || 0) + " pending here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still set; jumping to one may need a device " +
    "that kept it). Snooze +1h pushes the due time an " +
    "hour later; snooze tomorrow 9am sets that time.";
  if (!p.total) {
    return head + " No reminders pending yet — Remind " +
      "on any message and Devon surfaces it again at " +
      "the time you pick, on every synced device.";
  }
  var filters = [];
  if (p.query) {
    filters.push('matching "' + p.query + '"');
  }
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pending reminder matches those " +
        "filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out reminders have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* remind:end */
/* thread:start — pure reply-thread logic, node-tested by
 * extraction; identical in both UIs. A thread is the reply
 * chain around one entry, built only from entries already
 * in this browser's retained window: ancestors by walking
 * each entry's server-resolved quote id, descendants by
 * every entry quoting a chain member (branches kept, in
 * transcript order). A quoted parent outside the window is
 * named honestly (deleted / no longer synced / aged out)
 * and never invented; cycles and self-quotes stop the
 * walk. No server call — the words shown are the retained
 * entries' own current words. */
function threadEntryId(entry) {
  return (entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id))
    ? entry.id : null;
}
function threadParent(entry) {
  var id = threadEntryId(entry);
  if (!id) return null;
  var q = cleanQuote(entry.quote);
  if (!q || q.id === id) return null;
  return q;
}
function threadSnapshot(entry, relation, depth,
    presenceRaw) {
  var role = entry.role === "user" ? "you" : entry.role;
  var item = { id: entry.id, relation: relation,
    depth: depth };
  if (entry.deleted === true) {
    item.deleted = true;
    return item;
  }
  item.role = (role === "devon") ? "devon" : "you";
  item.text = (typeof entry.text === "string")
    ? entry.text.slice(0, 1000).replace(/[\\uD800-\\uDBFF]$/, "") : "";
  if ((typeof entry.text === "string" &&
       entry.text.length > 1000) ||
      entry.text_truncated === true) {
    item.text_truncated = true;
  }
  if (entry.edited === true) item.edited = true;
  if (item.role === "you" &&
      typeof deviceLabelFor === "function") {
    var deviceName = deviceLabelFor(
      entry.sent_device, presenceRaw);
    if (deviceName) item.deviceName = deviceName;
  }
  var atts = Array.isArray(entry.attachments)
    ? entry.attachments : [];
  if (atts.length && atts[0] &&
      typeof atts[0].name === "string" && atts[0].name) {
    item.attachment_name = atts[0].name.slice(0, 200);
  }
  return item;
}
function buildThread(entries, focusId, presenceRaw) {
  if (!Array.isArray(entries) ||
      typeof focusId !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(focusId)) return null;
  var byId = Object.create(null), order = [];
  entries.slice(0, 500).forEach(function (entry) {
    var id = threadEntryId(entry);
    if (id && !byId[id] && entry.undelivered !== true &&
        entry.queued !== true) {
      byId[id] = entry;
      order.push(id);
    }
  });
  if (!byId[focusId]) return null;
  var ancestors = [], seen = Object.create(null), missing = null;
  seen[focusId] = true;
  var cur = byId[focusId];
  while (true) {
    var q = threadParent(cur);
    if (!q) break;
    if (seen[q.id]) {
      missing = { id: q.id, kind: "cycle" };
      break;
    }
    seen[q.id] = true;
    if (!byId[q.id]) {
      missing = { id: q.id,
        kind: q.deleted ? "deleted"
          : q.unresolved ? "unresolved" : "aged-out" };
      break;
    }
    ancestors.unshift(byId[q.id]);
    cur = byId[q.id];
  }
  var children = Object.create(null);
  order.forEach(function (id) {
    var p = threadParent(byId[id]);
    if (p && byId[p.id]) {
      if (!children[p.id]) children[p.id] = [];
      children[p.id].push(id);
    }
  });
  var items = [], rootDepth = 0;
  if (missing) {
    items.push({ id: missing.id, relation: "missing",
      depth: 0, missing: missing.kind });
    rootDepth = 1;
  }
  ancestors.forEach(function (entry, i) {
    items.push(threadSnapshot(entry, "ancestor",
      rootDepth + i, presenceRaw));
  });
  var focusDepth = rootDepth + ancestors.length;
  items.push(threadSnapshot(byId[focusId], "focus",
    focusDepth, presenceRaw));
  var queue = [{ id: focusId, depth: focusDepth }];
  var visited = Object.create(null);
  visited[focusId] = true;
  ancestors.forEach(function (e) { visited[e.id] = true; });
  while (queue.length) {
    var node = queue.shift();
    (children[node.id] || []).forEach(function (cid) {
      if (visited[cid]) return;
      visited[cid] = true;
      items.push(threadSnapshot(byId[cid], "descendant",
        node.depth + 1, presenceRaw));
      queue.push({ id: cid, depth: node.depth + 1 });
    });
  }
  return { focus_id: focusId, items: items,
    missing: missing };
}
function hasThread(entries, entry) {
  var id = threadEntryId(entry);
  if (!id || entry.undelivered === true ||
      entry.queued === true) return false;
  if (threadParent(entry)) return true;
  if (!Array.isArray(entries)) return false;
  return entries.some(function (other) {
    var p = threadParent(other);
    return !!(p && p.id === id &&
      other.undelivered !== true &&
      other.queued !== true);
  });
}
function threadLabel(item) {
  if (!item || typeof item !== "object") return "";
  var indent = "";
  var d = (typeof item.depth === "number" && item.depth > 0)
    ? Math.min(Math.floor(item.depth), 8) : 0;
  for (var i = 0; i < d; i++) indent += "↳ ";
  if (item.relation === "missing") {
    if (item.missing === "deleted") {
      return indent + "Earlier message was deleted.";
    }
    if (item.missing === "cycle") {
      return indent + "Earlier link loops back — " +
        "chain stopped here.";
    }
    return indent + "Earlier message is no longer in " +
      "this browser's retained window.";
  }
  if (item.deleted) {
    return indent + "This message was deleted.";
  }
  var who = item.role === "devon" ? "Devon" : "you";
  var text = (typeof item.text === "string" ? item.text : "")
    .split(String.fromCharCode(10)).join(" ");
  if (text.length > 140) text = text.slice(0, 140) + "…";
  if (!text && item.attachment_name) {
    text = "[" + item.attachment_name + "]";
  }
  if (!text) text = "(no text)";
  var sentName = (item.role === "you" &&
      typeof item.deviceName === "string" &&
      item.deviceName.length <= 24)
    ? item.deviceName : "";
  return indent + (item.relation === "focus" ? "● " : "") +
    who + (sentName ? " (sent on " + sentName + ")" : "") +
    ": " + text + (item.edited ? " (edited)" : "") +
    (item.text_truncated
      ? " (first 1000 characters kept)" : "");
}
function threadTitle(thread) {
  if (!thread || !Array.isArray(thread.items)) return "";
  var n = thread.items.filter(function (item) {
    return item.relation !== "missing";
  }).length;
  return "Reply thread — " + n +
    (n === 1 ? " message" : " messages") +
    " in this browser's retained window";
}
/* thread:end */
/* threads-panel:start — pure threads-panel logic,
 * node-tested by extraction, identical in both UIs. Every
 * reply thread in the retained window in this browser
 * (synced entries included): root, message count and latest
 * reply, newest activity first. A reply whose parent is
 * outside the window is a partial thread and says so; its
 * parent's words are never invented. Deleted entries are
 * wordless members. Words at/under the clear floor, forged,
 * queued and undelivered entries never list. */
function threadPreview(entry) {
  if (entry.deleted === true) {
    return "This message was deleted.";
  }
  var text = typeof entry.text === "string" ? entry.text : "";
  if (!text.trim()) {
    var list = Array.isArray(entry.attachments) &&
      entry.attachments.length ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var first = list[0];
    if (first && typeof first.caption === "string" &&
        first.caption.trim()) {
      text = first.caption;
    } else if (first) {
      var kind = ["image", "audio", "video", "document"]
        .indexOf(first.kind) >= 0 ? first.kind : "file";
      var name = String(first.name || "file").slice(0, 80);
      text = "[" + kind + ": " + name + "]";
    }
  }
  var flat = text.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "").replace(/\\s+/g, " ").trim();
  return flat.length > 140 ? flat.slice(0, 140) + "…" : flat;
}
function threadWhen(entry, tz) {
  var p = stampParts(entry.ts, tz);
  return p ? p.day + " " + p.time + " (" + p.zone + ")"
    : "Time not recorded";
}
function threadDeviceName(entry, role, presenceRaw) {
  if (!entry || role !== "you" ||
      entry.deleted === true ||
      typeof deviceLabelFor !== "function") return "";
  return deviceLabelFor(entry.sent_device, presenceRaw);
}
function buildThreadsPanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var byId = Object.create(null), order = [];
  (Array.isArray(entries) ? entries : [])
    .slice(0, 500).forEach(function (e, idx) {
      if (!e || typeof e !== "object") return;
      var role = e.role === "user" ? "you" : e.role;
      if (role !== "you" && role !== "devon") return;
      var id = threadEntryId(e);
      if (!id || byId[id]) return;
      var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
        ? Math.floor(e.seq) : 0;
      if (seq && fl && seq <= fl) return;
      if (e.undelivered === true || e.queued === true) return;
      byId[id] = { entry: e, role: role, seq: seq, idx: idx };
      order.push(id);
    });
  var parent = Object.create(null),
      missing = Object.create(null),
      children = Object.create(null);
  order.forEach(function (id) {
    var p = threadParent(byId[id].entry);
    if (!p) return;
    if (byId[p.id]) {
      parent[id] = p.id;
      if (!children[p.id]) children[p.id] = [];
      children[p.id].push(id);
    } else {
      missing[id] = p.deleted ? "deleted"
        : p.unresolved ? "unresolved" : "aged-out";
    }
  });
  var seen = Object.create(null), threads = [];
  order.forEach(function (id) {
    if (seen[id]) return;
    var members = [], stack = [id];
    seen[id] = true;
    while (stack.length) {
      var cur = stack.pop();
      members.push(cur);
      var near = (children[cur] || []).slice();
      if (parent[cur]) near.push(parent[cur]);
      near.forEach(function (n) {
        if (!seen[n]) { seen[n] = true; stack.push(n); }
      });
    }
    var partial = members.some(function (m) {
      return !!missing[m];
    });
    if (members.length < 2 && !partial) return;
    members.sort(function (a, b) {
      return byId[a].idx - byId[b].idx;
    });
    var roots = members.filter(function (m) {
      return !parent[m];
    });
    var cycle = roots.length === 0;
    var rootId = cycle ? members[0] : roots[0];
    var latestId = members[0];
    members.forEach(function (m) {
      if (byId[m].seq > byId[latestId].seq ||
          (byId[m].seq === byId[latestId].seq &&
           byId[m].idx > byId[latestId].idx)) {
        latestId = m;
      }
    });
    var root = byId[rootId], latest = byId[latestId];
    var item = { rootId: rootId, entryId: rootId,
      rootRole: root.role,
      rootPreview: threadPreview(root.entry),
      rootWhen: threadWhen(root.entry, tz),
      rootDeleted: root.entry.deleted === true,
      rootDeviceName: threadDeviceName(
        root.entry, root.role, presenceRaw),
      missing: missing[rootId] || "",
      cycle: cycle, count: members.length,
      latestId: latestId, latestRole: latest.role,
      latestDeviceName: threadDeviceName(
        latest.entry, latest.role, presenceRaw),
      latestPreview: threadPreview(latest.entry),
      latestWhen: threadWhen(latest.entry, tz),
      latestSeq: latest.seq, latestIdx: latest.idx };
    var hay = members.map(function (m) {
      var hit = byId[m];
      return (hit.role === "you" ? "you" : "devon") + " " +
        (hit.entry.deleted === true ? ""
          : threadPreview(hit.entry) + " " +
            threadDeviceName(
              hit.entry, hit.role, presenceRaw));
    }).join(" ").toLowerCase();
    item._hay = hay;
    threads.push(item);
  });
  threads.sort(function (a, b) {
    if (b.latestSeq !== a.latestSeq) {
      return b.latestSeq - a.latestSeq;
    }
    return b.latestIdx - a.latestIdx;
  });
  var total = threads.length;
  var shown = q ? threads.filter(function (t) {
    return t._hay.indexOf(q) !== -1;
  }) : threads;
  shown.forEach(function (t) { delete t._hay; });
  return { threads: shown, total: total,
    matching: shown.length, query: q };
}
function threadsHeader(panel) {
  var p = panel || {};
  var head = "Reply threads in the retained window only: " +
    (p.total || 0) + " thread(s) kept in this browser " +
    "(synced entries included). Older, cleared or aged-out " +
    "messages are not listed.";
  if (!p.total) {
    return head + " Nothing here yet — reply to a message " +
      "and its thread will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.matching || 0) +
      " matching \\"" + p.query + "\\".";
    if (!p.matching) {
      head += " No reply thread in this window matches " +
        "that search.";
    }
  }
  return head;
}
function threadItemLabel(item) {
  var t = item || {};
  var who = t.rootRole === "you" ? "You" : "Devon";
  var latestWho = t.latestRole === "you" ? "You" : "Devon";
  var rootName = (t.rootRole === "you" &&
      typeof t.rootDeviceName === "string" &&
      t.rootDeviceName.length <= 24)
    ? t.rootDeviceName : "";
  var latestName = (t.latestRole === "you" &&
      typeof t.latestDeviceName === "string" &&
      t.latestDeviceName.length <= 24)
    ? t.latestDeviceName : "";
  var label = who +
    (rootName ? " (sent on " + rootName + ")" : "") +
    " · " + (t.rootWhen ||
    "Time not recorded") + " · " + (t.count || 0) +
    ((t.count === 1) ? " message" : " messages") +
    (t.rootPreview ? " · " + t.rootPreview : "");
  if (t.missing === "deleted") {
    label += " · Earlier message was deleted.";
  } else if (t.missing) {
    label += " · Earlier message is no longer in this " +
      "window.";
  }
  if (t.cycle) label += " · Reply chain loops back.";
  if (t.latestId && t.latestId !== t.rootId) {
    label += " · Latest: " + latestWho +
      (latestName ? " (sent on " + latestName + ")" : "") +
      " · " +
      (t.latestWhen || "Time not recorded") +
      (t.latestPreview ? " · " + t.latestPreview : "");
  }
  return label;
}
/* threads-panel:end */
/* reactions:start — pure reaction logic, node-tested by
 * extraction. One owner-seat reaction per synced entry from a
 * bounded emoji set; tapping the same emoji toggles it off,
 * tapping another replaces it. Reactions are server-held and
 * ride every transcript sync, so they show on every device;
 * the client only ever sends the entry id, chosen emoji and
 * the random origin-device tag — claimed names never ride,
 * rows compose the owner-chosen presence label. */
var REACTION_EMOJIS = ["👍", "❤️", "😂", "🎉", "🤔", "😢", "🔥", "👀"];
function cleanReaction(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id) ||
      REACTION_EMOJIS.indexOf(raw.emoji) < 0) return null;
  var out = { id: raw.id, emoji: raw.emoji };
  if (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991) {
    out.seq = Math.floor(raw.seq);
  }
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
    out.device = raw.device;
  }
  return out;
}
function cleanReactions(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.slice(0, 500).forEach(function (item) {
    var r = cleanReaction(item);
    if (r && !seen[r.id]) { seen[r.id] = true; out.push(r); }
  });
  return out;
}
function reactionFor(reactions, id) {
  var found = "";
  cleanReactions(reactions).forEach(function (r) {
    if (r.id === id) found = r.emoji;
  });
  return found;
}
function canReactEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function nextReaction(current, emoji) {
  /* Toggle/replace: same emoji clears, another replaces. */
  if (REACTION_EMOJIS.indexOf(emoji) < 0) return current || "";
  return current === emoji ? "" : emoji;
}
function visibleReactions(reactions, floor) {
  /* A this-browser clear sets a floor: reactions on entries at
   * or under it stay hidden here even though the server still
   * holds them for other devices. */
  return cleanReactions(reactions).filter(function (r) {
    return !(typeof r.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      r.seq <= floor);
  });
}
/* reactions:end */
/* reactions-panel:start — pure reactions-panel logic,
 * node-tested by extraction, identical in both UIs. Every
 * reacted entry in the retained window in this browser
 * (synced entries included), grouped by emoji. Reactions
 * whose entry is not in this window (aged out, cleared,
 * deleted or forged) are counted honestly as outside and
 * their words never show. Words at/under the clear floor
 * never list from a stale copy. */
function reactionPreview(entry) {
  var text = typeof entry.text === "string" ? entry.text : "";
  if (!text.trim()) {
    var list = Array.isArray(entry.attachments) &&
      entry.attachments.length ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var first = list[0];
    if (first && typeof first.caption === "string" &&
        first.caption.trim()) {
      text = first.caption;
    } else if (first) {
      var kind = ["image", "audio", "video", "document"]
        .indexOf(first.kind) >= 0 ? first.kind : "file";
      var name = String(first.name || "file").slice(0, 80);
      text = "[" + kind + ": " + name + "]";
    }
  }
  var flat = text.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "").replace(/\\s+/g, " ").trim();
  return flat.length > 140 ? flat.slice(0, 140) + "…" : flat;
}
function buildReactionsPanel(entries, reactions, floor,
    query, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var byId = Object.create(null);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    if (typeof e.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(e.id)) return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true || e.undelivered === true ||
        e.queued === true) return;
    if (!byId[e.id]) byId[e.id] = { entry: e, role: role };
  });
  var groups = Object.create(null), total = 0, outside = 0, matching = 0;
  visibleReactions(reactions, fl).forEach(function (r) {
    var hit = byId[r.id];
    if (!hit) { outside += 1; return; }
    total += 1;
    var p = stampParts(hit.entry.ts, tz);
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(r.device, presenceRaw) : "";
    var item = { emoji: r.emoji, entryId: r.id,
      role: hit.role, preview: reactionPreview(hit.entry),
      deviceName: deviceName,
      when: p ? p.day + " " + p.time + " (" + p.zone + ")"
        : "Time not recorded" };
    if (q && (r.emoji + " " + item.preview + " " +
        deviceName + " " +
        (hit.role === "you" ? "you" : "devon"))
        .toLowerCase().indexOf(q) === -1) return;
    matching += 1;
    if (!groups[r.emoji]) groups[r.emoji] = [];
    groups[r.emoji].push(item);
  });
  var ordered = [];
  REACTION_EMOJIS.forEach(function (emoji) {
    if (groups[emoji] && groups[emoji].length) {
      ordered.push({ emoji: emoji,
        count: groups[emoji].length, items: groups[emoji] });
    }
  });
  return { groups: ordered, total: total, outside: outside,
    matching: matching, query: q };
}
function reactionsHeader(panel) {
  var p = panel || {};
  var head = "Reactions in the retained window only: " +
    (p.total || 0) + " reacted message(s) kept in this " +
    "browser (synced entries included). Older, cleared or " +
    "aged-out messages are not listed.";
  if (p.outside) {
    head += " " + p.outside + " reaction(s) point at " +
      "messages outside this window; they still show on " +
      "devices that kept those messages.";
  }
  if (!p.total && !p.outside) {
    return head + " Nothing here yet — react to a message " +
      "and it will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.matching || 0) +
      " matching \\"" + p.query + "\\".";
    if (!p.matching) {
      head += " No reacted message in this window matches " +
        "that search.";
    }
  }
  return head;
}
function reactionItemLabel(item) {
  var c = item || {};
  var who = c.role === "you" ? "You" : "Devon";
  return (c.emoji || "") + " · from " + who + " · " +
    (c.when || "Time not recorded") +
    (c.deviceName ? " · reacted on " + c.deviceName : "") +
    (c.preview ? " · " + c.preview : "");
}
/* reactions-panel:end */
/* outbox:start — pure offline-outbox logic, node-tested by
 * extraction. A send that cannot reach Devon (network failure,
 * 408/429, or a 5xx) queues in this browser instead of dying
 * undelivered: visible queued state, order preserved (the head
 * retries first, new sends never leapfrog), auto-retry with
 * backoff on reconnect, cancellable, and delivered exactly
 * once — every send carries a client_id the server dedupes,
 * so a retry after a lost response cannot double-deliver.
 * Bounds are honest: at most 20 queued messages and 4 MB of
 * queued payload (attachments ride as base64 inside that);
 * anything over refuses in words, never a silent drop. */
var OUTBOX_MAX_ITEMS = 20;
var OUTBOX_MAX_BYTES = 4000000;
function outboxBackoffMs(attempts) {
  var n = Math.max(0, Math.min(6, Math.floor(attempts) || 0));
  return Math.min(60000, 1000 * Math.pow(2, n));
}
function isRetryableSendError(err) {
  if (!err || typeof err.status !== "number" || !err.status) {
    return true;
  }
  return err.status === 408 || err.status === 429 ||
    err.status >= 500;
}
function cleanOutboxItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id) ||
      !raw.payload || typeof raw.payload !== "object" ||
      typeof raw.payload.text !== "string") return null;
  var payload = { text: raw.payload.text.slice(0, 20000).replace(/[\\uD800-\\uDBFF]$/, "") };
  if (raw.payload.reply_to !== undefined &&
      raw.payload.reply_to !== "") {
    if (typeof raw.payload.reply_to !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(raw.payload.reply_to)) {
      return null;
    }
    payload.reply_to = raw.payload.reply_to;
  }
  if (raw.payload.attachments !== undefined) {
    if (!Array.isArray(raw.payload.attachments) ||
        raw.payload.attachments.length > 10) return null;
    var atts = [];
    for (var i = 0; i < raw.payload.attachments.length; i++) {
      var a = raw.payload.attachments[i];
      if (!a || typeof a !== "object" ||
          typeof a.data_b64 !== "string" || !a.data_b64) {
        return null;
      }
      atts.push({
        name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        data_b64: a.data_b64,
        voice: a.voice === true });
    }
    if (atts.length) payload.attachments = atts;
  }
  if (!payload.text.trim() &&
      !payload.attachments) return null;
  var item = {
    client_id: raw.client_id,
    label: String(raw.label || payload.text).slice(0, 20000),
    attempts: isFinite(raw.attempts)
      ? Math.max(0, Math.min(9007199254740991,
          Math.floor(raw.attempts) || 0)) : 0,
    queued_ts: typeof raw.queued_ts === "number" &&
      isFinite(raw.queued_ts) && raw.queued_ts > 0 &&
      raw.queued_ts < 4102444800000
      ? raw.queued_ts : 0,
    payload: payload };
  var q = cleanQuote(raw.quote);
  if (q) item.quote = q;
  return item;
}
function cleanOutbox(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanOutboxItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < OUTBOX_MAX_ITEMS) {
      seen[item.client_id] = true;
      out.push(item);
    }
  });
  return out;
}
function outboxBytes(items) {
  try { return JSON.stringify(items).length; }
  catch (e) { return OUTBOX_MAX_BYTES + 1; }
}
function planOutboxAdd(items, rawItem) {
  var queue = cleanOutbox(items);
  var item = cleanOutboxItem(rawItem);
  if (!item) {
    return { ok: false, items: queue,
      error: "that message cannot be queued offline — it " +
        "stays undelivered here; reconnect and resend it" };
  }
  var existing = queue.filter(function (q) {
    return q.client_id === item.client_id;
  });
  if (existing.length) return { ok: true, items: queue };
  if (queue.length >= OUTBOX_MAX_ITEMS) {
    return { ok: false, items: queue,
      error: "the offline outbox already holds " +
        OUTBOX_MAX_ITEMS + " queued messages — this one " +
        "stays undelivered here; reconnect or cancel a " +
        "queued message, then resend" };
  }
  if (outboxBytes([item]) > OUTBOX_MAX_BYTES) {
    return { ok: false, items: queue,
      error: "that message is too large to queue offline " +
        "(over the 4 MB queued-payload limit, attachments " +
        "included) — it stays undelivered here and your " +
        "picks are kept; reconnect and resend" };
  }
  if (outboxBytes(queue.concat([item])) > OUTBOX_MAX_BYTES) {
    return { ok: false, items: queue,
      error: "the offline outbox is full (4 MB of queued " +
        "payload) — this message stays undelivered here; " +
        "reconnect or cancel a queued message, then resend" };
  }
  return { ok: true, items: queue.concat([item]) };
}
function queuedEntryText(label) {
  return "Queued — will send when Devon is reachable: " + label;
}
/* outbox:end */
/* outbox-panel:start — pure outbox-panel logic, identical
 * in both UIs, node-tested by extraction with the outbox
 * block. The panel lists this browser's queued sends in
 * send order: position, preview, attempts, queued time
 * and attachment descriptors only — payload bytes never
 * enter a row. Retry now exists only for the head, so
 * order is never leapfrogged; cancelling a queued send
 * means it is not sent. A preview of each queued send
 * syncs to other devices (payload bytes never do), so
 * another device sees it and can cancel it; the send
 * itself still retries only from the browser that
 * queued it. */
function outboxPanelPreview(item) {
  var label = String(item.label || item.payload.text || "")
    .replace(/\s+/g, " ").trim();
  if (label.length > 140) label = label.slice(0, 139) + "…";
  return label || "[attachment]";
}
function buildOutboxPanel(rawItems, query, busy,
                          syncedRaw, presenceRaw) {
  var queue = cleanOutbox(rawItems);
  var synced = cleanSyncedOutbox(syncedRaw);
  var syncedIds = Object.create(null);
  synced.forEach(function (item) {
    syncedIds[item.client_id] = true;
  });
  var q = String(query || "").trim().toLowerCase();
  var rows = [];
  queue.forEach(function (item, idx) {
    var atts = (item.payload.attachments || []).map(
      function (a) {
        return { name: String(a.name || "file").slice(0, 200),
          voice: a.voice === true,
          kind: a.voice === true ? "voice"
            : String(a.mime || "").split("/")[0] || "file" };
      });
    var hay = (item.label + " " + item.payload.text + " " +
      atts.map(function (a) {
        return a.name + " " + a.kind;
      }).join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ client_id: item.client_id,
      position: idx + 1, head: idx === 0,
      preview: outboxPanelPreview(item),
      attempts: item.attempts,
      queued_ts: item.queued_ts || 0,
      reply: !!item.payload.reply_to,
      attachments: atts, mine: true,
      synced: !!syncedIds[item.client_id],
      sending: idx === 0 && busy === true });
  });
  var localIds = Object.create(null);
  queue.forEach(function (item) {
    localIds[item.client_id] = true;
  });
  synced.forEach(function (item) {
    if (localIds[item.client_id]) return;
    var atts = (item.attachments || []).map(
      function (a) {
        return { name: a.name, voice: a.voice,
          kind: a.voice ? "voice"
            : String(a.mime || "").split("/")[0] ||
              "file" };
      });
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(item.device, presenceRaw)
      : "";
    var hay = (item.preview + " " + deviceName +
      " " + atts.map(
      function (a) {
        return a.name + " " + a.kind;
      }).join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ client_id: item.client_id,
      position: rows.length + 1, head: false,
      preview: outboxPanelPreview(
        { label: item.preview, payload: {} }),
      attempts: item.attempts,
      queued_ts: item.queued_ts || 0,
      reply: item.reply === true,
      attachments: atts, mine: false,
      deviceName: deviceName,
      synced: true, sending: false });
  });
  return { total: queue.length +
      synced.filter(function (item) {
        return !localIds[item.client_id];
      }).length,
    mine: queue.length,
    items: rows,
    bytes: outboxBytes(queue), busy: busy === true,
    query: q };
}
function outboxPanelHeader(panel) {
  var scope = "Queued payloads live in this browser only — " +
    "these sends have not reached Devon yet. A preview " +
    "syncs to your other devices so you can see and " +
    "cancel them there, but each send retries only " +
    "from the browser that queued it, in order, head " +
    "first, automatically when Devon is reachable; " +
    "Retry now tries the head immediately and never " +
    "leapfrogs earlier queued messages. Cancel queued " +
    "means that message is not sent.";
  if (!panel.total) {
    return "Outbox — nothing queued. " + scope;
  }
  var head = "Outbox — " + panel.total + " queued (" +
    Math.max(1, Math.round(panel.bytes / 1024)) +
    " KB of the 4 MB queued-payload limit, at most " +
    OUTBOX_MAX_ITEMS + " messages). ";
  if (panel.query && !panel.items.length) {
    head += "No queued message matches that search. ";
  } else if (panel.query) {
    head += "Showing " + panel.items.length + " matching. ";
  }
  return head + scope;
}
function outboxItemLabel(row) {
  var parts = ["#" + row.position + " " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (a) {
      return "[" + a.kind + ": " + a.name + "]";
    }).join(" "));
  }
  if (row.reply) parts.push("(reply)");
  parts.push(row.attempts
    ? row.attempts + (row.attempts === 1
        ? " attempt" : " attempts")
    : "not tried yet");
  if (row.queued_ts) {
    parts.push("queued " +
      new Date(row.queued_ts).toLocaleString());
  }
  if (row.mine === false) {
    parts.push("queued on " +
      (row.deviceName || "another device") +
      " — its payload stays there; " +
      "cancelling here stops it");
  } else if (row.sending) parts.push("sending now…");
  else if (!row.head) {
    parts.push("waiting behind earlier queued messages");
  }
  return parts.join(" · ");
}
function removeOutboxItem(items, clientId) {
  return cleanOutbox(items).filter(function (q) {
    return q.client_id !== clientId;
  });
}
/* outbox-panel:end */
/* outboxsync:start — pure outbox sync
 * logic, node-tested by extraction. A
 * preview of each queued send (words
 * capped, attachment descriptors only,
 * never payload bytes) syncs through
 * Devon, so another device sees what is
 * still queued and can cancel it. The
 * payload stays in the browser that
 * queued it and retries only there;
 * delivery stays exactly-once through
 * the client_id dedupe, and a cancel
 * tombstone refuses a late retry. */
var OUTBOX_SYNC_MAX_ITEMS = 60;
function cleanSyncedOutboxItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(
        raw.client_id) ||
      typeof raw.preview !== "string" ||
      raw.preview.length > 500) return null;
  var atts = [];
  if (raw.attachments !== undefined) {
    if (!Array.isArray(raw.attachments) ||
        raw.attachments.length > 10) return null;
    for (var i = 0; i < raw.attachments.length;
         i++) {
      var a = raw.attachments[i];
      if (!a || typeof a !== "object") return null;
      atts.push({
        name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        voice: a.voice === true });
    }
  }
  if (!raw.preview.trim() && !atts.length)
    return null;
  var item = { client_id: raw.client_id,
    preview: raw.preview,
    attempts: isFinite(raw.attempts)
      ? Math.max(0, Math.min(9007199254740991,
          Math.floor(raw.attempts) || 0)) : 0,
    queued_ts: typeof raw.queued_ts === "number" &&
      isFinite(raw.queued_ts) && raw.queued_ts > 0 &&
      raw.queued_ts < 4102444800000
      ? raw.queued_ts : 0,
    reply: raw.reply === true };
  /* Only the random per-browser tag rides, so
   * another device can name where this queued
   * from the label already synced with
   * presence; claimed names never ride. */
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    item.device = raw.device;
  if (atts.length) item.attachments = atts;
  return item;
}
function cleanSyncedOutbox(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanSyncedOutboxItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < OUTBOX_SYNC_MAX_ITEMS) {
      seen[item.client_id] = true;
      out.push(item);
    }
  });
  return out;
}
function cleanOutboxCancelled(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (id) {
    if (typeof id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
        !seen[id] && out.length < 500) {
      seen[id] = true;
      out.push(id);
    }
  });
  return out;
}
function outboxMetadata(item, device) {
  var clean = cleanOutboxItem(item);
  if (!clean) return null;
  var meta = { client_id: clean.client_id,
    preview: String(clean.label || "").slice(0, 500),
    attempts: clean.attempts,
    queued_ts: clean.queued_ts || 0,
    reply: !!clean.payload.reply_to };
  if (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
    meta.device = device;
  var atts = (clean.payload.attachments || []).map(
    function (a) {
      return { name: a.name, mime: a.mime,
        voice: a.voice === true };
    });
  if (atts.length) meta.attachments = atts;
  return cleanSyncedOutboxItem(meta);
}
function cleanOutboxOp(raw) {
  if (!raw || typeof raw !== "object" ||
      ["register", "remove", "cancel", "ack"]
        .indexOf(raw.action) < 0 ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(
        raw.client_id)) return null;
  var op = { action: raw.action,
    client_id: raw.client_id };
  if (raw.action === "register") {
    var item = cleanSyncedOutboxItem(raw.item);
    if (!item ||
        item.client_id !== raw.client_id)
      return null;
    op.item = item;
  }
  return op;
}
function cleanOutboxOps(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (entry) {
    var op = cleanOutboxOp(entry);
    if (op) out = outboxOpsQueue(out, op);
  });
  return out;
}
function outboxOpsQueue(ops, rawOp) {
  var op = cleanOutboxOp(rawOp);
  var kept = (Array.isArray(ops) ? ops : [])
    .map(cleanOutboxOp).filter(Boolean);
  if (!op) return kept;
  var prior = kept.filter(function (o) {
    return o.client_id === op.client_id;
  })[0];
  /* A queued cancel is sticky: a later
   * register/remove for the same send
   * must not quietly undo it. Only the
   * origin device's ack clears it. */
  if (prior && prior.action === "cancel" &&
      op.action !== "ack") return kept;
  return kept.filter(function (o) {
    return o.client_id !== op.client_id;
  }).concat([op]);
}
function outboxSyncPlan(localItems, syncedRaw,
                        cancelledRaw, device) {
  var local = cleanOutbox(localItems);
  var synced = cleanSyncedOutbox(syncedRaw);
  var cancelled = cleanOutboxCancelled(
    cancelledRaw);
  var syncedById = Object.create(null), cancelledIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  cancelled.forEach(function (id) {
    cancelledIds[id] = true;
  });
  var drop = [], register = [], ack = [];
  local.forEach(function (item) {
    if (cancelledIds[item.client_id]) {
      drop.push(item.client_id);
      ack.push(item.client_id);
      return;
    }
    var held = syncedById[item.client_id];
    var tag = (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
      ? device : "";
    if (!held || held.attempts !== item.attempts ||
        (tag && held.device !== tag))
      register.push(outboxMetadata(item, tag));
  });
  return { drop: drop,
    register: register.filter(Boolean),
    ack: ack };
}
/* outboxsync:end */
/* undelivered-panel:start — pure undelivered-panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists this browser's own sends that finally failed
 * (labelled undelivered; words sync, bytes never): preview,
 * attempt time and reply mark. Plain text can be resent;
 * attachment bytes were never kept with an undelivered
 * entry, so an attachment send says so and must be attached
 * again — its label is never resent as if it were words.
 * Dismiss removes the entry and its paired Devon error
 * note, nothing else. Queued sends belong to the Outbox
 * panel and never list here. */
function isUndeliveredOwn(entry) {
  return !!(entry && (entry.role === "user" ||
      entry.role === "you") &&
    entry.undelivered === true &&
    entry.queued !== true && entry.deleted !== true &&
    typeof entry.text === "string");
}
function undeliveredAttachmentOnly(text) {
  var t = String(text || "").trim();
  if (t.charAt(0) !== "[" ||
      t.charAt(t.length - 1) !== "]") return false;
  var kinds = ["image", "audio", "video", "document",
    "voice", "file"];
  return t.slice(1, -1).split("] [").every(
    function (part) {
      var at = part.indexOf(": ");
      return at > 0 &&
        kinds.indexOf(part.slice(0, at)) >= 0 &&
        part.slice(at + 2).trim().length > 0 &&
        part.indexOf("[") < 0 &&
        part.indexOf("]") < 0;
    });
}
function buildUndeliveredPanel(rawEntries, query,
                                syncedRaw,
                                presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var rows = [], total = 0;
  var synced = cleanSyncedUndelivered(syncedRaw);
  var syncedById = Object.create(null), localIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  entries.forEach(function (entry, idx) {
    if (!isUndeliveredOwn(entry)) return;
    total += 1;
    var atts = (Array.isArray(entry.attachments) &&
        entry.attachments.length)
      ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var names = atts.map(function (m) {
      return String((m && m.name) || "file").slice(0, 200);
    });
    var hay = (entry.text + " " + names.join(" "))
      .toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    var preview = entry.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var resendable = !!entry.text.trim() &&
      !atts.length &&
      !undeliveredAttachmentOnly(entry.text);
    var cid = (typeof entry.client_id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id))
      ? entry.client_id : "";
    if (cid) localIds[cid] = true;
    rows.push({ index: idx, client_id: cid,
      mine: true, synced: !!(cid && syncedById[cid]),
      text: entry.text,
      preview: preview || "[attachment]",
      ts: (typeof entry.ts === "number" &&
        isFinite(entry.ts) && entry.ts > 0)
        ? entry.ts : 0,
      reply: !!(entry.quote &&
        typeof entry.quote.id === "string"),
      attachments: names,
      resendable: resendable,
      reason: resendable ? ""
        : "attachment bytes were not kept — attach " +
          "the file again to resend" });
  });
  synced.forEach(function (item) {
    if (localIds[item.client_id]) return;
    total += 1;
    var names = (item.attachments || []).map(
      function (m) { return m.name; });
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(item.device, presenceRaw)
      : "";
    var hay = (item.text + " " + deviceName +
      " " + names.join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    var preview = item.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var resendable = !!item.text.trim() &&
      !(item.attachments || []).length &&
      !item.truncated &&
      !undeliveredAttachmentOnly(item.text);
    rows.push({ index: -1, client_id: item.client_id,
      mine: false, synced: true, text: item.text,
      deviceName: deviceName,
      quote_id: item.quote_id || "",
      preview: preview || "[attachment]",
      ts: item.ts, reply: item.reply,
      attachments: names, resendable: resendable,
      reason: resendable ? ""
        : item.truncated
          ? "the full words stayed on the device " +
            "that failed — resend from there"
          : "attachment bytes were not kept — " +
            "attach the file again to resend" });
  });
  return { total: total, items: rows, query: q };
}
function undeliveredPanelHeader(panel) {
  var scope = "These sends did not reach Devon, and " +
    "Devon has not seen them. Their words sync through " +
    "Devon so another device can resend or dismiss " +
    "them; attachment bytes live in this browser only " +
    "and were never kept. Resend sends the same words " +
    "again (queued behind earlier queued messages, " +
    "never leapfrogging them); Dismiss removes the " +
    "entry everywhere.";
  if (!panel.total) {
    return "Undelivered — nothing failed. " + scope;
  }
  var head = "Undelivered — " + panel.total +
    " failed send" + (panel.total === 1 ? "" : "s") + ". ";
  if (panel.query && !panel.items.length) {
    head += "No undelivered message matches that search. ";
  } else if (panel.query) {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function undeliveredItemLabel(row) {
  var parts = [row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  parts.push(row.ts
    ? "attempted " +
      new Date(row.ts * 1000).toLocaleString()
    : "attempt time not recorded");
  if (row.reply) parts.push("reply");
  if (row.mine === false) {
    parts.push("failed on " +
      (row.deviceName || "another device") +
      " — resend or dismiss here");
  }
  if (!row.resendable) parts.push(row.reason);
  return parts.join(" · ");
}
var UNDELIVERED_SYNC_MAX_ITEMS = 60;
var UNDELIVERED_SYNC_MAX_TEXT = 4000;
function cleanSyncedUndeliveredItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id) ||
      typeof raw.text !== "string" ||
      raw.text.length > UNDELIVERED_SYNC_MAX_TEXT)
    return null;
  var atts = [];
  if (raw.attachments !== undefined) {
    if (!Array.isArray(raw.attachments) ||
        raw.attachments.length > 10) return null;
    for (var i = 0; i < raw.attachments.length; i++) {
      var a = raw.attachments[i];
      if (!a || typeof a !== "object") return null;
      atts.push({ name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        voice: a.voice === true });
    }
  }
  if (!raw.text.trim() && !atts.length) return null;
  var item = { client_id: raw.client_id, text: raw.text,
    truncated: raw.truncated === true,
    ts: typeof raw.ts === "number" && isFinite(raw.ts) &&
      raw.ts > 0 && raw.ts < 4102444800 ? raw.ts : 0,
    reply: raw.reply === true };
  if (typeof raw.quote_id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(raw.quote_id))
    item.quote_id = raw.quote_id;
  /* Only the random per-browser tag rides, so
   * another device can name where this failed
   * from the label already synced with
   * presence; claimed names never ride. */
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    item.device = raw.device;
  if (atts.length) item.attachments = atts;
  return item;
}
function cleanSyncedUndelivered(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanSyncedUndeliveredItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < UNDELIVERED_SYNC_MAX_ITEMS) {
      seen[item.client_id] = true; out.push(item);
    }
  });
  return out;
}
function cleanUndeliveredResolved(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (id) {
    if (typeof id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
        !seen[id] && out.length < 500) {
      seen[id] = true; out.push(id);
    }
  });
  return out;
}
function undeliveredMetadata(entry, device) {
  if (!isUndeliveredOwn(entry) ||
      typeof entry.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id))
    return null;
  var atts = (Array.isArray(entry.attachments) &&
      entry.attachments.length) ? entry.attachments
    : (entry.media ? [entry.media] : []);
  var meta = { client_id: entry.client_id,
    text: entry.text.slice(0, UNDELIVERED_SYNC_MAX_TEXT),
    truncated: entry.text.length > UNDELIVERED_SYNC_MAX_TEXT,
    ts: (typeof entry.ts === "number" &&
      isFinite(entry.ts) && entry.ts > 0) ? entry.ts : 0,
    reply: !!(entry.quote &&
      typeof entry.quote.id === "string") };
  if (meta.reply &&
      /^[A-Za-z0-9_-]{1,128}$/.test(entry.quote.id))
    meta.quote_id = entry.quote.id;
  var desc = atts.slice(0, 10).map(function (m) {
    return { name: String((m && m.name) || "file").slice(0, 200),
      mime: String((m && m.mime) || "").slice(0, 100),
      voice: !!(m && m.voice === true) };
  });
  if (desc.length) meta.attachments = desc;
  if (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
    meta.device = device;
  return cleanSyncedUndeliveredItem(meta);
}
function cleanUndeliveredOp(raw) {
  if (!raw || typeof raw !== "object" ||
      ["register", "resolve", "ack"].indexOf(raw.action) < 0 ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id))
    return null;
  var op = { action: raw.action, client_id: raw.client_id };
  if (raw.action === "register") {
    var item = cleanSyncedUndeliveredItem(raw.item);
    if (!item || item.client_id !== raw.client_id)
      return null;
    op.item = item;
  }
  return op;
}
function undeliveredOpsQueue(ops, rawOp) {
  var op = cleanUndeliveredOp(rawOp);
  var kept = (Array.isArray(ops) ? ops : [])
    .map(cleanUndeliveredOp).filter(Boolean);
  if (!op) return kept;
  var prior = kept.filter(function (o) {
    return o.client_id === op.client_id;
  })[0];
  if (prior && prior.action === "resolve" &&
      op.action !== "ack") return kept;
  return kept.filter(function (o) {
    return o.client_id !== op.client_id;
  }).concat([op]);
}
function cleanUndeliveredOps(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (entry) {
    var op = cleanUndeliveredOp(entry);
    if (op) out = undeliveredOpsQueue(out, op);
  });
  return out;
}
function undeliveredSyncPlan(localEntries, syncedRaw,
                             resolvedRaw, device) {
  var synced = cleanSyncedUndelivered(syncedRaw);
  var resolved = cleanUndeliveredResolved(resolvedRaw);
  var syncedById = Object.create(null), resolvedIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  resolved.forEach(function (id) {
    resolvedIds[id] = true;
  });
  var drop = [], register = [], ack = [];
  (Array.isArray(localEntries) ? localEntries : [])
    .forEach(function (entry) {
      var meta = undeliveredMetadata(entry, device);
      if (!meta) return;
      if (resolvedIds[meta.client_id]) {
        drop.push(meta.client_id);
        ack.push(meta.client_id);
        return;
      }
      var held = syncedById[meta.client_id];
      if (!held || JSON.stringify(held) !==
            JSON.stringify(meta))
        register.push(meta);
    });
  return { drop: drop, register: register, ack: ack };
}
function undeliveredDismissIndexes(entries, index) {
  var list = Array.isArray(entries) ? entries : [];
  if (!isUndeliveredOwn(list[index])) return [];
  var out = [index];
  var next = list[index + 1];
  if (next && next.role === "devon" &&
      next.undelivered === true &&
      next.deleted !== true) {
    out.push(index + 1);
  }
  return out;
}
/* undelivered-panel:end */
/* edited-panel:start — pure edited/deleted panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists edited and deleted entries in the retained
 * window only. An edited row shows the current words; the
 * earlier wording is not kept anywhere and is never
 * invented. A deleted row is wordless whatever text a
 * forged entry smuggles in. The recorded time is the
 * original send time — edit and deletion times are not
 * recorded. Queued and undelivered sends never list.
 * Edited and deleted rows name their origin device
 * from the owner-chosen presence label, matched by
 * the random per-browser tag only — claimed names
 * never ride, and a deleted row stays wordless
 * whatever device deleted it. */
function editedPanelKind(entry) {
  if (!entry || entry.undelivered === true ||
      entry.queued === true) return "";
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return "";
  if (entry.deleted === true) return "deleted";
  if (entry.edited === true &&
      typeof entry.text === "string") return "edited";
  return "";
}
function buildEditedPanel(rawEntries, query, filter,
    presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var f = (filter === "edited" || filter === "deleted")
    ? filter : "all";
  var rows = [], edited = 0, deleted = 0;
  entries.forEach(function (entry, idx) {
    var kind = editedPanelKind(entry);
    if (!kind) return;
    if (kind === "edited") edited += 1;
    else deleted += 1;
    if (f !== "all" && f !== kind) return;
    var sender = (entry.role === "devon")
      ? "Devon" : "you";
    var atts = (kind === "edited" &&
        Array.isArray(entry.attachments))
      ? entry.attachments
      : (kind === "edited" && entry.media
        ? [entry.media] : []);
    var names = atts.map(function (m) {
      return String((m && m.name) || "file").slice(0, 200);
    });
    var preview = kind === "deleted"
      ? "This message was deleted."
      : entry.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var deviceName =
        (typeof deviceLabelFor === "function")
      ? deviceLabelFor(kind === "edited"
          ? entry.edited_device
          : entry.deleted_device,
          presenceRaw) : "";
    var hay = (kind + " " + sender + " " + preview +
      " " + names.join(" ") + " " +
      deviceName).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ index: idx, kind: kind, sender: sender,
      deviceName: deviceName,
      preview: preview || "[attachment]",
      attachments: names,
      ts: (typeof entry.ts === "number" &&
        isFinite(entry.ts) && entry.ts > 0)
        ? entry.ts : 0 });
  });
  return { total: edited + deleted, edited: edited,
    deleted: deleted, items: rows, query: q, filter: f };
}
function editedPanelHeader(panel) {
  var scope = "Only the retained window in this " +
    "browser is listed. Edited rows show the current " +
    "words only — the earlier wording is not kept. " +
    "Deleted rows keep no words. Times are the " +
    "original send times; edit and deletion times " +
    "are not recorded.";
  if (!panel.total) {
    return "Edited & deleted — none in this window. " +
      scope;
  }
  var head = "Edited & deleted — " + panel.edited +
    " edited, " + panel.deleted + " deleted. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No edited or deleted message matches " +
      "that search or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function editedItemLabel(row) {
  var parts = [(row.kind === "edited"
      ? "Edited" : "Deleted") + " · " + row.sender +
    ": " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  if (row.deviceName) {
    parts.push((row.kind === "edited"
      ? "edited on " : "deleted on ") +
      row.deviceName);
  }
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  parts.push(row.kind === "edited"
    ? "current words; earlier wording not kept"
    : "words not kept");
  return parts.join(" · ");
}
/* edited-panel:end */
/* quoted-panel:start — pure quoted/reply panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window entries that quote another
 * message. The quote snapshot is the server-resolved one
 * already on the entry (cleanQuote); a quoted parent
 * outside this window is named as such and its words are
 * never invented beyond that snapshot. Queued,
 * undelivered and deleted replies never list. */
function quotedPanelRow(entries, entry, idx, presenceRaw) {
  if (!entry || entry.undelivered === true ||
      entry.queued === true ||
      entry.deleted === true) return null;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return null;
  var quote = cleanQuote(entry.quote);
  if (!quote || quote.id === entry.id) return null;
  var parentIndex = -1, parentState = "outside";
  for (var i = 0; i < entries.length; i += 1) {
    var p = entries[i];
    if (!p || p.id !== quote.id ||
        p.undelivered === true || p.queued === true) {
      continue;
    }
    var prole = p.role === "user" ? "you" : p.role;
    if (prole !== "you" && prole !== "devon") continue;
    parentIndex = i;
    parentState = p.deleted === true
      ? "deleted" : "in-window";
    break;
  }
  if (quote.deleted === true) parentState = "deleted";
  else if (quote.unresolved === true &&
      parentState !== "in-window") {
    parentState = "unresolved";
  }
  var atts = Array.isArray(entry.attachments)
    ? entry.attachments
    : (entry.media ? [entry.media] : []);
  var names = atts.map(function (m) {
    return String((m && m.name) || "file").slice(0, 200);
  });
  var preview = String(entry.text || "")
    .replace(/\s+/g, " ").trim();
  if (preview.length > 140) {
    preview = preview.slice(0, 139) + "…";
  }
  var quotePreview, quoteSender = "";
  if (quote.deleted === true) {
    quotePreview = "a message that was deleted";
  } else if (quote.unresolved === true) {
    quotePreview = "a message no longer in the " +
      "synced transcript";
  } else {
    quoteSender = quote.role === "devon"
      ? "Devon" : "you";
    quotePreview = quote.text.replace(/\s+/g, " ")
      .trim();
    if (quotePreview.length > 140) {
      quotePreview = quotePreview.slice(0, 139) + "…";
    }
    if (quote.edited === true) {
      quotePreview += " (edited)";
    }
  }
  return { index: idx,
    sender: role === "devon" ? "Devon" : "you",
    preview: preview || "[attachment]",
    attachments: names,
    quoteId: quote.id,
    quoteSender: quoteSender,
    quoteDeviceName: (quote.device &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(quote.device, presenceRaw) : "",
    quotePreview: quotePreview || "[attachment]",
    parentIndex: parentIndex,
    parentState: parentState,
    ts: (typeof entry.ts === "number" &&
      isFinite(entry.ts) && entry.ts > 0)
      ? entry.ts : 0 };
}
function buildQuotedPanel(rawEntries, query, filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var f = (filter === "in-window" || filter === "outside")
    ? filter : "all";
  var rows = [], total = 0, inWindow = 0;
  entries.forEach(function (entry, idx) {
    var row = quotedPanelRow(entries, entry, idx, presenceRaw);
    if (!row) return;
    total += 1;
    if (row.parentState === "in-window") inWindow += 1;
    if (f === "in-window" &&
        row.parentState !== "in-window") return;
    if (f === "outside" &&
        row.parentState === "in-window") return;
    var hay = (row.sender + " " + row.preview + " " +
      row.quoteSender + " " + row.quotePreview + " " +
      (row.quoteDeviceName || "") + " " +
      row.parentState + " " +
      row.attachments.join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push(row);
  });
  return { total: total, inWindow: inWindow,
    outside: total - inWindow, items: rows,
    query: q, filter: f };
}
function quotedPanelHeader(panel) {
  var scope = "Only replies in the retained window " +
    "in this browser are listed. Quoted words are the " +
    "server-resolved snapshot on each reply; a quoted " +
    "message outside this window is named as such and " +
    "cannot be jumped to here.";
  if (!panel.total) {
    return "Quoted — none in this window. " + scope;
  }
  var head = "Quoted — " + panel.total +
    (panel.total === 1 ? " reply" : " replies") +
    " quoting another message, " + panel.inWindow +
    " quoted in this window, " + panel.outside +
    " not. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No quoted reply matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function quotedItemLabel(row) {
  var parts = [row.sender + ": " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  parts.push("quoting " +
    (row.quoteSender ? row.quoteSender : "") +
    (row.quoteDeviceName
      ? " (sent on " + row.quoteDeviceName + ")" : "") +
    (row.quoteSender ? ": " : "") +
    row.quotePreview);
  parts.push(row.parentState === "in-window"
    ? "quoted message in this window"
    : row.parentState === "deleted"
      ? "quoted message deleted"
      : row.parentState === "unresolved"
        ? "quoted message unresolved"
        : "quoted message outside this window");
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
/* quoted-panel:end */
/* voice-panel:start — pure voice/audio panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window voice notes and audio
 * attachments in one place with in-panel playback; the
 * gallery mixes every media kind and its audio rows only
 * jump. Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Play is
 * pressed, never from a credential in a URL, and media
 * past its server TTL answers expired in words. Queued,
 * undelivered, deleted and forged entries never list;
 * words at/under the clear floor never list. */
function voicePanelFilter(raw) {
  return ["voice", "audio", "you", "devon"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildVoicePanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = voicePanelFilter(filter);
  var rows = [], total = 0, voice = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "audio" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      var isVoice = d.voice === true;
      if (isVoice) voice += 1;
      if (f === "voice" && !isVoice) return;
      if (f === "audio" && isVoice) return;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        voice: isVoice,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " " +
        (isVoice ? "voice" : "audio") + " " + row.name +
        " " + row.caption + " " + row.preview)
        .toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, voice: voice,
    audio: total - voice, items: rows,
    query: q, filter: f };
}
function voicePanelHeader(panel) {
  var scope = "Only voice notes and audio in the " +
    "retained window in this browser are listed. " +
    "Play fetches the bytes with your owner header; " +
    "audio past its server expiry answers expired " +
    "in words instead of playing.";
  if (!panel.total) {
    return "Voice — none in this window. " + scope;
  }
  var head = "Voice — " + panel.total +
    (panel.total === 1 ? " item" : " items") + ", " +
    panel.voice + " voice, " + panel.audio +
    " other audio. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No voice or audio matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function voiceItemLabel(row) {
  var parts = [(row.voice ? "voice" : "audio") +
    " · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function voicePlayStateLabel(state) {
  if (state === "loading") return "Loading audio…";
  if (state === "playing") return "Playing";
  if (state === "paused") return "Paused";
  if (state === "ended") return "Finished — play again";
  if (state === "unavailable") {
    return "Audio unavailable";
  }
  return "Not played yet";
}
/* voice-panel:end */
/* documents-panel:start — pure documents panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window document attachments in
 * one place with in-panel Download; the gallery mixes
 * every media kind and its document rows only jump, and
 * the transcript download link uses the raw file name.
 * Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Download
 * is pressed, never from a credential in a URL, the
 * saved name is sanitized, and media past its server
 * TTL answers expired in words. Queued, undelivered,
 * deleted and forged entries never list; words at/under
 * the clear floor never list. */
function documentsPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildDocumentsPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = documentsPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "document" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " document " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function documentsPanelHeader(panel) {
  var scope = "Only documents in the retained window " +
    "in this browser are listed. Download fetches the " +
    "bytes with your owner header; a document past its " +
    "server expiry answers expired in words instead " +
    "of downloading.";
  if (!panel.total) {
    return "Documents — none in this window. " + scope;
  }
  var head = "Documents — " + panel.total +
    (panel.total === 1 ? " document. " : " documents. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No document matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function documentItemLabel(row) {
  var parts = ["document · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function documentDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function documentDownloadStateLabel(state) {
  if (state === "loading") return "Fetching document…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Document unavailable";
  }
  return "Not downloaded yet";
}
/* documents-panel:end */
/* images-panel:start — pure images panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window image attachments in
 * one place with in-panel Open and Download; the
 * gallery mixes every media kind, and Download lives
 * only inside the lightbox after tapping a thumbnail.
 * Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Open or
 * Download is pressed, never from a credential in a URL, the
 * saved name is sanitized, and media past its server
 * TTL answers expired in words. Queued, undelivered,
 * deleted and forged entries never list; words at/under
 * the clear floor never list. */
function imagesPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildImagesPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = imagesPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "image" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " image " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function imagesPanelHeader(panel) {
  var scope = "Only images in the retained window " +
    "in this browser are listed. Download fetches the " +
    "bytes with your owner header; a image past its " +
    "server expiry answers expired in words instead " +
    "of downloading.";
  if (!panel.total) {
    return "Images — none in this window. " + scope;
  }
  var head = "Images — " + panel.total +
    (panel.total === 1 ? " image. " : " images. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No image matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function imageItemLabel(row) {
  var parts = ["image · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function imageDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function imageDownloadStateLabel(state) {
  if (state === "loading") return "Fetching image…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Image unavailable";
  }
  return "Not downloaded yet";
}
/* images-panel:end */
/* video-panel:start — pure video panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window video attachments in
 * one place with in-panel Play and Download; the
 * gallery mixes every media kind and its video rows
 * only jump. Descriptors only (opaque id via
 * exportAttachment): bytes are fetched with the owner
 * header when Play or Download is pressed, never from
 * a credential in a URL, the saved name is sanitized,
 * and media past its server TTL answers expired in
 * words. Queued, undelivered, deleted and forged
 * entries never list; words at/under the clear floor
 * never list. */
function videoPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildVideoPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = videoPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "video" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " video " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function videoPanelHeader(panel) {
  var scope = "Only videos in the retained window " +
    "in this browser are listed. Play and Download " +
    "fetch the bytes with your owner header; a video " +
    "past its server expiry answers expired in words " +
    "instead of playing or downloading.";
  if (!panel.total) {
    return "Video — none in this window. " + scope;
  }
  var head = "Video — " + panel.total +
    (panel.total === 1 ? " video. " : " videos. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No video matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function videoItemLabel(row) {
  var parts = ["video · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function videoDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function videoPlayStateLabel(state) {
  if (state === "loading") return "Loading video…";
  if (state === "playing") return "Playing";
  if (state === "paused") return "Paused";
  if (state === "ended") return "Finished — play again";
  if (state === "unavailable") {
    return "Video unavailable";
  }
  return "Not played yet";
}
function videoDownloadStateLabel(state) {
  if (state === "loading") return "Fetching video…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Video unavailable";
  }
  return "Not downloaded yet";
}
/* video-panel:end */
/* attachments-overview:start — pure attachments
 * overview logic, identical in both UIs, node-tested
 * by extraction. One place counts every delivered
 * attachment kind in the retained window (images,
 * audio incl. voice, video, documents), who sent
 * them, how many messages carry them, and the latest
 * of each kind, with cross-kind search and Jump to
 * message. Playback and download stay in the Voice,
 * Documents, Images and Video panels; this overview
 * never duplicates them. Queued and undelivered
 * attachments are counted separately in words and
 * never merged into the delivered total (the gallery
 * and stats count them in, the kind panels leave
 * them out — here the split is named). Descriptors
 * only via exportAttachment; bytes are never fetched
 * here, and media past its server TTL answers expired
 * in the kind panels. Deleted, forged and at/under
 * clear-floor entries count nowhere. */
function attachmentsKindFilter(raw) {
  return ["image", "audio", "voice", "video",
    "document"].indexOf(raw) >= 0 ? raw : "all";
}
function attachmentsSenderFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0
    ? raw : "all";
}
function buildAttachmentsOverview(rawEntries, floor,
    query, kind, sender, presenceRaw) {
  var entries = Array.isArray(rawEntries)
    ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var kf = attachmentsKindFilter(kind);
  var sf = attachmentsSenderFilter(sender);
  var ov = { total: 0, voice: 0, mine: 0, devon: 0,
    messages: 0, multiMessages: 0, queued: 0,
    undelivered: 0,
    counts: { image: 0, audio: 0, video: 0,
      document: 0 },
    latest: { image: null, audio: null, video: null,
      document: null },
    items: [], query: q, kind: kf, sender: sf };
  var seen = Object.create(null), seenPending = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you"
      : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    if (!list.length) return;
    if (entry.queued === true ||
        entry.undelivered === true) {
      list.forEach(function (d) {
        if (seen[d.id] || seenPending[d.id]) return;
        seenPending[d.id] = true;
        if (entry.queued === true) ov.queued += 1;
        else ov.undelivered += 1;
      });
      return;
    }
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var carried = 0;
    list.forEach(function (d) {
      if (seen[d.id]) return;
      seen[d.id] = true;
      carried += 1;
      ov.total += 1;
      ov.counts[d.kind] += 1;
      if (d.voice === true) ov.voice += 1;
      if (role === "you") ov.mine += 1;
      else ov.devon += 1;
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        kind: d.kind,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name,
        caption: d.caption, mime: d.mime,
        preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      if (d.voice === true) row.voice = true;
      ov.latest[d.kind] = row;
      if (kf === "voice" && d.voice !== true) return;
      if (kf !== "all" && kf !== "voice" &&
          d.kind !== kf) return;
      if (sf !== "all" && role !== sf) return;
      var hay = (row.sender + " " +
        (row.deviceName || "") + " " +
        (row.voice ? "voice " : "") + row.kind +
        " " + row.name + " " + row.caption + " " +
        row.mime + " " + row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      ov.items.push(row);
    });
    if (carried) {
      ov.messages += 1;
      if (carried > 1) ov.multiMessages += 1;
    }
  });
  return ov;
}
function attachmentsOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Only delivered attachments in the " +
    "retained window in this browser are counted. " +
    "Play and Download live in the Voice, Documents, " +
    "Images and Video panels; bytes past their " +
    "server expiry answer expired in words there.";
  if (!o.total && !o.queued && !o.undelivered) {
    return ["Attachments — none in this window. " +
      scope];
  }
  var lines = ["Attachments — " + (o.total || 0) +
    " delivered (images " + (c.image || 0) +
    ", audio " + (c.audio || 0) + " incl. " +
    (o.voice || 0) + " voice, video " +
    (c.video || 0) + ", documents " +
    (c.document || 0) + "). " + scope];
  lines.push("From you: " + (o.mine || 0) +
    " · From Devon: " + (o.devon || 0) +
    " · In " + (o.messages || 0) + " message(s)" +
    (o.multiMessages
      ? ", " + o.multiMessages +
        " carrying more than one"
      : "") + ".");
  if (o.queued || o.undelivered) {
    lines.push("Not delivered yet, not in the " +
      "total above: " + (o.queued || 0) +
      " queued, " + (o.undelivered || 0) +
      " undelivered.");
  }
  if ((o.query || o.kind !== "all" ||
       o.sender !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No attachment matches that search " +
        "or filter.");
  }
  return lines;
}
function attachmentOverviewLabel(row) {
  var kind = row.voice === true ? "voice"
    : row.kind;
  var parts = [kind + " · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
/* attachments-overview:end */
/* activity-overview:start — pure activity overview
 * logic, identical in both UIs, node-tested by
 * extraction. Recent activity over the retained
 * window in this browser, bucketed by calendar day
 * in the chat timezone the server reports, else
 * this browser's (the panel says which): today,
 * yesterday, earlier, future-dated and no recorded
 * time, each with you/Devon counts and attachment
 * kinds (voice named). Stats only named days active
 * and the busiest day; nothing split today from
 * yesterday by sender or kind, and nothing jumped
 * to the latest message of a day or sender.
 * Queued and undelivered messages are counted
 * separately in words and never merged into a day
 * total (their stamps are queue/attempt times, not
 * send times). Deleted entries count as deleted
 * only: their words and media never list or count.
 * Forged roles and at/under clear-floor entries
 * count nowhere; descriptors only via
 * exportAttachment, duplicate media ids count once;
 * entries with no recorded time are named, never
 * assigned a day. */
function activityDayFilter(raw) {
  return ["today", "yesterday", "earlier", "future",
    "notime"].indexOf(raw) >= 0 ? raw : "all";
}
function activitySenderFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0
    ? raw : "all";
}
function activityBucket() {
  return { total: 0, you: 0, devon: 0, deleted: 0,
    edited: 0, replies: 0, attachments: 0, voice: 0,
    media: { image: 0, audio: 0, video: 0,
      document: 0 } };
}
function buildActivityOverview(rawEntries, floor, tz,
    nowTs, query, day, sender, presenceRaw) {
  var entries = Array.isArray(rawEntries)
    ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var df = activityDayFilter(day);
  var sf = activitySenderFilter(sender);
  var nowParts = stampParts(nowTs, tz);
  var todayDay = nowParts ? nowParts.day : "";
  var yesterdayDay = "";
  if (todayDay) {
    var t = new Date(todayDay + "T00:00:00Z");
    if (!isNaN(t.getTime())) {
      yesterdayDay = new Date(t.getTime() - 86400000)
        .toISOString().slice(0, 10);
    }
  }
  var ov = { total: 0, queued: 0, undelivered: 0,
    todayDay: todayDay, yesterdayDay: yesterdayDay,
    zone: stampZone(tz),
    serverZone: !!cleanTimezone(tz),
    buckets: { today: activityBucket(),
      yesterday: activityBucket(),
      earlier: activityBucket(),
      future: activityBucket(),
      notime: activityBucket() },
    latest: { today: null, yesterday: null,
      you: null, devon: null, overall: null },
    items: [], query: q, day: df, sender: sf };
  var seenMedia = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object") return;
    var role = entry.role === "user" ? "you"
      : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var deleted = entry.deleted === true;
    if (!deleted && entry.queued === true) {
      ov.queued += 1;
      return;
    }
    if (!deleted && entry.undelivered === true) {
      ov.undelivered += 1;
      return;
    }
    var parts = stampParts(entry.ts, tz);
    var bucketName = "notime";
    if (parts && todayDay) {
      bucketName = parts.day === todayDay ? "today"
        : parts.day === yesterdayDay ? "yesterday"
        : parts.day > todayDay ? "future" : "earlier";
    } else if (parts) {
      bucketName = "earlier";
    }
    var bucket = ov.buckets[bucketName];
    ov.total += 1;
    bucket.total += 1;
    bucket[role] += 1;
    if (deleted) {
      bucket.deleted += 1;
      return;
    }
    if (entry.edited === true) bucket.edited += 1;
    var quote = entry.quote;
    if (quote && typeof quote === "object" &&
        typeof quote.id === "string" && quote.id &&
        quote.id !== entry.id) {
      bucket.replies += 1;
    }
    var list = entryAttachmentList(entry);
    var kinds = [];
    list.forEach(function (d) {
      if (seenMedia[d.id]) return;
      seenMedia[d.id] = true;
      bucket.attachments += 1;
      bucket.media[d.kind] += 1;
      if (d.voice === true) bucket.voice += 1;
      kinds.push(d.voice === true ? "voice" : d.kind);
    });
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var deviceName = (role === "you" &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(entry.sent_device,
          presenceRaw) : "";
    var row = { index: idx,
      id: (typeof entry.id === "string" &&
        entry.id.length <= 128) ? entry.id : "",
      role: role,
      sender: role === "devon" ? "Devon" : "you",
      bucket: bucketName,
      day: parts ? parts.day : "",
      time: parts ? parts.time : "",
      ts: parts ? entry.ts : 0,
      preview: preview, kinds: kinds,
      deviceName: deviceName,
      edited: entry.edited === true };
    ov.latest.overall = row;
    ov.latest[role] = row;
    if (bucketName === "today" ||
        bucketName === "yesterday") {
      ov.latest[bucketName] = row;
    }
    if (df !== "all" && bucketName !== df) return;
    if (sf !== "all" && role !== sf) return;
    var hay = (row.sender + " " + deviceName + " " +
      bucketName + " " +
      row.day + " " + kinds.join(" ") + " " +
      preview).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    ov.items.push(row);
  });
  return ov;
}
function activityBucketLine(label, b) {
  var x = b || activityBucket();
  var m = x.media || {};
  return label + ": " + x.total + " message(s) (you " +
    x.you + ", Devon " + x.devon + ") · attachments " +
    x.attachments + " (images " + (m.image || 0) +
    ", audio " + (m.audio || 0) + " incl. " + x.voice +
    " voice, video " + (m.video || 0) + ", documents " +
    (m.document || 0) + ") · replies " + x.replies +
    " · edited " + x.edited + " · deleted " +
    x.deleted + ".";
}
function activityOverviewLines(ov) {
  var o = ov || {};
  var b = o.buckets || {};
  var scope = "Only messages in the retained window " +
    "in this browser are counted (synced entries " +
    "included); older, cleared or aged-out messages " +
    "are not counted, and this is not Devon's memory. " +
    "Days use " + (o.serverZone
      ? "the chat timezone (" + o.zone + ")"
      : "this browser's timezone (" + o.zone + ")") +
    ".";
  if (!o.total && !o.queued && !o.undelivered) {
    return ["Activity — nothing in this window yet. " +
      scope];
  }
  var lines = ["Activity — " + (o.total || 0) +
    " delivered message(s) in this window. " + scope];
  lines.push(activityBucketLine(
    "Today" + (o.todayDay ? " (" + o.todayDay + ")"
      : ""), b.today));
  lines.push(activityBucketLine(
    "Yesterday" + (o.yesterdayDay
      ? " (" + o.yesterdayDay + ")" : ""),
    b.yesterday));
  if (b.earlier && b.earlier.total) {
    lines.push(activityBucketLine("Earlier",
      b.earlier));
  }
  if (b.future && b.future.total) {
    lines.push(activityBucketLine(
      "Future-dated (clock or timezone skew)",
      b.future));
  }
  if (b.notime && b.notime.total) {
    lines.push(activityBucketLine(
      "No recorded time (counted in totals, " +
      "assigned no day)", b.notime));
  }
  if (o.queued || o.undelivered) {
    lines.push("Not delivered yet, not in any day " +
      "total above: " + (o.queued || 0) + " queued, " +
      (o.undelivered || 0) + " undelivered.");
  }
  if ((o.query || o.day !== "all" ||
       o.sender !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No message matches that search or filter.");
  }
  return lines;
}
function activityRowLabel(row) {
  var sentName = (row.role === "you" &&
      typeof row.deviceName === "string" &&
      row.deviceName.length <= 24)
    ? row.deviceName : "";
  var parts = [row.bucket + " · from " + row.sender +
    (sentName ? " (sent on " + sentName + ")" : "")];
  if (row.kinds && row.kinds.length) {
    parts.push(row.kinds.join(", "));
  }
  if (row.preview) parts.push(row.preview);
  if (row.edited) parts.push("(edited)");
  parts.push(row.day
    ? row.day + " " + row.time
    : "time not recorded");
  return parts.join(" · ");
}
/* activity-overview:end */
/* pending-overview:start — pure pending overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over everything still
 * pending: scheduled messages and reminders held
 * by Devon (synced to every device), queued sends
 * whose preview syncs (payload in the browser that
 * queued it), and undelivered sends that live in
 * this browser only. Before this,
 * each kind lived in its own panel with its own
 * count, so nothing answered "what is still
 * pending, what is due next, and what never left
 * this browser" in one place. Rows are rebuilt
 * only through the existing cleaners
 * (scheduledCleanList, visibleReminders,
 * buildOutboxPanel, buildUndeliveredPanel), so
 * forged items, payload bytes and smuggled fields
 * never list; deleted or aged-out reminders stay
 * wordless; reminders hidden by a this-browser
 * clear floor stay hidden here too. Timed rows
 * sort by due time, then queued in send order,
 * then undelivered by attempt time. No server
 * change; actions stay in the kind panels. */
function pendingKindFilter(raw) {
  return ["scheduled", "reminder", "queued",
    "undelivered"].indexOf(raw) >= 0 ? raw : "all";
}
function pendingPreview(text) {
  var words = String(text || "")
    .replace(/\s+/g, " ").trim();
  if (words.length > 140) {
    words = words.slice(0, 139) + "…";
  }
  return words;
}
function buildPendingOverview(scheduled, reminders,
    floor, outboxItems, entries, nowMs, query, kind,
    busy, syncedOutboxRaw, syncedUndeliveredRaw,
    presenceRaw) {
  var now = (typeof nowMs === "number" &&
    isFinite(nowMs)) ? nowMs : Date.now();
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = pendingKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var retained = Object.create(null);
  list.forEach(function (entry) {
    if (!entry || typeof entry.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(entry.id)) return;
    if (entry.queued === true ||
        entry.undelivered === true ||
        entry.deleted === true) return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && floor > 0 && isFinite(floor) && floor <= 9007199254740991 && seq <= floor) return;
    retained[entry.id] = true;
  });
  var rows = [];
  scheduledCleanList(scheduled).forEach(function (item) {
    rows.push({ kind: "scheduled", id: item.id,
      due: item.send_at, scope: "synced",
      preview: pendingPreview(item.text),
      quote: !!item.quote_text,
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "",
      when: scheduledWhenText(item.send_at * 1000, now) });
  });
  visibleReminders(reminders, floor)
    .forEach(function (item) {
      var preview;
      if (item.deleted) {
        preview = "message was deleted";
      } else if (item.unavailable) {
        preview = "message is no longer in the " +
          "synced transcript";
      } else {
        preview = pendingPreview(item.text);
        if (item.attachment_kind ||
            item.attachment_name) {
          var media = "[" + (item.attachment_kind
            ? item.attachment_kind +
              (item.attachment_name
                ? ": " + item.attachment_name : "")
            : item.attachment_name) + "]";
          preview = preview ? preview + " " + media
            : media;
        }
        if (!preview) preview = "(no text)";
        if (item.role === "devon") {
          preview = "Devon: " + preview;
        } else {
          preview = "you: " + preview;
        }
        if (item.edited) preview += " (edited)";
      }
      rows.push({ kind: "reminder",
        id: item.reminder_id, entryId: item.id,
        due: item.remind_at, scope: "synced",
        deviceName: (typeof deviceLabelFor ===
            "function")
          ? deviceLabelFor(item.device, presenceRaw)
          : "",
        preview: pendingPreview(preview),
        retained: !!retained[item.id],
        gone: item.deleted === true ||
          item.unavailable === true,
        when: reminderWhenText(
          item.remind_at * 1000, now) });
    });
  buildOutboxPanel(outboxItems, "", busy,
      syncedOutboxRaw, presenceRaw).items
    .forEach(function (row) {
      rows.push({ kind: "queued",
        id: row.client_id, due: 0,
        scope: row.synced ? "synced" : "browser",
        preview: row.preview,
        position: row.position, head: row.head,
        attempts: row.attempts, reply: row.reply,
        sending: row.sending, mine: row.mine,
        attachments: row.attachments,
        when: row.mine === false
          ? "queued on " +
            (row.deviceName || "another device")
          : row.sending ? "sending now"
          : row.head ? "next to send when Devon " +
              "is reachable"
          : "waiting behind earlier queued messages" });
    });
  buildUndeliveredPanel(list, "",
      syncedUndeliveredRaw, presenceRaw).items
    .forEach(function (row) {
      rows.push({ kind: "undelivered",
        id: row.client_id || "",
        index: row.index, due: 0,
        scope: row.synced ? "synced" : "browser",
        mine: row.mine,
        preview: row.preview, ts: row.ts,
        reply: row.reply,
        attachments: row.attachments,
        resendable: row.resendable,
        when: row.ts ? "attempted " +
            new Date(row.ts * 1000).toLocaleString()
          : "attempt time not recorded" });
    });
  var counts = { scheduled: 0, reminder: 0,
    queued: 0, undelivered: 0 };
  var overdue = 0, next = null;
  rows.forEach(function (row) {
    counts[row.kind] += 1;
    if (row.due) {
      if (row.due * 1000 <= now) overdue += 1;
      if (!next || row.due < next.due) next = row;
    }
  });
  var order = { scheduled: 0, reminder: 0,
    queued: 1, undelivered: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.scope + " " +
      row.when + " " + row.preview + " " +
      (row.deviceName || "")).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    if (order[a.kind] !== order[b.kind]) {
      return order[a.kind] - order[b.kind];
    }
    if (a.due && b.due) return a.due - b.due;
    if (a.kind === "queued") {
      return a.position - b.position;
    }
    if (a.kind === "undelivered") {
      return (a.ts || Infinity) - (b.ts || Infinity);
    }
    return 0;
  });
  var syncedCount = rows.filter(function (row) {
    return row.scope === "synced";
  }).length;
  return { total: rows.length, counts: counts,
    synced: syncedCount,
    browser: rows.length - syncedCount,
    overdue: overdue, next: next, items: items,
    query: q, kind: kf, now: now };
}
function pendingOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Scheduled messages and reminders " +
    "are held by Devon and synced to every device; " +
    "a queued send's preview syncs too, but its " +
    "payload stays in the browser that queued it " +
    "and it has not reached Devon yet; undelivered " +
    "sends sync their words so another device can " +
    "resend or dismiss them. " +
    "Cancel, reschedule, snooze, retry, resend and " +
    "dismiss stay in each kind's own panel.";
  if (!o.total) {
    return ["Pending — nothing pending. " + scope];
  }
  var lines = ["Pending — " + o.total + " item(s): " +
    (c.scheduled || 0) + " scheduled, " +
    (c.reminder || 0) + " reminder(s), " +
    (c.queued || 0) + " queued, " +
    (c.undelivered || 0) + " undelivered. " +
    (o.synced || 0) + " held by Devon (synced), " +
    (o.browser || 0) + " in this browser only. " +
    scope];
  if (o.overdue) {
    lines.push(o.overdue + " timed item(s) are due " +
      "or overdue — Devon fires or surfaces them " +
      "as soon as it is running.");
  }
  if (o.next) {
    lines.push("Next due: " +
      (o.next.kind === "scheduled"
        ? "scheduled message" : "reminder") +
      " " + o.next.when + " — " + o.next.preview);
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No pending item matches that search " +
        "or filter.");
  }
  return lines;
}
function pendingRowLabel(row) {
  var names = { scheduled: "Scheduled",
    reminder: "Reminder", queued: "Queued",
    undelivered: "Undelivered" };
  var parts = [(names[row.kind] || row.kind) +
    " · " + row.when];
  if (row.kind === "queued") {
    parts.push("#" + row.position + " " + row.preview);
    if (row.attachments && row.attachments.length) {
      parts.push(row.attachments.map(function (a) {
        return "[" + a.kind + ": " + a.name + "]";
      }).join(" "));
    }
    parts.push(row.attempts
      ? row.attempts + (row.attempts === 1
          ? " attempt" : " attempts")
      : "not tried yet");
  } else {
    parts.push(row.preview);
  }
  if (row.deviceName) {
    parts.push("set on " + row.deviceName);
  }
  if (row.quote) parts.push("(replying to a message)");
  if (row.reply) parts.push("(reply)");
  if (row.kind === "reminder" && !row.retained &&
      !row.gone) {
    parts.push("outside this browser's retained " +
      "window");
  }
  if (row.kind === "undelivered" &&
      row.attachments && row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
    if (!row.resendable) {
      parts.push("attachment bytes were not kept");
    }
  }
  parts.push(row.scope === "synced"
    ? "held by Devon (synced)"
    : "this browser only");
  return parts.join(" · ");
}
/* pending-overview:end */
/* marks-overview:start — pure marks overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over every mark on a
 * message: saved, pinned and reacted, all held
 * by Devon and synced to every device. Before
 * this, each kind lived in its own panel with
 * its own count, so nothing answered "what have
 * I marked, how many distinct messages is that,
 * and which marks point outside this browser's
 * retained window" in one place. Rows rebuild
 * only through the existing cleaners
 * (visibleSaved, visiblePins, buildReactionsPanel,
 * visibleReactions), so forged items and smuggled
 * fields never list; deleted or aged-out saved
 * and pinned messages stay wordless; reactions
 * outside the window are counted, never worded;
 * marks hidden by a this-browser clear floor
 * stay hidden here too. No server change;
 * unsave, unpin and reaction changes stay in
 * each kind's own panel. */
function marksKindFilter(raw) {
  return ["saved", "pinned", "reaction"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function marksPreview(text) {
  var words = String(text || "")
    .replace(/\s+/g, " ").trim();
  if (words.length > 140) {
    words = words.slice(0, 139) + "…";
  }
  return words;
}
function marksSnapshotPreview(item) {
  if (item.deleted) return "message was deleted";
  if (item.unavailable) {
    return "message is no longer in the " +
      "synced transcript";
  }
  var preview = marksPreview(item.text);
  if (item.attachment_kind || item.attachment_name) {
    var media = "[" + (item.attachment_kind
      ? item.attachment_kind + (item.attachment_name
          ? ": " + item.attachment_name : "")
      : item.attachment_name) + "]";
    preview = preview ? preview + " " + media : media;
  }
  if (!preview) preview = "(no text)";
  preview = (item.role === "devon" ? "Devon: "
    : "you: ") + preview;
  if (item.edited) preview += " (edited)";
  return marksPreview(preview);
}
function buildMarksOverview(entries, saved, pins,
    reactions, floor, query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = marksKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var retained = Object.create(null);
  list.forEach(function (entry) {
    if (!entry || typeof entry.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(entry.id)) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    if (entry.queued === true ||
        entry.undelivered === true ||
        entry.deleted === true) return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    retained[entry.id] = true;
  });
  var rows = [];
  var kindsById = Object.create(null);
  function noteKind(id, kindName) {
    if (!kindsById[id]) kindsById[id] = Object.create(null);
    kindsById[id][kindName] = true;
  }
  visibleSaved(saved, fl).forEach(function (item) {
    noteKind(item.id, "saved");
    rows.push({ kind: "saved", entryId: item.id,
      preview: marksSnapshotPreview(item),
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw)
        : "",
      retained: !!retained[item.id],
      gone: item.deleted === true ||
        item.unavailable === true });
  });
  visiblePins(pins, fl).forEach(function (item) {
    noteKind(item.id, "pinned");
    rows.push({ kind: "pinned", entryId: item.id,
      preview: marksSnapshotPreview(item),
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw)
        : "",
      retained: !!retained[item.id],
      gone: item.deleted === true ||
        item.unavailable === true });
  });
  var panel = buildReactionsPanel(list, reactions, fl,
    "", tz, presenceRaw);
  panel.groups.forEach(function (group) {
    group.items.forEach(function (item) {
      rows.push({ kind: "reaction",
        entryId: item.entryId, emoji: item.emoji,
        deviceName: item.deviceName || "",
        preview: marksPreview(
          (item.role === "devon" ? "Devon: "
            : "you: ") + item.preview),
        when: item.when, retained: true,
        gone: false });
    });
  });
  var reactionTotal = 0;
  var emojiCounts = Object.create(null);
  visibleReactions(reactions, fl).forEach(function (r) {
    reactionTotal += 1;
    noteKind(r.id, "reaction");
    emojiCounts[r.emoji] =
      (emojiCounts[r.emoji] || 0) + 1;
  });
  var counts = { saved: 0, pinned: 0,
    reaction: reactionTotal };
  var retainedTotal = 0, outside = panel.outside || 0;
  var gone = 0;
  rows.forEach(function (row) {
    if (row.kind !== "reaction") counts[row.kind] += 1;
    if (row.retained) retainedTotal += 1;
    else outside += 1;
    if (row.gone) gone += 1;
  });
  var distinct = 0, multi = 0;
  Object.keys(kindsById).forEach(function (id) {
    distinct += 1;
    if (Object.keys(kindsById[id]).length > 1) {
      multi += 1;
    }
  });
  var order = { saved: 0, pinned: 1, reaction: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + (row.emoji || "") +
      " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.retained ? "retained"
        : "outside retained") + " " +
      (row.gone ? "deleted aged-out" : ""))
      .toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.saved + counts.pinned +
      counts.reaction,
    counts: counts, distinct: distinct, multi: multi,
    retained: retainedTotal, outside: outside,
    gone: gone, emojiCounts: emojiCounts,
    items: items, query: q, kind: kf };
}
function marksOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Saved, pinned and reacted marks " +
    "are held by Devon and synced to every device; " +
    "a mark outside this browser's retained window " +
    "still shows on devices that kept that message. " +
    "Unsave, unpin and reaction changes stay in " +
    "each kind's own panel.";
  if (!o.total) {
    return ["Marks — nothing marked yet. Save, Pin " +
      "or react to a message and it will show up " +
      "here. " + scope];
  }
  var lines = ["Marks — " + o.total + " mark(s) on " +
    (o.distinct || 0) + " distinct message(s): " +
    (c.saved || 0) + " saved, " + (c.pinned || 0) +
    " pinned, " + (c.reaction || 0) +
    " reaction(s). " + (o.retained || 0) +
    " in this browser's retained window, " +
    (o.outside || 0) + " outside it. " + scope];
  if (o.multi) {
    lines.push(o.multi + " message(s) carry more " +
      "than one kind of mark.");
  }
  var emojis = [];
  REACTION_EMOJIS.forEach(function (emoji) {
    var n = o.emojiCounts && o.emojiCounts[emoji];
    if (n) emojis.push(emoji + " ×" + n);
  });
  if (emojis.length) {
    lines.push("Reactions by emoji: " +
      emojis.join(", ") + ".");
  }
  if (o.gone) {
    lines.push(o.gone + " saved or pinned " +
      "message(s) were deleted or aged out; they " +
      "show no words and can be removed in their " +
      "own panel.");
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No mark matches that search or filter.");
  }
  return lines;
}
function marksRowLabel(row) {
  var names = { saved: "Saved", pinned: "Pinned",
    reaction: "Reaction" };
  var parts = [(names[row.kind] || row.kind) +
    (row.emoji ? " " + row.emoji : "")];
  parts.push(row.preview);
  if (row.deviceName) {
    parts.push((row.kind === "pinned"
      ? "pinned on " : row.kind === "reaction"
      ? "reacted on " : "saved on ") +
      row.deviceName);
  }
  if (row.when) parts.push(row.when);
  parts.push(row.retained
    ? "in this browser's retained window"
    : "outside this browser's retained window");
  return parts.join(" · ");
}
/* marks-overview:end */
/* conversation-overview:start — pure conversation
 * overview logic, identical in both UIs, node-tested
 * by extraction. One view over the shape of the
 * conversation in this browser's retained window:
 * reply threads, quoted replies and edited/deleted
 * messages. Before this, each lived in its own panel
 * with its own count, so nothing answered "how is
 * this conversation threaded, what quotes what, and
 * what was edited or deleted" in one place. Rows
 * rebuild only through the existing builders
 * (buildThreadsPanel, buildQuotedPanel,
 * buildEditedPanel), so forged, queued and
 * undelivered entries never list; words at/under a
 * this-browser clear floor stay hidden here too,
 * including a quoted parent under the floor, whose
 * snapshot words are not shown. Deleted rows stay
 * wordless; edited rows show current words only, and
 * both name their origin device from the presence
 * label.
 * The full thread, quoted and
 * edited views stay in each kind's own panel. */
function conversationKindFilter(raw) {
  return ["thread", "quoted", "edited", "deleted"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function conversationVisible(entry, floor) {
  if (!entry || typeof entry !== "object" ||
      entry.queued === true ||
      entry.undelivered === true) return false;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return false;
  var seq = (typeof entry.seq === "number" &&
    entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
  if (seq && floor && seq <= floor) return false;
  return true;
}
function conversationEntryId(entry) {
  return (entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id))
    ? entry.id : "";
}
function buildConversationOverview(entries, floor,
    query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = conversationKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var rows = [];
  var threadMessages = 0, partialThreads = 0;
  buildThreadsPanel(list, fl, "", tz, presenceRaw)
    .threads
    .forEach(function (item) {
      threadMessages += item.count || 0;
      var partial = !!(item.missing || item.cycle);
      if (partial) partialThreads += 1;
      rows.push({ kind: "thread",
        entryId: item.rootId, index: -1,
        count: item.count || 0, partial: partial,
        deviceName: (item.rootRole === "you" &&
            item.rootDeviceName)
          ? item.rootDeviceName
          : (item.latestRole === "you"
            ? (item.latestDeviceName || "") : ""),
        preview: threadItemLabel(item) });
    });
  var quotedInWindow = 0, quotedOutside = 0;
  buildQuotedPanel(list, "", "all", presenceRaw).items
    .forEach(function (row) {
      var entry = list[row.index];
      if (!conversationVisible(entry, fl) ||
          entry.deleted === true) return;
      var shown = row;
      if (row.parentState === "in-window" &&
          !conversationVisible(
            list[row.parentIndex], fl)) {
        shown = { index: row.index,
          sender: row.sender, preview: row.preview,
          attachments: row.attachments,
          quoteId: row.quoteId, quoteSender: "",
          quoteDeviceName: "",
          quotePreview: "a message outside this " +
            "window",
          parentIndex: -1, parentState: "outside",
          ts: row.ts };
      }
      if (shown.parentState === "in-window") {
        quotedInWindow += 1;
      } else {
        quotedOutside += 1;
      }
      var entryRole = entry.role === "user"
        ? "you" : entry.role;
      rows.push({ kind: "quoted",
        entryId: conversationEntryId(entry),
        index: row.index, quoteId: row.quoteId,
        parentIndex: shown.parentIndex,
        parentState: shown.parentState,
        deviceName: (entryRole === "you" &&
            entry.deleted !== true &&
            typeof deviceLabelFor === "function")
          ? deviceLabelFor(entry.sent_device,
              presenceRaw) : "",
        preview: quotedItemLabel(shown) });
    });
  buildEditedPanel(list, "", "all",
      presenceRaw).items
    .forEach(function (row) {
      var entry = list[row.index];
      if (!conversationVisible(entry, fl)) return;
      rows.push({ kind: row.kind,
        entryId: conversationEntryId(entry),
        index: row.index,
        deviceName: row.deviceName || "",
        preview: editedItemLabel(row) });
    });
  var counts = { thread: 0, quoted: 0,
    edited: 0, deleted: 0 };
  rows.forEach(function (row) {
    counts[row.kind] += 1;
  });
  var order = { thread: 0, quoted: 1,
    edited: 2, deleted: 3 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.partial ? "partial " : "") +
      (row.parentState || "")).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.thread + counts.quoted +
      counts.edited + counts.deleted,
    counts: counts,
    threadMessages: threadMessages,
    partialThreads: partialThreads,
    quotedInWindow: quotedInWindow,
    quotedOutside: quotedOutside,
    items: items, query: q, kind: kf };
}
function conversationOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Only this browser's retained window " +
    "is listed (synced entries included); older, " +
    "cleared or aged-out messages are not. Edited " +
    "rows show current words only — earlier wording " +
    "is not kept. Deleted rows keep no words. " +
    "Quoted words are the server-resolved snapshot " +
    "on each reply. The full thread, quoted and " +
    "edited views stay in each kind's own panel.";
  if (!o.total) {
    return ["Conversation — no threads, quoted " +
      "replies or edited/deleted messages in this " +
      "window yet. Reply to, quote or edit a " +
      "message and it will show up here. " + scope];
  }
  var lines = ["Conversation — " + o.total +
    " item(s) in this window: " + (c.thread || 0) +
    " thread(s) covering " +
    (o.threadMessages || 0) + " message(s), " +
    (c.quoted || 0) + " quoted repl" +
    ((c.quoted === 1) ? "y" : "ies") + " (" +
    (o.quotedInWindow || 0) +
    " quoting in this window, " +
    (o.quotedOutside || 0) + " not), " +
    (c.edited || 0) + " edited, " +
    (c.deleted || 0) + " deleted. " + scope];
  if (o.partialThreads) {
    lines.push(o.partialThreads +
      " thread(s) are partial — an earlier message " +
      "is deleted, unresolved or no longer in this " +
      "window, and its words are never invented.");
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No conversation item matches that search " +
        "or filter.");
  }
  return lines;
}
function conversationRowLabel(row) {
  var names = { thread: "Thread",
    quoted: "Quoted reply", edited: "Edited",
    deleted: "Deleted" };
  return (names[row.kind] || row.kind) + " · " +
    row.preview;
}
/* conversation-overview:end */
/* content-overview:start — pure content overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over the content carried
 * by this browser's retained window: links, code
 * snippets and media. Before this, each lived in
 * its own panel with its own count, so nothing
 * answered "what links, code and media are in
 * this conversation" in one place. Rows rebuild
 * only through the existing builders
 * (buildLinksPanel, buildCodePanel,
 * buildMediaGallery) over delivered entries only:
 * queued and undelivered sends never count here
 * (they live in Pending), forged roles and
 * deleted entries list nothing, words at/under a
 * this-browser clear floor stay hidden, only
 * http/https links list, inline code is not a
 * snippet, and media rows are descriptors only.
 * No server change; opening links, copying code
 * and playing/downloading media stay in each
 * kind's own panel. */
function contentKindFilter(raw) {
  return ["link", "code", "media"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildContentOverview(entries, floor,
    query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = contentKindFilter(kind);
  var delivered = (Array.isArray(entries)
    ? entries : []).filter(function (e) {
      return e && typeof e === "object" &&
        e.queued !== true && e.undelivered !== true;
    });
  var rows = [];
  var seenLinks = Object.create(null), distinctLinks = 0;
  buildLinksPanel(delivered, fl, "", tz,
    presenceRaw).items
    .forEach(function (item) {
      if (!seenLinks[item.href]) {
        seenLinks[item.href] = true;
        distinctLinks += 1;
      }
      rows.push({ kind: "link",
        entryId: item.entryId || "",
        deviceName: item.deviceName || "",
        preview: linkItemLabel(item),
        search: item.href + " " + item.label +
          " " + (item.deviceName || "") });
    });
  var codeLines = 0;
  buildCodePanel(delivered, fl, "", tz,
    presenceRaw).items
    .forEach(function (item) {
      codeLines += item.lines || 0;
      rows.push({ kind: "code",
        entryId: item.entryId || "",
        deviceName: item.deviceName || "",
        preview: codeItemLabel(item),
        search: item.lang + " " +
          String(item.code || "").slice(0, 2000) +
          " " + (item.deviceName || "") });
    });
  var gallery = buildMediaGallery(delivered, fl,
    "all", presenceRaw);
  var voice = 0;
  gallery.items.forEach(function (item) {
    if (item.voice === true) voice += 1;
    rows.push({ kind: "media",
      entryId: item.entryId || "",
      mediaKind: item.voice === true
        ? "voice" : item.kind,
      deviceName: item.deviceName || "",
      preview: galleryItemLabel(item),
      search: item.kind + " " +
        (item.caption || "") + " " +
        (item.name || "") + " " +
        (item.deviceName || "") });
  });
  var counts = { link: 0, code: 0, media: 0 };
  var seenEntries = Object.create(null), distinctMessages = 0;
  rows.forEach(function (row) {
    counts[row.kind] += 1;
    if (row.entryId) {
      if (!seenEntries[row.entryId]) {
        seenEntries[row.entryId] = true;
        distinctMessages += 1;
      }
    } else {
      distinctMessages += 1;
    }
  });
  var order = { link: 0, code: 1, media: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.mediaKind || "") + " " + row.search)
      .toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.link + counts.code +
      counts.media,
    counts: counts,
    mediaCounts: gallery.counts,
    voice: voice,
    codeLines: codeLines,
    distinctLinks: distinctLinks,
    distinctMessages: distinctMessages,
    items: items, query: q, kind: kf };
}
function contentOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var m = o.mediaCounts || {};
  var scope = "Only this browser's retained window " +
    "is listed (synced entries included); older, " +
    "cleared or aged-out messages are not. Queued " +
    "and undelivered sends are not counted here — " +
    "they live in Pending. Only http/https links " +
    "list; inline code is not a snippet; media " +
    "bytes past their server expiry answer expired " +
    "in words. Opening links, copying code and " +
    "playing or downloading media stay in each " +
    "kind's own panel.";
  if (!o.total) {
    return ["Content — no links, code snippets or " +
      "media in this window yet. Send or receive a " +
      "link, a fenced code block, a photo, voice " +
      "note, video or file and it will show up " +
      "here. " + scope];
  }
  var lines = ["Content — " + o.total +
    " item(s) across " + (o.distinctMessages || 0) +
    " message(s) in this window: " + (c.link || 0) +
    " link(s) (" + (o.distinctLinks || 0) +
    " distinct), " + (c.code || 0) +
    " code snippet(s) (" + (o.codeLines || 0) +
    " line(s)), " + (c.media || 0) + " media item(s) " +
    "(images " + (m.image || 0) + ", audio " +
    (m.audio || 0) + " including " + (o.voice || 0) +
    " voice, video " + (m.video || 0) +
    ", documents " + (m.document || 0) + "). " +
    scope];
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No content item matches that search " +
        "or filter.");
  }
  return lines;
}
function contentRowLabel(row) {
  var names = { link: "Link", code: "Code",
    media: "Media" };
  return (names[row.kind] || row.kind) + " · " +
    row.preview;
}
/* content-overview:end */
/* home-overview:start — pure home overview
 * logic, identical in both UIs, node-tested by
 * extraction. One home panel tying the existing
 * overviews together: pending, marks, activity,
 * attachments, conversation and content. Before
 * this, each overview had its own button and
 * count, so nothing answered "what needs
 * attention, what is marked, what happened today
 * and what is in this conversation" in one place.
 * Cards are built only from the existing overview
 * builders' counts and the validated origin-device
 * name already composed on each overview row — no
 * message words, previews, descriptors, raw device
 * tags or credentials are copied here, and the
 * next pending item is named by kind and time
 * only. Each card appends a bounded named-origins
 * breakdown so Home answers which of your devices
 * its items came from, and Home search matches the
 * device name. Panel counts overlap (one message can be
 * marked, carry an attachment and hold a link),
 * so they are never added into a grand total.
 * Scopes differ per card and are stated on each:
 * pending mixes Devon-held synced items with
 * this-browser-only sends, marks are synced, and
 * activity/attachments/conversation/content cover
 * only this browser's retained window. Opening a
 * card jumps to that overview; every action stays
 * in its own panel. No server change. */
function homeScopeFilter(raw) {
  return ["attention", "synced", "retained",
    "browser"].indexOf(raw) >= 0 ? raw : "all";
}
function homeCount(raw) {
  var n = (typeof raw === "number" &&
    isFinite(raw) && raw > 0) ? Math.floor(raw) : 0;
  return Math.min(n, 1000000);
}
function cleanHomeDeviceName(raw) {
  /* Same label grammar as presence/device naming:
   * bounded, never markup, address, URL, long digit
   * run or single long token. Home re-validates the
   * name already composed on each overview row, so
   * a claimed or junk label names none and the raw
   * random tag never enters a card. */
  if (typeof raw !== "string") return "";
  var label = raw;
  [9, 10, 13].forEach(function (code) {
    label = label.split(
      String.fromCharCode(code)).join(" ");
  });
  label = label.trim();
  while (label.indexOf("  ") !== -1)
    label = label.split("  ").join(" ");
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function homeDeviceBreakdown(part) {
  var items = (part && Array.isArray(part.items))
    ? part.items.slice(0, 10000) : [];
  var counts = Object.create(null), order = [];
  items.forEach(function (row) {
    var name = cleanHomeDeviceName(
      row && row.deviceName);
    if (!name) return;
    if (!counts[name]) order.push(name);
    counts[name] = (counts[name] || 0) + 1;
  });
  order.sort(function (a, b) {
    if (counts[b] !== counts[a])
      return counts[b] - counts[a];
    return a < b ? -1 : a > b ? 1 : 0;
  });
  var shown = order.slice(0, 4).map(function (name) {
    return { name: name, count: counts[name] };
  });
  if (!shown.length) return { devices: [], text: "" };
  var text = " · named origins in this overview: " +
    shown.map(function (d) {
      return d.name + " ×" + d.count;
    }).join(", ") +
    (order.length > shown.length
      ? ", +" + (order.length - shown.length) +
        " more device(s)" : "");
  return { devices: shown, text: text };
}
function buildHomeOverview(parts, query, scope) {
  var p = (parts && typeof parts === "object")
    ? parts : {};
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var sf = homeScopeFilter(scope);
  var pending = p.pending || {};
  var pc = pending.counts || {};
  var pScheduled = homeCount(pc.scheduled);
  var pReminder = homeCount(pc.reminder);
  var pQueued = homeCount(pc.queued);
  var pUndelivered = homeCount(pc.undelivered);
  var pTotal = pScheduled + pReminder + pQueued +
    pUndelivered;
  var pOverdue = Math.min(homeCount(pending.overdue),
    pScheduled + pReminder);
  var nextKind = pending.next &&
    ["scheduled", "reminder"].indexOf(
      pending.next.kind) >= 0 ? pending.next.kind : "";
  var nextWhen = nextKind
    ? String(pending.next.when || "").slice(0, 80)
      .split("").filter(function (ch) {
        var code = ch.charCodeAt(0);
        return code >= 32 && code !== 127;
      }).join("").trim()
    : "";
  var marks = p.marks || {};
  var mc = marks.counts || {};
  var mSaved = homeCount(mc.saved);
  var mPinned = homeCount(mc.pinned);
  var mReaction = homeCount(mc.reaction);
  var mTotal = mSaved + mPinned + mReaction;
  var activity = p.activity || {};
  var buckets = activity.buckets || {};
  function bucket(name) {
    var b = buckets[name] || {};
    return { total: homeCount(b.total),
      you: homeCount(b.you),
      devon: homeCount(b.devon) };
  }
  var today = bucket("today");
  var yesterday = bucket("yesterday");
  var aTotal = today.total + yesterday.total +
    bucket("earlier").total + bucket("future").total +
    bucket("notime").total;
  var attach = p.attachments || {};
  var ac = attach.counts || {};
  var aImage = homeCount(ac.image);
  var aAudio = homeCount(ac.audio);
  var aVideo = homeCount(ac.video);
  var aDocument = homeCount(ac.document);
  var attTotal = aImage + aAudio + aVideo + aDocument;
  var attVoice = Math.min(homeCount(attach.voice),
    aAudio);
  var conv = p.conversation || {};
  var cc = conv.counts || {};
  var cThread = homeCount(cc.thread);
  var cQuoted = homeCount(cc.quoted);
  var cEdited = homeCount(cc.edited);
  var cDeleted = homeCount(cc.deleted);
  var convTotal = cThread + cQuoted + cEdited +
    cDeleted;
  var content = p.content || {};
  var xc = content.counts || {};
  var xLink = homeCount(xc.link);
  var xCode = homeCount(xc.code);
  var xMedia = homeCount(xc.media);
  var contentTotal = xLink + xCode + xMedia;
  var attention = pOverdue + pQueued + pUndelivered;
  var cards = [
    { key: "pending", title: "Pending",
      count: pTotal, scopes: ["synced", "browser"],
      scope: "Scheduled messages and reminders are " +
        "held by Devon and synced; queued and " +
        "undelivered sends live in this browser only.",
      detail: pScheduled + " scheduled · " +
        pReminder + " reminder(s) · " + pQueued +
        " queued · " + pUndelivered +
        " undelivered" +
        (pOverdue ? " · " + pOverdue +
          " due or overdue" : "") +
        (nextKind ? " · next " +
          (nextKind === "scheduled"
            ? "scheduled message" : "reminder") +
          (nextWhen ? " " + nextWhen : "") : ""),
      attention: attention > 0 },
    { key: "marks", title: "Marks", count: mTotal,
      scopes: ["synced"],
      scope: "Saved, pinned and reacted marks are " +
        "held by Devon and synced to every device.",
      detail: mSaved + " saved · " + mPinned +
        " pinned · " + mReaction +
        " reaction(s) across " +
        Math.min(homeCount(marks.distinct), mTotal) +
        " distinct message(s) · " +
        Math.min(homeCount(marks.retained), mTotal) +
        " in this window, " +
        Math.min(homeCount(marks.outside), mTotal) +
        " outside it",
      attention: false },
    { key: "activity", title: "Activity",
      count: today.total, scopes: ["retained"],
      scope: "Only this browser's retained window " +
        "is counted; older, cleared or aged-out " +
        "messages are not.",
      detail: today.total + " today (" + today.you +
        " yours, " + today.devon + " Devon's) · " +
        yesterday.total + " yesterday · " + aTotal +
        " retained in all" +
        ((homeCount(activity.queued) ||
          homeCount(activity.undelivered))
          ? " · " + homeCount(activity.queued) +
            " queued and " +
            homeCount(activity.undelivered) +
            " undelivered counted separately"
          : ""),
      attention: false },
    { key: "attachments", title: "Attachments",
      count: attTotal, scopes: ["retained"],
      scope: "Delivered attachments in this " +
        "browser's retained window only; bytes past " +
        "their server expiry answer expired in " +
        "words in the kind panels.",
      detail: aImage + " image(s) · " + aAudio +
        " audio including " + attVoice + " voice · " +
        aVideo + " video(s) · " + aDocument +
        " document(s) across " +
        Math.min(homeCount(attach.messages),
          attTotal) + " message(s)" +
        ((homeCount(attach.queued) ||
          homeCount(attach.undelivered))
          ? " · " + homeCount(attach.queued) +
            " queued and " +
            homeCount(attach.undelivered) +
            " undelivered not in the delivered total"
          : ""),
      attention: false },
    { key: "conversation", title: "Conversation",
      count: convTotal, scopes: ["retained"],
      scope: "Threads, quoted replies and " +
        "edited/deleted messages in this browser's " +
        "retained window only.",
      detail: cThread + " thread(s) covering " +
        homeCount(conv.threadMessages) +
        " message(s) · " + cQuoted +
        " quoted repl" + (cQuoted === 1 ? "y" : "ies") +
        " · " + cEdited + " edited · " + cDeleted +
        " deleted" +
        (homeCount(conv.partialThreads)
          ? " · " + homeCount(conv.partialThreads) +
            " partial thread(s)" : ""),
      attention: false },
    { key: "content", title: "Content",
      count: contentTotal, scopes: ["retained"],
      scope: "Links, code snippets and media in " +
        "this browser's retained window only; " +
        "queued and undelivered sends live in " +
        "Pending.",
      detail: xLink + " link(s) (" +
        Math.min(homeCount(content.distinctLinks),
          xLink) + " distinct) · " + xCode +
        " code snippet(s) (" +
        homeCount(content.codeLines) +
        " line(s)) · " + xMedia +
        " media item(s) across " +
        Math.min(homeCount(content.distinctMessages),
          contentTotal) + " message(s)",
      attention: false }
  ];
  var homePartsByKey = { pending: pending,
    marks: marks, activity: activity,
    attachments: attach, conversation: conv,
    content: content };
  cards.forEach(function (card) {
    var breakdown = homeDeviceBreakdown(
      homePartsByKey[card.key]);
    card.devices = breakdown.devices;
    card.detail += breakdown.text;
  });
  var items = cards.filter(function (card) {
    if (sf === "attention" && !card.attention) {
      return false;
    }
    if (sf !== "all" && sf !== "attention" &&
        card.scopes.indexOf(sf) < 0) return false;
    if (!q) return true;
    var hay = (card.title + " " + card.detail + " " +
      card.scope).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  return { attention: attention, cards: cards,
    items: items, query: q, scope: sf };
}
function homeOverviewLines(ov) {
  var o = ov || {};
  var scope = "Each card opens its own overview, " +
    "where every action stays. Counts overlap — " +
    "one message can be marked, carry an " +
    "attachment and hold a link — so they are " +
    "never added into a grand total. Scopes " +
    "differ per card and are stated on each.";
  var lines = [];
  if (o.attention) {
    lines.push("Home — " + o.attention +
      " item(s) need attention: due or overdue " +
      "timed items, queued sends and undelivered " +
      "sends. " + scope);
  } else {
    lines.push("Home — nothing needs attention " +
      "right now. " + scope);
  }
  if ((o.query || o.scope !== "all")) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " card(s)."
      : "No home card matches that search " +
        "or filter.");
  }
  return lines;
}
function homeCardLabel(card) {
  return card.title + " (" + card.count + ") · " +
    card.detail + " — " + card.scope;
}
/* home-overview:end */
/* transcript-export:start — pure export logic, node-tested by
 * extraction. Export covers only the retained transcript window
 * kept in this browser (synced entries from other devices
 * included); the header says so, so an export never claims to
 * be Devon's memory or the full history. Every entry is rebuilt
 * from safe fields only: attachment descriptors (id/kind/name/
 * caption/mime/voice), never bytes, server paths or credentials;
 * deleted entries export wordless; quote (with its thread
 * parent id)/pin/saved/reminder/reaction/edit/undelivered/
 * queued state rides along. Saved and reminder snapshots are
 * rebuilt by their cleaners (smuggled fields dropped, deleted
 * or aged-out targets wordless) and respect the clear floor. */
function cleanExportDeviceName(raw) {
  /* Same label grammar as presence/device naming:
   * bounded, never markup, address, URL, long digit
   * run or single long token. Import re-validates
   * with this, so a forged file cannot smuggle a
   * claimed name past the preview. */
  if (typeof raw !== "string") return "";
  var label = raw;
  [9, 10, 13].forEach(function (code) {
    label = label.split(
      String.fromCharCode(code)).join(" ");
  });
  label = label.trim();
  while (label.indexOf("  ") !== -1)
    label = label.split("  ").join(" ");
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function exportDeviceName(device, presenceRaw) {
  /* Only the random tag already on the entry is
   * read; the owner-chosen label already synced
   * with presence is composed from it. Claimed
   * names never ride, junk tags/labels name none,
   * and the raw tag itself never enters the file. */
  return (typeof deviceLabelFor === "function")
    ? cleanExportDeviceName(
        deviceLabelFor(device, presenceRaw)) : "";
}
function exportTs(raw) {
  return (typeof raw === "number" && isFinite(raw) &&
    raw > 0 && raw < 4102444800) ? raw : 0;
}
function exportAttachment(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var kind = ["image", "audio", "video", "document"]
    .indexOf(raw.kind) >= 0 ? raw.kind : "document";
  var cap = String(raw.caption || "");
  var out = { id: raw.id, kind: kind,
    name: String(raw.name || "file").slice(0, 200),
    caption: cap.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, ""),
    mime: String(raw.mime || "").slice(0, 100) };
  /* A cut caption is named, never presented whole; a
   * claimed flag under the cap strips, exact cap with
   * the flag (persisted cut) keeps it. */
  if (cap.length > 2000 ||
      (cap.length === 2000 &&
       raw.caption_truncated === true)) {
    out.caption_truncated = true;
  }
  if (raw.voice === true && kind === "audio") out.voice = true;
  return out;
}
function repairEditedCaption(entry, list) {
  /* The first attachment's caption mirrors the message
   * words on send, so an edit rewrites it from the
   * edited text; edited-out words must not live on in
   * the descriptor (lightbox, panels, search, export).
   * Other attachments never carried the words and stay
   * untouched; Devon captions are their own. */
  if (!entry || entry.edited !== true ||
      !list || !list.length) return list;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you") return list;
  var text = typeof entry.text === "string"
    ? entry.text : "";
  var first = list[0];
  var label = "[" + first.kind + ": " + first.name + "]";
  if (text === label) text = "";
  else if (text.length > label.length &&
      text.slice(text.length - label.length - 1) ===
        " " + label) {
    text = text.slice(0, text.length - label.length - 1);
  }
  first.caption = text.slice(0, 2000).replace(/[\\uD800-\\uDBFF]$/, "");
  if (text.length > 2000) {
    first.caption_truncated = true;
  } else {
    delete first.caption_truncated;
  }
  return list;
}
function entryAttachmentList(entry) {
  var list = [], seen = Object.create(null);
  (entry && Array.isArray(entry.attachments)
    ? entry.attachments.slice(0, 10) : [])
    .forEach(function (m) {
      var d = exportAttachment(m);
      if (d && !seen[d.id]) {
        seen[d.id] = true; list.push(d);
      }
    });
  if (!list.length && entry) {
    var single = exportAttachment(entry.media);
    if (single) list = [single];
  }
  return repairEditedCaption(entry, list);
}
function buildTranscriptExport(entries, pins, reactions, floor,
    exportedAt, saved, reminders, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var shownPins = visiblePins(pins, fl);
  var pinnedIds = Object.create(null);
  shownPins.forEach(function (p) { pinnedIds[p.id] = true; });
  var shownReactions = visibleReactions(reactions, fl);
  var shownSaved = visibleSaved(saved, fl);
  var savedIds = Object.create(null);
  shownSaved.forEach(function (p) { savedIds[p.id] = true; });
  var shownReminders = visibleReminders(reminders, fl);
  var remindersById = Object.create(null);
  shownReminders.forEach(function (r) {
    if (!remindersById[r.id]) remindersById[r.id] = [];
    remindersById[r.id].push(r);
  });
  function exportMark(item, field) {
    var copy = {};
    Object.keys(item).forEach(function (k) {
      if (k !== "device") copy[k] = item[k];
    });
    var name = exportDeviceName(item.device,
      presenceRaw);
    if (name) copy[field] = name;
    return copy;
  }
  var exportPins = shownPins.map(function (p) {
    return exportMark(p, "pinned_on");
  });
  var exportSaved = shownSaved.map(function (p) {
    return exportMark(p, "saved_on");
  });
  var exportReminders = shownReminders.map(
    function (r) {
      return exportMark(r, "set_on");
    });
  var out = [];
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    /* Words cleared from this browser (at/under the local
     * floor) never export from a stale in-memory copy. */
    if (seq && fl && seq <= fl) return;
    var item = { role: role };
    if (typeof e.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) item.id = e.id;
    if (seq) item.seq = seq;
    var ts = exportTs(e.ts);
    if (ts) {
      item.ts = ts;
      item.timestamp = new Date(ts * 1000).toISOString();
    }
    var quote = cleanQuote(e.quote);
    if (quote && quote.id !== item.id) {
      item.reply_to = quote.id;
    }
    if (e.deleted === true) {
      item.deleted = true;
      item.text = "";
      if (item.id && pinnedIds[item.id]) item.pinned = true;
      if (item.id && savedIds[item.id]) item.saved = true;
      out.push(item);
      return;
    }
    item.text = typeof e.text === "string"
      ? e.text.slice(0, 20000).replace(/[\\uD800-\\uDBFF]$/, "") : "";
    if (e.edited === true) item.edited = true;
    if (e.text_truncated === true &&
        e.queued !== true &&
        e.undelivered !== true) {
      item.text_truncated = true;
    }
    if (e.undelivered === true) item.undelivered = true;
    if (e.queued === true) item.queued = true;
    if (role === "you" && e.queued !== true &&
        e.undelivered !== true) {
      var sentOn = exportDeviceName(e.sent_device,
        presenceRaw);
      if (sentOn) item.sent_on = sentOn;
    }
    if (quote && quote.id !== item.id) {
      var exportedQuote = { id: quote.id };
      if (quote.unresolved) exportedQuote.unresolved = true;
      else if (quote.deleted) exportedQuote.deleted = true;
      else {
        exportedQuote.role = quote.role;
        exportedQuote.text = quote.text;
        if (quote.text_truncated) {
          exportedQuote.text_truncated = true;
        }
        if (quote.edited) exportedQuote.edited = true;
        if (quote.role === "you") {
          var quoteSentOn = exportDeviceName(
            quote.device, presenceRaw);
          if (quoteSentOn)
            exportedQuote.sent_on = quoteSentOn;
        }
      }
      item.quote = exportedQuote;
    }
    var list = entryAttachmentList(e);
    if (list.length) item.attachments = list;
    if (item.id && pinnedIds[item.id]) item.pinned = true;
    if (item.id && savedIds[item.id]) item.saved = true;
    if (item.id && remindersById[item.id]) {
      item.reminders = remindersById[item.id].map(
        function (r) {
          return { reminder_id: r.reminder_id,
            remind_at: r.remind_at,
            remind_at_iso: new Date(
              r.remind_at * 1000).toISOString() };
        });
    }
    if (item.id) {
      var emoji = reactionFor(shownReactions, item.id);
      if (emoji) item.reaction = emoji;
    }
    out.push(item);
  });
  var at = (typeof exportedAt === "string" &&
    /^\d{4}-\d{2}-\d{2}T/.test(exportedAt)) ? exportedAt : "";
  return {
    kind: "devon-transcript-export",
    version: 2,
    exported_at: at,
    window: {
      entries: out.length,
      note: "This export covers only the " + out.length +
        " message(s) kept in this browser's retained " +
        "transcript window (synced entries from other " +
        "devices included). Older, cleared or aged-out " +
        "messages are not included, and this is not " +
        "Devon's memory. Attachment bytes are not " +
        "included — descriptors only (name, kind, mime, " +
        "caption). Deleted messages export wordless. " +
        "Your messages name the device they were " +
        "sent on where known; raw device tags are " +
        "never included."
    },
    entries: out,
    pins: exportPins,
    saved: exportSaved,
    reminders: exportReminders
  };
}
function exportInline(raw) {
  return String(raw === undefined || raw === null ? "" : raw)
    .replace(/[\\r\\n`]+/g, " ").slice(0, 200);
}
function transcriptExportMarkdown(exp) {
  var lines = ["# Devon transcript export", ""];
  if (exp.exported_at) {
    lines.push("Exported: " + exp.exported_at, "");
  }
  lines.push("> " + exp.window.note, "");
  if (!exp.entries.length) {
    lines.push("_No messages in the retained window._", "");
  }
  exp.entries.forEach(function (e) {
    var who = e.role === "devon" ? "Devon" : "You";
    var head = "## " + who;
    if (e.timestamp) head += " — " + e.timestamp;
    var marks = [];
    if (e.pinned) marks.push("pinned");
    if (e.saved) marks.push("saved");
    (e.reminders || []).forEach(function (r) {
      marks.push("reminder " + r.remind_at_iso);
    });
    if (e.reaction) marks.push("reaction " + e.reaction);
    if (e.edited) marks.push("edited");
    if (e.text_truncated === true && !e.deleted &&
        !e.queued && !e.undelivered) {
      marks.push("first 20000 characters kept");
    }
    if (e.undelivered) marks.push("undelivered");
    if (e.queued) marks.push("queued");
    var sentOn = (e.role !== "devon" && !e.deleted &&
        !e.queued && !e.undelivered)
      ? cleanExportDeviceName(e.sent_on) : "";
    if (sentOn) marks.push("sent on " + sentOn);
    if (marks.length) head += " (" + marks.join(", ") + ")";
    lines.push(head, "");
    if (e.deleted) {
      lines.push("_This message was deleted._", "");
      return;
    }
    if (e.reply_to) {
      lines.push("Reply to: `" + exportInline(e.reply_to) +
        "`", "");
    }
    if (e.quote) {
      var q = e.quote;
      if (q.deleted) {
        lines.push("> Replying to a message that was deleted.",
          "");
      } else if (q.unresolved) {
        lines.push("> Replying to a message that is no " +
          "longer in the synced transcript.", "");
      } else {
        var qwho = q.role === "devon" ? "Devon" : "you";
        String(q.text || "").split("\\n").forEach(function (ln) {
          lines.push("> " + ln);
        });
        var qSentOn = q.role !== "devon"
          ? cleanExportDeviceName(q.sent_on) : "";
        lines.push("> — " + qwho +
          (qSentOn ? " (sent on " + qSentOn + ")" : "") +
          (q.edited ? " (edited)" : "") +
          (q.text_truncated ? " (first 1000 characters kept)" : ""), "");
      }
    }
    if (e.text) lines.push(e.text, "");
    (e.attachments || []).forEach(function (a) {
      var line = "- Attachment: `" + exportInline(a.name) +
        "` (" + a.kind +
        (a.mime ? ", " + exportInline(a.mime) : "") +
        (a.voice ? ", voice note" : "") + ")";
      lines.push(line);
      if (a.caption) {
        lines.push("  Caption: " + a.caption +
          (a.caption_truncated
            ? " (first 2000 characters kept)" : ""));
      }
    });
    if ((e.attachments || []).length) lines.push("");
    if (!e.text && !(e.attachments || []).length) {
      lines.push("_(no text)_", "");
    }
  });
  if (exp.pins && exp.pins.length) {
    lines.push("## Pinned messages", "");
    exp.pins.forEach(function (p) {
      var pinnedOn = cleanExportDeviceName(
        p.pinned_on);
      lines.push("- " + pinLabel(p) +
        (pinnedOn ? " · pinned on " + pinnedOn
          : ""));
    });
    lines.push("");
  }
  if (exp.saved && exp.saved.length) {
    lines.push("## Saved messages", "");
    exp.saved.forEach(function (p) {
      var savedOn = cleanExportDeviceName(p.saved_on);
      lines.push("- " + savedLabel(p) +
        (savedOn ? " · saved on " + savedOn
          : ""));
    });
    lines.push("");
  }
  if (exp.reminders && exp.reminders.length) {
    lines.push("## Reminders", "");
    exp.reminders.forEach(function (r) {
      var when = new Date(r.remind_at * 1000).toISOString();
      var label = r.deleted
        ? "message was deleted"
        : r.unavailable
          ? "message is no longer in the synced transcript"
          : (r.role === "devon" ? "Devon" : "you") + ": " +
            exportInline(r.text || r.attachment_name ||
              "(no text)") +
            (r.edited ? " (edited)" : "");
      var setOn = cleanExportDeviceName(r.set_on);
      lines.push("- " + when + " · " + label +
        (setOn ? " · set on " + setOn : "") +
        " (entry `" + exportInline(r.id) + "`)");
    });
    lines.push("");
  }
  return lines.join("\\n");
}
function transcriptExportFilename(ext, exportedAt) {
  var day = (typeof exportedAt === "string" &&
    /^\d{4}-\d{2}-\d{2}/.test(exportedAt))
    ? exportedAt.slice(0, 10) : "undated";
  return "devon-transcript-" + day + "." +
    (ext === "json" ? "json" : "md");
}
/* transcript-export:end */
/* import-preview:start — pure import-preview logic, node-tested
 * by extraction, identical in both UIs. An exported transcript
 * JSON (version 1 or 2) opens as a READ-ONLY preview: it never
 * merges into the live transcript, never sends, and never
 * touches Devon. Every entry is rebuilt from safe fields only
 * (smuggled tokens/paths/bytes dropped, deleted wordless,
 * forged roles refused); counts, date range and
 * saved/pinned/reminder marks are computed from the cleaned
 * copy, and search runs over that copy only. */
function importId(raw) {
  return (typeof raw === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(raw)) ? raw : "";
}
function cleanImportEntry(raw, pinnedIds, savedIds) {
  if (!raw || typeof raw !== "object") return null;
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  var item = { role: role };
  var id = importId(raw.id);
  if (id) item.id = id;
  if (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991) {
    item.seq = Math.floor(raw.seq);
  }
  var ts = exportTs(raw.ts);
  if (ts) {
    item.ts = ts;
    item.timestamp = new Date(ts * 1000).toISOString();
  }
  var replyTo = importId(raw.reply_to);
  if (replyTo && replyTo !== id) item.reply_to = replyTo;
  if (raw.deleted === true) {
    item.deleted = true;
    item.text = "";
  } else {
    item.text = typeof raw.text === "string"
      ? raw.text.slice(0, 20000).replace(/[\\uD800-\\uDBFF]$/, "") : "";
    if (raw.edited === true) item.edited = true;
    if ((raw.text_truncated === true ||
        (typeof raw.text === "string" &&
         raw.text.length > 20000)) &&
        raw.queued !== true &&
        raw.undelivered !== true) {
      item.text_truncated = true;
    }
    if (raw.undelivered === true) item.undelivered = true;
    if (raw.queued === true) item.queued = true;
    if (role === "you" && raw.queued !== true &&
        raw.undelivered !== true) {
      var sentOn = cleanExportDeviceName(raw.sent_on);
      if (sentOn) item.sent_on = sentOn;
    }
    var quote = cleanQuote(raw.quote);
    if (quote && quote.id !== id) {
      if (quote.role === "you" && raw.quote) {
        var quoteSentOn = cleanExportDeviceName(
          raw.quote.sent_on);
        if (quoteSentOn) quote.sent_on = quoteSentOn;
      }
      item.quote = quote;
      if (!item.reply_to) item.reply_to = quote.id;
    }
    var list = entryAttachmentList(raw);
    if (list.length) item.attachments = list;
    if (typeof raw.reaction === "string" &&
        raw.reaction.length <= 8 &&
        !/[<>&]/.test(raw.reaction)) {
      item.reaction = raw.reaction;
    }
    var rems = [];
    (Array.isArray(raw.reminders)
      ? raw.reminders.slice(0, 10) : [])
      .forEach(function (r) {
        if (!r || typeof r !== "object") return;
        var rid = importId(r.reminder_id);
        var at = exportTs(r.remind_at);
        if (rid && at) {
          rems.push({ reminder_id: rid, remind_at: at,
            remind_at_iso: new Date(at * 1000).toISOString() });
        }
      });
    if (rems.length) item.reminders = rems;
  }
  if (raw.pinned === true || (id && pinnedIds[id])) {
    item.pinned = true;
  }
  if (raw.saved === true || (id && savedIds[id])) {
    item.saved = true;
  }
  return item;
}
function parseTranscriptImport(rawText) {
  function fail(error) {
    return { ok: false, error: error, preview: null };
  }
  if (typeof rawText !== "string" || !rawText.trim()) {
    return fail("That file is empty — choose a Devon " +
      "transcript export JSON file.");
  }
  if (rawText.length > 10000000) {
    return fail("That file is over 10 MB — too large " +
      "for a transcript export preview.");
  }
  var data;
  try { data = JSON.parse(rawText); } catch (e) {
    return fail("That file is not valid JSON — export " +
      "JSON from Devon first, then preview that file.");
  }
  if (!data || typeof data !== "object" ||
      data.kind !== "devon-transcript-export") {
    return fail("That JSON is not a Devon transcript " +
      "export (its kind is not devon-transcript-export).");
  }
  if (data.version !== 1 && data.version !== 2) {
    return fail("Unsupported export version " +
      String(data.version).slice(0, 20) +
      " — this preview reads version 1 and 2 exports.");
  }
  if (!Array.isArray(data.entries)) {
    return fail("That export has no entries list — " +
      "nothing to preview.");
  }
  var pins = cleanPins(data.pins);
  var saved = cleanSaved(data.saved);
  var reminders = cleanReminders(data.reminders);
  function importMarks(cleaned, rawList, key, field) {
    return cleaned.map(function (item) {
      var copy = {};
      Object.keys(item).forEach(function (k) {
        if (k !== "device") copy[k] = item[k];
      });
      (Array.isArray(rawList) ? rawList : [])
        .forEach(function (raw) {
          if (raw && raw[key] === item[key]) {
            var name = cleanExportDeviceName(
              raw[field]);
            if (name) copy[field] = name;
          }
        });
      return copy;
    });
  }
  pins = importMarks(pins, data.pins, "id",
    "pinned_on");
  saved = importMarks(saved, data.saved, "id",
    "saved_on");
  reminders = importMarks(reminders, data.reminders,
    "reminder_id", "set_on");
  var pinnedIds = Object.create(null),
      savedIds = Object.create(null);
  pins.forEach(function (p) { pinnedIds[p.id] = true; });
  saved.forEach(function (p) { savedIds[p.id] = true; });
  var entries = [], dropped = 0;
  data.entries.slice(0, 5000).forEach(function (raw) {
    var item = cleanImportEntry(raw, pinnedIds, savedIds);
    if (item) entries.push(item); else dropped++;
  });
  if (data.entries.length > 5000) {
    dropped += data.entries.length - 5000;
  }
  var summary = { total: entries.length, you: 0, devon: 0,
    deleted: 0, edited: 0, attachments: 0, pinned: 0,
    saved: 0, reminders: reminders.length, dropped: dropped,
    from: "", to: "" };
  var minTs = 0, maxTs = 0;
  entries.forEach(function (e) {
    summary[e.role]++;
    if (e.deleted) summary.deleted++;
    if (e.edited) summary.edited++;
    summary.attachments += (e.attachments || []).length;
    if (e.pinned) summary.pinned++;
    if (e.saved) summary.saved++;
    if (e.ts && (!minTs || e.ts < minTs)) minTs = e.ts;
    if (e.ts && e.ts > maxTs) maxTs = e.ts;
  });
  if (minTs) {
    summary.from = new Date(minTs * 1000).toISOString();
    summary.to = new Date(maxTs * 1000).toISOString();
  }
  var exportedAt = (typeof data.exported_at === "string" &&
    /^\d{4}-\d{2}-\d{2}T/.test(data.exported_at))
    ? data.exported_at.slice(0, 40) : "";
  return { ok: true, error: "", preview: {
    version: data.version, exported_at: exportedAt,
    entries: entries, pins: pins, saved: saved,
    reminders: reminders, summary: summary } };
}
function searchImportPreview(preview, query) {
  var entries = (preview && Array.isArray(preview.entries))
    ? preview.entries : [];
  var q = String(query || "").trim().toLowerCase();
  var out = [];
  entries.forEach(function (e, i) {
    if (!q) { out.push(i); return; }
    var hay = [e.text || ""];
    if (e.sent_on) {
      hay.push(e.sent_on, "sent on " + e.sent_on);
    }
    if (e.quote && e.quote.sent_on) {
      hay.push(e.quote.sent_on,
        "sent on " + e.quote.sent_on);
    }
    (e.attachments || []).forEach(function (a) {
      hay.push(a.name || "", a.caption || "");
    });
    if (hay.join("\\n").toLowerCase().indexOf(q) >= 0) {
      out.push(i);
    }
  });
  return out;
}
function importPreviewSummaryLine(preview) {
  var s = preview.summary;
  var parts = [s.total + " message(s): " + s.you +
    " from you, " + s.devon + " from Devon"];
  if (s.from) {
    parts.push(s.from.slice(0, 10) + " to " + s.to.slice(0, 10));
  } else { parts.push("no recorded times"); }
  if (s.pinned) parts.push(s.pinned + " pinned");
  if (s.saved) parts.push(s.saved + " saved");
  if (s.reminders) parts.push(s.reminders + " reminder(s)");
  if (s.attachments) {
    parts.push(s.attachments + " attachment descriptor(s)");
  }
  if (s.deleted) parts.push(s.deleted + " deleted");
  if (s.dropped) {
    parts.push(s.dropped + " entr(ies) refused as " +
      "forged or over the preview cap");
  }
  return "Read-only preview of export version " +
    preview.version + " — " + parts.join(" · ") +
    ". Nothing was merged into this chat or sent.";
}
function importPreviewLabel(entry) {
  var who = entry.role === "devon" ? "Devon" : "You";
  var head = who;
  if (entry.timestamp) head += " — " + entry.timestamp;
  var marks = [];
  if (entry.pinned) marks.push("pinned");
  if (entry.saved) marks.push("saved");
  (entry.reminders || []).forEach(function (r) {
    marks.push("reminder " + r.remind_at_iso);
  });
  if (entry.reaction) marks.push("reaction " + entry.reaction);
  if (entry.edited) marks.push("edited");
  var sentOn = (entry.role !== "devon" &&
      !entry.deleted && !entry.queued &&
      !entry.undelivered)
    ? cleanExportDeviceName(entry.sent_on) : "";
  if (sentOn) marks.push("sent on " + sentOn);
  if (marks.length) head += " (" + marks.join(", ") + ")";
  if (entry.deleted) return head + ": (deleted message)";
  var body = String(entry.text || "").slice(0, 500);
  var names = (entry.attachments || []).map(function (a) {
    return "[" + a.kind + ": " + a.name + "]";
  }).join(" ");
  var tail = [body, names].filter(Boolean).join(" ");
  return head + ": " + (tail || "(no text)");
}
/* import-preview:end */
/* transcript-stats:start — pure stats logic, node-tested by
 * extraction, identical in both UIs. Counts cover only the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out messages are not
 * counted and this is not Devon's memory. Words at/under the
 * clear floor never count from a stale copy; forged roles are
 * dropped; deleted entries count as deleted only (their media
 * and words never count); saved/pinned/reminder/reaction marks
 * count only when their entry is in the window, with marks
 * outside it named separately. Days use the chat timezone the
 * server reports, else this browser's, and the panel says
 * which; entries with no recorded time are named, never
 * assigned a day. */
function buildTranscriptStats(entries, pins, reactions, floor,
    tz, saved, reminders, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var stats = { total: 0, you: 0, devon: 0, deleted: 0,
    edited: 0, queued: 0, undelivered: 0, replies: 0,
    characters: 0, attachments: 0, voice: 0,
    media: { image: 0, audio: 0, video: 0, document: 0 },
    saved: 0, savedOutside: 0, pinned: 0, pinnedOutside: 0,
    reminders: 0, remindersOutside: 0, reactions: 0,
    reactionsOutside: 0, reactionKinds: Object.create(null),
    sentDevices: [],
    daysActive: 0, firstDay: "", lastDay: "",
    busiestDay: "", busiestCount: 0, noTime: 0,
    zone: stampZone(tz), serverZone: !!cleanTimezone(tz) };
  var ids = Object.create(null), days = {};
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    stats.total += 1;
    stats[role] += 1;
    if (typeof e.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ids[e.id] = true;
    var parts = stampParts(e.ts, tz);
    if (parts) {
      days[parts.day] = (days[parts.day] || 0) + 1;
      if (!stats.firstDay || parts.day < stats.firstDay) {
        stats.firstDay = parts.day;
      }
      if (parts.day > stats.lastDay) stats.lastDay = parts.day;
    } else {
      stats.noTime += 1;
    }
    if (e.deleted === true) { stats.deleted += 1; return; }
    if (e.edited === true) stats.edited += 1;
    if (e.queued === true) stats.queued += 1;
    if (e.undelivered === true) stats.undelivered += 1;
    if (role === "you" && e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function") {
      var sentName = deviceLabelFor(e.sent_device,
        presenceRaw);
      if (sentName) {
        var known = null;
        stats.sentDevices.forEach(function (d) {
          if (d.name === sentName) known = d;
        });
        if (known) known.count += 1;
        else if (stats.sentDevices.length < 12) {
          stats.sentDevices.push(
            { name: sentName, count: 1 });
        }
      }
    }
    var quote = cleanQuote(e.quote);
    if (quote && quote.id !== e.id) stats.replies += 1;
    if (typeof e.text === "string") {
      stats.characters += Math.min(e.text.length, 20000);
    }
    var list = entryAttachmentList(e);
    list.forEach(function (d) {
      stats.attachments += 1;
      stats.media[d.kind] += 1;
      if (d.voice === true) stats.voice += 1;
    });
  });
  Object.keys(days).sort().forEach(function (day) {
    stats.daysActive += 1;
    if (days[day] > stats.busiestCount) {
      stats.busiestDay = day;
      stats.busiestCount = days[day];
    }
  });
  visibleSaved(saved, fl).forEach(function (p) {
    if (ids[p.id]) stats.saved += 1;
    else stats.savedOutside += 1;
  });
  visiblePins(pins, fl).forEach(function (p) {
    if (ids[p.id]) stats.pinned += 1;
    else stats.pinnedOutside += 1;
  });
  visibleReminders(reminders, fl).forEach(function (r) {
    if (ids[r.id]) stats.reminders += 1;
    else stats.remindersOutside += 1;
  });
  visibleReactions(reactions, fl).forEach(function (r) {
    if (ids[r.id]) {
      stats.reactions += 1;
      stats.reactionKinds[r.emoji] =
        (stats.reactionKinds[r.emoji] || 0) + 1;
    } else {
      stats.reactionsOutside += 1;
    }
  });
  return stats;
}
function statsOutside(n) {
  return n ? " (" + n + " more outside the retained window)"
    : "";
}
function transcriptStatsLines(stats) {
  var s = stats || {};
  var lines = ["Retained window only: " + (s.total || 0) +
    " message(s) kept in this browser (synced entries " +
    "included). Older, cleared or aged-out messages are " +
    "not counted, and this is not Devon's memory."];
  if (!s.total) {
    lines.push("Nothing to count yet — send Devon a message " +
      "and the stats will fill in.");
    return lines;
  }
  lines.push("You: " + s.you + " · Devon: " + s.devon +
    " · " + s.characters + " character(s) of text");
  var devices = (Array.isArray(s.sentDevices)
    ? s.sentDevices : []).filter(function (d) {
      return d && typeof d.name === "string" &&
        d.name && d.name.length <= 24 &&
        typeof d.count === "number" && d.count > 0;
    }).slice(0, 12).sort(function (a, b) {
      return b.count - a.count ||
        (a.name < b.name ? -1 : 1);
    });
  if (devices.length) {
    lines.push("Your delivered messages sent on " +
      devices.map(function (d) {
        return d.name + " ×" +
          Math.floor(d.count);
      }).join(", ") + ".");
  }
  lines.push("Attachments: " + s.attachments + " (images " +
    s.media.image + ", audio " + s.media.audio + " incl. " +
    s.voice + " voice, video " + s.media.video +
    ", documents " + s.media.document + ")");
  lines.push("Saved: " + s.saved + statsOutside(s.savedOutside) +
    " · Pinned: " + s.pinned +
    statsOutside(s.pinnedOutside) +
    " · Reminders pending: " + s.reminders +
    statsOutside(s.remindersOutside));
  var kinds = Object.keys(s.reactionKinds || {}).sort()
    .map(function (k) {
      return k + " ×" + s.reactionKinds[k];
    }).join(", ");
  lines.push("Reactions: " + s.reactions +
    (kinds ? " (" + kinds + ")" : "") +
    statsOutside(s.reactionsOutside));
  lines.push("Replies: " + s.replies + " · Edited: " +
    s.edited + " · Deleted: " + s.deleted +
    " · Queued: " + s.queued + " · Undelivered: " +
    s.undelivered);
  if (s.daysActive) {
    lines.push("Days active: " + s.daysActive + " (" +
      s.firstDay + " to " + s.lastDay + ") · Busiest day: " +
      s.busiestDay + " with " + s.busiestCount +
      " message(s), in " + (s.serverZone
        ? "the chat timezone (" + s.zone + ")"
        : "this browser's timezone (" + s.zone + ")"));
  }
  if (s.noTime) {
    lines.push(s.noTime + " message(s) have no recorded " +
      "time, so they count toward totals but no day.");
  }
  return lines;
}
/* transcript-stats:end */
/* media-gallery:start — pure gallery logic, node-tested by
 * extraction, identical in both UIs. Items come only from the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out media is not listed.
 * Descriptors only (opaque id, kind, name, caption, mime):
 * bytes are fetched with the owner header when a thumbnail or
 * the lightbox needs them, never from a credential in a URL,
 * and media past its server TTL answers expired in words.
 * Words at/under the clear floor never list from a stale copy;
 * forged roles are dropped; deleted entries list nothing;
 * duplicate media ids list once; smuggled fields are dropped
 * by the descriptor cleaner. */
function galleryFilter(raw) {
  return ["image", "audio", "video", "document"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildMediaGallery(entries, floor, filter,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var want = galleryFilter(filter);
  var counts = { image: 0, audio: 0, video: 0, document: 0 };
  var items = [], seen = Object.create(null);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var list = entryAttachmentList(e);
    list.forEach(function (d) {
      if (seen[d.id]) return;
      seen[d.id] = true;
      counts[d.kind] += 1;
      if (want !== "all" && d.kind !== want) return;
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(e.sent_device,
            presenceRaw) : "";
      var item = { id: d.id, kind: d.kind, name: d.name,
        caption: d.caption, mime: d.mime, entryId: entryId,
        role: role, deviceName: deviceName };
      if (d.voice === true) item.voice = true;
      items.push(item);
    });
  });
  var total = counts.image + counts.audio + counts.video +
    counts.document;
  return { items: items, counts: counts, total: total,
    filter: want };
}
function galleryHeader(gallery) {
  var g = gallery || {};
  var c = g.counts || {};
  var head = "Media in the retained window only: " +
    (g.total || 0) + " item(s) kept in this browser (synced " +
    "entries included) — images " + (c.image || 0) +
    ", audio " + (c.audio || 0) + ", video " +
    (c.video || 0) + ", documents " + (c.document || 0) +
    ". Older, cleared or aged-out media is not listed, and " +
    "bytes past their server expiry answer expired in words.";
  if (!g.total) {
    return head + " Nothing here yet — send or receive a " +
      "photo, voice note, video or file and it will show up.";
  }
  if (g.filter && g.filter !== "all") {
    head += " Showing " + (g.items || []).length + " " +
      g.filter + " item(s).";
    if (!(g.items || []).length) {
      head += " None of that kind in this window.";
    }
  }
  return head;
}
function galleryItemLabel(item) {
  var m = item || {};
  var kind = m.voice === true ? "voice" : (m.kind || "file");
  var who = m.role === "you" ? "You" : "Devon";
  var label = kind + " · " + (m.caption || m.name || "file") +
    " · from " + who +
    (m.deviceName
      ? " (sent on " + m.deviceName + ")" : "");
  if (m.caption && m.name && m.caption !== m.name) {
    label += " (" + m.name + ")";
  }
  return label;
}
/* media-gallery:end */
/* links-panel:start — pure links logic, node-tested by
 * extraction, identical in both UIs. Links come only from the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out messages contribute
 * nothing. Only http/https hrefs that pass safeRichHref list —
 * javascript:, data:, credential-bearing and protocol-relative
 * forms stay literal words in the message and never list.
 * Links inside code spans/fences are not listed, matching how
 * the message renders. Words at/under the clear floor never
 * list from a stale copy; forged roles are dropped; deleted
 * entries list nothing. */
function extractEntryLinks(text) {
  var s = String(text === undefined || text === null ? "" : text)
    .slice(0, 20000)
    .replace(/```[\\s\\S]*?(?:```|$)/g, " ")
    .replace(/`[^`\\n]*`/g, " ");
  var out = [], seen = Object.create(null);
  function add(href, label) {
    var safe = safeRichHref(href);
    if (!safe || seen[safe]) return;
    seen[safe] = true;
    var words = String(label || "").replace(/\\s+/g, " ")
      .trim().slice(0, 200);
    out.push({ href: safe, label: words || safe });
  }
  var md = /\\[([^\\]\\n]+)\\]\\((https?:\\/\\/[^\\s()]+)\\)/gi, m;
  var masked = s.replace(md, function (whole, label, href) {
    add(href, label);
    return " ";
  });
  var bare = /https?:\\/\\/[^\\s<>"']+/gi;
  while ((m = bare.exec(masked)) !== null) {
    var url = m[0];
    while (url && ".,;:!?".indexOf(url[url.length - 1]) !== -1) {
      url = url.slice(0, -1);
    }
    while (url && url[url.length - 1] === ")" &&
        url.split("(").length <= url.split(")").length - 1) {
      url = url.slice(0, -1);
    }
    while (url && "]}\\u201d".indexOf(url[url.length - 1]) !== -1) {
      url = url.slice(0, -1);
    }
    add(url, url);
  }
  return out;
}
function buildLinksPanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var items = [], total = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var words = [typeof e.text === "string" ? e.text : ""];
    (Array.isArray(e.attachments) ? e.attachments.slice(0, 10)
      : []).forEach(function (a) {
        if (a && typeof a.caption === "string") {
          words.push(a.caption);
        }
      });
    if (e.media && typeof e.media.caption === "string") {
      words.push(e.media.caption);
    }
    var found = [], seenHere = Object.create(null);
    words.forEach(function (w) {
      extractEntryLinks(w).forEach(function (l) {
        if (seenHere[l.href]) return;
        seenHere[l.href] = true;
        found.push(l);
      });
    });
    var p = stampParts(e.ts, tz);
    var when = p ? p.day + " " + p.time + " (" + p.zone + ")"
      : "Time not recorded";
    var deviceName = (role === "you" &&
        e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(e.sent_device,
          presenceRaw) : "";
    found.forEach(function (l) {
      total += 1;
      var item = { href: l.href, label: l.label, role: role,
        entryId: entryId, when: when,
        deviceName: deviceName };
      if (q && (l.href + " " + l.label + " " +
          deviceName + " " +
          (role === "you" ? "you" : "devon"))
          .toLowerCase().indexOf(q) === -1) return;
      items.push(item);
    });
  });
  return { items: items, total: total, query: q };
}
function linksHeader(panel) {
  var p = panel || {};
  var head = "Links in the retained window only: " +
    (p.total || 0) + " link(s) kept in this browser (synced " +
    "entries included). Older, cleared or aged-out messages " +
    "are not listed; only http/https links list.";
  if (!p.total) {
    return head + " Nothing here yet — send or receive a " +
      "message with a link and it will show up.";
  }
  if (p.query) {
    head += " Showing " + (p.items || []).length +
      " matching \\"" + p.query + "\\".";
    if (!(p.items || []).length) {
      head += " No link in this window matches that search.";
    }
  }
  return head;
}
function linkItemLabel(item) {
  var l = item || {};
  var who = l.role === "you" ? "You" : "Devon";
  var sentName = (l.role === "you" &&
      typeof l.deviceName === "string" &&
      l.deviceName.length <= 24)
    ? l.deviceName : "";
  var label = (l.label || l.href || "link") + " · from " +
    who + (sentName
      ? " (sent on " + sentName + ")" : "") +
    " · " + (l.when || "Time not recorded");
  if (l.label && l.href && l.label !== l.href) {
    label += " (" + l.href + ")";
  }
  return label;
}
/* links-panel:end */
/* unread-awareness:start — pure unread logic, node-tested by
 * extraction, identical in both UIs. Read state is a per-browser
 * last-read seq: Devon entries past it (and past any clear floor)
 * are unread. Deleted entries never count, your own entries never
 * count, and seq-less local notes never count — no fake badges. */
function unreadSeq(v) {
  return (typeof v === "number" && isFinite(v) && v > 0)
    ? Math.floor(v) : 0;
}
function unreadCount(entries, readSeq, floor) {
  var base = Math.max(unreadSeq(readSeq), unreadSeq(floor));
  var n = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (e && e.role === "devon" && e.deleted !== true &&
        unreadSeq(e.seq) > base) n++;
  });
  return n;
}
function unreadMaxSeq(entries, floor) {
  var m = unreadSeq(floor);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (e && unreadSeq(e.seq) > m) m = unreadSeq(e.seq);
  });
  return m;
}
function unreadNearBottom(top, height, total) {
  var t = unreadSeq(top), h = unreadSeq(height),
      s = unreadSeq(total);
  if (!s || s <= h) return true;
  return t + h >= s - 80;
}
function unreadViewing(hidden, nearBottom) {
  return !hidden && !!nearBottom;
}
function unreadTitle(base, count) {
  var b = String(base || "Devon");
  var n = unreadSeq(count);
  return n > 0 ? "(" + (n > 99 ? "99+" : n) + ") " + b : b;
}
function unreadJumpLabel(count) {
  var n = unreadSeq(count);
  return n === 1 ? "1 new message ↓" : n + " new messages ↓";
}
function unreadNotifyDecision(enabled, supported, permission,
                              hidden, count) {
  if (!enabled || unreadSeq(count) <= 0) return "off";
  if (!supported) return "unsupported";
  if (permission === "denied") return "denied";
  if (permission !== "granted") return "ask";
  return hidden ? "show" : "visible";
}
function unreadNotifyStatus(enabled, supported, permission) {
  if (!supported) {
    return "Browser notifications are not supported in this " +
      "browser — the unread count and tab title still work.";
  }
  if (permission === "denied") {
    return "Notifications are blocked for this site in the " +
      "browser — allow them in site settings to use this. " +
      "The unread count and tab title still work.";
  }
  if (enabled && permission === "granted") {
    return "On — Devon notifies only while this tab is hidden.";
  }
  return "Off — turn on to be notified while this tab is hidden.";
}
/* unread-awareness:end */
/* code-render:start — pure code parsing, node-tested by
 * extraction, identical in both UIs. Fenced blocks and inline
 * code are split out of the raw reply text; the raw text itself
 * is never mutated, so search, export and quotes still see
 * exactly what Devon sent. Rendering builds nodes with
 * textContent only — reply words are never parsed as HTML. */
function codeLang(raw) {
  var s = String(raw === undefined || raw === null ? "" : raw)
    .trim().toLowerCase().split(/\\s+/)[0] || "";
  return /^[a-z0-9][a-z0-9_+#.-]{0,31}$/.test(s) ? s : "";
}
function parseCodeSegments(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var lines = s.split("\\n"), out = [], buf = [];
  function flushText() {
    if (buf.length) {
      out.push({ type: "text", text: buf.join("\\n") });
      buf = [];
    }
  }
  for (var i = 0; i < lines.length; i++) {
    var m = lines[i].match(/^\\s{0,3}`{3,}([^`]*)$/);
    if (m) {
      flushText();
      var code = [];
      i++;
      for (; i < lines.length; i++) {
        if (/^\\s{0,3}`{3,}\\s*$/.test(lines[i])) break;
        code.push(lines[i]);
      }
      out.push({ type: "code", lang: codeLang(m[1]),
        code: code.join("\\n") });
    } else {
      buf.push(lines[i]);
    }
  }
  flushText();
  return out.length ? out : [{ type: "text", text: "" }];
}
function parseInlineCode(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var out = [], re = /`([^`\\n]+)`/g, pos = 0, m;
  while ((m = re.exec(s)) !== null) {
    if (m.index > pos) {
      out.push({ text: s.slice(pos, m.index), code: false });
    }
    out.push({ text: m[1], code: true });
    pos = m.index + m[0].length;
  }
  if (pos < s.length || !out.length) {
    out.push({ text: s.slice(pos), code: false });
  }
  return out;
}
function codeBlockLabel(lang) {
  return codeLang(lang) || "code";
}
function copyFeedbackText(ok) {
  return ok ? "Copied"
    : "Copy failed — select the code and copy it manually";
}
/* code-render:end */
/* code-panel:start — pure code-snippets logic, node-tested
 * by extraction, identical in both UIs. Snippets come only
 * from fenced blocks in the retained transcript window in
 * this browser (synced entries included); older, cleared or
 * aged-out messages contribute nothing. Inline code is not
 * a snippet. Words at/under the clear floor never list from
 * a stale copy; forged roles are dropped; deleted entries
 * list nothing; empty blocks list nothing. */
function extractEntryCode(text) {
  var s = String(text === undefined || text === null ? "" : text)
    .slice(0, 20000);
  var out = [];
  parseCodeSegments(s).forEach(function (seg) {
    if (seg.type !== "code") return;
    var code = String(seg.code || "").slice(0, 20000);
    if (!code.trim()) return;
    out.push({ lang: codeBlockLabel(seg.lang), code: code });
  });
  return out;
}
function buildCodePanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var items = [], total = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var words = [typeof e.text === "string" ? e.text : ""];
    (Array.isArray(e.attachments) ? e.attachments.slice(0, 10)
      : []).forEach(function (a) {
        if (a && typeof a.caption === "string") {
          words.push(a.caption);
        }
      });
    if (e.media && typeof e.media.caption === "string") {
      words.push(e.media.caption);
    }
    var found = [];
    words.forEach(function (w) {
      extractEntryCode(w).forEach(function (c) {
        found.push(c);
      });
    });
    var p = stampParts(e.ts, tz);
    var when = p ? p.day + " " + p.time + " (" + p.zone + ")"
      : "Time not recorded";
    var deviceName = (role === "you" &&
        e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(e.sent_device,
          presenceRaw) : "";
    found.forEach(function (c) {
      total += 1;
      var lines = c.code.split("\\n").length;
      var item = { lang: c.lang, code: c.code, lines: lines,
        role: role, entryId: entryId, when: when,
        deviceName: deviceName };
      if (q && (c.lang + " " + c.code + " " +
          deviceName + " " +
          (role === "you" ? "you" : "devon"))
          .toLowerCase().indexOf(q) === -1) return;
      items.push(item);
    });
  });
  return { items: items, total: total, query: q };
}
function codeHeader(panel) {
  var p = panel || {};
  var head = "Code snippets in the retained window only: " +
    (p.total || 0) + " fenced block(s) kept in this browser " +
    "(synced entries included). Older, cleared or aged-out " +
    "messages are not listed; inline code is not a snippet.";
  if (!p.total) {
    return head + " Nothing here yet — a message with a " +
      "fenced code block will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.items || []).length +
      " matching \\"" + p.query + "\\".";
    if (!(p.items || []).length) {
      head += " No snippet in this window matches that search.";
    }
  }
  return head;
}
function codeItemLabel(item) {
  var c = item || {};
  var who = c.role === "you" ? "You" : "Devon";
  var sentName = (c.role === "you" &&
      typeof c.deviceName === "string" &&
      c.deviceName.length <= 24)
    ? c.deviceName : "";
  var n = c.lines || 1;
  return (c.lang || "code") + " · " + n + " line" +
    (n === 1 ? "" : "s") + " · from " + who +
    (sentName ? " (sent on " + sentName + ")" : "") +
    " · " + (c.when || "Time not recorded");
}
/* code-panel:end */
/* rich-render:start — pure rich-text parsing, node-tested by
 * extraction, identical in both UIs. Links, bold/italic, lists,
 * headings and blockquotes are split out of the raw reply text
 * (code segments are handled before this and never reach it);
 * the raw text itself is never mutated, so search, export and
 * quotes still see exactly what Devon sent. Only http/https
 * links become links — javascript:, data: and friends stay
 * literal words. Rendering builds nodes with textContent only,
 * so reply words are never parsed as HTML. */
function safeRichHref(raw) {
  var s = String(raw === undefined || raw === null ? "" : raw).trim();
  if (!/^https?:\\/\\/[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9](?::[0-9]{1,5})?(?:[/?#][^\\s<>"'\\\\]*)?$/i
      .test(s) &&
      !/^https?:\\/\\/[A-Za-z0-9](?::[0-9]{1,5})?(?:[/?#][^\\s<>"'\\\\]*)?$/i
      .test(s)) return "";
  if (s.indexOf("..") !== -1 &&
      s.split("/")[2].indexOf("..") !== -1) return "";
  return s;
}
function richInlineTokens(text, allowLinks) {
  var s = String(text === undefined || text === null ? "" : text);
  var out = [], buf = "";
  function flush() {
    if (buf) { out.push({ type: "text", text: buf }); buf = ""; }
  }
  var i = 0;
  while (i < s.length) {
    var rest = s.slice(i), m = null;
    if (rest[0] === "\\\\" && rest.length > 1 &&
        "*_`[]\\\\".indexOf(rest[1]) !== -1) {
      buf += rest[1]; i += 2; continue;
    }
    if ((m = rest.match(/^`([^`\\n]+)`/))) {
      flush();
      out.push({ type: "code", text: m[1] });
      i += m[0].length; continue;
    }
    if (allowLinks &&
        (m = rest.match(/^\\[([^\\]\\n]+)\\]\\(([^\\s()]+)\\)/))) {
      var href = safeRichHref(m[2]);
      if (href) {
        flush();
        out.push({ type: "link", href: href,
          children: richInlineTokens(m[1], false) });
        i += m[0].length; continue;
      }
    }
    if (allowLinks &&
        (m = rest.match(/^https?:\\/\\/[^\\s<>"']+/i))) {
      var url = m[0];
      while (url && ".,;:!?".indexOf(url[url.length - 1]) !== -1) {
        url = url.slice(0, -1);
      }
      while (url && url[url.length - 1] === ")" &&
          url.split("(").length <= url.split(")").length - 1) {
        url = url.slice(0, -1);
      }
      while (url && "]}\\u201d".indexOf(url[url.length - 1]) !== -1) {
        url = url.slice(0, -1);
      }
      var bare = safeRichHref(url);
      if (bare) {
        flush();
        out.push({ type: "link", href: bare,
          children: [{ type: "text", text: bare }] });
        i += bare.length; continue;
      }
    }
    if ((m = rest.match(/^(\\*\\*|__)(?=\\S)([\\s\\S]*?\\S)\\1/)) &&
        m[2].indexOf("\\n\\n") === -1) {
      flush();
      out.push({ type: "strong",
        children: richInlineTokens(m[2], allowLinks) });
      i += m[0].length; continue;
    }
    if ((m = rest.match(/^\\*(?=\\S)([^*\\n]*?\\S)\\*/))) {
      flush();
      out.push({ type: "em",
        children: richInlineTokens(m[1], allowLinks) });
      i += m[0].length; continue;
    }
    if (rest[0] === "_" &&
        (i === 0 || /[\\s(\\u201c]/.test(s[i - 1])) &&
        (m = rest.match(/^_(?=\\S)([^_\\n]*?\\S)_(?=$|[\\s).,;:!?])/))) {
      flush();
      out.push({ type: "em",
        children: richInlineTokens(m[1], allowLinks) });
      i += m[0].length; continue;
    }
    buf += rest[0]; i++;
  }
  flush();
  return out.length ? out : [{ type: "text", text: "" }];
}
function parseRichInline(text) {
  return richInlineTokens(text, true);
}
function splitTableRow(line) {
  var s = String(line === undefined || line === null ? "" : line).trim();
  if (s.charAt(0) === "|") s = s.slice(1);
  if (s.length && s.charAt(s.length - 1) === "|" &&
      s.charAt(s.length - 2) !== "\\\\") s = s.slice(0, -1);
  var cells = [], cur = "", code = false;
  for (var i = 0; i < s.length; i++) {
    var ch = s.charAt(i);
    if (ch === "\\\\" && s.charAt(i + 1) === "|") {
      cur += "|"; i++; continue;
    }
    if (ch === "`") { code = !code; cur += ch; continue; }
    if (ch === "|" && !code) {
      cells.push(cur.trim()); cur = ""; continue;
    }
    cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}
function tableAlign(cell) {
  if (!/^:?-+:?$/.test(cell)) return undefined;
  var left = cell.charAt(0) === ":";
  var right = cell.charAt(cell.length - 1) === ":";
  return left && right ? "center" : right ? "right"
    : left ? "left" : null;
}
function parseTableAt(lines, idx) {
  if (idx + 1 >= lines.length) return null;
  var headLine = lines[idx], delimLine = lines[idx + 1];
  if (headLine.indexOf("|") === -1) return null;
  if (!/^[\\s|:-]+$/.test(delimLine) ||
      delimLine.indexOf("-") === -1) return null;
  var header = splitTableRow(headLine);
  var delim = splitTableRow(delimLine);
  if (!header.length || header.length !== delim.length) return null;
  if (!header.some(function (c) { return c; })) return null;
  var align = [];
  for (var k = 0; k < delim.length; k++) {
    var a = tableAlign(delim[k]);
    if (a === undefined) return null;
    align.push(a);
  }
  var rows = [], j = idx + 2;
  while (j < lines.length && lines[j].trim() &&
      lines[j].indexOf("|") !== -1) {
    var cells = splitTableRow(lines[j]);
    while (cells.length < header.length) cells.push("");
    rows.push(cells.slice(0, header.length));
    j++;
  }
  return { block: { type: "table", header: header,
    align: align, rows: rows }, next: j };
}
function parseRichBlocks(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var lines = s.split("\\n"), out = [], i = 0;
  function isBlockStart(line) {
    return /^\\s{0,3}#{1,6}\\s+\\S/.test(line) ||
      /^\\s{0,3}>\\s?/.test(line) ||
      /^\\s{0,6}[-*+]\\s+\\S/.test(line) ||
      /^\\s{0,6}[0-9]{1,9}[.)]\\s+\\S/.test(line) ||
      /^\\s{0,3}([-*_])(\\s*\\1){2,}\\s*$/.test(line);
  }
  while (i < lines.length) {
    var line = lines[i], m = null;
    if (!line.trim()) { i++; continue; }
    if ((m = line.match(/^\\s{0,3}(#{1,6})\\s+(.+?)\\s*#*\\s*$/))) {
      out.push({ type: "heading", level: m[1].length,
        text: m[2] });
      i++; continue;
    }
    if (/^\\s{0,3}([-*_])(\\s*\\1){2,}\\s*$/.test(line)) {
      out.push({ type: "rule" }); i++; continue;
    }
    if (/^\\s{0,3}>/.test(line)) {
      var quote = [];
      while (i < lines.length && /^\\s{0,3}>/.test(lines[i])) {
        quote.push(lines[i].replace(/^\\s{0,3}>\\s?/, ""));
        i++;
      }
      out.push({ type: "quote", text: quote.join("\\n") });
      continue;
    }
    var table = parseTableAt(lines, i);
    if (table) {
      out.push(table.block); i = table.next; continue;
    }
    var ordered = /^\\s{0,6}[0-9]{1,9}[.)]\\s+\\S/.test(line);
    if (ordered || /^\\s{0,6}[-*+]\\s+\\S/.test(line)) {
      var items = [], start = 1;
      while (i < lines.length) {
        var cur = lines[i];
        var im = ordered
          ? cur.match(/^(\\s{0,6})([0-9]{1,9})[.)]\\s+(.*)$/)
          : cur.match(/^(\\s{0,6})[-*+]\\s+(.*)$/);
        if (im) {
          if (ordered && !items.length) start = parseInt(im[2], 10);
          items.push({
            level: Math.min(3, Math.floor(im[1].length / 2)),
            text: ordered ? im[3] : im[2] });
          i++; continue;
        }
        if (items.length && /^\\s{2,}\\S/.test(cur) &&
            !isBlockStart(cur.trimStart())) {
          items[items.length - 1].text += "\\n" + cur.trim();
          i++; continue;
        }
        break;
      }
      out.push({ type: "list", ordered: ordered,
        start: start, items: items });
      continue;
    }
    var para = [line]; i++;
    while (i < lines.length && lines[i].trim() &&
        !isBlockStart(lines[i]) && !parseTableAt(lines, i)) {
      para.push(lines[i]); i++;
    }
    out.push({ type: "paragraph", text: para.join("\\n") });
  }
  return out;
}
/* rich-render:end */

/* Rich-text DOM: headings, quotes, lists, links, bold/italic
 * built from textContent / text nodes only — markup in a reply
 * stays inert words and only http/https hrefs (safeRichHref)
 * ever reach an anchor, always rel="noopener noreferrer". */
function appendRichInline(parent, tokens, prefix, codeClass) {
  tokens.forEach(function (t) {
    if (t.type === "code") {
      var c = document.createElement("code");
      c.className = codeClass; c.textContent = t.text;
      parent.appendChild(c);
    } else if (t.type === "link") {
      var a = document.createElement("a");
      a.className = prefix + "link";
      a.href = t.href; a.target = "_blank";
      a.rel = "noopener noreferrer";
      appendRichInline(a, t.children, prefix, codeClass);
      parent.appendChild(a);
    } else if (t.type === "strong" || t.type === "em") {
      var n = document.createElement(t.type);
      appendRichInline(n, t.children, prefix, codeClass);
      parent.appendChild(n);
    } else if (t.text) {
      parent.appendChild(document.createTextNode(t.text));
    }
  });
}
function appendRichBlocks(parent, text, prefix, codeClass) {
  parseRichBlocks(text).forEach(function (b) {
    if (b.type === "rule") {
      var hr = document.createElement("hr");
      hr.className = prefix + "rule";
      parent.appendChild(hr);
    } else if (b.type === "list") {
      var list = document.createElement(b.ordered ? "ol" : "ul");
      list.className = prefix + "list";
      if (b.ordered && b.start !== 1) list.start = b.start;
      b.items.forEach(function (item) {
        var li = document.createElement("li");
        li.className = prefix + "li" +
          (item.level ? " " + prefix + "li-" + item.level : "");
        appendRichInline(li, parseRichInline(item.text),
          prefix, codeClass);
        list.appendChild(li);
      });
      parent.appendChild(list);
    } else if (b.type === "table") {
      var wrap = document.createElement("div");
      wrap.className = prefix + "table-wrap";
      var tbl = document.createElement("table");
      tbl.className = prefix + "table";
      function tableRow(cells, tag, cls) {
        var tr = document.createElement("tr");
        cells.forEach(function (cell, idx) {
          var td = document.createElement(tag);
          td.className = prefix + cls;
          if (b.align[idx]) td.style.textAlign = b.align[idx];
          appendRichInline(td, parseRichInline(cell),
            prefix, codeClass);
          tr.appendChild(td);
        });
        return tr;
      }
      var thead = document.createElement("thead");
      thead.appendChild(tableRow(b.header, "th", "th"));
      tbl.appendChild(thead);
      var tbody = document.createElement("tbody");
      b.rows.forEach(function (row) {
        tbody.appendChild(tableRow(row, "td", "td"));
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      parent.appendChild(wrap);
    } else {
      var tag = b.type === "heading" ? "h" + b.level
        : b.type === "quote" ? "blockquote" : "p";
      var node = document.createElement(tag);
      node.className = prefix + b.type;
      if (b.type === "quote") {
        appendRichBlocks(node, b.text, prefix, codeClass);
      } else {
        appendRichInline(node, parseRichInline(b.text),
          prefix, codeClass);
      }
      parent.appendChild(node);
    }
  });
}

/* Code rendering DOM: fenced blocks become a labelled,
 * horizontally scrolling <pre> with a Copy button; inline code
 * is styled. Nodes are built with textContent / text nodes
 * only, so markup in a reply stays inert words. */
function copyTextToClipboard(text,btn,feedback,resetLabel){
function done(ok){btn.textContent=feedback(ok);
setTimeout(function(){btn.textContent=resetLabel||"Copy";},2500);}
function fallback(){try{
var ta=document.createElement("textarea");ta.value=text;
ta.setAttribute("readonly","");
ta.style.position="fixed";ta.style.opacity="0";
document.body.appendChild(ta);ta.select();
var ok=document.execCommand&&document.execCommand("copy");
document.body.removeChild(ta);done(!!ok);
}catch(e){done(false);}}
if(navigator.clipboard&&navigator.clipboard.writeText){
navigator.clipboard.writeText(text).then(
function(){done(true);},fallback);}else fallback();}
function copyCodeText(code,btn){
copyTextToClipboard(code,btn,copyFeedbackText);}
function copyButton(e){
var b=document.createElement("button");b.type="button";
b.className="copybtn";b.textContent="Copy";
if(b.setAttribute)b.setAttribute("aria-label",
"Copy message text");
b.onclick=function(){
var plan=copyEntryText(e);
if(!plan.ok){meta.textContent=plan.note;
b.textContent="Nothing to copy";
setTimeout(function(){b.textContent="Copy";},2500);
return;}
copyTextToClipboard(plan.text,b,messageCopyFeedbackText);};
return b;}
/* Message deep link: synced entries get a Copy link
 * button carrying origin + pathname + hash only
 * (query dropped, no credential can ride it).
 * Clicking also points the address bar at the
 * message, panels preserved. Queued, undelivered,
 * deleted and id-less entries get no button. */
function copyLinkButton(e){
var id=msgDeepLinkEntryId(e);if(!id)return null;
var b=document.createElement("button");b.type="button";
b.className="copybtn copylinkbtn";b.textContent="Copy link";
if(b.setAttribute)b.setAttribute("aria-label",
"Copy link to this message");
b.onclick=function(){
var url=msgDeepLinkUrl(location.origin,
location.pathname,panelNavStack,id);
msgDeepLinkSet(id);
copyTextToClipboard(url,b,msgDeepLinkFeedback,
"Copy link");};
return b;}

/* Read aloud: Listen/Stop on Devon's text entries via
 * speechSynthesis; one entry at a time, chunk chain, stop
 * on new Listen / pagehide / entry leaving transcript.
 * Unsupported browsers say so on the button. */
var readAloudState={btn:null,key:"",token:0,adopted:false};
function readAloudKey(e,plan){return (e&&e.id?String(e.id):"")+
"|"+(plan?plan.text.slice(0,200):"");}
function resetListenButton(b){if(!b)return;
b.textContent=readAloudButtonLabel(false,
readAloudSupported(window));
if(b.setAttribute){b.setAttribute("aria-pressed","false");
b.setAttribute("aria-label","Listen to this message");}}
function stopReadAloud(){readAloudState.token+=1;
var b=readAloudState.btn;readAloudState.btn=null;
readAloudState.key="";resetListenButton(b);
if(readAloudSupported(window)){
try{window.speechSynthesis.cancel();}catch(e){}}}
function listenButton(e){
if(!e||e.role!=="devon")return null;
var supported=readAloudSupported(window);
var b=document.createElement("button");b.type="button";
b.className="listenbtn";
b.textContent=readAloudButtonLabel(false,supported);
if(b.setAttribute)b.setAttribute("aria-pressed","false");
if(!supported){b.disabled=true;
b.title="Read aloud is not supported in this browser";
if(b.setAttribute)b.setAttribute("aria-label",b.title);
return b;}
if(b.setAttribute)b.setAttribute("aria-label",
"Listen to this message");
var key=readAloudKey(e,readAloudPlan(e));
if(readAloudState.btn&&readAloudState.key===key){
readAloudState.btn=b;readAloudState.adopted=true;
b.textContent=readAloudButtonLabel(true,true);
if(b.setAttribute){b.setAttribute("aria-pressed","true");
b.setAttribute("aria-label",
"Stop listening to this message");}}
b.onclick=function(){
if(readAloudState.btn===b){stopReadAloud();return;}
var plan=readAloudPlan(e);
if(!plan.ok){meta.textContent=plan.note;
b.textContent="Nothing to listen to";
setTimeout(function(){if(readAloudState.btn!==b)
resetListenButton(b);},2500);return;}
stopReadAloud();
var token=++readAloudState.token;
readAloudState.btn=b;
readAloudState.key=readAloudKey(e,plan);
b.textContent=readAloudButtonLabel(true,true);
if(b.setAttribute){b.setAttribute("aria-pressed","true");
b.setAttribute("aria-label",
"Stop listening to this message");}
var index=0;
function speakNext(){
if(token!==readAloudState.token)return;
if(index>=plan.chunks.length){stopReadAloud();return;}
var utter=new window.SpeechSynthesisUtterance(
plan.chunks[index]);index+=1;
utter.onend=speakNext;
utter.onerror=function(ev){
if(token!==readAloudState.token)return;
var err=ev&&ev.error;stopReadAloud();
if(err!=="canceled"&&err!=="interrupted")
meta.textContent="Read aloud failed in this browser.";};
try{window.speechSynthesis.speak(utter);}
catch(err2){stopReadAloud();
meta.textContent="Read aloud failed in this browser.";}}
speakNext();};
return b;}
window.addEventListener("pagehide",stopReadAloud);
function renderRichText(body,text){body.textContent="";
parseCodeSegments(text).forEach(function(seg){
if(seg.type==="code"){
var wrap=document.createElement("div");
wrap.className="codeblock";
var head=document.createElement("div");
head.className="codeblockhead";
var lang=document.createElement("span");
lang.className="codeblocklang";
lang.textContent=codeBlockLabel(seg.lang);
head.appendChild(lang);
var btn=document.createElement("button");btn.type="button";
btn.className="codeblockcopy";btn.textContent="Copy";
if(btn.setAttribute)btn.setAttribute("aria-label",
"Copy "+codeBlockLabel(seg.lang)+" code");
(function(code,b){b.onclick=function(){
copyCodeText(code,b);};})(seg.code,btn);
head.appendChild(btn);wrap.appendChild(head);
var pre=document.createElement("pre");
pre.className="codeblockpre";
var codeEl=document.createElement("code");
codeEl.textContent=seg.code;pre.appendChild(codeEl);
wrap.appendChild(pre);body.appendChild(wrap);
}else{
appendRichBlocks(body,seg.text,"rich","inlinecode");
}});}

/* Theme DOM: light/dark/auto, persisted per browser under a
   key shared with the web UI, applied before first paint by
   the boot script in the page head (no flash of the wrong
   theme), following the OS live while on Auto and syncing
   across tabs via the storage event. */
var THEMEKEY="devon.theme.v1";
function themeSystemDark(){return !!(window.matchMedia&&
window.matchMedia("(prefers-color-scheme: dark)").matches);}
function applyTheme(choice){
var resolved=themeResolve(choice,themeSystemDark());
document.documentElement.dataset.theme=resolved;
document.documentElement.style.colorScheme=resolved;
var btn=document.getElementById("themebtn");
if(btn){var label=themeLabel(choice,themeSystemDark());
btn.textContent=label;
btn.setAttribute("aria-label",label+". Activate to change theme");
btn.title=preferencesNoteText()+(preferencesSyncError?
" "+preferencesSyncError:"");}
return resolved;}
function storedTheme(){try{
return themeChoice(localStorage.getItem(THEMEKEY));
}catch(e){return "auto";}}
(function wireTheme(){
var btn=document.getElementById("themebtn");
if(!btn)return;
var choice=storedTheme();
applyTheme(choice);
btn.addEventListener("click",function(){
choice=themeNext(choice);
try{localStorage.setItem(THEMEKEY,choice);}catch(e){}
applyTheme(choice);
preferencesRecord({theme:choice});});
preferencesAppliers.push(function(prefs){
choice=prefs.theme;applyTheme(choice);});
if(window.matchMedia){
var mq=window.matchMedia("(prefers-color-scheme: dark)");
var onChange=function(){if(choice==="auto")applyTheme(choice);};
if(mq.addEventListener)mq.addEventListener("change",onChange);
else if(mq.addListener)mq.addListener(onChange);}
window.addEventListener("storage",function(ev){
if(ev.key===THEMEKEY){choice=themeChoice(ev.newValue);
applyTheme(choice);}});
})();
/* Text size DOM: stepped Small/Default/Large/Extra large,
   persisted per browser under a key shared with the web UI,
   applied before first paint by the boot script in the page
   head (no flash of the wrong size) and syncing across tabs
   via the storage event. The label always names the current
   step and percentage; the step buttons disable at the ends
   instead of wrapping. The middle button resets to Default. */
var TEXTSIZEKEY="devon.textsize.v1";
function applyTextSize(choice){
var c=textSizeChoice(choice);
if(!document.documentElement)return c;
document.documentElement.dataset.textsize=c;
document.documentElement.style.setProperty(
"--text-scale",String(textSizeScale(c)));
var reset=document.getElementById("textsizereset");
if(reset){var label=textSizeLabel(c);
reset.textContent=label.replace(/ \\(\\d+%\\)$/,"");
reset.setAttribute("aria-label",
label+". Activate to reset text size");
reset.title=label+" \u2014 reset. "+preferencesNoteText()+
(preferencesSyncError?" "+preferencesSyncError:"");}
var down=document.getElementById("textsizedown");
var up=document.getElementById("textsizeup");
if(down)down.disabled = c === "small";
if(up)up.disabled = c === "xlarge";
return c;}
function storedTextSize(){try{
return textSizeChoice(localStorage.getItem(TEXTSIZEKEY));
}catch(e){return "default";}}
(function wireTextSize(){
var down=document.getElementById("textsizedown");
var up=document.getElementById("textsizeup");
var reset=document.getElementById("textsizereset");
if(!down||!up||!reset)return;
var choice=storedTextSize();
applyTextSize(choice);
function set(next){choice=textSizeChoice(next);
try{localStorage.setItem(TEXTSIZEKEY,choice);}catch(e){}
applyTextSize(choice);
preferencesRecord({text_size:choice});}
preferencesAppliers.push(function(prefs){
choice=prefs.text_size;applyTextSize(choice);});
down.addEventListener("click",function(){
set(textSizeStep(choice, -1));});
up.addEventListener("click",function(){
set(textSizeStep(choice, 1));});
reset.addEventListener("click",function(){set("default");});
window.addEventListener("storage",function(ev){
if(ev.key===TEXTSIZEKEY){
choice=textSizeChoice(ev.newValue);
applyTextSize(choice);}});
})();

/* Audio speed DOM: one persisted speed for every audio /
   voice player, shared with the web UI under the same key.
   The header button and the button beside each player cycle
   the same value; changing it re-rates players already on
   screen, and players created later pick it up. */
var AUDIOSPEEDKEY="devon.audiospeed.v1";
function storedAudioSpeed(){try{
return audioSpeedChoice(localStorage.getItem(AUDIOSPEEDKEY));
}catch(e){return 1;}}
var audioSpeed=storedAudioSpeed();
function refreshAudioSpeed(){
if(typeof document.querySelectorAll!=="function")return;
document.querySelectorAll("audio").forEach(function(node){
applyAudioSpeed(node,audioSpeed);});
document.querySelectorAll("[data-audio-speed]")
.forEach(function(btn){
btn.textContent=audioSpeedLabel(audioSpeed);
btn.setAttribute("aria-label",audioSpeedLabel(audioSpeed)+
". Activate to change audio playback speed");
btn.title="Audio playback speed \u2014 activate to change. "+
preferencesNoteText()+(preferencesSyncError?
" "+preferencesSyncError:"");});}
function setAudioSpeed(next){
audioSpeed=audioSpeedChoice(next);
try{localStorage.setItem(AUDIOSPEEDKEY,String(audioSpeed));}
catch(e){}
refreshAudioSpeed();
preferencesRecord({audio_speed:audioSpeed});}
preferencesAppliers.push(function(prefs){
audioSpeed=prefs.audio_speed;refreshAudioSpeed();});
function cycleAudioSpeed(){
setAudioSpeed(audioSpeedNext(audioSpeed));}
function audioSpeedButton(){
var btn=document.createElement("button");
btn.type="button";btn.className="audiospeedbtn";
btn.setAttribute("data-audio-speed","1");
btn.textContent=audioSpeedLabel(audioSpeed);
btn.setAttribute("aria-label",audioSpeedLabel(audioSpeed)+
". Activate to change audio playback speed");
btn.title="Audio playback speed \u2014 activate to change";
btn.addEventListener("click",cycleAudioSpeed);
return btn;}
function wireAudioPlayer(node){
if(!node)return null;
applyAudioSpeed(node,audioSpeed);
if(typeof node.addEventListener==="function"){
["loadedmetadata","play"].forEach(function(ev){
node.addEventListener(ev,function(){
applyAudioSpeed(node,audioSpeed);});});}
return audioSpeedButton();}
(function wireAudioSpeed(){
var btn=document.getElementById("audiospeedbtn");
if(btn)btn.addEventListener("click",cycleAudioSpeed);
var rec=document.getElementById("recaudio");
if(rec)wireAudioPlayer(rec);
refreshAudioSpeed();
window.addEventListener("storage",function(ev){
if(ev.key===AUDIOSPEEDKEY){
audioSpeed=audioSpeedChoice(ev.newValue);
refreshAudioSpeed();}});
})();
/* Unread awareness DOM: read seq + opt-in notify
   want synced through Devon (permission stays
   per-browser). Permission requested only from the
   explicit toggle or Allow button, never unasked. */
var RKEY="devon.console.chat.readseq";
var NKEY="devon.console.chat.notify";
var unreadReadSeq=0,unreadNotifyOn=false,unreadLastCount=0;
var unreadBaseTitle=document.title;
try{unreadReadSeq=parseInt(localStorage.getItem(RKEY)||"0",10)||0;
unreadNotifyOn=localStorage.getItem(NKEY)==="1";}catch(e){}
function saveUnreadRead(){try{localStorage.setItem(RKEY,
String(unreadReadSeq));}catch(e){}}
function unreadNear(){return unreadNearBottom(window.scrollY,
window.innerHeight,document.body.scrollHeight);}
function unreadIsViewing(){return unreadViewing(document.hidden,
unreadNear());}
function markUnreadRead(){var m=unreadMaxSeq(transcript,syncFloor);
if(m>unreadReadSeq){unreadReadSeq=m;saveUnreadRead();
readSeqRecord(m);}}
function maybeNotifyUnread(count){
var supported="Notification" in window;
var perm=supported?Notification.permission:"unsupported";
if(unreadNotifyDecision(unreadNotifyOn,supported,perm,
document.hidden,count)!=="show")return;
try{var n=new Notification("Devon",{body:count===1?
"1 new message":count+" new messages",tag:"devon-unread"});
n.onclick=function(){window.focus();jumpToNew();n.close();};}
catch(e){}}
function refreshUnread(notify){
if(unreadIsViewing())markUnreadRead();
var count=unreadCount(transcript,unreadReadSeq,syncFloor);
var btn=document.getElementById("jumpnew");
if(btn){btn.hidden=count<=0;
btn.textContent=unreadJumpLabel(count);
btn.title=readSeqSyncError||"";}
document.title=unreadTitle(unreadBaseTitle,count);
if(notify&&count>unreadLastCount)maybeNotifyUnread(count);
unreadLastCount=count;return count;}
function jumpToNew(){window.scrollTo(0,document.body.scrollHeight);
markUnreadRead();refreshUnread(false);}
function syncNotifyToggle(){
var box=document.getElementById("notify");
var status=document.getElementById("notifystatus");
var allow=document.getElementById("notifyallow");
var supported="Notification" in window;
var perm=supported?Notification.permission:"unsupported";
if(box)box.checked=unreadNotifyOn;
if(allow)allow.hidden=!(unreadNotifyOn&&supported&&
perm==="default");
if(status)status.textContent=notifySyncStatus(
unreadNotifyOn,supported,perm)+
(notifyWantSyncError?" "+notifyWantSyncError:"");}
function wireUnread(){
var btn=document.getElementById("jumpnew");
if(btn)btn.onclick=jumpToNew;
window.addEventListener("scroll",function(){
if(unreadNear())refreshUnread(false);});
document.addEventListener("visibilitychange",function(){
if(!document.hidden)refreshUnread(false);});
window.addEventListener("focus",function(){refreshUnread(false);});
notifyWantAppliers.push(function(want){
unreadNotifyOn=want;syncNotifyToggle();});
readSeqAppliers.push(function(seq){
if(seq>unreadReadSeq){unreadReadSeq=seq;
saveUnreadRead();}
refreshUnread(false);});
var box=document.getElementById("notify");
if(box)box.onchange=function(){
var want=box.checked;notifyWantRecord(want);
if(want&&"Notification" in window&&
Notification.permission==="default"){
Notification.requestPermission()
.then(syncNotifyToggle).catch(syncNotifyToggle);}};
var allow=document.getElementById("notifyallow");
if(allow)allow.onclick=function(){
if("Notification" in window&&
Notification.permission==="default"){
Notification.requestPermission()
.then(syncNotifyToggle).catch(syncNotifyToggle);}};
notifyWantApply();
syncNotifyToggle();readSeqApply();
refreshUnread(false);}

/* transcript-search:start — pure search logic, node-tested by
 * extraction. Search covers only the retained transcript window
 * kept in this browser (synced entries from other devices
 * included); it never claims to search Devon's memory or
 * aged-out/cleared history. Matching is plain case-insensitive
 * substring over message text, attachment captions and
 * attachment names — no regex, so a query is always literal. */
function searchQuery(raw) {
  return String(raw === undefined || raw === null ? "" : raw)
    .trim().slice(0, 200);
}
function entrySearchFields(entry, presenceRaw) {
  var fields = [];
  if (!entry) return fields;
  if (typeof entry.text === "string" && entry.text) {
    fields.push({ field: "text", text: entry.text });
  }
  var list = Array.isArray(entry.attachments) &&
    entry.attachments.length ? entry.attachments
    : (entry.media ? [entry.media] : []);
  list.forEach(function (m) {
    if (!m) return;
    if (m.caption) {
      fields.push({ field: "caption", text: String(m.caption) });
    }
    if (m.name) {
      fields.push({ field: "attachment", text: String(m.name) });
    }
  });
  if ((entry.role === "you" ||
        entry.role === "user") &&
      entry.deleted !== true &&
      entry.queued !== true &&
      entry.undelivered !== true &&
      typeof deviceLabelFor === "function") {
    var sentName = deviceLabelFor(entry.sent_device,
      presenceRaw);
    if (sentName) {
      fields.push({ field: "device",
        text: "sent on " + sentName });
    }
  }
  return fields;
}
function findTranscriptMatches(entries, rawQuery,
    presenceRaw) {
  var q = searchQuery(rawQuery);
  if (!q || !Array.isArray(entries)) return [];
  var needle = q.toLowerCase(), out = [];
  entries.forEach(function (entry, index) {
    var fields = entrySearchFields(entry, presenceRaw),
      hit = null;
    for (var i = 0; i < fields.length; i++) {
      if (fields[i].text.toLowerCase().indexOf(needle) >= 0) {
        hit = fields[i].field;
        break;
      }
    }
    if (hit) {
      out.push({ index: index,
        id: entry && entry.id ? entry.id : null, field: hit });
    }
  });
  return out;
}
function highlightParts(text, rawQuery) {
  var s = String(text === undefined || text === null ? "" : text);
  var q = searchQuery(rawQuery);
  if (!q || !s) return [{ text: s, match: false }];
  var hay = s.toLowerCase(), needle = q.toLowerCase();
  var parts = [], pos = 0, hits = 0;
  while (hits < 50) {
    var at = hay.indexOf(needle, pos);
    if (at < 0) break;
    if (at > pos) parts.push({ text: s.slice(pos, at), match: false });
    parts.push({ text: s.slice(at, at + q.length), match: true });
    pos = at + q.length;
    hits++;
  }
  if (pos < s.length) {
    parts.push({ text: s.slice(pos), match: false });
  }
  return parts.length ? parts : [{ text: s, match: false }];
}
function searchStatusText(rawQuery, matchCount, total) {
  var q = searchQuery(rawQuery);
  var note = " Search covers only the " + total +
    " message(s) kept in this browser's retained transcript " +
    "window (synced entries included) — older or cleared " +
    "messages are not searched.";
  if (!q) return "Search the transcript kept here." + note;
  if (!matchCount) return "No matches for \\"" + q + "\\"." + note;
  return matchCount + " matching message(s) for \\"" + q + "\\"." + note;
}
/* transcript-search:end */

/* search-filters:start — pure search-filter logic,
 * node-tested by extraction; identical in both UIs.
 * Filters compose with the text query (AND): role
 * (all / mine / Devon's), has-media, saved only,
 * pinned only, and a date range (today / yesterday /
 * last 7 days / custom from-to). With no query,
 * active filters alone browse the retained window;
 * with neither, there is no search. Saved/pinned
 * match by entry id against the ids the UI passes in
 * (the visible saved/pin lists) — an entry with no id
 * can never be saved or pinned. Dates are calendar
 * days in the chat timezone the server reports, else
 * this browser's timezone; an entry with no recorded
 * time or no sequence number never matches a date
 * filter, and the status line says so. Junk filter
 * shapes read as no filter. Counts stay honest: only
 * the retained window. */
function cleanSearchDay(raw) {
  if (typeof raw !== \"string\") return \"\";
  var day = raw.trim();
  if (!/^\\d{4}-\\d{2}-\\d{2}$/.test(day)) return \"\";
  var d = new Date(day + \"T00:00:00Z\");
  if (isNaN(d.getTime()) ||
      d.toISOString().slice(0, 10) !== day) return \"\";
  return day;
}
function cleanSearchFilters(raw) {
  var f = { role: \"all\", media: false, saved: false,
    pinned: false, date: \"all\", from: \"\", to: \"\" };
  if (!raw || typeof raw !== \"object\") return f;
  if (raw.role === \"you\" || raw.role === \"devon\") {
    f.role = raw.role;
  }
  f.media = raw.media === true;
  f.saved = raw.saved === true;
  f.pinned = raw.pinned === true;
  if (raw.date === \"today\" || raw.date === \"yesterday\" ||
      raw.date === \"week\" || raw.date === \"custom\") {
    f.date = raw.date;
  }
  f.from = cleanSearchDay(raw.from);
  f.to = cleanSearchDay(raw.to);
  if (f.from && f.to && f.from > f.to) {
    var swap = f.from; f.from = f.to; f.to = swap;
  }
  return f;
}
function searchDateActive(raw) {
  var f = cleanSearchFilters(raw);
  if (f.date === \"custom\") return !!(f.from || f.to);
  return f.date !== \"all\";
}
function searchFiltersActive(raw) {
  var f = cleanSearchFilters(raw);
  return f.role !== \"all\" || f.media || f.saved ||
    f.pinned || searchDateActive(f);
}
function searchDateLabel(raw) {
  var f = cleanSearchFilters(raw);
  if (f.date === \"today\") return \"today\";
  if (f.date === \"yesterday\") return \"yesterday\";
  if (f.date === \"week\") return \"last 7 days\";
  if (f.date === \"custom\") {
    if (f.from && f.to) return f.from + \" to \" + f.to;
    if (f.from) return \"from \" + f.from;
    if (f.to) return \"until \" + f.to;
  }
  return \"\";
}
function searchFilterLabel(raw) {
  var f = cleanSearchFilters(raw), parts = [];
  if (f.role === \"you\") parts.push(\"from you\");
  if (f.role === \"devon\") parts.push(\"from Devon\");
  if (f.media) parts.push(\"with media\");
  if (f.saved) parts.push(\"saved only\");
  if (f.pinned) parts.push(\"pinned only\");
  var when = searchDateLabel(f);
  if (when) parts.push(when);
  return parts.join(\", \");
}
function searchDayOf(ts, tz) {
  if (typeof ts !== \"number\" || !isFinite(ts) ||
      ts <= 0 || ts >= 4102444800) return \"\";
  var opts = { year: \"numeric\", month: \"2-digit\",
    day: \"2-digit\" };
  if (typeof tz === \"string\" && tz.trim() &&
      tz.trim().length <= 80) {
    try {
      new Intl.DateTimeFormat(\"en\",
        { timeZone: tz.trim() });
      opts.timeZone = tz.trim();
    } catch (e) { /* fall back to browser timezone */ }
  }
  var parts = {};
  try {
    new Intl.DateTimeFormat(\"en-GB\", opts)
      .formatToParts(new Date(ts * 1000))
      .forEach(function (p) { parts[p.type] = p.value; });
  } catch (e) { return \"\"; }
  if (!parts.year || !parts.month || !parts.day) return \"\";
  return parts.year + \"-\" + parts.month + \"-\" + parts.day;
}
function searchDayShift(day, delta) {
  var d = new Date(day + \"T00:00:00Z\");
  if (isNaN(d.getTime())) return \"\";
  return new Date(d.getTime() + delta * 86400000)
    .toISOString().slice(0, 10);
}
function searchDateRange(raw, nowTs, tz) {
  var f = cleanSearchFilters(raw);
  if (!searchDateActive(f)) return null;
  if (f.date === \"custom\") {
    return { from: f.from, to: f.to };
  }
  var today = searchDayOf(
    (typeof nowTs === \"number\" && nowTs > 0)
      ? nowTs : Date.now() / 1000, tz);
  if (!today) return null;
  if (f.date === \"today\") return { from: today, to: today };
  if (f.date === \"yesterday\") {
    var y = searchDayShift(today, -1);
    return { from: y, to: y };
  }
  return { from: searchDayShift(today, -6), to: today };
}
function entryMatchesSearchDate(entry, raw, nowTs, tz) {
  var range = searchDateRange(raw, nowTs, tz);
  if (!range) return true;
  if (!entry || typeof entry.seq !== \"number\" ||
      !(entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)) return false;
  var day = searchDayOf(entry.ts, tz);
  if (!day) return false;
  if (range.from && day < range.from) return false;
  if (range.to && day > range.to) return false;
  return true;
}
function searchDateZoneNote(raw, tz) {
  if (!searchDateActive(raw)) return \"\";
  var zone = \"\";
  if (typeof tz === \"string\" && tz.trim() &&
      tz.trim().length <= 80) {
    try {
      new Intl.DateTimeFormat(\"en\",
        { timeZone: tz.trim() });
      zone = tz.trim();
    } catch (e) { zone = \"\"; }
  }
  return \" Dates are calendar days in \" +
    (zone ? \"the chat timezone (\" + zone + \")\"
      : \"this browser's timezone\") +
    \"; messages with no recorded time or no sequence \" +
    \"number never match a date filter.\";
}
function searchIdSet(list) {
  var set = Object.create(null);
  (Array.isArray(list) ? list : []).slice(0, 1000)
    .forEach(function (item) {
      var id = typeof item === \"string\" ? item
        : (item && typeof item.id === \"string\"
          ? item.id : null);
      if (id && /^[A-Za-z0-9_-]{1,128}$/.test(id)) {
        set[id] = true;
      }
    });
  return set;
}
function entryMatchesSearchFilters(entry, raw, savedIds,
    pinnedIds, nowTs, tz) {
  var f = cleanSearchFilters(raw);
  if (!entry) return false;
  var role = entry.role === \"user\" ? \"you\" : entry.role;
  if (f.role !== \"all\" && role !== f.role) return false;
  if (f.media) {
    var has = (Array.isArray(entry.attachments) &&
      entry.attachments.length > 0) || !!entry.media;
    if (!has) return false;
  }
  if (f.saved && !(entry.id &&
      searchIdSet(savedIds)[entry.id])) return false;
  if (f.pinned && !(entry.id &&
      searchIdSet(pinnedIds)[entry.id])) return false;
  if (!entryMatchesSearchDate(entry, f, nowTs, tz)) {
    return false;
  }
  return true;
}
function findFilteredMatches(entries, rawQuery, rawFilters,
    savedIds, pinnedIds, nowTs, tz, presenceRaw) {
  var q = searchQuery(rawQuery);
  var f = cleanSearchFilters(rawFilters);
  if (!Array.isArray(entries) ||
      (!q && !searchFiltersActive(f))) return [];
  var needle = q.toLowerCase(), out = [];
  entries.forEach(function (entry, index) {
    if (!entryMatchesSearchFilters(entry, f, savedIds,
        pinnedIds, nowTs, tz)) return;
    if (!q) {
      out.push({ index: index,
        id: entry && entry.id ? entry.id : null,
        field: \"filter\" });
      return;
    }
    var fields = entrySearchFields(entry, presenceRaw),
      hit = null;
    for (var i = 0; i < fields.length; i++) {
      if (fields[i].text.toLowerCase()
          .indexOf(needle) >= 0) {
        hit = fields[i].field;
        break;
      }
    }
    if (hit) {
      out.push({ index: index,
        id: entry && entry.id ? entry.id : null,
        field: hit });
    }
  });
  return out;
}
function searchFilterStatusText(rawQuery, rawFilters,
    matchCount, total, tz) {
  var q = searchQuery(rawQuery);
  var label = searchFilterLabel(rawFilters);
  if (!label) {
    return searchStatusText(q, matchCount, total);
  }
  var note = \" Search covers only the \" + total +
    \" message(s) kept in this browser's retained \" +
    \"transcript window (synced entries included) — \" +
    \"older or cleared messages are not searched.\" +
    searchDateZoneNote(rawFilters, tz);
  var what = q ? \"\\\"\" + q + \"\\\" (\" + label + \")\"
    : label;
  if (!matchCount) {
    return \"No matches for \" + what + \".\" + note;
  }
  return matchCount + \" matching message(s) for \" +
    what + \".\" + note;
}
/* search-filters:end */
function cleanEntry(r){if(!r||(r.role!=="you"&&r.role!=="devon")||
typeof r.text!=="string")return null;
if(r.deleted===true){var t={role:r.role,text:"",deleted:true};
if(typeof r.id==="string"&&/^[A-Za-z0-9_-]{1,128}$/.test(r.id))t.id=r.id;
if(typeof r.seq==="number"&&r.seq>0 && isFinite(r.seq) && r.seq <= 9007199254740991)t.seq=Math.floor(r.seq);
if(exportTs(r.ts))t.ts=exportTs(r.ts);
if(typeof r.deleted_device==="string"&&
/^[A-Za-z0-9_-]{8,64}$/.test(r.deleted_device))
t.deleted_device=r.deleted_device;
return t.id?t:null;}
var e={role:r.role,text:r.text.slice(0,20000).replace(/[\\uD800-\\uDBFF]$/, "")},list=entryAttachmentList(r);
if(r.role==="you"&&typeof r.sent_device==="string"&&
/^[A-Za-z0-9_-]{8,64}$/.test(r.sent_device))
e.sent_device=r.sent_device;
if(r.edited===true){e.edited=true;
if(typeof r.edited_device==="string"&&
/^[A-Za-z0-9_-]{8,64}$/.test(r.edited_device))
e.edited_device=r.edited_device;}
if(list.length){e.media=list[0];e.attachments=list;}
if(r.undelivered===true)e.undelivered=true;
if((r.queued===true||r.undelivered===true)&&
typeof r.client_id==="string"&&
/^[A-Za-z0-9_-]{1,128}$/.test(r.client_id)){
if(r.queued===true)e.queued=true;
e.client_id=r.client_id;}
if(!e.queued&&!e.undelivered&&(r.text_truncated===true||
r.text.length>20000))e.text_truncated=true;
if(typeof r.id==="string"&&/^[A-Za-z0-9_-]{1,128}$/.test(r.id))e.id=r.id;
if(typeof r.seq==="number"&&r.seq>0 && isFinite(r.seq) && r.seq <= 9007199254740991)e.seq=Math.floor(r.seq);
if(exportTs(r.ts))e.ts=exportTs(r.ts);
var q=cleanQuote(r.quote);if(q&&q.id!==e.id)e.quote=q;return e;}
function saveTranscript(){try{localStorage.setItem(TKEY,
JSON.stringify(transcript.slice(-100)));}catch(e){}}
function loadTranscript(){
try{var raw=JSON.parse(localStorage.getItem(TKEY)||"[]");
if(Array.isArray(raw))transcript=raw.map(cleanEntry).filter(Boolean).slice(-100);}catch(e){}
if(!transcript.length){try{var old=JSON.parse(sessionStorage.getItem("devon.console.log")||"[]");
if(Array.isArray(old))transcript=old.map(function(r){return Array.isArray(r)?
cleanEntry({role:r[0],text:String(r[1]||"")}):null;}).filter(Boolean).slice(-100);
if(transcript.length)saveTranscript();}catch(e){}}}

/* Transcript search DOM: highlights are <mark> elements built
 * from textContent/text nodes only — message text and the query
 * are never parsed as HTML. Jump scrolls the matching entry
 * into view in its transcript context and outlines it. */
var searchMatches=[],searchPos=-1,searchPainted=[];
function paintHighlighted(node,text,q){node.textContent="";
highlightParts(text,q).forEach(function(p){
if(p.match){var m=document.createElement("mark");
m.className="searchmark";m.textContent=p.text;node.appendChild(m);}
else node.appendChild(document.createTextNode(p.text));});}
function clearSearchPaint(){searchPainted.forEach(function(rec){
if(rec.line&&rec.line.parentNode)
rec.line.parentNode.removeChild(rec.line);});
searchPainted=[];
transcript.forEach(function(e){
if(e._body&&typeof e._displayText==="string")
renderRichText(e._body,e._displayText);
if(e._node&&e._node.classList)e._node.classList.remove("searchcurrent");});}
function currentSearchFilters(){
var role=document.getElementById("searchrole");
var media=document.getElementById("searchmedia");
var saved=document.getElementById("searchsaved");
var pinned=document.getElementById("searchpinned");
var when=document.getElementById("searchdate");
var from=document.getElementById("searchfrom");
var to=document.getElementById("searchto");
var custom=!!(when&&when.value==="custom");
[from,to].forEach(function(input){
if(input)input.hidden=!custom;});
return cleanSearchFilters({
role:role?role.value:"all",
media:!!(media&&media.checked),
saved:!!(saved&&saved.checked),
pinned:!!(pinned&&pinned.checked),
date:when?when.value:"all",
from:from?from.value:"",
to:to?to.value:""});}
function searchStatusLine(q){
var status=document.getElementById("searchstatus");if(!status)return;
var prefix=searchMatches.length&&searchPos>=0?
"Match "+(searchPos+1)+" of "+searchMatches.length+". ":"";
status.textContent=prefix+
searchFilterStatusText(q,currentSearchFilters(),
searchMatches.length,transcript.length,tzName);}
function markSearchCurrent(scroll){
transcript.forEach(function(e){
if(e._node&&e._node.classList)e._node.classList.remove("searchcurrent");});
var m=searchMatches[searchPos];
var e=m&&transcript[m.index];
if(e&&e._node){if(e._node.classList)e._node.classList.add("searchcurrent");
if(scroll&&e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}}
function applyTranscriptSearch(jumpFirst){
var input=document.getElementById("search");
var q=searchQuery(input?input.value:"");
clearSearchPaint();
var filters=currentSearchFilters();
searchMatches=findFilteredMatches(transcript,q,filters,
visibleSaved(savedList,syncFloor),
visiblePins(pins,syncFloor),
Date.now()/1000,tzName,presenceSynced);
if(typeof searchDeepLinkMirror==="function")
searchDeepLinkMirror();
if(!q&&!searchFiltersActive(filters)){
searchPos=-1;searchStatusLine(q);return;}
if(searchPos>=searchMatches.length)
searchPos=searchMatches.length-1;
searchMatches.forEach(function(m){
var e=transcript[m.index];if(!e)return;
if(e._body&&typeof e._displayText==="string"&&
highlightParts(e._displayText,q).some(function(p){return p.match;}))
paintHighlighted(e._body,e._displayText,q);
if(!q)return;
var needle=q.toLowerCase();
var fields=entrySearchFields(e,presenceSynced).filter(function(f){
return f.field!=="text"&&
f.text.toLowerCase().indexOf(needle)>=0;});
if(fields.length&&e._node){
var line=document.createElement("div");line.className="searchline";
fields.forEach(function(f,i){
if(i)line.appendChild(document.createTextNode(" · "));
var span=document.createElement("span");
paintHighlighted(span,f.text,q);line.appendChild(span);});
e._node.appendChild(line);
searchPainted.push({entry:e,line:line});}});
if(jumpFirst&&searchMatches.length){searchPos=0;
markSearchCurrent(true);}
else if(searchPos>=0&&searchMatches.length)
markSearchCurrent(false);
searchStatusLine(q);
if(typeof searchDeepLinkMirror==="function")
searchDeepLinkMirror();}
function jumpTranscriptSearch(delta){
if(!searchMatches.length)return;
searchPos=(searchPos+delta+searchMatches.length)%
searchMatches.length;
markSearchCurrent(true);
var input=document.getElementById("search");
searchStatusLine(searchQuery(input?input.value:""));}
function clearTranscriptSearch(){
var input=document.getElementById("search");
if(input)input.value="";
var role=document.getElementById("searchrole");
if(role)role.value="all";
["searchmedia","searchsaved","searchpinned"]
.forEach(function(id){
var box=document.getElementById(id);
if(box)box.checked=false;});
var when=document.getElementById("searchdate");
if(when)when.value="all";
["searchfrom","searchto"].forEach(function(id){
var input=document.getElementById(id);
if(input){input.value="";input.hidden=true;}});
searchPos=-1;applyTranscriptSearch(false);}
var pendingReply=null,pins=[],reactions=[],savedList=[],savedOpen=false;
var reminderList=[],remindersOpen=false,remindTarget=null;
function setReply(entry){if(!canReply(entry))return;
pendingReply={id:entry.id,role:entry.role,text:entry.text};
if(entry.sent_device)pendingReply.device=entry.sent_device;
var bar=document.getElementById("replybar"),
label=document.getElementById("replytext");
if(bar&&label){label.textContent=quoteLabel(pendingReply,presenceSynced);bar.hidden=false;}
saveDraft();
var box=document.getElementById("text");if(box)box.focus();}
function clearReply(){pendingReply=null;
var bar=document.getElementById("replybar");if(bar)bar.hidden=true;
saveDraft();}
/* Draft autosave DOM: composer text + pending quote persist
   per browser and restore on reload; attachments are counted
   only, never stored, and the status line says so. The draft
   clears when a send is captured (delivered or queued) and
   never sends itself. Storage refusal is said in words. */
function draftAttachCount(){
return (typeof pickedFiles!=="undefined"&&pickedFiles?
pickedFiles.length:0)+
(typeof recordedFile!=="undefined"&&recordedFile?1:0);}
draftSyncComposer=function(){
var box=document.getElementById("text");
return buildDraft(box?box.value:"",pendingReply,
draftAttachCount(),0);};
var lastDraftNotice=null;
function draftDeviceName(device){
return (typeof deviceLabelFor==="function")
?deviceLabelFor(device,presenceSynced):"";}
draftNameRender=function(){
if(!lastDraftNotice)return;
var status=document.getElementById("draftstatus");
if(!status||status.textContent!==lastDraftNotice.text)return;
var text=lastDraftNotice.plan==="conflict"
?draftConflictNote(draftDeviceName(lastDraftNotice.device))
:draftSyncNotice(lastDraftNotice.synced,
draftDeviceName(lastDraftNotice.device));
lastDraftNotice.text=text;status.textContent=text;};
draftSyncAppliers.push(function(plan,synced,device){
var status=document.getElementById("draftstatus");
if(plan==="error"){
if(status)status.textContent=draftSyncError;
return;}
if(plan==="conflict"){
var conflictText=draftConflictNote(draftDeviceName(device));
lastDraftNotice={plan:plan,synced:synced,device:device,text:conflictText};
if(status)status.textContent=conflictText;
return;}
if(plan==="saved"){
if(status&&synced)status.textContent=
draftSavedNote(synced)+
" Synced to your other devices.";
return;}
var box=document.getElementById("text");
if(box)box.value=synced?synced.text:"";
pendingReply=synced&&synced.quote?synced.quote:null;
var bar=document.getElementById("replybar"),
label=document.getElementById("replytext");
if(bar&&label){
label.textContent=quoteLabel(pendingReply,presenceSynced);
bar.hidden=!pendingReply;}
try{
["devon.web.draft.v1","devon.console.draft.v1"]
.forEach(function(key){
if(synced)localStorage.setItem(key,
JSON.stringify(synced));
else localStorage.removeItem(key);});
}catch(e){}
var noticeText=draftSyncNotice(synced,draftDeviceName(device));
lastDraftNotice={plan:plan,synced:synced,device:device,text:noticeText};
if(status)status.textContent=noticeText;});
function saveDraft(){
var box=document.getElementById("text");
var draft=buildDraft(box?box.value:"",pendingReply,
draftAttachCount(),Date.now());
draftSyncRecord(draft);
ownerTypingActivity(!!(box&&box.value));
var status=document.getElementById("draftstatus");
try{
if(draft){localStorage.setItem(DKEY,JSON.stringify(draft));
if(status)status.textContent=draftSavedNote(draft);}
else{localStorage.removeItem(DKEY);
if(status)status.textContent="";}
}catch(e){
if(status)status.textContent=draft?
"Draft could not be saved in this browser "+
"(storage refused) - it will not survive a reload.":"";}}
function clearDraft(){
draftSyncRecord(null);
ownerTypingActivity(false);
try{localStorage.removeItem(DKEY);}catch(e){}
var status=document.getElementById("draftstatus");
if(status)status.textContent="";}
function restoreDraft(){
var draft=null;
try{draft=parseDraft(localStorage.getItem(DKEY));}
catch(e){draft=null;}
if(!draft)return;
var box=document.getElementById("text");
if(box&&draft.text)box.value=draft.text;
if(draft.quote){pendingReply=draft.quote;
var bar=document.getElementById("replybar"),
label=document.getElementById("replytext");
if(bar&&label){label.textContent=quoteLabel(pendingReply,presenceSynced);
bar.hidden=false;}}
var status=document.getElementById("draftstatus");
if(status)status.textContent=draftNotice(draft);}
function quoteBlock(e){var q=cleanQuote(e&&e.quote);if(!q)return null;
var d=document.createElement("div");d.className="quote";
d.textContent=quoteLabel(q,presenceSynced);return d;}
function replyButton(e){if(!canReply(e))return null;
var b=document.createElement("button");b.type="button";
b.className="reply";b.textContent="Reply";
b.onclick=function(){setReply(e);};return b;}
function applyLocalUpdate(raw){var e=cleanEntry(raw);if(!e||!e.id)return;
transcript=applyTranscriptUpdate(transcript,e).slice(-100);
if(pendingReply&&pendingReply.id===e.id)clearReply();
saveTranscript();renderAll();}
function editDeleteButtons(e,row){if(!canEditEntry(e))return;
var eb=document.createElement("button");eb.type="button";
eb.className="editbtn";eb.textContent="Edit";
eb.onclick=function(){startEdit(e,row);};row.appendChild(eb);
var db=document.createElement("button");db.type="button";
db.className="deletebtn";db.textContent="Delete";
db.onclick=function(){
if(!confirm("Delete this message from the synced transcript "+
"on every device? Devon already received it; this removes "+
"the shared record."))return;
call("/console/transcript/delete",{method:"POST",
body:JSON.stringify({id:e.id,
device:placeDevice()})}).then(function(d){
applyLocalUpdate(d.entry);meta.textContent=
"Message deleted everywhere the synced transcript shows.";
}).catch(function(err){meta.textContent=
"Could not delete: "+err.message;});};
row.appendChild(db);}
function startEdit(e,row){
if(row.querySelector(".editbox"))return;
var box=document.createElement("textarea");box.className="editbox";
box.value=e.text;box.setAttribute("aria-label","Edit message");
row.appendChild(box);box.focus();
var save=document.createElement("button");save.type="button";
save.className="editbtn";save.textContent="Save edit";
var cancel=document.createElement("button");cancel.type="button";
cancel.className="editbtn";cancel.textContent="Cancel";
function done(){[box,save,cancel].forEach(function(n){
if(n.parentNode)n.parentNode.removeChild(n);});}
cancel.onclick=done;
save.onclick=function(){var text=box.value;
if(!text.trim()){meta.textContent=
"Edited text cannot be empty — delete the message instead.";
return;}
if(text.length>20000){meta.textContent=
"Edited text is over 20000 characters — shorten it; "+
"nothing was changed.";return;}
call("/console/transcript/edit",{method:"POST",
body:JSON.stringify({id:e.id,text:text,
device:placeDevice()})}).then(function(d){
done();applyLocalUpdate(d.entry);meta.textContent=
"Message edited; other devices pick it up on next sync.";
}).catch(function(err){meta.textContent=
"Could not edit: "+err.message;});};
row.appendChild(save);row.appendChild(cancel);}
function refreshPinButtons(){
document.querySelectorAll("button.pinbtn").forEach(function(b){
b.textContent=isPinned(pins,b.getAttribute("data-pin-id"))?
"Unpin":"Pin";});}
function jumpToPin(pin){
var e=null;transcript.forEach(function(x){
if(x.id===pin.id)e=x;});
if(!e||!e._node){meta.textContent=
"That pinned message is not in this browser's retained "+
"window — it is still pinned on Devon and shows on devices "+
"that kept it.";return;}
transcript.forEach(function(x){
if(x._node)x._node.classList.remove("pincurrent");});
e._node.classList.add("pincurrent");
if(e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}
function setPin(id,want){
return call("/console/transcript/pin",{method:"POST",
body:JSON.stringify({id:id,pinned:want,
device:placeDevice()})}).then(function(d){
pins=cleanPins(d.pins);renderPins();refreshPinButtons();
meta.textContent=want?
"Pinned — it now shows on every synced device.":
"Unpinned everywhere the synced transcript shows.";
}).catch(function(err){meta.textContent=
"Could not "+(want?"pin":"unpin")+": "+err.message;});}
function renderPins(){renderMarksOverview();var bar=document.getElementById("pinbar");
var filters=document.getElementById("pinfilters");
var shown=visiblePins(pins,syncFloor);
if(filters)filters.hidden=!shown.length;
if(!bar)return;bar.innerHTML="";
bar.hidden=!shown.length;
if(!shown.length)return;
var search=document.getElementById("pinsearch");
var role=document.getElementById("pinrole");
var media=document.getElementById("pinmedia");
var retainedIds=transcript.filter(function(e){
return e&&e.id&&!(typeof e.seq==="number"&&syncFloor>0&&
e.seq<=syncFloor);}).map(function(e){return e.id;});
var panel=filterPins(pins,syncFloor,
search?search.value:"",role?role.value:"all",
media?media.value:"all",retainedIds,presenceSynced);
var status=document.getElementById("pinstatus");
if(status)status.textContent=pinnedSearchHeader(panel);
if(!panel.items.length){var empty=document.createElement("div");
empty.className="pinempty";
empty.textContent="No pinned message matches those filters.";
bar.appendChild(empty);return;}
panel.items.forEach(function(pin){
var item=document.createElement("div");item.className="pinitem";
var jump=document.createElement("button");jump.type="button";
jump.className="pinjump";
jump.textContent=pinLabel(pin,presenceSynced)+
(pin.retained?"":" · outside this browser's retained window");
jump.onclick=function(){jumpToPin(pin);};
item.appendChild(jump);
var un=document.createElement("button");un.type="button";
un.className="pinunpin";un.textContent="Unpin";
un.onclick=function(){setPin(pin.id,false);};
item.appendChild(un);bar.appendChild(item);});}
function pinButton(e){if(!canPinEntry(e))return null;
var b=document.createElement("button");b.type="button";
b.className="pinbtn";if(b.setAttribute)b.setAttribute("data-pin-id",e.id);
b.textContent=isPinned(pins,e.id)?"Unpin":"Pin";
b.onclick=function(){setPin(e.id,!isPinned(pins,e.id));};
return b;}
function refreshSaveButtons(){
document.querySelectorAll("button.savebtn").forEach(function(b){
b.textContent=isSaved(savedList,b.getAttribute("data-save-id"))?
"Unsave":"Save";});}
function jumpToSaved(item){
var e=null;transcript.forEach(function(x){
if(x.id===item.id)e=x;});
if(!e||!e._node){meta.textContent=
"That saved message is not in this browser's retained "+
"window — it is still saved on Devon and shows on devices "+
"that kept it.";return;}
transcript.forEach(function(x){
if(x._node)x._node.classList.remove("savedcurrent");});
e._node.classList.add("savedcurrent");
if(e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}
function setSaved(id,want){
return call("/console/transcript/save",{method:"POST",
body:JSON.stringify({id:id,saved:want,
device:placeDevice()})}).then(function(d){
savedList=cleanSaved(d.saved_list);renderSaved();refreshSaveButtons();
meta.textContent=want?
"Saved — find it under Saved on every synced device.":
"Unsaved everywhere the synced transcript shows.";
}).catch(function(err){meta.textContent=
"Could not "+(want?"save":"unsave")+": "+err.message;});}
function renderSaved(){renderMarksOverview();var bar=document.getElementById("savedbar");
var toggle=document.getElementById("savedtoggle");
var filters=document.getElementById("savedfilters");
var shown=visibleSaved(savedList,syncFloor);
if(toggle){toggle.textContent=savedToggleLabel(shown.length,savedOpen);
toggle.setAttribute("aria-expanded",savedOpen?"true":"false");}
if(filters)filters.hidden=!savedOpen;
if(!bar)return;bar.innerHTML="";bar.hidden=!savedOpen;
if(!savedOpen)return;
var search=document.getElementById("savedsearch");
var role=document.getElementById("savedrole");
var media=document.getElementById("savedmedia");
var retainedIds=transcript.filter(function(e){
return e&&e.id&&!(typeof e.seq==="number"&&syncFloor>0&&
e.seq<=syncFloor);}).map(function(e){return e.id;});
var panel=filterSaved(savedList,syncFloor,
search?search.value:"",role?role.value:"all",
media?media.value:"all",retainedIds,presenceSynced);
var status=document.getElementById("savedstatus");
if(status)status.textContent=savedSearchHeader(panel);
if(!panel.items.length){var empty=document.createElement("div");
empty.className="savedempty";
empty.textContent=panel.total?
"No saved message matches those filters.":
"No saved messages here yet — Save on any "+
"message keeps it in this list on every synced device.";
bar.appendChild(empty);return;}
panel.items.forEach(function(item){
var row=document.createElement("div");row.className="saveditem";
var jump=document.createElement("button");jump.type="button";
jump.className="savedjump";
jump.textContent=savedLabel(item,presenceSynced)+
(item.retained?"":" · outside this browser's retained window");
jump.onclick=function(){jumpToSaved(item);};
row.appendChild(jump);
var un=document.createElement("button");un.type="button";
un.className="savedunsave";un.textContent="Unsave";
un.onclick=function(){setSaved(item.id,false);};
row.appendChild(un);bar.appendChild(row);});}
function saveButton(e){if(!canSaveEntry(e))return null;
var b=document.createElement("button");b.type="button";
b.className="savebtn";if(b.setAttribute)b.setAttribute("data-save-id",e.id);
b.textContent=isSaved(savedList,e.id)?"Unsave":"Save";
b.onclick=function(){setSaved(e.id,!isSaved(savedList,e.id));};
return b;}
var savedToggleBtn=document.getElementById("savedtoggle");
if(savedToggleBtn)savedToggleBtn.onclick=function(){
savedOpen=!savedOpen;renderSaved();};
["pinsearch","pinrole","pinmedia"].forEach(function(id){
var control=document.getElementById(id);
if(control){control.oninput=function(){renderPins();};
control.onchange=function(){renderPins();};}});
["savedsearch","savedrole","savedmedia"].forEach(function(id){
var control=document.getElementById(id);
if(control){control.oninput=function(){renderSaved();};
control.onchange=function(){renderSaved();};}});
function jumpToReminder(item){
var e=null;transcript.forEach(function(x){
if(x.id===item.id)e=x;});
if(!e||!e._node){meta.textContent=
"That message is not in this browser's retained "+
"window — the reminder is still set on Devon and shows "+
"on devices that kept it.";return;}
transcript.forEach(function(x){
if(x._node)x._node.classList.remove("savedcurrent");});
e._node.classList.add("savedcurrent");
if(e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}
function renderReminders(){renderPendingOverview();var bar=document.getElementById("remindbar");
var toggle=document.getElementById("remindtoggle");
var filters=document.getElementById("remindfilters");
var shown=visibleReminders(reminderList,syncFloor);
if(toggle){toggle.textContent=reminderToggleLabel(shown.length,remindersOpen);
toggle.setAttribute("aria-expanded",remindersOpen?"true":"false");}
if(filters)filters.hidden=!remindersOpen;
if(!bar)return;bar.innerHTML="";bar.hidden=!remindersOpen;
if(!remindersOpen)return;
var search=document.getElementById("remindsearch");
var role=document.getElementById("remindrole");
var media=document.getElementById("remindmedia");
var retainedIds=transcript.filter(function(e){return e&&e.id&&
!(typeof e.seq==="number"&&syncFloor>0&&e.seq<=syncFloor);})
.map(function(e){return e.id;});
var panel=filterReminders(reminderList,syncFloor,
search?search.value:"",role?role.value:"all",
media?media.value:"all",retainedIds,presenceSynced);
var status=document.getElementById("remindstatus");
if(status)status.textContent=reminderSearchHeader(panel);
if(!panel.items.length){var empty=document.createElement("div");
empty.className="remindempty";
empty.textContent=panel.total?
"No pending reminder matches those filters.":
"No reminders pending — Remind on any message and Devon "+
"will surface it again at the time you pick, on every "+
"synced device.";
bar.appendChild(empty);return;}
panel.items.forEach(function(item){
var row=document.createElement("div");row.className="reminditem";
var jump=document.createElement("button");jump.type="button";
jump.className="remindjump";
jump.textContent=reminderLabel(item,Date.now(),presenceSynced)+(item.retained?
"":" · outside this browser's retained window");
jump.onclick=function(){jumpToReminder(item);};
row.appendChild(jump);
[["1h","Snooze +1h"],["tomorrow","Snooze tomorrow 9am"]]
.forEach(function(pair){
var sn=document.createElement("button");sn.type="button";
sn.className="remindcancel";sn.textContent=pair[1];
sn.onclick=function(){snoozeReminder(item,pair[0]);};
row.appendChild(sn);});
var un=document.createElement("button");un.type="button";
un.className="remindcancel";un.textContent="Cancel reminder";
un.onclick=function(){cancelReminder(item.reminder_id);};
row.appendChild(un);bar.appendChild(row);});}
function snoozeReminder(item,kind){
var atMs=snoozeReminderAt(kind,item,Date.now());
var check=remindValidate(atMs,Date.now());
if(!check.ok){meta.textContent=check.error;return;}
call("/console/reminders/snooze",{method:"POST",
body:JSON.stringify({id:item.reminder_id,
remind_at:atMs/1000})}).then(function(d){
reminderList=cleanReminders(d.reminders);renderReminders();
meta.textContent="Reminder snoozed — Devon will surface "+
"that message "+reminderWhenText(atMs,Date.now())+
", on every synced device.";}).catch(function(err){
meta.textContent="Could not snooze the reminder: "+
err.message;});}
function closeRemindChooser(){remindTarget=null;
var box=document.getElementById("remindchooser");
if(box)box.hidden=true;}
function openRemindChooser(entry){
if(!canRemindEntry(entry))return;
remindTarget={id:entry.id,role:entry.role,text:entry.text};
var box=document.getElementById("remindchooser");
var label=document.getElementById("remindchooserlabel");
if(label)label.textContent="Remind me about this message:";
if(box){box.hidden=false;
if(box.scrollIntoView)box.scrollIntoView({block:"center"});}}
function setReminder(atMs){
if(!remindTarget)return;
var check=remindValidate(atMs,Date.now());
if(!check.ok){meta.textContent=check.error;return;}
var id=remindTarget.id;
call("/console/reminders",{method:"POST",
body:JSON.stringify({id:id,remind_at:atMs/1000,device:placeDevice()})}).then(function(d){
reminderList=cleanReminders(d.reminders);renderReminders();
closeRemindChooser();
meta.textContent="Reminder set — Devon will surface that "+
"message "+reminderWhenText(atMs,Date.now())+
", on every synced device.";
}).catch(function(err){meta.textContent=
"Could not set the reminder: "+err.message;});}
function cancelReminder(reminderId){
call("/console/reminders/cancel",{method:"POST",
body:JSON.stringify({id:reminderId})}).then(function(d){
reminderList=cleanReminders(d.reminders);renderReminders();
meta.textContent="Reminder cancelled everywhere the "+
"synced transcript shows.";
}).catch(function(err){meta.textContent=
"Could not cancel the reminder: "+err.message;});}
function remindButton(e){if(!canRemindEntry(e))return null;
var b=document.createElement("button");b.type="button";
b.className="remindbtn";if(b.setAttribute)b.setAttribute("data-remind-id",e.id);
b.textContent="Remind";
b.onclick=function(){openRemindChooser(e);};
return b;}
["remindsearch","remindrole","remindmedia"].forEach(function(id){
var control=document.getElementById(id);
if(control){control.oninput=function(){renderReminders();};
control.onchange=function(){renderReminders();};}});
var remindToggleBtn=document.getElementById("remindtoggle");
if(remindToggleBtn)remindToggleBtn.onclick=function(){
remindersOpen=!remindersOpen;renderReminders();};
var remind1hBtn=document.getElementById("remind1h");
if(remind1hBtn)remind1hBtn.onclick=function(){
setReminder(remindPresetAt("1h",Date.now()));};
var remindTomorrowBtn=document.getElementById("remindtomorrow");
if(remindTomorrowBtn)remindTomorrowBtn.onclick=function(){
setReminder(remindPresetAt("tomorrow",Date.now()));};
var remindCustomBtn=document.getElementById("remindcustomset");
if(remindCustomBtn)remindCustomBtn.onclick=function(){
var input=document.getElementById("remindcustom");
setReminder(input?new Date(input.value).getTime():NaN);};
var remindChooserCancel=document.getElementById("remindchoosercancel");
if(remindChooserCancel)remindChooserCancel.onclick=function(){
closeRemindChooser();};
function jumpToThreadItem(item){
var e=null;transcript.forEach(function(x){
if(x.id===item.id)e=x;});
if(!e||!e._node){meta.textContent=
"That message is not in this browser's retained window.";
return;}
transcript.forEach(function(x){
if(x._node)x._node.classList.remove("savedcurrent");});
e._node.classList.add("savedcurrent");
if(e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}
function closeThread(){
var bar=document.getElementById("threadbar");
if(bar){bar.innerHTML="";bar.hidden=true;}
if(typeof threadDeepLinkId==="string"&&threadDeepLinkId){
threadDeepLinkId="";threadDeepLinkPending="";
panelDeepLinkSync();}}
function openThread(entry,keepScroll){
var bar=document.getElementById("threadbar");
if(!bar||!entry)return;
threadDeepLinkId=threadDeepLinkEntryId(entry)||
threadDeepLinkCleanId(entry.id);
if(threadDeepLinkPending!==threadDeepLinkId)
threadDeepLinkPending="";
var thread=buildThread(transcript,entry.id,presenceSynced);
bar.innerHTML="";
if(!thread){bar.hidden=false;
var empty=document.createElement("div");
empty.className="threadempty";
empty.textContent="That message is not in this browser's "+
"retained window, so its thread cannot be shown.";
bar.appendChild(empty);panelDeepLinkSync();return;}
var head=document.createElement("div");
head.className="threadhead";
var title=document.createElement("span");
title.className="threadtitle";
title.textContent=threadTitle(thread);
head.appendChild(title);
var close=document.createElement("button");close.type="button";
close.className="threadclose";close.textContent="Close thread";
close.onclick=function(){closeThread();};
head.appendChild(close);
var threadLink=document.createElement("button");
threadLink.type="button";
threadLink.className="threadcopylink";
threadLink.textContent="Copy thread link";
if(threadLink.setAttribute)threadLink.setAttribute(
"aria-label","Copy link to this thread");
threadLink.onclick=function(){
var url=threadDeepLinkUrl(location.origin,
location.pathname,panelNavStack,msgDeepLinkId,
threadDeepLinkId);
copyTextToClipboard(url,threadLink,
threadDeepLinkFeedback,"Copy thread link");};
head.appendChild(threadLink);bar.appendChild(head);
thread.items.forEach(function(item){
var row=document.createElement("div");
row.className="threaditem"+
(item.relation==="focus"?" threadfocus":"");
if(item.relation==="missing"){
var miss=document.createElement("span");
miss.className="threadmissing";
miss.textContent=threadLabel(item);
row.appendChild(miss);
}else{
var jump=document.createElement("button");jump.type="button";
jump.className="threadjump";
jump.textContent=threadLabel(item);
jump.onclick=function(){jumpToThreadItem(item);};
row.appendChild(jump);}
bar.appendChild(row);});
bar.hidden=false;
if(bar.scrollIntoView&&!keepScroll)bar.scrollIntoView({block:"center"});
panelDeepLinkSync();}
function threadButton(e){
if(!hasThread(transcript,e))return null;
var b=document.createElement("button");b.type="button";
b.className="threadbtn";
if(b.setAttribute)b.setAttribute("data-thread-id",e.id);
b.textContent="Thread";
b.onclick=function(){openThread(e);};
return b;}
function refreshReactions(){
if(!document.querySelectorAll)return;
var shown=visibleReactions(reactions,syncFloor);
document.querySelectorAll(".reactbar").forEach(function(bar){
var cur=reactionFor(shown,bar.getAttribute("data-react-id"));
bar.querySelectorAll("button.reactbtn").forEach(function(b){
var on=b.getAttribute("data-emoji")===cur;
b.className="reactbtn"+(on?" on":"");
b.setAttribute("aria-pressed",on?"true":"false");});});renderReactionsPanel();}
function setReaction(id,emoji){
return call("/console/transcript/react",{method:"POST",
body:JSON.stringify({id:id,emoji:emoji,device:placeDevice()})}).then(function(d){
reactions=cleanReactions(d.reactions);refreshReactions();
meta.textContent=d.emoji?
"Reacted "+d.emoji+" — it now shows on every synced device.":
"Reaction removed everywhere the synced transcript shows.";
}).catch(function(err){meta.textContent=
"Could not react: "+err.message;});}
function reactionBar(e){if(!canReactEntry(e))return null;
var bar=document.createElement("div");bar.className="reactbar";
if(bar.setAttribute){bar.setAttribute("data-react-id",e.id);
bar.setAttribute("aria-label","React to this message");}
REACTION_EMOJIS.forEach(function(emoji){
var b=document.createElement("button");b.type="button";
b.className="reactbtn";b.textContent=emoji;
if(b.setAttribute){b.setAttribute("data-emoji",emoji);
b.setAttribute("aria-pressed","false");
b.setAttribute("aria-label","React "+emoji);}
b.onclick=function(){setReaction(e.id,
nextReaction(reactionFor(visibleReactions(reactions,syncFloor),e.id),emoji));};
bar.appendChild(b);});
return bar;}
function noteTimezone(d){
if(!d||typeof d.timezone!=="string")return;
var zone=cleanTimezone(d.timezone);
if(zone===tzName)return;
tzName=zone;
try{if(zone)localStorage.setItem(TZKEY,zone);
else localStorage.removeItem(TZKEY);}catch(e){}
if(transcript.length)renderAll();}
function appendStampDivider(like){
var div=stampDivider(lastStampDay,like,tzName,Date.now()/1000);
lastStampDay=div.day;
if(!div.label)return;
var node=document.createElement("div");
node.className="datedivider";node.textContent=div.label;
node.title=timezoneNote(tzName);log.appendChild(node);}
var sentNameSig=null;
function sentNameRender(){
var sig=transcript.map(function(e){var q=e.quote&&e.quote.device?
e.quote.device:"";return (e.sent_device||q)?
(e.sent_device||"")+":"+q+":"+(typeof deviceLabelFor==="function"?
deviceLabelFor(e.sent_device||q,presenceSynced)+"/"+
deviceLabelFor(q,presenceSynced):""):"";}).join("|");
if(sig===sentNameSig)return;sentNameSig=sig;
if(transcript.length)renderAll();
if(typeof refreshLightboxCaption==="function")
refreshLightboxCaption();
var tb=document.getElementById("threadbar");
if(tb&&!tb.hidden&&typeof threadDeepLinkId==="string"&&threadDeepLinkId){
var te=null;transcript.forEach(function(e){
if(e.id===threadDeepLinkId)te=e;});
openThread(te||{id:threadDeepLinkId},true);}}
function stampNode(like){
var stamp=entryStamp(like,tzName,
like&&like.sent_device&&typeof deviceLabelFor==="function"?
deviceLabelFor(like.sent_device,presenceSynced):"");
var node=document.createElement("div");
node.className="stamp";node.textContent=stamp.text;
node.title=stamp.title;
if(node.setAttribute)node.setAttribute("aria-label",stamp.title);
return node;}
function renderText(e){var d=document.createElement("div");
d.className="row "+e.role+(e.undelivered?" undelivered":"")+
(e.queued?" queued":"")+(e.deleted?" deleted":"");
var q=quoteBlock(e);if(q)d.appendChild(q);
var body=document.createElement("div");
var displayText=e.deleted?deletedEntryText():
e.queued?queuedEntryText(e.text):
(e.undelivered?"Undelivered — ":"")+e.text;
renderRichText(body,displayText);
d.appendChild(body);
if(e.edited&&!e.deleted){var em=document.createElement("div");
em.className="editedmark";em.textContent="(edited)";
d.appendChild(em);}
d.appendChild(stampNode(e));
var rb=replyButton(e);if(rb)d.appendChild(rb);
d.appendChild(copyButton(e));
var linkBtn=copyLinkButton(e);if(linkBtn)d.appendChild(linkBtn);
var lb=listenButton(e);if(lb)d.appendChild(lb);
if(e.queued&&e.client_id){var cb=document.createElement(
"button");cb.type="button";cb.className="cancelqueued";
cb.textContent="Cancel queued";
cb.onclick=function(){cancelQueued(e.client_id);};
d.appendChild(cb);}
editDeleteButtons(e,d);
var pb=pinButton(e);if(pb)d.appendChild(pb);
var svb=saveButton(e);if(svb)d.appendChild(svb);
var rmb=remindButton(e);if(rmb)d.appendChild(rmb);
var thb=threadButton(e);if(thb)d.appendChild(thb);
var xb=reactionBar(e);if(xb)d.appendChild(xb);
Object.defineProperty(e,"_body",{value:body,configurable:true});
Object.defineProperty(e,"_displayText",
{value:displayText,configurable:true});
Object.defineProperty(e,"_node",{value:d,configurable:true});
Object.defineProperty(e,"_replyBtn",{value:rb,configurable:true});
var wasNearText=unreadNear();appendStampDivider(e);
log.appendChild(d);
if(wasNearText||e.role==="you")window.scrollTo(0,document.body.scrollHeight);return d;}
function add(who,text,opts){var e={role:who,text:String(text)};
if(opts&&opts.undelivered)e.undelivered=true;
if(opts&&opts.id)e.id=opts.id;if(opts&&opts.seq)e.seq=opts.seq;
if(opts&&stampTs(opts.ts))e.ts=opts.ts;
else if(opts&&opts.persist===false)e.ts=Date.now()/1000;
if(opts&&opts.quote){var q=cleanQuote(opts.quote);if(q)e.quote=q;}
Object.defineProperty(e,"_node",
{value:renderText(e),configurable:true});
if(!opts||opts.persist!==false){transcript.push(e);saveTranscript();}
refreshUnread(true);return e;}
function renderEntry(e){if(e.deleted){renderText(e);return;}
var list=e.attachments&&e.attachments.length?e.attachments:(e.media?[e.media]:[]);
if(list.length)list.forEach(function(m,i){
renderMedia(m,e.role,e.undelivered,i===0?e:null,e.ts,e);
});else renderText(e);}
function renderAll(){var wasNearAll=unreadNear();
var prevY=window.scrollY;log.innerHTML="";
lastStampDay="";
readAloudState.adopted=false;
transcript.forEach(renderEntry);
if(readAloudState.btn&&!readAloudState.adopted)
stopReadAloud();
renderPins();renderSaved();renderReminders();refreshReactions();
renderStats();renderGallery();renderLinks();renderCode();renderReactionsPanel();renderThreadsPanel();renderOutboxPanel();renderUndeliveredPanel();renderEditedPanel();renderQuotedPanel();renderVoicePanel();renderDocumentsPanel();renderImagesPanel();renderVideoPanel();renderAttachmentsOverview();renderActivityOverview();renderPendingOverview();renderMarksOverview();renderConversationOverview();renderContentOverview();renderHomeOverview();
var si=document.getElementById("search");
if(si&&(searchQuery(si.value)||
searchFiltersActive(currentSearchFilters())))
applyTranscriptSearch(false);
if(!wasNearAll)window.scrollTo(0,prevY);
else window.scrollTo(0,document.body.scrollHeight);
refreshUnread(true);msgDeepLinkPaint();threadDeepLinkPaint();}
/* Offline outbox DOM: queued sends persist in localStorage
 * (payload included, bounds in the pure block above), render
 * as queued transcript entries with a Cancel button, and
 * flush head-first with backoff on load / online / timer.
 * The server dedupes client_id, so a retry after a lost
 * response delivers exactly once. */
var OKEY="devon.console.outbox.v1",outbox=[],outboxTimer=null,
outboxBusy=false;
function loadOutbox(){try{outbox=cleanOutbox(
JSON.parse(localStorage.getItem(OKEY)||"[]"));}
catch(e){outbox=[];}}
function saveOutbox(){try{localStorage.setItem(OKEY,
JSON.stringify(outbox));return true;}catch(e){return false;}}
function mintClientId(){return "c-"+
Math.random().toString(36).slice(2)+Date.now().toString(36);}
function queuedEntry(item){return transcript.filter(
function(e){return e.client_id===item.client_id;})[0]||null;}
function ensureQueuedEntries(){var changed=false;
outbox.forEach(function(item){if(!queuedEntry(item)){
var e={role:"you",text:item.label,queued:true,
client_id:item.client_id};
if(item.queued_ts)e.ts=item.queued_ts/1000;
if(item.quote)e.quote=item.quote;
transcript.push(e);changed=true;}});
if(changed)saveTranscript();}
function cancelQueued(clientId){
var mine=outbox.some(function(q){
return q.client_id===clientId;});
if(!mine){outboxSyncRecord("cancel",clientId);
meta.textContent="Cancelling that queued message on your other device — it will not be sent.";
renderOutboxPanel();return;}
outbox=outbox.filter(function(q){
return q.client_id!==clientId;});
saveOutbox();outboxSyncRecord("remove",clientId);
transcript=transcript.filter(function(e){
return e.client_id!==clientId;});
saveTranscript();renderAll();
meta.textContent="Queued message cancelled — it was not sent.";
scheduleOutbox(0);}
function queueSend(item,mine){
var plan=planOutboxAdd(outbox,item);
if(!plan.ok)return plan;
var before=outbox;outbox=plan.items;
if(!saveOutbox()){outbox=before;return {ok:false,error:
"this browser would not store the queued message "+
"(storage full or blocked) — it stays undelivered here; "+
"reconnect and resend"};}
mine.queued=true;mine.client_id=item.client_id;
if(item.queued_ts)mine.ts=item.queued_ts/1000;
delete mine.undelivered;
saveTranscript();renderAll();
outboxSyncRecord("register",item);
scheduleOutbox(outboxBackoffMs(item.attempts));
return {ok:true};}
function scheduleOutbox(ms){
if(outboxTimer)clearTimeout(outboxTimer);
if(!outbox.length)return;
outboxTimer=setTimeout(flushOutbox,Math.max(0,ms||0));}
function applySendSuccess(mine,d,text,replyTarget){
delete mine.queued;delete mine.client_id;
if(d.entry_id&&transcript.some(function(e){
return e!==mine&&e.id===d.entry_id;})){
transcript=transcript.filter(function(e){return e!==mine;});
saveTranscript();renderAll();return;}
var list=d.attachments&&d.attachments.length?d.attachments:
(d.media?[d.media]:[]);
if(list.length){var at=transcript.indexOf(mine);
if(at>=0)transcript.splice(at,1);
saveTranscript();
addAttachments(list,d.entry_id,d.seq,"you",text||undefined,
d.quote||replyTarget,d.ts);renderAll();}
else{if(d.entry_id)mine.id=d.entry_id;
if(d.seq)mine.seq=d.seq;
if(stampTs(d.ts))mine.ts=d.ts;
var sq=cleanQuote(d.quote);if(sq)mine.quote=sq;
saveTranscript();renderAll();}}
function flushOutbox(){
if(outboxBusy||!outbox.length)return;
ensureQueuedEntries();
var item=outbox[0];outboxBusy=true;renderOutboxPanel();
var payload={text:item.payload.text,session_id:sid,
device:item.payload.device||placeDevice(),
client_id:item.client_id};
if(item.payload.reply_to)
payload.reply_to=item.payload.reply_to;
if(item.payload.attachments)
payload.attachments=item.payload.attachments;
var proceed=false;
call("/console/message",{method:"POST",
body:JSON.stringify(payload)}).then(function(d){
outbox=removeOutboxItem(outbox,item.client_id);saveOutbox();
outboxSyncRecord("remove",item.client_id);proceed=true;
var mine=queuedEntry(item);
if(mine)applySendSuccess(mine,d,item.payload.text,
item.quote);
meta.textContent="Devon is working…";poll();
}).catch(function(e){
if(e&&e.data&&e.data.code==="outbox_cancelled"){
outbox=removeOutboxItem(outbox,item.client_id);saveOutbox();
outboxSyncRecord("ack",item.client_id);proceed=true;
transcript=transcript.filter(function(en){
return en.client_id!==item.client_id;});
saveTranscript();renderAll();
meta.textContent="Queued message cancelled on your other device — it was not sent.";
}else if(isRetryableSendError(e)){
item.attempts=(item.attempts||0)+1;saveOutbox();
outboxSyncRecord("register",item);
if(e.status===403)
document.getElementById("tokenbox").hidden=false;
meta.textContent="Queued — Devon unreachable, retrying "+
"automatically ("+outbox.length+" queued).";
scheduleOutbox(outboxBackoffMs(item.attempts));
}else{
outbox=removeOutboxItem(outbox,item.client_id);saveOutbox();
outboxSyncRecord("remove",item.client_id);proceed=true;
var mine=queuedEntry(item);
if(mine){delete mine.queued;
mine.undelivered=true;
if(!mine.ts)mine.ts=Date.now()/1000;
saveTranscript();renderAll();
undeliveredSyncRecord("register",mine);}
add("devon","That queued message did not reach Devon: "+
e.message,{undelivered:true,ts:Date.now()/1000});}
}).then(function(){outboxBusy=false;renderOutboxPanel();
if(proceed&&outbox.length)flushOutbox();});}
window.addEventListener("online",function(){
scheduleOutbox(0);});
function maxSeq(){var m=Math.max(syncFloor,syncCursor);
transcript.forEach(function(e){
if(e.seq&&e.seq>m)m=e.seq;});return m;}
function noteCursor(d){if(d&&typeof d.latest_seq==="number"&&
d.latest_seq>syncCursor){syncCursor=d.latest_seq;
try{localStorage.setItem(CKEY,String(syncCursor));}catch(e){}}}
var mediaWorkerReady=null;
function postMediaToken(){if(!("serviceWorker" in navigator))return;
var msg={type:"devon-console-media-token",token:tok()};
if(navigator.serviceWorker.controller)
navigator.serviceWorker.controller.postMessage(msg);
navigator.serviceWorker.getRegistration("/").then(function(reg){
if(reg&&reg.active)reg.active.postMessage(msg);}).catch(function(){});}
function ensureMediaWorker(){
if(mediaWorkerReady)return mediaWorkerReady;
if(!("serviceWorker" in navigator)){mediaWorkerReady=Promise.resolve(false);
return mediaWorkerReady;}
mediaWorkerReady=navigator.serviceWorker.register(
"/console/media-sw.js",{scope:"/"}).then(function(reg){
postMediaToken();
if(navigator.serviceWorker.controller)return true;
return new Promise(function(resolve){
var done=false;function finish(v){if(!done){done=true;resolve(v);}}
navigator.serviceWorker.addEventListener("controllerchange",
function(){postMediaToken();finish(true);});
setTimeout(function(){finish(!!navigator.serviceWorker.controller);},1500);
});}).catch(function(){return false;});
return mediaWorkerReady;}
/* medialabel:start — pure logic, identical in both UIs */
function mediaOriginLabel(entry,presenceRaw){
  if(!entry||entry.deleted===true)return "";
  var role=entry.role==="user"?"you":entry.role;
  if(role!=="you"&&role!=="devon")return "";
  if(role==="devon")return "from Devon";
  var name=(!entry.queued&&!entry.undelivered&&
      typeof deviceLabelFor==="function")
    ?deviceLabelFor(entry.sent_device,presenceRaw):"";
  return "from You"+(name?" (sent on "+name+")":"");}
function mediaNodeLabel(m,entry,presenceRaw){
  m=m||{};
  var kind=m.kind==="image"?"Image":
    m.voice===true&&m.kind==="audio"?"Voice note":
    m.kind==="audio"?"Audio":
    m.kind==="video"?"Video":"Document";
  var caption=String(m.caption||"");
  var cut=caption.length>2000||
    (caption.length===2000&&m.caption_truncated===true);
  /* Edited owner entry, first attachment: the caption
   * mirrors the edited words, never the stale cut. */
  var role=entry&&entry.role==="user"?"you":
    entry&&entry.role;
  var atts=entry&&Array.isArray(entry.attachments)?
    entry.attachments:(entry&&entry.media?[entry.media]:[]);
  if(entry&&entry.edited===true&&role==="you"&&
      atts.length&&m.id&&atts[0]&&atts[0].id===m.id&&
      typeof entry.text==="string"){
    var text=entry.text;
    var label="["+kind.toLowerCase()+": "+
      String(m.name||"file").slice(0,200)+"]";
    if(text===label)text="";
    caption=text;cut=text.length>2000;}
  var base=caption.slice(0,2000).replace(/[\\uD800-\\uDBFF]$/, "")||
    String(m.name||"").slice(0,200)||kind;
  if(cut&&caption)base+=" (first 2000 characters kept)";
  var origin=mediaOriginLabel(entry,presenceRaw);
  return origin?base+" \\u00b7 "+origin:base;}
/* medialabel:end */

/* lightbox:start — pure logic, identical in both UIs */
function lightboxImages(entries,presenceRaw){
  var out=[];var seen={};
  (Array.isArray(entries)?entries:[]).forEach(function(e){
    if(!e||e.deleted===true)return;
    var role=e.role==="user"?"you":e.role;
    if(role!=="you"&&role!=="devon")role="";
    var deviceName=(role==="you"&&!e.queued&&
        !e.undelivered&&
        typeof deviceLabelFor==="function")
      ?deviceLabelFor(e.sent_device,presenceRaw):"";
    var list=Array.isArray(e.attachments)&&e.attachments.length?
      e.attachments:(e.media?[e.media]:[]);
    list.forEach(function(m,idx){
      if(!m||m.kind!=="image"||!m.id)return;
      var id=String(m.id);if(seen[id])return;seen[id]=true;
      var caption=String(m.caption||"");
      var cut=caption.length>2000||
        (caption.length===2000&&
         m.caption_truncated===true);
      if(idx===0&&e.edited===true&&role==="you"&&
          typeof e.text==="string"){
        var text=e.text;
        var label="[image: "+
          String(m.name||"image").slice(0,200)+"]";
        if(text===label)text="";
        caption=text;cut=text.length>2000;}
      var item={id:id,kind:"image",
        name:String(m.name||"image").slice(0,200),
        caption:caption.slice(0,2000).replace(/[\\uD800-\\uDBFF]$/, ""),
        mime:String(m.mime||"").slice(0,100),
        role:role,deviceName:deviceName};
      if(cut&&caption)item.caption_truncated=true;
      out.push(item);});});
  return out;}
function lightboxStep(index,delta,count){
  if(!count||count<1)return -1;
  var n=((index+delta)%count+count)%count;return n;}
function lightboxCaption(m){
  if(!m)return "";
  var cap=String(m.caption||"");
  var base=cap.slice(0,2000).replace(/[\\uD800-\\uDBFF]$/, "")||String(m.name||"")||"Image";
  if(cap&&(cap.length>2000||m.caption_truncated===true))
    base+=" (first 2000 characters kept)";
  if(m.role!=="you"&&m.role!=="devon")return base;
  var sentName=(m.role==="you"&&
      typeof m.deviceName==="string"&&
      m.deviceName.length>=1&&m.deviceName.length<=24&&
      m.deviceName.indexOf("@")<0&&
      m.deviceName.indexOf("<")<0&&
      m.deviceName.indexOf(">")<0&&
      m.deviceName.indexOf("://")<0)
    ?m.deviceName:"";
  return base+" \\u00b7 from "+
    (m.role==="you"?"You":"Devon")+
    (sentName?" (sent on "+sentName+")":"");}
function lightboxDownloadName(m){
  var name=String((m&&m.name)||"image")
    .replace(/[\\\\/\\u0000-\\u001f\\u007f]+/g,"-")
    .replace(/^\\.+$/,"image").slice(0,200);
  return name||"image";}
/* lightbox:end */
var lightboxState={list:[],index:-1,urls:{},returnFocus:null,seq:0};
function ensureLightbox(){var box=document.getElementById("lightbox");
if(box)return box;
box=document.createElement("div");box.id="lightbox";box.hidden=true;
box.setAttribute("role","dialog");box.setAttribute("aria-modal","true");
box.setAttribute("aria-label","Image viewer");
var img=document.createElement("img");img.id="lightboximg";
var status=document.createElement("div");status.id="lightboxstatus";
var caption=document.createElement("div");caption.id="lightboxcaption";
var bar=document.createElement("div");bar.id="lightboxbar";
function btn(id,text,label){var b=document.createElement("button");
b.type="button";b.id=id;b.className="lightboxbtn";b.textContent=text;
b.setAttribute("aria-label",label);bar.appendChild(b);return b;}
btn("lightboxprev","‹ Prev","Previous image").onclick=function(){
lightboxShow(lightboxStep(lightboxState.index,-1,lightboxState.list.length));};
var counter=document.createElement("span");counter.id="lightboxcounter";
bar.appendChild(counter);
btn("lightboxnext","Next ›","Next image").onclick=function(){
lightboxShow(lightboxStep(lightboxState.index,1,lightboxState.list.length));};
var dl=document.createElement("a");dl.id="lightboxdownload";
dl.className="lightboxbtn";dl.textContent="Download";
dl.setAttribute("aria-label","Download this image");bar.appendChild(dl);
btn("lightboxclose","Close ✕","Close image viewer").onclick=closeLightbox;
box.appendChild(img);box.appendChild(status);
box.appendChild(caption);box.appendChild(bar);
box.addEventListener("click",function(ev){
if(ev.target===box)closeLightbox();});
box.addEventListener("keydown",function(ev){
if(ev.key==="Escape"){ev.preventDefault();closeLightbox();}
else if(ev.key==="ArrowLeft"){ev.preventDefault();
lightboxShow(lightboxStep(lightboxState.index,-1,lightboxState.list.length));}
else if(ev.key==="ArrowRight"){ev.preventDefault();
lightboxShow(lightboxStep(lightboxState.index,1,lightboxState.list.length));}
else if(ev.key==="Tab"){var f=box.querySelectorAll("button,a[href]");
if(!f.length)return;var first=f[0],last=f[f.length-1];
if(ev.shiftKey&&document.activeElement===first){
ev.preventDefault();last.focus();}
else if(!ev.shiftKey&&document.activeElement===last){
ev.preventDefault();first.focus();}}});
document.body.appendChild(box);return box;}
function lightboxShow(index){var list=lightboxState.list;
if(index<0||index>=list.length)return;
lightboxState.index=index;var m=list[index];
var seq=++lightboxState.seq;
var img=document.getElementById("lightboximg");
var status=document.getElementById("lightboxstatus");
var dl=document.getElementById("lightboxdownload");
document.getElementById("lightboxcaption").textContent=lightboxCaption(m);
document.getElementById("lightboxcounter").textContent=
(index+1)+" / "+list.length;
document.getElementById("lightboxprev").disabled=list.length<2;
document.getElementById("lightboxnext").disabled=list.length<2;
img.alt=lightboxCaption(m);dl.removeAttribute("href");
dl.download=lightboxDownloadName(m);
var cached=lightboxState.urls[m.id];
if(cached){img.src=cached;img.hidden=false;
status.textContent="";dl.href=cached;return;}
img.hidden=true;img.removeAttribute("src");
status.textContent="Loading "+m.name+"…";
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(m.id),{headers:headers})
.then(function(r){if(r.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token and try again");}
if(!r.ok)throw new Error(r.status===410?
"this media expired or is no longer available":
"console answered "+r.status);return r.blob();})
.then(function(b){if(seq!==lightboxState.seq)return;
var url=URL.createObjectURL(b);lightboxState.urls[m.id]=url;
img.src=url;img.hidden=false;status.textContent="";dl.href=url;})
.catch(function(e){if(seq!==lightboxState.seq)return;
img.hidden=true;
status.textContent="Image unavailable: "+e.message;});}
function openLightbox(mediaId,opener){
var list=lightboxImages(transcript,presenceSynced);var index=-1;
list.forEach(function(m,i){if(m.id===String(mediaId))index=i;});
if(index<0)return;lightboxState.list=list;
lightboxState.returnFocus=opener||document.activeElement;
var box=ensureLightbox();box.hidden=false;lightboxShow(index);
document.getElementById("lightboxclose").focus();}
function refreshLightboxCaption(){
var box=document.getElementById("lightbox");
if(!box||box.hidden||lightboxState.index<0)return;
var cur=lightboxState.list[lightboxState.index];
if(!cur)return;
var list=lightboxImages(transcript,presenceSynced);
var idx=-1;list.forEach(function(m,i){if(m.id===cur.id)idx=i;});
if(idx<0)return;lightboxState.list=list;lightboxState.index=idx;
var m=list[idx];
document.getElementById("lightboxcaption").textContent=
lightboxCaption(m);
document.getElementById("lightboximg").alt=lightboxCaption(m);
document.getElementById("lightboxcounter").textContent=
(idx+1)+" / "+list.length;}
function closeLightbox(){var box=document.getElementById("lightbox");
if(!box||box.hidden)return;box.hidden=true;lightboxState.seq+=1;
var back=lightboxState.returnFocus;lightboxState.returnFocus=null;
if(back&&back.focus)back.focus();}
function mediaNode(m,url,entry){var node;
var mediaLabel=mediaNodeLabel(m,entry,presenceSynced);
if(m.kind==="image"){node=document.createElement("button");
node.type="button";node.className="mediaopen";
node.setAttribute("aria-label","View image full screen: "+mediaLabel);
var thumb=document.createElement("img");
thumb.alt=mediaLabel;thumb.src=url;
node.appendChild(thumb);
(function(btn,mid){btn.onclick=function(){
openLightbox(mid,btn);};})(node,m.id);}
else if(m.kind==="audio"){var player=document.createElement("audio");
if(player.setAttribute)player.setAttribute("aria-label",mediaLabel);
player.controls=true;player.preload="metadata";
var speedBtn=wireAudioPlayer(player);
node=document.createElement("span");node.className="audiowrap";
node.appendChild(player);node.appendChild(speedBtn);
node._player=player;}
else if(m.kind==="video"){node=document.createElement("video");
if(node.setAttribute)node.setAttribute("aria-label",mediaLabel);
node.controls=true;node.preload="metadata";}
else{node=document.createElement("a");
if(node.setAttribute)node.setAttribute("aria-label","Download "+mediaLabel);
node.textContent="Download "+(m.name||"file");
node.download=m.name||"download";}
if(node._player)node._player.src=url;
else if(node.tagName!=="BUTTON")node.src=url;
if(node.tagName==="A")node.href=url;return node;}
var mediaCache={};
function fetchMedia(d,label,m,entry){
var cached=mediaCache[m.id];
if(cached){if(cached.url){label.textContent=m.caption||"";
d.appendChild(mediaNode(m,cached.url,entry));}else{
label.textContent=(m.caption?m.caption+"\\n":"")+
"Media unavailable: "+cached.error;}return;}
label.textContent=(m.caption?m.caption+"\\n":"")+
"Loading "+(m.name||"media")+"…";
var headers={};if(tok())headers["X-Console-Token"]=tok();
var streamable=(m.kind==="image"||m.kind==="audio"||m.kind==="video");
var start=streamable?ensureMediaWorker():Promise.resolve(false);
start.then(function(ready){
var probeHeaders=Object.assign({},headers);
if(ready)probeHeaders["Range"]="bytes=0-0";
return fetch("/console/media?id="+encodeURIComponent(m.id),
{headers:probeHeaders}).then(function(r){
if(r.status===403){document.getElementById("tokenbox").hidden=false;
label.textContent=(m.caption?m.caption+"\\n":"")+
"Media locked: enter the console token above and it will load here.";
lockedMedia.push(function(){fetchMedia(d,label,m,entry);});
throw new Error("locked");}
if(!r.ok)throw new Error(r.status===410?
"this media expired or is no longer available":"console answered "+r.status);
if(ready&&(r.status===206||r.status===200)){
if(r.body&&r.body.cancel)r.body.cancel().catch(function(){});
postMediaToken();
return {streamUrl:"/console/media?id="+encodeURIComponent(m.id)};}
return r.blob();});}).then(function(b){
var url=(b&&b.streamUrl)?b.streamUrl:URL.createObjectURL(b);
mediaCache[m.id]={url:url};
var node=mediaNode(m,url,entry);
label.textContent=m.caption||"";d.appendChild(node);
if(unreadNear())window.scrollTo(0,document.body.scrollHeight);})
.catch(function(e){if(e.message!=="locked"){
mediaCache[m.id]={error:e.message};
label.textContent=(m.caption?m.caption+"\\n":"")+
"Media unavailable: "+e.message;}});}
function renderMedia(m,role,undelivered,entry,ts,originEntry){var d=document.createElement("div");
d.className="row "+(role==="you"?"you":"devon")+(undelivered?" undelivered":"");
if(entry){var q=quoteBlock(entry);if(q)d.appendChild(q);}
var label=document.createElement("div");d.appendChild(label);
d.appendChild(stampNode(entry||{ts:ts,
undelivered:!!undelivered}));
if(entry){var rb=replyButton(entry);if(rb)d.appendChild(rb);
d.appendChild(copyButton(entry));
var mediaLinkBtn=copyLinkButton(entry);
if(mediaLinkBtn)d.appendChild(mediaLinkBtn);
var lb2=listenButton(entry);if(lb2)d.appendChild(lb2);
editDeleteButtons(entry,d);
var pb2=pinButton(entry);if(pb2)d.appendChild(pb2);
var svb2=saveButton(entry);if(svb2)d.appendChild(svb2);
var rmb2=remindButton(entry);if(rmb2)d.appendChild(rmb2);
var thb2=threadButton(entry);if(thb2)d.appendChild(thb2);
var xb2=reactionBar(entry);if(xb2)d.appendChild(xb2);
Object.defineProperty(entry,"_node",{value:d,configurable:true});}
appendStampDivider(entry||{ts:ts});
log.appendChild(d);
fetchMedia(d,label,m,originEntry||entry||{role:role});return d;}
function addMedia(raw,entryId,seq,role,ts){
addAttachments([raw],entryId,seq,role,undefined,undefined,ts);}
function addAttachments(rawList,entryId,seq,role,text,quote,ts){var list=cleanMediaList(rawList);
role=role==="you"?"you":"devon";
if(!list.length){add(role,"Media unavailable: no valid media id was supplied.",
{id:entryId,seq:seq,quote:quote});return;}
var e={role:role,text:text||list.map(function(m){
return (m.caption?m.caption+" ":"")+"["+m.kind+": "+m.name+"]";}).join(" "),
media:list[0],attachments:list};
if(entryId)e.id=entryId;if(seq)e.seq=seq;
if(stampTs(ts))e.ts=ts;
var q=cleanQuote(quote);if(q)e.quote=q;
list.forEach(function(m,i){
renderMedia(m,role,false,i===0?e:null,e.ts,e);});
transcript.push(e);saveTranscript();refreshUnread(true);}
loadTranscript();
transcript.forEach(renderEntry);
wireUnread();
var replyCancelBtn=document.getElementById("replycancel");
if(replyCancelBtn)replyCancelBtn.onclick=function(){clearReply();};
var searchInput=document.getElementById("search");
if(searchInput){searchInput.addEventListener("input",function(){
applyTranscriptSearch(true);});
searchInput.addEventListener("keydown",function(ev){
if(ev.key==="Enter"){ev.preventDefault();
jumpTranscriptSearch(ev.shiftKey?-1:1);}
else if(ev.key==="Escape"){ev.preventDefault();clearTranscriptSearch();}});}
var searchPrevBtn=document.getElementById("searchprev");
if(searchPrevBtn)searchPrevBtn.onclick=function(){
jumpTranscriptSearch(-1);};
var searchNextBtn=document.getElementById("searchnext");
if(searchNextBtn)searchNextBtn.onclick=function(){
jumpTranscriptSearch(1);};
var searchClearBtn=document.getElementById("searchclear");
if(searchClearBtn)searchClearBtn.onclick=function(){
clearTranscriptSearch();};
var searchLinkBtn=document.getElementById("searchlink");
if(searchLinkBtn)searchLinkBtn.onclick=function(){
var input=document.getElementById("search");
var raw=input?input.value:"";
var excluded=!!raw.trim()&&
!searchDeepLinkCleanQuery(raw);
var url=searchDeepLinkUrl(location.origin,
location.pathname,panelNavStack,msgDeepLinkId,
threadDeepLinkId,raw,currentSearchFilters());
copyTextToClipboard(url,searchLinkBtn,
function(ok){return searchDeepLinkFeedback(ok,excluded);},
"Copy search link");};
["searchrole","searchmedia","searchsaved","searchpinned",
"searchdate","searchfrom","searchto"]
.forEach(function(id){
var control=document.getElementById(id);
if(control)control.addEventListener("change",function(){
applyTranscriptSearch(true);});});
function downloadTranscriptExport(ext){
var at=new Date().toISOString();
var exp=buildTranscriptExport(transcript,pins,reactions,syncFloor,at,savedList,reminderList,presenceSynced);
if(!exp.entries.length){meta.textContent=
"Nothing to export yet — the retained transcript window in "+
"this browser is empty.";return;}
var body=ext==="json"?JSON.stringify(exp,null,2)+"\\n"
:transcriptExportMarkdown(exp);
var blob=new Blob([body],{type:ext==="json"
?"application/json":"text/markdown"});
var url=URL.createObjectURL(blob);
var a=document.createElement("a");a.href=url;
a.download=transcriptExportFilename(ext,at);
document.body.appendChild(a);a.click();a.remove();
setTimeout(function(){URL.revokeObjectURL(url);},1000);
meta.textContent="Exported "+exp.entries.length+
" message(s) from this browser's retained window — "+
"attachment descriptors only, no bytes.";}
var exportMdBtn=document.getElementById("exportmd");
if(exportMdBtn)exportMdBtn.onclick=function(){
downloadTranscriptExport("md");};
var exportJsonBtn=document.getElementById("exportjson");
if(exportJsonBtn)exportJsonBtn.onclick=function(){
downloadTranscriptExport("json");};

var galleryOpen=false;var galleryKind="all";
var galleryUrls={};
function jumpToGalleryItem(item){
var e=null;transcript.forEach(function(x){
if(item.entryId&&x.id===item.entryId)e=x;});
if(!e||!e._node){meta.textContent=
"That message is not in this browser's retained "+
"window — the media shows on devices that kept it.";return;}
transcript.forEach(function(x){
if(x._node)x._node.classList.remove("pincurrent");});
e._node.classList.add("pincurrent");
if(e._node.scrollIntoView)
e._node.scrollIntoView({block:"center",behavior:"smooth"});}
function renderGallery(){
var bar=document.getElementById("gallerybar");if(!bar)return;
bar.hidden=!galleryOpen;
var toggle=document.getElementById("gallerytoggle");
if(toggle)toggle.setAttribute("aria-expanded",
galleryOpen?"true":"false");
if(!galleryOpen)return;
var gallery=buildMediaGallery(transcript,syncFloor,galleryKind,presenceSynced);
document.getElementById("galleryhead").textContent=
galleryHeader(gallery);
var grid=document.getElementById("gallerygrid");
var list=document.getElementById("gallerylist");
grid.textContent="";list.textContent="";
gallery.items.forEach(function(item){
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(it){jump.onclick=function(){
jumpToGalleryItem(it);};})(item);
if(item.kind==="image"){
var cell=document.createElement("span");
var btn=document.createElement("button");btn.type="button";
btn.setAttribute("aria-label","View image full screen: "+
galleryItemLabel(item));
var img=document.createElement("img");
img.alt=item.caption||item.name||"image";
img.style.maxWidth="120px";btn.appendChild(img);
(function(it,b,im){
b.onclick=function(){openLightbox(it.id,b);};
if(galleryUrls[it.id]){im.src=galleryUrls[it.id];return;}
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(it.id),
{headers:headers}).then(function(r){
if(r.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token and try again");}
if(!r.ok)throw new Error(r.status===410?
"this media expired or is no longer available":
"console answered "+r.status);return r.blob();})
.then(function(blob){
var url=URL.createObjectURL(blob);
galleryUrls[it.id]=url;im.src=url;})
.catch(function(err){
b.textContent="Image unavailable: "+err.message;});
})(item,btn,img);
cell.appendChild(btn);cell.appendChild(jump);
grid.appendChild(cell);
}else{
var row=document.createElement("div");
var label=document.createElement("span");
label.textContent=galleryItemLabel(item);
row.appendChild(label);row.appendChild(jump);
list.appendChild(row);}});}
var galleryToggle=document.getElementById("gallerytoggle");
if(galleryToggle)galleryToggle.onclick=function(){
galleryOpen=!galleryOpen;renderGallery();};
var galleryClose=document.getElementById("galleryclose");
if(galleryClose)galleryClose.onclick=function(){
galleryOpen=false;renderGallery();};
var gallerySelect=document.getElementById("galleryfilter");
if(gallerySelect)gallerySelect.onchange=function(){
galleryKind=galleryFilter(gallerySelect.value);
renderGallery();};
var linksOpen=false;
function renderLinks(){
var bar=document.getElementById("linksbar");if(!bar)return;
bar.hidden=!linksOpen;
var toggle=document.getElementById("linkstoggle");
if(toggle)toggle.setAttribute("aria-expanded",
linksOpen?"true":"false");
if(!linksOpen)return;
var search=document.getElementById("linkssearch");
var panel=buildLinksPanel(transcript,syncFloor,
search?search.value:"",tzName,presenceSynced);
document.getElementById("linkshead").textContent=
linksHeader(panel);
var list=document.getElementById("linkslist");
list.textContent="";
panel.items.forEach(function(item){
var row=document.createElement("div");
var a=document.createElement("a");
a.href=item.href;a.target="_blank";
a.rel="noopener noreferrer";
a.textContent=linkItemLabel(item);
row.appendChild(a);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(it){jump.onclick=function(){
jumpToGalleryItem(it);};})(item);
row.appendChild(jump);list.appendChild(row);});}
var linksToggle=document.getElementById("linkstoggle");
if(linksToggle)linksToggle.onclick=function(){
linksOpen=!linksOpen;renderLinks();};
var linksClose=document.getElementById("linksclose");
if(linksClose)linksClose.onclick=function(){
linksOpen=false;renderLinks();};
var linksSearch=document.getElementById("linkssearch");
if(linksSearch)linksSearch.oninput=function(){renderLinks();};
var codeOpen=false;
function renderCode(){
var bar=document.getElementById("codebar");if(!bar)return;
bar.hidden=!codeOpen;
var toggle=document.getElementById("codetoggle");
if(toggle)toggle.setAttribute("aria-expanded",
codeOpen?"true":"false");
if(!codeOpen)return;
var search=document.getElementById("codesearch");
var panel=buildCodePanel(transcript,syncFloor,
search?search.value:"",tzName,presenceSynced);
document.getElementById("codehead").textContent=
codeHeader(panel);
var list=document.getElementById("codelist");
list.textContent="";
panel.items.forEach(function(item){
var row=document.createElement("div");
var head=document.createElement("div");
head.textContent=codeItemLabel(item);
row.appendChild(head);
var pre=document.createElement("pre");
pre.textContent=item.code;row.appendChild(pre);
var copy=document.createElement("button");
copy.type="button";copy.textContent="Copy";
(function(it,btn){copy.onclick=function(){
copyCodeText(it.code,btn);};})(item,copy);
row.appendChild(copy);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(it){jump.onclick=function(){
jumpToGalleryItem(it);};})(item);
row.appendChild(jump);list.appendChild(row);});}
var codeToggle=document.getElementById("codetoggle");
if(codeToggle)codeToggle.onclick=function(){
codeOpen=!codeOpen;renderCode();};
var codeClose=document.getElementById("codeclose");
if(codeClose)codeClose.onclick=function(){
codeOpen=false;renderCode();};
var codeSearch=document.getElementById("codesearch");
if(codeSearch)codeSearch.oninput=function(){renderCode();};
var reactionsOpen=false;
function renderReactionsPanel(){
renderMarksOverview();
var bar=document.getElementById("reactionsbar");if(!bar)return;
bar.hidden=!reactionsOpen;
var toggle=document.getElementById("reactionstoggle");
if(toggle)toggle.setAttribute("aria-expanded",
reactionsOpen?"true":"false");
if(!reactionsOpen)return;
var search=document.getElementById("reactionssearch");
var panel=buildReactionsPanel(transcript,reactions,syncFloor,
search?search.value:"",tzName,presenceSynced);
document.getElementById("reactionshead").textContent=
reactionsHeader(panel);
var list=document.getElementById("reactionslist");
list.textContent="";
panel.groups.forEach(function(group){
var head=document.createElement("div");
head.textContent=group.emoji+" ×"+group.count;
list.appendChild(head);
group.items.forEach(function(item){
var row=document.createElement("div");
var label=document.createElement("div");
label.textContent=reactionItemLabel(item);
row.appendChild(label);
REACTION_EMOJIS.forEach(function(emoji){
var btn=document.createElement("button");
btn.type="button";btn.textContent=emoji;
if(btn.setAttribute){btn.setAttribute("aria-label",
"React "+emoji+" (same again removes it)");
btn.setAttribute("aria-pressed",
emoji===item.emoji?"true":"false");}
(function(it,em){btn.onclick=function(){
setReaction(it.entryId,nextReaction(it.emoji,em))
.then(renderReactionsPanel);};})(item,emoji);
row.appendChild(btn);});
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(it){jump.onclick=function(){
jumpToGalleryItem(it);};})(item);
row.appendChild(jump);list.appendChild(row);});});}
var reactionsToggle=document.getElementById("reactionstoggle");
if(reactionsToggle)reactionsToggle.onclick=function(){
reactionsOpen=!reactionsOpen;renderReactionsPanel();};
var reactionsClose=document.getElementById("reactionsclose");
if(reactionsClose)reactionsClose.onclick=function(){
reactionsOpen=false;renderReactionsPanel();};
var reactionsSearch=document.getElementById("reactionssearch");
if(reactionsSearch)reactionsSearch.oninput=function(){
renderReactionsPanel();};
var threadsOpen=false;
function renderThreadsPanel(){
var bar=document.getElementById("threadsbar");if(!bar)return;
bar.hidden=!threadsOpen;
var toggle=document.getElementById("threadstoggle");
if(toggle)toggle.setAttribute("aria-expanded",
threadsOpen?"true":"false");
if(!threadsOpen)return;
var search=document.getElementById("threadssearch");
var panel=buildThreadsPanel(transcript,syncFloor,
search?search.value:"",tzName,presenceSynced);
document.getElementById("threadshead").textContent=
threadsHeader(panel);
var list=document.getElementById("threadslist");
list.textContent="";
panel.threads.forEach(function(item){
var row=document.createElement("div");
var label=document.createElement("div");
label.textContent=threadItemLabel(item);
row.appendChild(label);
var open=document.createElement("button");
open.type="button";open.textContent="Open thread";
(function(it){open.onclick=function(){
var entry=null;transcript.forEach(function(e){
if(e.id===it.rootId)entry=e;});
openThread(entry||{id:it.rootId});};})(item);
row.appendChild(open);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(it){jump.onclick=function(){
jumpToGalleryItem(it);};})(item);
row.appendChild(jump);list.appendChild(row);});}
var threadsToggle=document.getElementById("threadstoggle");
if(threadsToggle)threadsToggle.onclick=function(){
threadsOpen=!threadsOpen;renderThreadsPanel();};
var threadsClose=document.getElementById("threadsclose");
if(threadsClose)threadsClose.onclick=function(){
threadsOpen=false;renderThreadsPanel();};
var threadsSearch=document.getElementById("threadssearch");
if(threadsSearch)threadsSearch.oninput=function(){
renderThreadsPanel();};
var outboxOpen=false;
function renderOutboxPanel(){
renderPendingOverview();
var toggle=document.getElementById("outboxtoggle");
var panelTotal=buildOutboxPanel(outbox,"",outboxBusy,outboxSyncItems()).total;
if(toggle){toggle.textContent=panelTotal?
"Outbox ("+panelTotal+")":"Outbox";
toggle.setAttribute("aria-expanded",
outboxOpen?"true":"false");}
var bar=document.getElementById("outboxbar");if(!bar)return;
bar.hidden=!outboxOpen;if(!outboxOpen)return;
var search=document.getElementById("outboxsearch");
var panel=buildOutboxPanel(outbox,
search?search.value:"",outboxBusy,outboxSyncItems(),presenceSynced);
document.getElementById("outboxhead").textContent=
outboxPanelHeader(panel)+(outboxSyncError?" "+outboxSyncError:"");
var retry=document.getElementById("outboxretry");
if(retry){retry.disabled=!panel.mine||panel.busy;
retry.textContent=panel.busy?"Sending…":"Retry now";}
var list=document.getElementById("outboxlist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=outboxItemLabel(row);
div.appendChild(label);
if(row.head&&!row.sending){
var rb=document.createElement("button");
rb.type="button";rb.textContent="Retry now";
rb.onclick=function(){scheduleOutbox(0);};
div.appendChild(rb);}
var cb=document.createElement("button");
cb.type="button";cb.textContent="Cancel queued";
cb.disabled=row.sending;
if(row.sending)cb.title="This message is sending now "+
"and cannot be cancelled";
(function(cid){cb.onclick=function(){
cancelQueued(cid);};})(row.client_id);
div.appendChild(cb);list.appendChild(div);});}
var outboxToggle=document.getElementById("outboxtoggle");
if(outboxToggle)outboxToggle.onclick=function(){
outboxOpen=!outboxOpen;renderOutboxPanel();};
var outboxClose=document.getElementById("outboxclose");
if(outboxClose)outboxClose.onclick=function(){
outboxOpen=false;renderOutboxPanel();};
var outboxSearch=document.getElementById("outboxsearch");
if(outboxSearch)outboxSearch.oninput=function(){
renderOutboxPanel();};
var outboxRetry=document.getElementById("outboxretry");
if(outboxRetry)outboxRetry.onclick=function(){
scheduleOutbox(0);};

var undeliveredOpen=false;
function dismissUndelivered(index){
var drop=undeliveredDismissIndexes(transcript,index);
if(!drop.length)return;
var gone=transcript[index];
if(gone&&gone.client_id)
undeliveredSyncRecord("resolve",gone.client_id);
transcript=transcript.filter(function(e,i){
return drop.indexOf(i)<0;});
saveTranscript();renderAll();
meta.textContent=
"Undelivered message dismissed — it was not sent.";}
function resendUndelivered(index){
var entry=transcript[index];
var row=buildUndeliveredPanel(transcript,"").items.filter(
function(r){return r.index===index;})[0];
if(!entry||!row||!row.resendable||entry._resending)return;
entry._resending=true;renderUndeliveredPanel();
var clientId=mintClientId();
var replyTarget=entry.quote||null;
function queueIt(attempts,cause){
var oldId=entry.client_id;
var stored={text:entry.text};
if(replyTarget)stored.reply_to=replyTarget.id;
var item={client_id:clientId,label:entry.text,
attempts:attempts,queued_ts:Date.now(),payload:stored};
if(replyTarget)item.quote=replyTarget;
var plan=queueSend(item,entry);
if(plan.ok&&oldId)
undeliveredSyncRecord("resolve",oldId);
meta.textContent=plan.ok?
"Queued — this will send automatically when the "+
"connection returns ("+outbox.length+" queued).":
"Still undelivered: "+cause.message+" — and "+
plan.error+".";}
function done(){delete entry._resending;
renderUndeliveredPanel();}
if(outbox.length){queueIt(0,new Error(
"earlier messages are still queued"));done();return;}
var payload={text:entry.text,session_id:sid,
device:placeDevice(),
client_id:clientId};
if(replyTarget)payload.reply_to=replyTarget.id;
call("/console/message",{method:"POST",
body:JSON.stringify(payload)}).then(function(d){
var oldId=entry.client_id;
delete entry.undelivered;
if(oldId)undeliveredSyncRecord("resolve",oldId);
applySendSuccess(entry,d,entry.text,replyTarget);
meta.textContent="Devon is working…";poll();
}).catch(function(e){
if(isRetryableSendError(e)){queueIt(1,e);}
else{meta.textContent="Still undelivered — that did "+
"not reach Devon: "+e.message;}
}).then(done);}
function renderUndeliveredPanel(){
renderPendingOverview();
var total=buildUndeliveredPanel(transcript,"",
undeliveredSyncItems()).total;
var toggle=document.getElementById("undeliveredtoggle");
if(toggle){toggle.textContent=total?
"Undelivered ("+total+")":"Undelivered";
toggle.setAttribute("aria-expanded",
undeliveredOpen?"true":"false");}
var bar=document.getElementById("undeliveredbar");
if(!bar)return;
bar.hidden=!undeliveredOpen;if(!undeliveredOpen)return;
var search=document.getElementById("undeliveredsearch");
var panel=buildUndeliveredPanel(transcript,
search?search.value:"",undeliveredSyncItems(),presenceSynced);
document.getElementById("undeliveredhead").textContent=
undeliveredPanelHeader(panel)+
(undeliveredSyncError?" "+undeliveredSyncError:"");
var list=document.getElementById("undeliveredlist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=undeliveredItemLabel(row);
div.appendChild(label);
var entry=transcript[row.index];
var rb=document.createElement("button");
rb.type="button";
rb.textContent=entry&&entry._resending?
"Resending…":"Resend";
rb.disabled=!row.resendable||!!(entry&&entry._resending);
if(!row.resendable)rb.title=row.reason;
(function(idx,r){rb.onclick=function(){
if(r.mine===false){
var e2=add("you",r.text,{undelivered:true,
ts:r.ts||Date.now()/1000});
e2.client_id=r.client_id;
if(r.quote_id)e2.quote={id:r.quote_id,
role:"devon",text:""};
saveTranscript();renderAll();
resendUndelivered(transcript.indexOf(e2));
}else resendUndelivered(idx);};})(row.index,row);
div.appendChild(rb);
var db=document.createElement("button");
db.type="button";db.textContent="Dismiss";
db.disabled=!!(entry&&entry._resending);
(function(idx,r){db.onclick=function(){
if(r.mine===false){
undeliveredSyncRecord("resolve",r.client_id);
renderUndeliveredPanel();
}else dismissUndelivered(idx);};})(row.index,row);
div.appendChild(db);list.appendChild(div);});}
var undeliveredToggle=
document.getElementById("undeliveredtoggle");
if(undeliveredToggle)undeliveredToggle.onclick=function(){
undeliveredOpen=!undeliveredOpen;
renderUndeliveredPanel();};
var undeliveredClose=
document.getElementById("undeliveredclose");
if(undeliveredClose)undeliveredClose.onclick=function(){
undeliveredOpen=false;renderUndeliveredPanel();};
var undeliveredSearch=
document.getElementById("undeliveredsearch");
if(undeliveredSearch)undeliveredSearch.oninput=function(){
renderUndeliveredPanel();};

var editedOpen=false;
function jumpToEditedItem(row){
var entry=transcript[row.index];
if(!entry||!entry._node||
editedPanelKind(entry)!==row.kind){
meta.textContent="That message is no longer in this "+
"browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderEditedPanel(){
var total=buildEditedPanel(transcript,"","all",
presenceSynced).total;
var toggle=document.getElementById("editedtoggle");
if(toggle){toggle.textContent=total?
"Edited & deleted ("+total+")":"Edited & deleted";
toggle.setAttribute("aria-expanded",
editedOpen?"true":"false");}
var bar=document.getElementById("editedbar");
if(!bar)return;
bar.hidden=!editedOpen;if(!editedOpen)return;
var search=document.getElementById("editedsearch");
var filter=document.getElementById("editedfilter");
var panel=buildEditedPanel(transcript,
search?search.value:"",filter?filter.value:"all",
presenceSynced);
document.getElementById("editedhead").textContent=
editedPanelHeader(panel);
var list=document.getElementById("editedlist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=editedItemLabel(row);
div.appendChild(label);
var jb=document.createElement("button");
jb.type="button";jb.textContent="Jump to message";
(function(r){jb.onclick=function(){
jumpToEditedItem(r);};})(row);
div.appendChild(jb);list.appendChild(div);});}
var editedToggle=document.getElementById("editedtoggle");
if(editedToggle)editedToggle.onclick=function(){
editedOpen=!editedOpen;renderEditedPanel();};
var editedClose=document.getElementById("editedclose");
if(editedClose)editedClose.onclick=function(){
editedOpen=false;renderEditedPanel();};
var editedSearch=document.getElementById("editedsearch");
if(editedSearch)editedSearch.oninput=function(){
renderEditedPanel();};
var editedFilter=document.getElementById("editedfilter");
if(editedFilter)editedFilter.onchange=function(){
renderEditedPanel();};

var quotedOpen=false;
function jumpToQuotedIndex(index,check,missing){
var entry=transcript[index];
if(!entry||!entry._node||!check(entry)){
meta.textContent=missing;return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function jumpToQuotedReply(row){
jumpToQuotedIndex(row.index,function(entry){
var q=cleanQuote(entry.quote);
return !!q&&q.id===row.quoteId;},
"That reply is no longer in this browser's "+
"retained window.");}
function jumpToQuotedParent(row){
jumpToQuotedIndex(row.parentIndex,function(entry){
return entry.id===row.quoteId;},
"The quoted message is not in this browser's "+
"retained window.");}
function renderQuotedPanel(){
var total=buildQuotedPanel(transcript,"","all",presenceSynced).total;
var toggle=document.getElementById("quotedtoggle");
if(toggle){toggle.textContent=total?
"Quoted ("+total+")":"Quoted";
toggle.setAttribute("aria-expanded",
quotedOpen?"true":"false");}
var bar=document.getElementById("quotedbar");
if(!bar)return;
bar.hidden=!quotedOpen;if(!quotedOpen)return;
var search=document.getElementById("quotedsearch");
var filter=document.getElementById("quotedfilter");
var panel=buildQuotedPanel(transcript,
search?search.value:"",filter?filter.value:"all",presenceSynced);
document.getElementById("quotedhead").textContent=
quotedPanelHeader(panel);
var list=document.getElementById("quotedlist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=quotedItemLabel(row);
div.appendChild(label);
var rb=document.createElement("button");
rb.type="button";rb.textContent="Jump to reply";
(function(r){rb.onclick=function(){
jumpToQuotedReply(r);};})(row);
div.appendChild(rb);
if(row.parentState==="in-window"&&row.parentIndex>=0){
var pb=document.createElement("button");
pb.type="button";pb.textContent="Jump to quoted";
(function(r){pb.onclick=function(){
jumpToQuotedParent(r);};})(row);
div.appendChild(pb);}
list.appendChild(div);});}
var quotedToggle=document.getElementById("quotedtoggle");
if(quotedToggle)quotedToggle.onclick=function(){
quotedOpen=!quotedOpen;renderQuotedPanel();};
var quotedClose=document.getElementById("quotedclose");
if(quotedClose)quotedClose.onclick=function(){
quotedOpen=false;renderQuotedPanel();};
var quotedSearch=document.getElementById("quotedsearch");
if(quotedSearch)quotedSearch.oninput=function(){
renderQuotedPanel();};
var quotedFilter=document.getElementById("quotedfilter");
if(quotedFilter)quotedFilter.onchange=function(){
renderQuotedPanel();};

var voiceOpen=false;var voiceUrls={};var voiceSignature="";
function jumpToVoiceRow(row){
var entry=transcript[row.index];var ok=false;
if(entry&&entry._node){
var list=Array.isArray(entry.attachments)?entry.attachments:
(entry.media?[entry.media]:[]);
list.forEach(function(m){var d=exportAttachment(m);
if(d&&d.id===row.mediaId&&d.kind==="audio")ok=true;});}
if(!ok){meta.textContent="That voice note is no longer in "+
"this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderVoicePanel(){
var total=buildVoicePanel(transcript,syncFloor,"","all").total;
var toggle=document.getElementById("voicetoggle");
if(toggle){toggle.textContent=total?
"Voice ("+total+")":"Voice";
toggle.setAttribute("aria-expanded",
voiceOpen?"true":"false");}
var bar=document.getElementById("voicebar");
if(!bar)return;
bar.hidden=!voiceOpen;
if(!voiceOpen){voiceSignature="";return;}
var search=document.getElementById("voicesearch");
var filter=document.getElementById("voicefilter");
var panel=buildVoicePanel(transcript,syncFloor,
search?search.value:"",filter?filter.value:"all",presenceSynced);
var signature=panel.query+"|"+panel.filter+"|"+
panel.items.map(function(r){return r.mediaId+":"+(r.deviceName||"");}).join(",");
if(signature===voiceSignature)return;
voiceSignature=signature;
document.getElementById("voicehead").textContent=
voicePanelHeader(panel);
var list=document.getElementById("voicelist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=voiceItemLabel(row);
div.appendChild(label);
var state=document.createElement("span");
state.textContent=voicePlayStateLabel("idle");
var player=document.createElement("audio");
player.controls=true;player.preload="none";
var play=document.createElement("button");
play.type="button";play.textContent="Play";
(function(r,p,st,btn){
["play","pause","ended","error"].forEach(function(ev){
p.addEventListener(ev,function(){
st.textContent=voicePlayStateLabel(
ev==="play"?"playing":ev==="pause"?
(p.ended?"ended":"paused"):ev==="ended"?"ended":
"unavailable");});});
btn.onclick=function(){
if(p.src){p.play();return;}
st.textContent=voicePlayStateLabel("loading");
if(voiceUrls[r.mediaId]){p.src=voiceUrls[r.mediaId];
p.play();return;}
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(r.mediaId),
{headers:headers}).then(function(resp){
if(resp.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token "+
"and try again");}
if(!resp.ok)throw new Error(resp.status===410?
"this media expired or is no longer available":
"console answered "+resp.status);return resp.blob();})
.then(function(blob){
var url=URL.createObjectURL(blob);
voiceUrls[r.mediaId]=url;p.src=url;p.play();})
.catch(function(err){
st.textContent=voicePlayStateLabel("unavailable")+
": "+err.message;});};
})(row,player,state,play);
div.appendChild(play);div.appendChild(player);
var speedBtn=wireAudioPlayer(player);
if(speedBtn)div.appendChild(speedBtn);
div.appendChild(state);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToVoiceRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var voiceToggle=document.getElementById("voicetoggle");
if(voiceToggle)voiceToggle.onclick=function(){
voiceOpen=!voiceOpen;renderVoicePanel();};
var voiceClose=document.getElementById("voiceclose");
if(voiceClose)voiceClose.onclick=function(){
voiceOpen=false;renderVoicePanel();};
var voiceSearch=document.getElementById("voicesearch");
if(voiceSearch)voiceSearch.oninput=function(){
renderVoicePanel();};
var voiceFilter=document.getElementById("voicefilter");
if(voiceFilter)voiceFilter.onchange=function(){
renderVoicePanel();};

var documentsOpen=false;var documentsUrls={};
function jumpToDocumentRow(row){
var entry=transcript[row.index];var ok=false;
if(entry&&entry._node){
var list=Array.isArray(entry.attachments)?entry.attachments:
(entry.media?[entry.media]:[]);
list.forEach(function(m){var d=exportAttachment(m);
if(d&&d.id===row.mediaId&&d.kind==="document")ok=true;});}
if(!ok){meta.textContent="That document is no longer in "+
"this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderDocumentsPanel(){
var total=buildDocumentsPanel(transcript,syncFloor,"","all").total;
var toggle=document.getElementById("documentstoggle");
if(toggle){toggle.textContent=total?
"Documents ("+total+")":"Documents";
toggle.setAttribute("aria-expanded",
documentsOpen?"true":"false");}
var bar=document.getElementById("documentsbar");
if(!bar)return;
bar.hidden=!documentsOpen;
if(!documentsOpen)return;
var search=document.getElementById("documentssearch");
var filter=document.getElementById("documentsfilter");
var panel=buildDocumentsPanel(transcript,syncFloor,
search?search.value:"",filter?filter.value:"all",presenceSynced);
document.getElementById("documentshead").textContent=
documentsPanelHeader(panel);
var list=document.getElementById("documentslist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=documentItemLabel(row);
div.appendChild(label);
var state=document.createElement("span");
state.textContent=documentDownloadStateLabel("idle");
var download=document.createElement("button");
download.type="button";download.textContent="Download";
(function(r,st,btn){
btn.onclick=function(){
function save(url){
var a=document.createElement("a");a.href=url;
a.download=documentDownloadName(r);
document.body.appendChild(a);a.click();a.remove();
st.textContent=documentDownloadStateLabel("ready");}
if(documentsUrls[r.mediaId]){
save(documentsUrls[r.mediaId]);return;}
st.textContent=documentDownloadStateLabel("loading");
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(r.mediaId),
{headers:headers}).then(function(resp){
if(resp.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token "+
"and try again");}
if(!resp.ok)throw new Error(resp.status===410?
"this media expired or is no longer available":
"console answered "+resp.status);return resp.blob();})
.then(function(blob){
var url=URL.createObjectURL(blob);
documentsUrls[r.mediaId]=url;save(url);})
.catch(function(err){
st.textContent=documentDownloadStateLabel("unavailable")+
": "+err.message;});};
})(row,state,download);
div.appendChild(download);div.appendChild(state);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToDocumentRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var documentsToggle=document.getElementById("documentstoggle");
if(documentsToggle)documentsToggle.onclick=function(){
documentsOpen=!documentsOpen;renderDocumentsPanel();};
var documentsClose=document.getElementById("documentsclose");
if(documentsClose)documentsClose.onclick=function(){
documentsOpen=false;renderDocumentsPanel();};
var documentsSearch=document.getElementById("documentssearch");
if(documentsSearch)documentsSearch.oninput=function(){
renderDocumentsPanel();};
var documentsFilter=document.getElementById("documentsfilter");
if(documentsFilter)documentsFilter.onchange=function(){
renderDocumentsPanel();};

var imagesOpen=false;var imagesUrls={};
function jumpToImageRow(row){
var entry=transcript[row.index];var ok=false;
if(entry&&entry._node){
var list=Array.isArray(entry.attachments)?entry.attachments:
(entry.media?[entry.media]:[]);
list.forEach(function(m){var d=exportAttachment(m);
if(d&&d.id===row.mediaId&&d.kind==="image")ok=true;});}
if(!ok){meta.textContent="That image is no longer in "+
"this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderImagesPanel(){
var total=buildImagesPanel(transcript,syncFloor,"","all").total;
var toggle=document.getElementById("imagestoggle");
if(toggle){toggle.textContent=total?
"Images ("+total+")":"Images";
toggle.setAttribute("aria-expanded",
imagesOpen?"true":"false");}
var bar=document.getElementById("imagesbar");
if(!bar)return;
bar.hidden=!imagesOpen;
if(!imagesOpen)return;
var search=document.getElementById("imagessearch");
var filter=document.getElementById("imagesfilter");
var panel=buildImagesPanel(transcript,syncFloor,
search?search.value:"",filter?filter.value:"all",presenceSynced);
document.getElementById("imageshead").textContent=
imagesPanelHeader(panel);
var list=document.getElementById("imageslist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=imageItemLabel(row);
div.appendChild(label);
var state=document.createElement("span");
state.textContent=imageDownloadStateLabel("idle");
var download=document.createElement("button");
download.type="button";download.textContent="Download";
(function(r,st,btn){
btn.onclick=function(){
function save(url){
var a=document.createElement("a");a.href=url;
a.download=imageDownloadName(r);
document.body.appendChild(a);a.click();a.remove();
st.textContent=imageDownloadStateLabel("ready");}
if(imagesUrls[r.mediaId]){
save(imagesUrls[r.mediaId]);return;}
st.textContent=imageDownloadStateLabel("loading");
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(r.mediaId),
{headers:headers}).then(function(resp){
if(resp.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token "+
"and try again");}
if(!resp.ok)throw new Error(resp.status===410?
"this media expired or is no longer available":
"console answered "+resp.status);return resp.blob();})
.then(function(blob){
var url=URL.createObjectURL(blob);
imagesUrls[r.mediaId]=url;save(url);})
.catch(function(err){
st.textContent=imageDownloadStateLabel("unavailable")+
": "+err.message;});};
})(row,state,download);
div.appendChild(download);div.appendChild(state);
var view=document.createElement("img");
view.alt=row.caption||row.name||"image";
view.hidden=true;view.style.maxWidth="100%";
var open=document.createElement("button");
open.type="button";open.textContent="Open";
(function(r,st,vw,btn){
btn.onclick=function(){
if(!vw.hidden){vw.hidden=true;
btn.textContent="Open";return;}
function show(url){vw.src=url;vw.hidden=false;
btn.textContent="Hide";st.textContent="Image open";}
if(imagesUrls[r.mediaId]){show(imagesUrls[r.mediaId]);return;}
st.textContent=imageDownloadStateLabel("loading");
var headers={};if(tok())headers["X-Console-Token"]=tok();
fetch("/console/media?id="+encodeURIComponent(r.mediaId),
{headers:headers}).then(function(resp){
if(resp.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token "+
"and try again");}
if(!resp.ok)throw new Error(resp.status===410?
"this media expired or is no longer available":
"console answered "+resp.status);return resp.blob();})
.then(function(blob){
var url=URL.createObjectURL(blob);
imagesUrls[r.mediaId]=url;show(url);})
.catch(function(err){
st.textContent=imageDownloadStateLabel("unavailable")+
": "+err.message;});};
})(row,state,view,open);
div.appendChild(open);div.appendChild(view);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToImageRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var imagesToggle=document.getElementById("imagestoggle");
if(imagesToggle)imagesToggle.onclick=function(){
imagesOpen=!imagesOpen;renderImagesPanel();};
var imagesClose=document.getElementById("imagesclose");
if(imagesClose)imagesClose.onclick=function(){
imagesOpen=false;renderImagesPanel();};
var imagesSearch=document.getElementById("imagessearch");
if(imagesSearch)imagesSearch.oninput=function(){
renderImagesPanel();};
var imagesFilter=document.getElementById("imagesfilter");
if(imagesFilter)imagesFilter.onchange=function(){
renderImagesPanel();};

var videoOpen=false;var videoUrls={};var videoSignature="";
function jumpToVideoRow(row){
var entry=transcript[row.index];var ok=false;
if(entry&&entry._node){
var list=Array.isArray(entry.attachments)?entry.attachments:
(entry.media?[entry.media]:[]);
list.forEach(function(m){var d=exportAttachment(m);
if(d&&d.id===row.mediaId&&d.kind==="video")ok=true;});}
if(!ok){meta.textContent="That video is no longer in "+
"this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function fetchVideoBlob(id){
var headers={};if(tok())headers["X-Console-Token"]=tok();
return fetch("/console/media?id="+encodeURIComponent(id),
{headers:headers}).then(function(resp){
if(resp.status===403){
document.getElementById("tokenbox").hidden=false;
throw new Error("locked: enter the console token "+
"and try again");}
if(!resp.ok)throw new Error(resp.status===410?
"this media expired or is no longer available":
"console answered "+resp.status);return resp.blob();});}
function renderVideoPanel(){
var total=buildVideoPanel(transcript,syncFloor,"","all").total;
var toggle=document.getElementById("videotoggle");
if(toggle){toggle.textContent=total?
"Video ("+total+")":"Video";
toggle.setAttribute("aria-expanded",
videoOpen?"true":"false");}
var bar=document.getElementById("videobar");
if(!bar)return;
bar.hidden=!videoOpen;
if(!videoOpen){videoSignature="";return;}
var search=document.getElementById("videosearch");
var filter=document.getElementById("videofilter");
var panel=buildVideoPanel(transcript,syncFloor,
search?search.value:"",filter?filter.value:"all",presenceSynced);
var signature=panel.query+"|"+panel.filter+"|"+
panel.items.map(function(r){return r.mediaId+":"+(r.deviceName||"");}).join(",");
if(signature===videoSignature)return;
videoSignature=signature;
document.getElementById("videohead").textContent=
videoPanelHeader(panel);
var list=document.getElementById("videolist");
list.textContent="";
panel.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=videoItemLabel(row);
div.appendChild(label);
var state=document.createElement("span");
state.textContent=videoPlayStateLabel("idle");
var player=document.createElement("video");
player.controls=true;player.preload="none";
player.style.maxWidth="100%";
var play=document.createElement("button");
play.type="button";play.textContent="Play";
(function(r,p,st,btn){
["play","pause","ended","error"].forEach(function(ev){
p.addEventListener(ev,function(){
st.textContent=videoPlayStateLabel(
ev==="play"?"playing":ev==="pause"?
(p.ended?"ended":"paused"):ev==="ended"?"ended":
"unavailable");});});
btn.onclick=function(){
if(p.src){p.play();return;}
st.textContent=videoPlayStateLabel("loading");
if(videoUrls[r.mediaId]){p.src=videoUrls[r.mediaId];
p.play();return;}
fetchVideoBlob(r.mediaId).then(function(blob){
var url=URL.createObjectURL(blob);
videoUrls[r.mediaId]=url;p.src=url;p.play();})
.catch(function(err){
st.textContent=videoPlayStateLabel("unavailable")+
": "+err.message;});};
})(row,player,state,play);
div.appendChild(play);div.appendChild(player);
div.appendChild(state);
var dlState=document.createElement("span");
dlState.textContent=videoDownloadStateLabel("idle");
var download=document.createElement("button");
download.type="button";download.textContent="Download";
(function(r,st,btn){
btn.onclick=function(){
function save(url){
var a=document.createElement("a");a.href=url;
a.download=videoDownloadName(r);
document.body.appendChild(a);a.click();a.remove();
st.textContent=videoDownloadStateLabel("ready");}
if(videoUrls[r.mediaId]){save(videoUrls[r.mediaId]);return;}
st.textContent=videoDownloadStateLabel("loading");
fetchVideoBlob(r.mediaId).then(function(blob){
var url=URL.createObjectURL(blob);
videoUrls[r.mediaId]=url;save(url);})
.catch(function(err){
st.textContent=videoDownloadStateLabel("unavailable")+
": "+err.message;});};
})(row,dlState,download);
div.appendChild(download);div.appendChild(dlState);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToVideoRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var videoToggle=document.getElementById("videotoggle");
if(videoToggle)videoToggle.onclick=function(){
videoOpen=!videoOpen;renderVideoPanel();};
var videoClose=document.getElementById("videoclose");
if(videoClose)videoClose.onclick=function(){
videoOpen=false;renderVideoPanel();};
var videoSearch=document.getElementById("videosearch");
if(videoSearch)videoSearch.oninput=function(){
renderVideoPanel();};
var videoFilter=document.getElementById("videofilter");
if(videoFilter)videoFilter.onchange=function(){
renderVideoPanel();};

var attachmentsOpen=false;
function jumpToAttachmentRow(row){
var entry=transcript[row.index];var ok=false;
if(entry&&entry._node&&entry.queued!==true&&
entry.undelivered!==true&&entry.deleted!==true){
var list=Array.isArray(entry.attachments)?entry.attachments:
(entry.media?[entry.media]:[]);
list.forEach(function(m){var d=exportAttachment(m);
if(d&&d.id===row.mediaId&&d.kind===row.kind)ok=true;});}
if(!ok){meta.textContent="That attachment is no longer "+
"in this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderAttachmentsOverview(){
var total=buildAttachmentsOverview(transcript,syncFloor,
"","all","all",presenceSynced).total;
var toggle=document.getElementById("attachmentstoggle");
if(toggle){toggle.textContent=total?
"Attachments ("+total+")":"Attachments";
toggle.setAttribute("aria-expanded",
attachmentsOpen?"true":"false");}
var bar=document.getElementById("attachmentsbar");
if(!bar)return;
bar.hidden=!attachmentsOpen;
if(!attachmentsOpen)return;
var search=document.getElementById("attachmentssearch");
var kind=document.getElementById("attachmentskind");
var sender=document.getElementById("attachmentssender");
var ov=buildAttachmentsOverview(transcript,syncFloor,
search?search.value:"",kind?kind.value:"all",
sender?sender.value:"all",presenceSynced);
var head=document.getElementById("attachmentshead");
head.textContent="";
attachmentsOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var latest=document.getElementById("attachmentslatest");
latest.textContent="";
["image","audio","video","document"].forEach(function(k){
var row=ov.latest[k];if(!row)return;
var btn=document.createElement("button");
btn.type="button";
btn.textContent="Jump to latest "+k+": "+
(row.caption||row.name)+
(row.deviceName?" (sent on "+row.deviceName+")":"");
(function(r){btn.onclick=function(){
jumpToAttachmentRow(r);};})(row);
latest.appendChild(btn);});
var list=document.getElementById("attachmentslist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=attachmentOverviewLabel(row);
div.appendChild(label);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToAttachmentRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var attachmentsToggle=
document.getElementById("attachmentstoggle");
if(attachmentsToggle)attachmentsToggle.onclick=function(){
attachmentsOpen=!attachmentsOpen;
renderAttachmentsOverview();};
var attachmentsClose=
document.getElementById("attachmentsclose");
if(attachmentsClose)attachmentsClose.onclick=function(){
attachmentsOpen=false;renderAttachmentsOverview();};
var attachmentsSearch=
document.getElementById("attachmentssearch");
if(attachmentsSearch)attachmentsSearch.oninput=function(){
renderAttachmentsOverview();};
var attachmentsKind=
document.getElementById("attachmentskind");
if(attachmentsKind)attachmentsKind.onchange=function(){
renderAttachmentsOverview();};
var attachmentsSender=
document.getElementById("attachmentssender");
if(attachmentsSender)attachmentsSender.onchange=function(){
renderAttachmentsOverview();};
var activityOpen=false;
function jumpToActivityRow(row){
var entry=transcript[row.index];
var role=entry&&entry.role==="user"?"you":
entry&&entry.role;
var ok=!!(entry&&entry._node&&entry.queued!==true&&
entry.undelivered!==true&&entry.deleted!==true&&
role===row.role&&(!row.id||entry.id===row.id));
if(!ok){meta.textContent="That message is no longer "+
"in this browser's retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderActivityOverview(){
var today=buildActivityOverview(transcript,syncFloor,
tzName,Date.now()/1000,"","all","all",presenceSynced)
.buckets.today.total;
var toggle=document.getElementById("activitytoggle");
if(toggle){toggle.textContent=today?
"Activity ("+today+" today)":"Activity";
toggle.setAttribute("aria-expanded",
activityOpen?"true":"false");}
var bar=document.getElementById("activitybar");
if(!bar)return;
bar.hidden=!activityOpen;
if(!activityOpen)return;
var search=document.getElementById("activitysearch");
var day=document.getElementById("activityday");
var sender=document.getElementById("activitysender");
var ov=buildActivityOverview(transcript,syncFloor,
tzName,Date.now()/1000,search?search.value:"",
day?day.value:"all",sender?sender.value:"all",
presenceSynced);
var head=document.getElementById("activityhead");
head.textContent="";
activityOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var latest=document.getElementById("activitylatest");
latest.textContent="";
[["today","Jump to latest today"],
["yesterday","Jump to latest yesterday"],
["you","Jump to your latest"],
["devon","Jump to Devon's latest"],
["overall","Jump to latest overall"]]
.forEach(function(pair){
var row=ov.latest[pair[0]];if(!row)return;
var btn=document.createElement("button");
btn.type="button";
btn.textContent=pair[1]+": "+
(row.preview||row.kinds.join(", ")||row.sender)+
(row.deviceName?" (sent on "+row.deviceName+")":"");
(function(r){btn.onclick=function(){
jumpToActivityRow(r);};})(row);
latest.appendChild(btn);});
var list=document.getElementById("activitylist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=activityRowLabel(row);
div.appendChild(label);
var jump=document.createElement("button");
jump.type="button";jump.textContent="Jump to message";
(function(r){jump.onclick=function(){
jumpToActivityRow(r);};})(row);
div.appendChild(jump);
list.appendChild(div);});}
var activityToggle=
document.getElementById("activitytoggle");
if(activityToggle)activityToggle.onclick=function(){
activityOpen=!activityOpen;
renderActivityOverview();};
var activityClose=
document.getElementById("activityclose");
if(activityClose)activityClose.onclick=function(){
activityOpen=false;renderActivityOverview();};
var activitySearch=
document.getElementById("activitysearch");
if(activitySearch)activitySearch.oninput=function(){
renderActivityOverview();};
var activityDay=document.getElementById("activityday");
if(activityDay)activityDay.onchange=function(){
renderActivityOverview();};
var activitySender=
document.getElementById("activitysender");
if(activitySender)activitySender.onchange=function(){
renderActivityOverview();};
var pendingOpen=false;
function pendingJumpToEntry(entry){
if(!entry||!entry._node){meta.textContent=
"That message is no longer in this browser's "+
"retained window.";return;}
transcript.forEach(function(e){
if(e._node)e._node.classList.remove("pincurrent");});
entry._node.classList.add("pincurrent");
if(entry._node.scrollIntoView)
entry._node.scrollIntoView({block:"center",
behavior:"smooth"});}
function pendingRowAction(row){
if(row.kind==="undelivered"){
var entry=transcript[row.index];
if(entry&&isUndeliveredOwn(entry))
pendingJumpToEntry(entry);
else meta.textContent="That undelivered message is "+
"no longer in this browser.";
return;}
if(row.kind==="reminder"&&row.retained){
var found=null;
transcript.forEach(function(e){
if(!found&&e&&e.id===row.entryId&&
e.queued!==true&&e.undelivered!==true&&
e.deleted!==true)found=e;});
pendingJumpToEntry(found);return;}
if(row.kind==="reminder"){
remindersOpen=true;renderReminders();
var bar=document.getElementById("remindbar");
if(bar&&bar.scrollIntoView)
bar.scrollIntoView({block:"center",
behavior:"smooth"});
return;}
if(row.kind==="queued"){
outboxOpen=true;renderOutboxPanel();
var obar=document.getElementById("outboxbar");
if(obar&&obar.scrollIntoView)
obar.scrollIntoView({block:"center",
behavior:"smooth"});
return;}
var list=document.getElementById("schedlist");
if(list&&list.scrollIntoView)
list.scrollIntoView({block:"center",
behavior:"smooth"});}
function pendingActionLabel(row){
if(row.kind==="undelivered"||
(row.kind==="reminder"&&row.retained))
return "Jump to message";
if(row.kind==="reminder")return "Open reminders";
if(row.kind==="queued")return "Open outbox";
return "Open scheduled list";}
function renderPendingOverview(){
renderHomeOverview();
var ov0=buildPendingOverview(schedItems,reminderList,
syncFloor,outbox,transcript,Date.now(),"","all",
outboxBusy,outboxSyncItems(),undeliveredSyncItems(),presenceSynced);
var toggle=document.getElementById("pendingtoggle");
if(toggle){toggle.textContent=ov0.total?
"Pending ("+ov0.total+")":"Pending";
toggle.setAttribute("aria-expanded",
pendingOpen?"true":"false");}
var bar=document.getElementById("pendingbar");
if(!bar)return;
bar.hidden=!pendingOpen;
if(!pendingOpen)return;
var search=document.getElementById("pendingsearch");
var kind=document.getElementById("pendingkind");
var ov=buildPendingOverview(schedItems,reminderList,
syncFloor,outbox,transcript,Date.now(),
search?search.value:"",kind?kind.value:"all",
outboxBusy,outboxSyncItems(),undeliveredSyncItems(),presenceSynced);
var head=document.getElementById("pendinghead");
head.textContent="";
pendingOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var list=document.getElementById("pendinglist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=pendingRowLabel(row);
div.appendChild(label);
var btn=document.createElement("button");
btn.type="button";
btn.textContent=pendingActionLabel(row);
(function(r){btn.onclick=function(){
pendingRowAction(r);};})(row);
div.appendChild(btn);
list.appendChild(div);});}
var pendingToggle=
document.getElementById("pendingtoggle");
if(pendingToggle)pendingToggle.onclick=function(){
pendingOpen=!pendingOpen;
renderPendingOverview();};
var pendingClose=
document.getElementById("pendingclose");
if(pendingClose)pendingClose.onclick=function(){
pendingOpen=false;renderPendingOverview();};
var pendingSearch=
document.getElementById("pendingsearch");
if(pendingSearch)pendingSearch.oninput=function(){
renderPendingOverview();};
var pendingKind=document.getElementById("pendingkind");
if(pendingKind)pendingKind.onchange=function(){
renderPendingOverview();};
var marksOpen=false;
function marksRowAction(row){
if(row.retained){
var found=null;
transcript.forEach(function(e){
if(!found&&e&&e.id===row.entryId&&
e.queued!==true&&e.undelivered!==true&&
e.deleted!==true)found=e;});
pendingJumpToEntry(found);return;}
if(row.kind==="saved"){
savedOpen=true;renderSaved();
var sbar=document.getElementById("savedbar");
if(sbar&&sbar.scrollIntoView)
sbar.scrollIntoView({block:"center",
behavior:"smooth"});
return;}
if(row.kind==="pinned"){
var pbar=document.getElementById("pinbar");
if(pbar&&pbar.scrollIntoView)
pbar.scrollIntoView({block:"center",
behavior:"smooth"});
return;}
reactionsOpen=true;renderReactionsPanel();
var rbar=document.getElementById("reactionsbar");
if(rbar&&rbar.scrollIntoView)
rbar.scrollIntoView({block:"center",
behavior:"smooth"});}
function marksActionLabel(row){
if(row.retained)return "Jump to message";
if(row.kind==="saved")return "Open saved";
if(row.kind==="pinned")return "Open pinned";
return "Open reactions";}
function renderMarksOverview(){
renderHomeOverview();
var ov0=buildMarksOverview(transcript,savedList,pins,
reactions,syncFloor,"","all",tzName,presenceSynced);
var toggle=document.getElementById("markstoggle");
if(toggle){toggle.textContent=ov0.total?
"Marks ("+ov0.total+")":"Marks";
toggle.setAttribute("aria-expanded",
marksOpen?"true":"false");}
var bar=document.getElementById("marksbar");
if(!bar)return;
bar.hidden=!marksOpen;
if(!marksOpen)return;
var search=document.getElementById("markssearch");
var kind=document.getElementById("markskind");
var ov=buildMarksOverview(transcript,savedList,pins,
reactions,syncFloor,search?search.value:"",
kind?kind.value:"all",tzName,presenceSynced);
var head=document.getElementById("markshead");
head.textContent="";
marksOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var list=document.getElementById("markslist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=marksRowLabel(row);
div.appendChild(label);
var btn=document.createElement("button");
btn.type="button";
btn.textContent=marksActionLabel(row);
(function(r){btn.onclick=function(){
marksRowAction(r);};})(row);
div.appendChild(btn);
list.appendChild(div);});}
var marksToggle=document.getElementById("markstoggle");
if(marksToggle)marksToggle.onclick=function(){
marksOpen=!marksOpen;renderMarksOverview();};
var marksClose=document.getElementById("marksclose");
if(marksClose)marksClose.onclick=function(){
marksOpen=false;renderMarksOverview();};
var marksSearch=document.getElementById("markssearch");
if(marksSearch)marksSearch.oninput=function(){
renderMarksOverview();};
var marksKind=document.getElementById("markskind");
if(marksKind)marksKind.onchange=function(){
renderMarksOverview();};

var conversationOpen=false;
function conversationRowAction(row){
if(row.kind==="thread"){
var entry=null;
transcript.forEach(function(e){
if(!entry&&e&&e.id===row.entryId)entry=e;});
openThread(entry||{id:row.entryId});return;}
if(row.kind==="quoted"){
jumpToQuotedReply(row);return;}
jumpToEditedItem(row);}
function conversationActionLabel(row){
if(row.kind==="thread")return "Open thread";
if(row.kind==="quoted")return "Jump to reply";
return "Jump to message";}
function renderConversationOverview(){
var ov0=buildConversationOverview(transcript,
syncFloor,"","all",tzName,presenceSynced);
var toggle=document.getElementById("conversationtoggle");
if(toggle){toggle.textContent=ov0.total?
"Conversation ("+ov0.total+")":"Conversation";
toggle.setAttribute("aria-expanded",
conversationOpen?"true":"false");}
var bar=document.getElementById("conversationbar");
if(!bar)return;
bar.hidden=!conversationOpen;
if(!conversationOpen)return;
var search=document.getElementById("conversationsearch");
var kind=document.getElementById("conversationkind");
var ov=buildConversationOverview(transcript,
syncFloor,search?search.value:"",
kind?kind.value:"all",tzName,presenceSynced);
var head=document.getElementById("conversationhead");
head.textContent="";
conversationOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var list=document.getElementById("conversationlist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=conversationRowLabel(row);
div.appendChild(label);
var btn=document.createElement("button");
btn.type="button";
btn.textContent=conversationActionLabel(row);
(function(r){btn.onclick=function(){
conversationRowAction(r);};})(row);
div.appendChild(btn);
list.appendChild(div);});}
var conversationToggle=
document.getElementById("conversationtoggle");
if(conversationToggle)conversationToggle.onclick=function(){
conversationOpen=!conversationOpen;
renderConversationOverview();};
var conversationClose=
document.getElementById("conversationclose");
if(conversationClose)conversationClose.onclick=function(){
conversationOpen=false;
renderConversationOverview();};
var conversationSearch=
document.getElementById("conversationsearch");
if(conversationSearch)conversationSearch.oninput=function(){
renderConversationOverview();};
var conversationKind=
document.getElementById("conversationkind");
if(conversationKind)conversationKind.onchange=function(){
renderConversationOverview();};

var contentOpen=false;
function renderContentOverview(){
var ov0=buildContentOverview(transcript,
syncFloor,"","all",tzName,presenceSynced);
var toggle=document.getElementById("contenttoggle");
if(toggle){toggle.textContent=ov0.total?
"Content ("+ov0.total+")":"Content";
toggle.setAttribute("aria-expanded",
contentOpen?"true":"false");}
var bar=document.getElementById("contentbar");
if(!bar)return;
bar.hidden=!contentOpen;
if(!contentOpen)return;
var search=document.getElementById("contentsearch");
var kind=document.getElementById("contentkind");
var ov=buildContentOverview(transcript,
syncFloor,search?search.value:"",
kind?kind.value:"all",tzName,presenceSynced);
var head=document.getElementById("contenthead");
head.textContent="";
contentOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var list=document.getElementById("contentlist");
list.textContent="";
ov.items.forEach(function(row){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=contentRowLabel(row);
div.appendChild(label);
var btn=document.createElement("button");
btn.type="button";
btn.textContent="Jump to message";
btn.disabled=!row.entryId;
(function(r){btn.onclick=function(){
jumpToGalleryItem(r);};})(row);
div.appendChild(btn);
list.appendChild(div);});}
var contentToggle=
document.getElementById("contenttoggle");
if(contentToggle)contentToggle.onclick=function(){
contentOpen=!contentOpen;
renderContentOverview();};
var contentClose=
document.getElementById("contentclose");
if(contentClose)contentClose.onclick=function(){
contentOpen=false;
renderContentOverview();};
var contentSearch=
document.getElementById("contentsearch");
if(contentSearch)contentSearch.oninput=function(){
renderContentOverview();};
var contentKind=document.getElementById("contentkind");
if(contentKind)contentKind.onchange=function(){
renderContentOverview();};

var homeOpen=false;
function homeParts(){
return {
pending:buildPendingOverview(schedItems,reminderList,
syncFloor,outbox,transcript,Date.now(),"","all",
outboxBusy,outboxSyncItems(),undeliveredSyncItems(),presenceSynced),
marks:buildMarksOverview(transcript,savedList,pins,
reactions,syncFloor,"","all",tzName,presenceSynced),
activity:buildActivityOverview(transcript,syncFloor,
tzName,Date.now()/1000,"","all","all",presenceSynced),
attachments:buildAttachmentsOverview(transcript,
syncFloor,"","all","all",presenceSynced),
conversation:buildConversationOverview(transcript,
syncFloor,"","all",tzName,presenceSynced),
content:buildContentOverview(transcript,syncFloor,
"","all",tzName,presenceSynced)};}
function homeCardAction(card){
var openers={
pending:[function(){pendingOpen=true;
renderPendingOverview();},"pendingbar"],
marks:[function(){marksOpen=true;
renderMarksOverview();},"marksbar"],
activity:[function(){activityOpen=true;
renderActivityOverview();},"activitybar"],
attachments:[function(){attachmentsOpen=true;
renderAttachmentsOverview();},"attachmentsbar"],
conversation:[function(){conversationOpen=true;
renderConversationOverview();},"conversationbar"],
content:[function(){contentOpen=true;
renderContentOverview();},"contentbar"]};
var pair=openers[card.key];
if(!pair)return;
pair[0]();
var bar=document.getElementById(pair[1]);
if(bar&&bar.scrollIntoView)
bar.scrollIntoView({block:"center",
behavior:"smooth"});}
function renderHomeOverview(){
var ov0=buildHomeOverview(homeParts(),"","all");
var toggle=document.getElementById("hometoggle");
if(toggle){toggle.textContent=ov0.attention?
"Home ("+ov0.attention+" attention)":"Home";
toggle.setAttribute("aria-expanded",
homeOpen?"true":"false");}
var bar=document.getElementById("homebar");
if(!bar)return;
bar.hidden=!homeOpen;
if(!homeOpen)return;
var search=document.getElementById("homesearch");
var scope=document.getElementById("homescope");
var ov=buildHomeOverview(homeParts(),
search?search.value:"",scope?scope.value:"all");
var head=document.getElementById("homehead");
head.textContent="";
homeOverviewLines(ov).forEach(function(line){
var div=document.createElement("div");
div.textContent=line;head.appendChild(div);});
var list=document.getElementById("homelist");
list.textContent="";
ov.items.forEach(function(card){
var div=document.createElement("div");
var label=document.createElement("div");
label.textContent=homeCardLabel(card);
div.appendChild(label);
var btn=document.createElement("button");
btn.type="button";
btn.textContent="Open "+card.title.toLowerCase();
(function(c){btn.onclick=function(){
homeCardAction(c);};})(card);
div.appendChild(btn);
list.appendChild(div);});}
var homeToggle=document.getElementById("hometoggle");
if(homeToggle)homeToggle.onclick=function(){
homeOpen=!homeOpen;renderHomeOverview();};
var homeClose=document.getElementById("homeclose");
if(homeClose)homeClose.onclick=function(){
homeOpen=false;renderHomeOverview();};
var homeSearch=document.getElementById("homesearch");
if(homeSearch)homeSearch.oninput=function(){
renderHomeOverview();};
var homeScope=document.getElementById("homescope");
if(homeScope)homeScope.onchange=function(){
renderHomeOverview();};
var statsOpen=false;
function renderStats(){
var bar=document.getElementById("statsbar");if(!bar)return;
bar.hidden=!statsOpen;
var toggle=document.getElementById("statstoggle");
if(toggle)toggle.setAttribute("aria-expanded",
statsOpen?"true":"false");
if(!statsOpen)return;
var list=document.getElementById("statslist");
list.textContent="";
transcriptStatsLines(buildTranscriptStats(transcript,pins,
reactions,syncFloor,tzName,savedList,reminderList,
presenceSynced))
.forEach(function(line){
var row=document.createElement("div");
row.textContent=line;list.appendChild(row);});}
var statsToggle=document.getElementById("statstoggle");
if(statsToggle)statsToggle.onclick=function(){
statsOpen=!statsOpen;renderStats();};
var statsClose=document.getElementById("statsclose");
if(statsClose)statsClose.onclick=function(){
statsOpen=false;renderStats();};
var importPreview=null;
function renderImportPreview(){
var bar=document.getElementById("importbar");if(!bar)return;
if(!importPreview){bar.hidden=true;return;}
bar.hidden=false;
document.getElementById("importstatus").textContent=
importPreviewSummaryLine(importPreview);
var q=document.getElementById("importsearch").value;
var hits=searchImportPreview(importPreview,q);
var list=document.getElementById("importlist");
list.textContent="";
hits.slice(0,200).forEach(function(i){
var row=document.createElement("div");
row.textContent=importPreviewLabel(importPreview.entries[i]);
list.appendChild(row);});
var note=document.createElement("div");
note.textContent=hits.length+" matching message(s)"+
(hits.length>200?" — showing first 200":"")+
" in this read-only preview.";
list.appendChild(note);}
var importFile=document.getElementById("importfile");
if(importFile)importFile.onchange=function(){
var file=importFile.files&&importFile.files[0];
importFile.value="";if(!file)return;
if(file.size>10000000){meta.textContent=
"That file is over 10 MB — too large for a transcript "+
"export preview.";return;}
file.text().then(function(text){
var parsed=parseTranscriptImport(text);
if(!parsed.ok){meta.textContent=parsed.error;return;}
importPreview=parsed.preview;
document.getElementById("importsearch").value="";
renderImportPreview();
meta.textContent="Previewing that export read-only — "+
"nothing merged into this chat, nothing sent.";
}).catch(function(){meta.textContent=
"Could not read that file — choose the exported JSON "+
"again.";});};
var importSearch=document.getElementById("importsearch");
if(importSearch)importSearch.oninput=renderImportPreview;
var importClose=document.getElementById("importclose");
if(importClose)importClose.onclick=function(){
importPreview=null;renderImportPreview();
meta.textContent="Import preview closed — this chat was "+
"never changed.";};
document.getElementById("clear").onclick=function(){
syncFloor=maxSeq();syncCursor=syncFloor;
unreadReadSeq=Math.max(unreadReadSeq,syncFloor);saveUnreadRead();
try{localStorage.setItem(CKEY,String(syncCursor));}catch(e){}
try{localStorage.setItem(FKEY,String(syncFloor));
localStorage.removeItem(TKEY);sessionStorage.removeItem("devon.console.log");}catch(e){}
transcript=transcript.filter(function(e){return e.queued;});
saveTranscript();renderAll();clearReply();
clearTranscriptSearch();renderPins();renderSaved();renderReminders();refreshReactions();meta.textContent=
"Cleared in this browser only — the synced transcript still exists "+
"on Devon and other devices; new messages will appear here. "+
"Devon's memory and session are untouched.";};
var clearAllBtn=document.getElementById("clearall");
if(clearAllBtn)clearAllBtn.onclick=function(){
call("/console/transcript/clear",{method:"POST",body:"{}"}).then(function(d){
syncEpoch=d.epoch||syncEpoch;syncFloor=d.latest_seq||maxSeq();
unreadReadSeq=Math.max(unreadReadSeq,syncFloor);saveUnreadRead();
syncCursor=syncFloor;
try{localStorage.setItem(CKEY,String(syncCursor));}catch(e){}
transcript=transcript.filter(function(e){
return e.undelivered||e.queued;});
try{localStorage.setItem(EKEY,String(syncEpoch));
localStorage.setItem(FKEY,String(syncFloor));}catch(e){}
pins=[];reactions=[];savedList=[];reminderList=[];closeRemindChooser();saveTranscript();renderAll();clearReply();
clearTranscriptSearch();renderPins();renderSaved();renderReminders();meta.textContent=
"Synced transcript cleared everywhere — other devices drop their "+
"synced copy on next sync. Undelivered notes stay on the device "+
"that wrote them. Devon's memory and session are untouched.";
}).catch(fail);};
function call(path,opts){opts=opts||{};opts.headers={"Content-Type":"application/json"};
if(tok())opts.headers["X-Console-Token"]=tok();
return fetch(path,opts).then(function(r){return r.json().catch(function(){return{};}).then(function(d){
if(!r.ok){var e=new Error(d.error||("console answered "+r.status));e.status=r.status;e.data=d;throw e;}return d;});});}
function fail(e){if(e.status===403){document.getElementById("tokenbox").hidden=false;
meta.textContent="Console token needed or rejected — enter it above. It stays in this tab only, never in the URL.";}
else meta.textContent="That did not reach Devon: "+e.message;}
/* Server-side transcript sync: the adapter records every owner
   message and reply part, so another device sees the same
   conversation. Merge is by stable entry id (no duplication);
   pre-sync local entries import once under client ids (undelivered
   never imports -- it never reached Devon); a server epoch bump
   (clear everywhere) drops this browser's synced copy; the local
   floor keeps a this-browser clear from being resurrected. */
favouritesPost=function(op){return call("/console/favourites",{method:"POST",body:JSON.stringify({hash:op.hash,pinned:op.pinned})});};
recentsPost=function(op){return call("/console/recents",{method:"POST",body:JSON.stringify({hash:op.hash,clear:op.clear})});};
placePost=function(op){return call("/console/current-place",{method:"POST",body:JSON.stringify({hash:op.hash,device:op.device})});};
presencePost=function(op){return call("/console/presence",{method:"POST",body:JSON.stringify({device:op.device,ui:"console",label:op.label||""})});};
ownerTypingPost=function(op){return call("/console/owner-typing",{method:"POST",body:JSON.stringify({device:op.device,ui:"console",typing:op.typing})});};
ownerRecordingPost=function(op){return call("/console/owner-recording",{method:"POST",body:JSON.stringify({device:op.device,ui:"console",recording:op.recording})});};
ownerDictatingPost=function(op){return call("/console/owner-dictating",{method:"POST",body:JSON.stringify({device:op.device,ui:"console",dictating:op.dictating})});};
emojiRecentsPost=function(op){return call("/console/emoji-recents",{method:"POST",body:JSON.stringify({emoji:op.emoji})});};
preferencesPost=function(op){return call("/console/preferences",{method:"POST",body:JSON.stringify(op)});};
notifyWantPost=function(op){return call("/console/notify-preference",{method:"POST",body:JSON.stringify({notify:op.notify})});};
readSeqPost=function(op){return call("/console/read-state",{method:"POST",body:JSON.stringify({read_seq:op.read_seq})});};
draftSyncPost=function(op){return call("/console/draft",{method:"POST",body:JSON.stringify({draft:op.draft,base_rev:op.base_rev,device:op.device||""})});};
outboxSyncPost=function(op){return call("/console/outbox",{method:"POST",body:JSON.stringify(op)});};
outboxSyncLocal=function(){return outbox;};
outboxSyncRender=function(){renderOutboxPanel();};
scheduledNameRender=function(){renderScheduled();};
reminderNameRender=function(){renderReminders();};
savedNameRender=function(){renderSaved();};
pinNameRender=function(){renderPins();};
reactionNameRender=function(){renderReactionsPanel();};
editedNameRender=function(){renderEditedPanel();
renderConversationOverview();};
outboxSyncDrop=function(ids){var before=outbox.length;outbox=outbox.filter(function(q){return ids.indexOf(q.client_id)<0;});saveOutbox();transcript=transcript.filter(function(e){return !e.client_id||ids.indexOf(e.client_id)<0;});saveTranscript();renderAll();if(outbox.length!==before)meta.textContent="Queued message cancelled on your other device — it was not sent.";scheduleOutbox(0);};
undeliveredSyncPost=function(op){return call("/console/undelivered",{method:"POST",body:JSON.stringify(op)});};
undeliveredSyncLocal=function(){var changed=false;
transcript.forEach(function(e){
if(isUndeliveredOwn(e)&&!e.client_id){
e.client_id=mintClientId();changed=true;}});
if(changed)saveTranscript();return transcript;};
undeliveredSyncRender=function(){renderUndeliveredPanel();};
undeliveredSyncDrop=function(ids){var dropIdx={};
transcript.forEach(function(e,i){
if(isUndeliveredOwn(e)&&e.client_id&&
ids.indexOf(e.client_id)>=0){
undeliveredDismissIndexes(transcript,i).forEach(
function(j){dropIdx[j]=true;});}});
if(!Object.keys(dropIdx).length)return;
transcript=transcript.filter(function(e,i){
return !dropIdx[i];});
saveTranscript();renderAll();
meta.textContent="Undelivered message dismissed "+
"or resent on your other device.";};
function mergeServer(entries,updates,pinList,reactionList,savedRaw,remindersRaw,favouritesRaw,recentsRaw,emojiRecentsRaw,preferencesRaw,notifyRaw,readRaw,draftRaw,outboxRaw,outboxCancelledRaw,undeliveredRaw,undeliveredResolvedRaw,currentPlaceRaw,presenceRaw,ownerTypingRaw,ownerRecordingRaw,ownerDictatingRaw){favouritesNoteSync(favouritesRaw);recentsNoteSync(recentsRaw);emojiRecentsNoteSync(emojiRecentsRaw);preferencesNoteSync(preferencesRaw);notifyWantNoteSync(notifyRaw);readSeqNoteSync(readRaw);draftSyncNoteSync(draftRaw);outboxSyncNoteSync(outboxRaw,outboxCancelledRaw);undeliveredSyncNoteSync(undeliveredRaw,undeliveredResolvedRaw);placeNoteSync(currentPlaceRaw);presenceNoteSync(presenceRaw);ownerTypingNoteSync(ownerTypingRaw);ownerRecordingNoteSync(ownerRecordingRaw);ownerDictatingNoteSync(ownerDictatingRaw);var known={},changed=false;
if(Array.isArray(pinList)){var cleanedPins=cleanPins(pinList);
if(JSON.stringify(cleanedPins)!==JSON.stringify(pins)){
pins=cleanedPins;renderPins();refreshPinButtons();}}
if(Array.isArray(reactionList)){
var cleanedReactions=cleanReactions(reactionList);
if(JSON.stringify(cleanedReactions)!==JSON.stringify(reactions)){
reactions=cleanedReactions;refreshReactions();}}
if(Array.isArray(savedRaw)){var cleanedSaved=cleanSaved(savedRaw);
if(JSON.stringify(cleanedSaved)!==JSON.stringify(savedList)){
savedList=cleanedSaved;renderSaved();refreshSaveButtons();}}
if(Array.isArray(remindersRaw)){var cleanedReminders=cleanReminders(remindersRaw);
if(JSON.stringify(cleanedReminders)!==JSON.stringify(reminderList)){
reminderList=cleanedReminders;renderReminders();}}
transcript.forEach(function(e){if(e.id)known[e.id]=true;});
(entries||[]).forEach(function(raw){var e=cleanEntry(raw);
if(!e||!e.id||known[e.id])return;
if(e.seq&&e.seq<=syncFloor)return;
known[e.id]=true;transcript.push(e);changed=true;});
(updates||[]).forEach(function(u){var e=cleanEntry(u&&u.entry);
if(!e||!e.id)return;
if(e.seq&&e.seq<=syncFloor)return;
var before=JSON.stringify(transcript.filter(function(x){
return x.id===e.id;})[0]||null);
transcript=applyTranscriptUpdate(transcript,e);
if(JSON.stringify(e)!==before)changed=true;
if(pendingReply&&pendingReply.id===e.id&&e.deleted)clearReply();});
if(changed){transcript.sort(function(a,b){
return (a.seq||1e15)-(b.seq||1e15);});
transcript=transcript.slice(-100);saveTranscript();renderAll();}
return changed;}
function importLegacy(){var legacy=transcript.filter(function(e){
return !e.id&&!e.undelivered&&!e.queued;});
if(!legacy.length)return Promise.resolve();
legacy.forEach(function(e){e.id="c-"+Math.random().toString(36).slice(2)+
Date.now().toString(36);});saveTranscript();
var chain=Promise.resolve();
for(var i=0;i<legacy.length;i+=10){(function(batch){
chain=chain.then(function(){return call("/console/transcript/import",
{method:"POST",body:JSON.stringify({entries:batch,epoch:syncEpoch})});});
})(legacy.slice(i,i+10));}
return chain;}
/* One sync page holds 200; the retained window holds more.
 * Follow has_more/next_after until whole — noting latest_seq
 * after a cut page would skip the rest forever. */
function fetchTranscriptPages(after){var pages=[];
function step(cursor,left){
return call("/console/transcript?after="+cursor+"&limit=200")
.then(function(d){pages.push(d);
if(d&&d.has_more===true&&typeof d.next_after==="number"&&
d.next_after>cursor&&left>1)return step(d.next_after,left-1);
return pages;});}
return step(after,50);}
function mergeTranscriptPages(pages){pages.forEach(function(d){
noteTimezone(d);
mergeServer(d.entries,d.updates,d.pins,d.reactions,d.saved,d.reminders,d.favourites,d.recents,d.emoji_recents,d?d.preferences:undefined,d?d.notify_want:undefined,d?d.read_seq:undefined,d?d.composer_draft:undefined,d?d.outbox_items:undefined,d?d.outbox_cancelled:undefined,d?d.undelivered_items:undefined,d?d.undelivered_resolved:undefined,d?d.current_place:undefined,d?d.presence:undefined,d?d.owner_typing:undefined,d?d.owner_recording:undefined,d?d.owner_dictating:undefined);});
var last=pages[pages.length-1];
if(last&&last.has_more!==true)noteCursor(last);}
function syncTranscript(){if(syncBusy)return Promise.resolve();
syncBusy=true;
return importLegacy().then(function(){
return fetchTranscriptPages(maxSeq());
}).then(function(pages){var d=pages[0];
if(typeof d.epoch==="number"&&d.epoch!==syncEpoch){
var firstSync=!syncEpoch&&!syncFloor;
syncEpoch=d.epoch;
try{localStorage.setItem(EKEY,String(syncEpoch));}catch(e){}
if(!firstSync){transcript=transcript.filter(function(e){
return e.undelivered||!e.seq;});syncFloor=0;
unreadReadSeq=0;saveUnreadRead();
try{localStorage.setItem(FKEY,"0");}catch(e){}
saveTranscript();renderAll();}
syncCursor=0;
return fetchTranscriptPages(0)
.then(function(pages2){mergeTranscriptPages(pages2);});}
mergeTranscriptPages(pages);
}).catch(function(e){if(e.status===403)
document.getElementById("tokenbox").hidden=false;})
.then(function(){syncBusy=false;});}
function poll(){pollCount++;
if(pollCount%10===1)syncTranscript();
return call("/console/parts?session_id="+encodeURIComponent(sid)).then(function(d){
if(d.dropped)add("devon","("+d.dropped+" earlier reply part(s) expired before this tab read them.)",{persist:false});
var ids=d.entry_ids||[],seqs=d.entry_seqs||[],
tss=d.entry_ts||[];
(d.parts||[]).forEach(function(p,i){
if(ids[i]&&transcript.some(function(e){return e.id===ids[i];}))return;
if(p&&typeof p==="object"&&p.kind==="media")
addMedia(p.media||{},ids[i],seqs[i],"devon",tss[i]);
else add("devon",String(p),{id:ids[i],seq:seqs[i],ts:tss[i]});});
return call("/console/typing?session_id="+encodeURIComponent(sid)).then(function(t){
meta.textContent=t.typing?"Devon is typing…":"";});}).catch(fail);}
document.getElementById("savetoken").onclick=function(){
sessionStorage.setItem("devon.console.token",document.getElementById("token").value);
postMediaToken();
document.getElementById("token").value="";document.getElementById("tokenbox").hidden=true;
var retry=lockedMedia;lockedMedia=[];retry.forEach(function(f){f();});
syncTranscript();poll();scheduleOutbox(0);};
var attachInput=document.getElementById("attach"),
attachName=document.getElementById("attachname"),
voiceLabel=document.getElementById("voicelabel"),
voiceBox=document.getElementById("voice");
/* Multi-attachment picks: up to 10 files, 20 MB each, 50 MB
   total, each removable, audio flaggable voice per file. A
   recording rides alongside picks instead of replacing them.
   The server batch is atomic: one bad file refuses the whole
   message naming it, and picks stay here so it can be removed. */
var pickedFiles=[],MAX_ATTACHMENTS=10,MAX_TOTAL_BYTES=50000000;
function renderPicked(){var box=document.getElementById("attachlist");
if(!box)return;box.innerHTML="";
pickedFiles.forEach(function(item,i){var row=document.createElement("span");
row.textContent=(item.name||item.file.name)+" ("+Math.max(1,Math.round(item.file.size/1024))+" KB) ";
if(item.file.type.indexOf("audio/")===0){var lab=document.createElement("label");
var cb=document.createElement("input");cb.type="checkbox";cb.checked=!!item.voice;
cb.onchange=function(){item.voice=cb.checked;};
lab.appendChild(cb);lab.appendChild(document.createTextNode(" voice note "));
row.appendChild(lab);}
var rm=document.createElement("button");rm.type="button";rm.textContent="Remove";
rm.onclick=function(){pickedFiles.splice(i,1);renderPicked();};
row.appendChild(rm);box.appendChild(row);});
attachName.textContent=pickedFiles.length?pickedFiles.length+" file(s) attached":"";
saveDraft();}
/* paste-drop:start — pure planning, node-tested by extraction.
 * Paste/drop/pick all feed the same picks; every file is either
 * accepted or refused in words naming it — never silently
 * dropped. Caps mirror the server batch (10 / 20 MB / 50 MB). */
function pickedDisplayName(file, source) {
  var name = (file && file.name ? String(file.name) : "").trim();
  if (name && name !== "blob") return name;
  var ext = { "image/png": "png", "image/jpeg": "jpg",
    "image/gif": "gif", "image/webp": "webp",
    "audio/ogg": "ogg", "audio/mpeg": "mp3",
    "audio/mp4": "m4a", "audio/webm": "webm",
    "video/mp4": "mp4", "video/webm": "webm",
    "application/pdf": "pdf" }[file && file.type] || "bin";
  return (source === "paste" ? "pasted" : "dropped") +
    "-file." + ext;
}
function planPickedAdd(count, totalBytes, files, source, caps) {
  var accept = [], refused = [];
  Array.prototype.forEach.call(files || [], function (file) {
    var name = pickedDisplayName(file, source);
    var size = file && typeof file.size === "number"
      ? file.size : -1;
    if (size < 0) {
      refused.push(name + " could not be read as a file — " +
        "it was not attached.");
    } else if (size === 0) {
      refused.push(name + " is empty (0 bytes) — " +
        "it was not attached.");
    } else if (size > caps.maxEach) {
      refused.push(name + " is over the 20 MB upload limit — " +
        "it was not attached.");
    } else if (count + accept.length >= caps.maxCount) {
      refused.push(name + " was not attached — at most " +
        caps.maxCount + " attachments per message; remove a " +
        "file first.");
    } else if (totalBytes + size > caps.maxTotal) {
      refused.push(name + " was not attached — attachments " +
        "together would pass the 50 MB total limit; remove a " +
        "file first.");
    } else {
      totalBytes += size;
      accept.push({ file: file, name: name });
    }
  });
  return { accept: accept, refused: refused };
}
/* paste-drop:end */

function addPickedFiles(files,source){
var list=Array.prototype.slice.call(files||[]);
if(!list.length){meta.textContent="No file in that "+source+
" — nothing was attached. Copy or drag a file, or use Attach.";return;}
var count=pickedFiles.length+(recordedFile?1:0);
var total=recordedFile?recordedFile.size:0;
pickedFiles.forEach(function(it){total+=it.file.size;});
var plan=planPickedAdd(count,total,list,source,{maxCount:MAX_ATTACHMENTS,
maxEach:MAX_UPLOAD_BYTES,maxTotal:MAX_TOTAL_BYTES});
plan.accept.forEach(function(a){
pickedFiles.push({file:a.file,name:a.name,voice:false});});
if(plan.accept.length){renderPicked();
meta.textContent="Attached "+plan.accept.length+" file(s) from "+
source+" — review below, then Send.";}
if(plan.refused.length)meta.textContent=plan.refused.join(" ");}
function transferFiles(dt){if(!dt)return null;
if(dt.files&&dt.files.length)return Array.prototype.slice.call(dt.files);
var out=[];if(dt.items)Array.prototype.forEach.call(dt.items,function(item){
if(item&&item.kind==="file"&&item.getAsFile){var f=item.getAsFile();
if(f)out.push(f);}});return out;}
if(attachInput)attachInput.onchange=function(){
addPickedFiles(attachInput.files,"selection");attachInput.value="";};
/* Paste a screenshot/file anywhere except another field (text
   paste stays untouched); drag files onto the composer; a file
   dropped elsewhere must not navigate the browser away to it. */
document.addEventListener("paste",function(ev){
var composer=document.getElementById("text"),t=ev.target;
if(t&&t!==composer&&(t.tagName==="INPUT"||t.tagName==="TEXTAREA"||
t.isContentEditable))return;
var files=transferFiles(ev.clipboardData);
if(!files||!files.length)return;
ev.preventDefault();addPickedFiles(files,"paste");
if(composer)composer.focus();});
var composerForm=document.getElementById("f");
if(composerForm){
composerForm.addEventListener("dragover",function(ev){
ev.preventDefault();if(ev.dataTransfer)ev.dataTransfer.dropEffect="copy";
composerForm.classList.add("dragover");});
composerForm.addEventListener("dragleave",function(ev){
if(!composerForm.contains(ev.relatedTarget))
composerForm.classList.remove("dragover");});
composerForm.addEventListener("drop",function(ev){
composerForm.classList.remove("dragover");
var files=transferFiles(ev.dataTransfer);
if(files&&files.length){ev.preventDefault();
addPickedFiles(files,"drop");}
else if(ev.target!==document.getElementById("text")){
ev.preventDefault();
meta.textContent="No file in that drop — nothing was attached. "+
"Drag a file onto the message box, or use Attach.";}});}
window.addEventListener("dragover",function(ev){ev.preventDefault();});
window.addEventListener("drop",function(ev){
if(composerForm&&composerForm.contains(ev.target))return;
ev.preventDefault();var files=transferFiles(ev.dataTransfer);
if(files&&files.length)meta.textContent=
"Drop files on the message box to attach them — nothing was attached.";});
function fileB64(file){return file.arrayBuffer().then(function(buf){
var bytes=new Uint8Array(buf),out="",CH=32768;
for(var i=0;i<bytes.length;i+=CH)
out+=String.fromCharCode.apply(null,bytes.subarray(i,i+CH));
return btoa(out);});}
/* Voice recording: MediaRecorder capture sent through the landed
   upload path flagged voice (same MediaRef shape as a Telegram
   voice note; synced transcript renders it playable elsewhere).
   Bounds match the upload contract -- 5:00 and the 20 MB decoded
   cap, checked while recording. Unsupported/denied is said in
   words; nothing sends until Send. */
var MAX_RECORD_MS=300000,MAX_UPLOAD_BYTES=20000000;
var recorder=null,recordStream=null,recordChunks=[],recordBytes=0,
recordStarted=0,recordTimer=null,recordedFile=null,recordedUrl="",
recordDiscard=false,recordDiscardMsg="";
function recordSupported(){return !!(navigator.mediaDevices&&
navigator.mediaDevices.getUserMedia&&
typeof MediaRecorder!=="undefined");}
function pickRecordMime(){var c=["audio/webm;codecs=opus","audio/webm",
"audio/mp4","audio/ogg;codecs=opus","audio/ogg","audio/mpeg",
"audio/aac"];for(var i=0;i<c.length;i++){
if(MediaRecorder.isTypeSupported&&MediaRecorder.isTypeSupported(c[i]))
return c[i];}return "";}
function extForRecordMime(m){if(m.indexOf("webm")>=0)return "webm";
if(m.indexOf("mp4")>=0)return "m4a";if(m.indexOf("ogg")>=0)return "ogg";
if(m.indexOf("mpeg")>=0)return "mp3";if(m.indexOf("aac")>=0)return "aac";
if(m.indexOf("wav")>=0)return "wav";return "webm";}
function fmtRecordTime(ms){var t=Math.floor(ms/1000),m=Math.floor(t/60),
sec=t%60;return m+":"+(sec<10?"0":"")+sec;}
function setRecordState(msg){var el=document.getElementById("recstate");
if(el)el.textContent=msg||"";}
function clearRecording(){recordedFile=null;
if(recordedUrl)URL.revokeObjectURL(recordedUrl);recordedUrl="";
var pv=document.getElementById("recpreview");if(pv)pv.hidden=true;
var au=document.getElementById("recaudio");
if(au)au.removeAttribute("src");setRecordState("");
saveDraft();}
function stopRecordTracks(){ownerRecordingActivity(false);if(recordStream){
recordStream.getTracks().forEach(function(t){t.stop();});
recordStream=null;}
if(recordTimer){clearInterval(recordTimer);recordTimer=null;}
var b=document.getElementById("record");
if(b){b.textContent="Record voice";b.setAttribute("aria-pressed","false");}}
function finishRecording(){var discard=recordDiscard;recordDiscard=false;
var mime=(recorder&&recorder.mimeType)||"";recorder=null;
stopRecordTracks();
if(discard){recordChunks=[];clearRecording();if(recordDiscardMsg)setRecordState(recordDiscardMsg);recordDiscardMsg="";return;}
var blob=new Blob(recordChunks,{type:mime||"audio/webm"});
recordChunks=[];
var cleanMime=(blob.type||"audio/webm").split(";")[0];
if(blob.size<512){clearRecording();setRecordState(
"That recording was empty — nothing to send. Try recording again.");
return;}
if(blob.size>MAX_UPLOAD_BYTES){clearRecording();setRecordState(
"That recording is over the 20 MB upload limit — nothing was sent.");
return;}
var name="voice-note."+extForRecordMime(cleanMime);
recordedFile=(typeof File!=="undefined")?
new File([blob],name,{type:cleanMime}):blob;
if(!recordedFile.name)recordedFile.name=name;
if(voiceLabel)voiceLabel.hidden=true;
if(recordedUrl)URL.revokeObjectURL(recordedUrl);
recordedUrl=URL.createObjectURL(blob);
var au=document.getElementById("recaudio");if(au)au.src=recordedUrl;
var pv=document.getElementById("recpreview");if(pv)pv.hidden=false;
saveDraft();
setRecordState("Voice note ready ("+
fmtRecordTime(Date.now()-recordStarted)+", "+
Math.max(1,Math.round(blob.size/1024))+
" KB) — preview it, then Send.");}
function startRecording(){if(!recordSupported()){setRecordState(
"Voice recording isn't supported in this browser — attach an "+
"audio file instead and flag it as a voice note.");return;}
stopDictation();
clearRecording();
navigator.mediaDevices.getUserMedia({audio:true}).then(function(stream){
recordStream=stream;recordChunks=[];recordBytes=0;recordDiscard=false;
var mime=pickRecordMime();
try{recorder=mime?new MediaRecorder(stream,{mimeType:mime}):
new MediaRecorder(stream);}
catch(e){recorder=new MediaRecorder(stream);}
recorder.ondataavailable=function(ev){
if(!ev.data||!ev.data.size)return;
recordChunks.push(ev.data);recordBytes+=ev.data.size;
if(recordBytes>MAX_UPLOAD_BYTES&&recorder&&
recorder.state==="recording"){recordDiscard=true;
recordDiscardMsg="Recording stopped: over the 20 MB upload limit "+
"— nothing was sent.";recorder.stop();}};
recorder.onstop=finishRecording;
recorder.onerror=function(){recordDiscard=true;stopRecordTracks();
recorder=null;setRecordState("Recording failed in this browser — "+
"nothing was sent. Attach an audio file instead.");};
recordStarted=Date.now();recorder.start(1000);ownerRecordingActivity(true);
var b=document.getElementById("record");
if(b){b.textContent="Stop recording";b.setAttribute("aria-pressed","true");}
setRecordState("Recording… 0:00 (max 5:00)");
recordTimer=setInterval(function(){
var elapsed=Date.now()-recordStarted;
if(elapsed>=MAX_RECORD_MS){
if(recorder&&recorder.state==="recording")recorder.stop();
setRecordState("Recording stopped at the 5:00 limit — preview "+
"it, then Send.");return;}
setRecordState("Recording… "+fmtRecordTime(elapsed)+" (max 5:00)");},
500);}).catch(function(err){stopRecordTracks();
if(err&&(err.name==="NotAllowedError"||err.name==="SecurityError"))
setRecordState("Microphone permission was denied — allow it in "+
"the browser to record, or attach an audio file instead.");
else if(err&&err.name==="NotFoundError")
setRecordState("No microphone was found on this device — attach "+
"an audio file instead.");
else setRecordState("Could not start recording: "+
((err&&err.message)||err)+" — attach an audio file instead.");});}
var recordBtn=document.getElementById("record");
if(recordBtn)recordBtn.onclick=function(){
if(recorder&&recorder.state==="recording")recorder.stop();
else startRecording();};
var recDiscardBtn=document.getElementById("recdiscard");
if(recDiscardBtn)recDiscardBtn.onclick=function(){
if(recorder&&recorder.state==="recording"){
recordDiscard=true;recorder.stop();}else clearRecording();};
var recAgainBtn=document.getElementById("recagain");
if(recAgainBtn)recAgainBtn.onclick=function(){
clearRecording();startRecording();};

/* Dictation: mic speech-to-text into the composer via
 * SpeechRecognition where available; interim live at the
 * caret anchor, final replaces it, never auto-sends, draft
 * autosave picks words up, Send/pagehide stop it.
 * Unsupported or denied is said in words. */
var dictationState={rec:null,listening:false,base:"",
start:0,end:0,note:"",heard:false};
function setDictateState(note){
var e=document.getElementById("dictstate");
if(e)e.textContent=note||"";}
function syncDictateButton(){
var b=document.getElementById("dictate");if(!b)return;
var supported=dictationSupported(window);
b.textContent=dictationLabel(dictationState.listening,
supported);
if(b.setAttribute)b.setAttribute("aria-pressed",
dictationState.listening?"true":"false");
if(!supported){b.disabled=true;
b.title="Dictation is not supported in this browser - "+
"type, or record a voice note instead";
if(b.setAttribute)b.setAttribute("aria-label",b.title);}
else{b.disabled=false;
b.title=dictationState.listening?
"Stop dictating into the message box":
"Dictate into the message box (never sends)";
if(b.setAttribute)b.setAttribute("aria-label",b.title);}}
function stopDictation(note){ownerDictatingActivity(false);
var rec=dictationState.rec;dictationState.rec=null;
var was=dictationState.listening;
dictationState.listening=false;
if(note)dictationState.note=note;
syncDictateButton();
if(rec){try{rec.stop();}catch(e){}}
return was;}
function startDictation(){
var Ctor=dictationCtor(window);
if(!Ctor){setDictateState("Dictation is not supported "+
"in this browser - type, or record a voice note instead.");
syncDictateButton();return;}
if(typeof recorder!=="undefined"&&recorder&&
recorder.state==="recording"){
setDictateState("Stop the voice recording first - "+
"the microphone is busy.");return;}
if(typeof stopReadAloud==="function")stopReadAloud();
var input=document.getElementById("text");if(!input)return;
var rec;try{rec=new Ctor();}catch(e){
setDictateState(dictationErrorNote(""));return;}
dictationState.base=input.value;
dictationState.start=typeof input.selectionStart==="number"?
input.selectionStart:input.value.length;
dictationState.end=typeof input.selectionEnd==="number"?
input.selectionEnd:dictationState.start;
dictationState.note="";dictationState.heard=false;
rec.continuous=true;rec.interimResults=true;
rec.maxAlternatives=1;
if(navigator.language)rec.lang=navigator.language;
rec.onresult=function(ev){
if(dictationState.rec!==rec)return;
var parts=dictationResultText(ev&&ev.results);
var done=dictationCompose(dictationState.base,
dictationState.start,dictationState.end,
parts.finalText,parts.interimText);
if(!done.spoken)return;
dictationState.heard=true;
input.value=done.text;
try{input.setSelectionRange(done.caret,done.caret);}
catch(e){}
saveDraft();
setDictateState(parts.interimText?
"Listening... interim words show in the box; nothing "+
"sends until you tap Send.":
"Listening... words are in the box; nothing sends "+
"until you tap Send.");};
rec.onerror=function(ev){
if(dictationState.rec!==rec)return;
var note=dictationErrorNote(ev&&ev.error);
if(note){dictationState.note=note;setDictateState(note);}};
rec.onend=function(){
if(dictationState.rec!==rec)return;
dictationState.rec=null;dictationState.listening=false;ownerDictatingActivity(false);
syncDictateButton();
if(dictationState.note)setDictateState(dictationState.note);
else if(dictationState.heard)setDictateState(
"Dictation stopped - the words are in the box and saved "+
"as a draft. Tap Dictate to add more, or Send when ready.");
else setDictateState("Dictation stopped - tap Dictate "+
"to try again, or type instead.");
saveDraft();};
dictationState.rec=rec;dictationState.listening=true;
syncDictateButton();
setDictateState("Listening... speak now; interim words "+
"show in the box and nothing sends itself.");
input.focus();
try{rec.start();ownerDictatingActivity(true);}catch(e){dictationState.rec=null;
dictationState.listening=false;syncDictateButton();
setDictateState(dictationErrorNote(""));}}
function toggleDictation(){
if(dictationState.listening){
var heard=dictationState.heard;stopDictation();
setDictateState(heard?
"Dictation stopped - the words are in the box and "+
"saved as a draft. Send when ready.":
"Dictation stopped - nothing was added.");
saveDraft();}
else startDictation();}
var dictateBtn=document.getElementById("dictate");
if(dictateBtn)dictateBtn.onclick=toggleDictation;
syncDictateButton();
window.addEventListener("pagehide",function(){
stopDictation();});

/* Scheduled send: composer text held server-side until the
 * chosen time, then fired through the same runtime intake.
 * Text-only (media TTL would expire first) - attachments
 * refuse in words. List/cancel ride the same owner header. */
function setSchedState(note){
var e=document.getElementById("schedstate");
if(e)e.textContent=note||"";}
var schedItems=[];
function renderScheduled(items){
if(items!==undefined)schedItems=items;
renderPendingOverview();
var box=document.getElementById("schedlist");if(!box)return;
var search=document.getElementById("schedsearch");
var whenF=document.getElementById("schedwhenfilter");
var filters=document.getElementById("schedfilters");
var panel=filterScheduled(schedItems,
search?search.value:"",whenF?whenF.value:"all",Date.now(),presenceSynced);
if(filters)filters.hidden=!panel.total;
var status=document.getElementById("schedstatus");
if(status)status.textContent=scheduledSearchHeader(panel);
box.textContent="";
if(panel.total&&!panel.items.length){
var empty=document.createElement("div");
empty.textContent="No pending scheduled message matches "+
"those filters.";box.appendChild(empty);return;}
panel.items.forEach(function(item){
var row=document.createElement("div");
var label=document.createElement("span");
label.textContent="Scheduled: "+
scheduledLabel(item,Date.now(),presenceSynced)+" ";
row.appendChild(label);
[["1h","Reschedule +1h"],
["tomorrow","Reschedule tomorrow 9am"]].forEach(function(pair){
var sn=document.createElement("button");
sn.type="button";sn.textContent=pair[1];
sn.onclick=function(){rescheduleScheduled(item,pair[0]);};
row.appendChild(sn);});
var btn=document.createElement("button");
btn.type="button";btn.textContent="Cancel";
btn.onclick=function(){
call("/console/scheduled/cancel",{method:"POST",
body:JSON.stringify({id:item.id})}).then(function(){
setSchedState("Scheduled message cancelled - it "+
"will not be sent.");refreshScheduled();
}).catch(function(e){setSchedState(
"Could not cancel: "+e.message);});};
row.appendChild(btn);
box.appendChild(row);});}
function rescheduleScheduled(item,kind){
var atMs=rescheduleScheduledAt(kind,item,Date.now());
var check=scheduledValidate(item.text,atMs,Date.now(),0);
if(!check.ok){setSchedState(check.error);return;}
call("/console/scheduled/reschedule",{method:"POST",
body:JSON.stringify({id:item.id,send_at:atMs/1000})})
.then(function(d){
renderScheduled(d.scheduled||[]);
setSchedState("Rescheduled - Devon will get it "+
scheduledWhenText(atMs,Date.now())+
". Cancel it below any time before then.");
}).catch(function(e){setSchedState(
"Could not reschedule: "+e.message);});}
["schedsearch","schedwhenfilter"].forEach(function(id){
var control=document.getElementById(id);
if(control){control.oninput=function(){renderScheduled();};
control.onchange=function(){renderScheduled();};}});
function refreshScheduled(){
return call("/console/scheduled",{method:"GET"})
.then(function(d){renderScheduled(d.scheduled||[]);})
.catch(function(){});}
var schedBtn=document.getElementById("schedbtn");
if(schedBtn)schedBtn.onclick=function(){
var box=document.getElementById("text");
var when=document.getElementById("schedwhen");
var text=box?box.value:"";
var sendAtMs=when&&when.value?
new Date(when.value).getTime():NaN;
var attachCount=(typeof pickedFiles!=="undefined"&&
pickedFiles?pickedFiles.length:0)+
(typeof recordedFile!=="undefined"&&recordedFile?1:0);
var check=scheduledValidate(text,sendAtMs,Date.now(),
attachCount);
if(!check.ok){setSchedState(check.error);return;}
var payload={text:text,send_at:sendAtMs/1000,device:placeDevice()};
if(pendingReply&&pendingReply.id)
payload.reply_to=pendingReply.id;
schedBtn.disabled=true;
call("/console/scheduled",{method:"POST",
body:JSON.stringify(payload)}).then(function(d){
schedBtn.disabled=false;
if(box)box.value="";clearReply();clearDraft();
setSchedState("Scheduled - Devon will get it "+
scheduledWhenText(sendAtMs,Date.now())+
". Cancel it below any time before then.");
renderScheduled(d.scheduled||[]);
}).catch(function(e){schedBtn.disabled=false;
setSchedState("Not scheduled: "+e.message+
" Your words are still in the box.");});};
refreshScheduled();
setInterval(refreshScheduled,30000);
document.getElementById("f").onsubmit=function(ev){ev.preventDefault();
stopDictation();
var box=document.getElementById("text"),text=box.value.trim();
if(recorder&&recorder.state==="recording"){meta.textContent=
"Stop the recording first — preview it, then Send.";return;}
var items=pickedFiles.slice();
if(recordedFile)items.push({file:recordedFile,voice:true});
if(!text&&!items.length)return;
if(items.length>MAX_ATTACHMENTS){meta.textContent=
"At most "+MAX_ATTACHMENTS+" attachments per message — remove "+
(items.length-MAX_ATTACHMENTS)+" file(s); nothing was sent.";return;}
var total=0,bad=null;
items.forEach(function(it){total+=it.file.size;
if(it.file.size>MAX_UPLOAD_BYTES&&!bad)bad=it.name||it.file.name;});
if(bad){meta.textContent=bad+" is over the 20 MB upload limit — "+
"remove it; nothing was sent.";return;}
if(total>MAX_TOTAL_BYTES){meta.textContent=
"Attachments together are over the 50 MB total limit — remove a "+
"file; nothing was sent.";return;}
var label=text||items.map(function(it){return "["+
(it.file.type.split("/")[0]||"file")+": "+(it.name||it.file.name)+"]";}).join(" ");
var replyTarget=pendingReply;
var mine=add("you",label,{ts:Date.now()/1000,
quote:replyTarget||undefined});box.value="";
meta.textContent=items.length?"Uploading to Devon…":"Sending to Devon…";
var clientId=mintClientId();
var prepare=Promise.all(items.map(function(it){
return fileB64(it.file).then(function(b64){return{name:it.name||it.file.name,
mime:it.file.type||"application/octet-stream",data_b64:b64,
voice:!!it.voice};});})).then(function(attachments){
var payload={text:text,session_id:sid,client_id:clientId,
device:placeDevice()};
if(replyTarget)payload.reply_to=replyTarget.id;
if(attachments.length)payload.attachments=attachments;return payload;});
function captured(){clearReply();
pickedFiles=[];renderPicked();
if(voiceLabel)voiceLabel.hidden=true;
if(voiceBox)voiceBox.checked=false;
clearRecording();clearDraft();}
function undelivered(e,note){fail(e);mine.undelivered=true;
mine.client_id=clientId;
if(!mine.ts)mine.ts=Date.now()/1000;
saveTranscript();renderAll();
undeliveredSyncRecord("register",mine);
add("devon",note||("That did not reach Devon: "+e.message),
{undelivered:true,ts:Date.now()/1000});}
function tryQueue(payload,attempts,cause){
var stored={text:payload.text};
if(payload.device)stored.device=payload.device;
if(payload.reply_to)stored.reply_to=payload.reply_to;
if(payload.attachments)stored.attachments=payload.attachments;
var item={client_id:clientId,label:label,attempts:attempts,
queued_ts:Date.now(),payload:stored};
if(replyTarget)item.quote=replyTarget;
var plan=queueSend(item,mine);
if(plan.ok){captured();
meta.textContent="Queued — Devon unreachable; this will "+
"send automatically when the connection returns ("+
outbox.length+" queued).";}
else undelivered(cause,"That did not reach Devon: "+
cause.message+" — and "+plan.error+".");}
prepare.then(function(payload){
if(outbox.length){tryQueue(payload,0,
new Error("earlier messages are still queued"));return null;}
return call("/console/message",{method:"POST",
body:JSON.stringify(payload)}).then(function(d){
captured();applySendSuccess(mine,d,text,replyTarget);
meta.textContent="Devon is working…";poll();
}).catch(function(e){
if(isRetryableSendError(e))tryQueue(payload,1,e);
else undelivered(e);});})
.catch(function(e){undelivered(e);});};
var slashState={open:false,items:[],active:-1,info:null,seq:0,
timer:0,dismissed:null};
function slashHide(){slashState.open=false;slashState.items=[];
slashState.active=-1;var box=document.getElementById("slashbox");
box.hidden=true;box.textContent="";
document.getElementById("text").setAttribute("aria-expanded","false");}
function slashRender(note){var box=document.getElementById("slashbox");
box.textContent="";slashState.open=true;box.hidden=false;
document.getElementById("text").setAttribute("aria-expanded","true");
if(note){var n=document.createElement("div");n.className="slashnote";
n.textContent=note;box.appendChild(n);return;}
slashState.items.forEach(function(item,i){
var b=document.createElement("button");b.type="button";
b.className="slashitem"+(i===slashState.active?" active":"");
b.setAttribute("role","option");
b.setAttribute("aria-selected",i===slashState.active?"true":"false");
var nm=document.createElement("span");nm.className="slashname";
nm.textContent="/"+item.name+(item.needs_args?" …":"");
var ds=document.createElement("span");ds.className="slashdesc";
ds.textContent=item.description||item.usage||"";
b.appendChild(nm);b.appendChild(ds);
b.addEventListener("mousedown",function(ev){ev.preventDefault();
slashPick(i);});
box.appendChild(b);});}
function slashPick(i){var item=slashState.items[i];
var input=document.getElementById("text");
if(!item||!slashState.info)return;
var done=slashComplete(input.value,slashState.info,item.name);
slashHide();if(!done)return;
input.value=done.text;input.focus();
try{input.setSelectionRange(done.caret,done.caret);}catch(e){}
saveDraft();}
function slashUpdate(){var input=document.getElementById("text");
var info=slashQuery(input.value,
typeof input.selectionStart==="number"?input.selectionStart:null);
if(!info){slashState.dismissed=null;slashHide();return;}
if(slashState.dismissed===info.query){slashHide();return;}
slashState.info=info;var seq=++slashState.seq;
clearTimeout(slashState.timer);
slashState.timer=setTimeout(function(){
call("/console/commands?q="+encodeURIComponent(info.query)+
"&limit=8").then(function(d){
if(seq!==slashState.seq)return;
slashState.items=cleanSlashCommands(d&&d.commands);
slashState.active=slashState.items.length?0:-1;
if(slashState.items.length)slashRender("");
else slashRender("No command matches /"+info.query+
" — Enter sends it as typed.");}).catch(function(){
if(seq!==slashState.seq)return;
slashState.items=[];slashState.active=-1;
slashRender("Command suggestions unavailable — "+
"typing and sending still work.");});},120);}
document.getElementById("text").addEventListener("input",function(){
saveDraft();slashUpdate();});
document.getElementById("text").addEventListener("keydown",function(ev){
var action=slashKeyAction(ev.key,slashState.open,
slashState.items.length);
if(action==="dismiss"){ev.preventDefault();
slashState.dismissed=slashState.info?slashState.info.query:"";
slashHide();return;}
if(action==="next"||action==="prev"){ev.preventDefault();
slashState.active=slashMove(slashState.active,
slashState.items.length,action==="next"?1:-1);
slashRender("");return;}
if(action==="complete"&&!ev.shiftKey){ev.preventDefault();
slashPick(slashState.active);return;}
if(ev.key==="Enter"&&!ev.shiftKey){ev.preventDefault();slashHide();
document.getElementById("f").requestSubmit();}});
document.getElementById("text").addEventListener("blur",function(){
setTimeout(slashHide,150);});
var emojiState={open:false,recents:emojiRecentsList()};
function emojiButton(item){var b=document.createElement("button");
b.type="button";b.className="emojiitem";b.textContent=item.e;
b.title=item.name;
b.setAttribute("aria-label","Insert "+item.name);
b.addEventListener("mousedown",function(ev){ev.preventDefault();});
b.addEventListener("click",function(){emojiPick(item.e);});
return b;}
function emojiRender(){var query=
document.getElementById("emojisearch").value;
var recentBox=document.getElementById("emojirecent");
recentBox.textContent="";
if(!query.trim()&&emojiState.recents.length){
var label=document.createElement("span");
label.className="emojirecentlabel";label.textContent="Recent";
label.title=emojiRecentsNoteText();recentBox.appendChild(label);
if(emojiRecentsSyncError){var syncNote=document.createElement("span");
syncNote.className="emojirecentlabel";
syncNote.textContent=emojiRecentsSyncError;
recentBox.appendChild(syncNote);}
emojiState.recents.forEach(function(e){
recentBox.appendChild(emojiButton({e:e,name:emojiName(e)}));});}
var items=emojiSearch(query,96);
var grid=document.getElementById("emojigrid");
grid.textContent="";
items.forEach(function(item){
grid.appendChild(emojiButton(item));});
document.getElementById("emojinote").textContent=items.length?"":(
"No emoji matches \u201c"+query.trim()+
"\u201d — try a shorter word.");}
function emojiPick(e){var input=document.getElementById("text");
var done=emojiInsert(input.value,
typeof input.selectionStart==="number"?input.selectionStart:null,
typeof input.selectionEnd==="number"?input.selectionEnd:null,e);
if(!done)return;input.value=done.text;
emojiRecentsRecord(e);emojiState.recents=emojiRecentsList();
saveDraft();emojiRender();input.focus();
try{input.setSelectionRange(done.caret,done.caret);}catch(err){}}
function emojiSetOpen(open,refocus){emojiState.open=open;
document.getElementById("emojibox").hidden=!open;
document.getElementById("emojibtn").setAttribute("aria-expanded",
open?"true":"false");
if(open){emojiRender();
document.getElementById("emojisearch").focus();}
else if(refocus)document.getElementById("emojibtn").focus();}
document.getElementById("emojibtn").addEventListener("click",
function(){emojiSetOpen(!emojiState.open,false);});
document.getElementById("emojisearch").addEventListener("input",
emojiRender);
document.getElementById("emojibox").addEventListener("keydown",
function(ev){if(ev.key==="Escape"){ev.preventDefault();
emojiSetOpen(false,true);return;}
var deltas={ArrowRight:1,ArrowLeft:-1,ArrowDown:8,ArrowUp:-8};
if(!(ev.key in deltas))return;
var buttons=Array.prototype.slice.call(
document.getElementById("emojigrid")
.querySelectorAll(".emojiitem"));
var index=buttons.indexOf(document.activeElement);
if(index<0)return;ev.preventDefault();
var next=emojiMove(index,buttons.length,deltas[ev.key]);
if(buttons[next])buttons[next].focus();});
document.addEventListener("click",function(ev){
if(!emojiState.open)return;
if(document.getElementById("emojibox").contains(ev.target)||
document.getElementById("emojibtn").contains(ev.target))return;
emojiSetOpen(false,false);});

/* Panel navigation: every panel joins one open stack.
   Opening a panel (toggle, Home card, overview Open)
   moves focus into it; closing the panel that held
   focus returns focus to its toggle; Escape closes
   the focused/topmost panel (see shortcuts wiring);
   Close panels empties the stack. The stack reconciles
   from the bars' real hidden state after every click,
   so no panel's own toggle/close handler changes. */
var PANEL_NAV = [
["saved","savedbar","savedtoggle","savedsearch",function(){savedOpen=false;renderSaved();}],
["remind","remindbar","remindtoggle","remindsearch",function(){remindersOpen=false;renderReminders();}],
["gallery","gallerybar","gallerytoggle","galleryfilter",function(){galleryOpen=false;renderGallery();}],
["links","linksbar","linkstoggle","linkssearch",function(){linksOpen=false;renderLinks();}],
["code","codebar","codetoggle","codesearch",function(){codeOpen=false;renderCode();}],
["reactions","reactionsbar","reactionstoggle","reactionssearch",function(){reactionsOpen=false;renderReactionsPanel();}],
["threads","threadsbar","threadstoggle","threadssearch",function(){threadsOpen=false;renderThreadsPanel();}],
["outbox","outboxbar","outboxtoggle","outboxsearch",function(){outboxOpen=false;renderOutboxPanel();}],
["undelivered","undeliveredbar","undeliveredtoggle","undeliveredsearch",function(){undeliveredOpen=false;renderUndeliveredPanel();}],
["edited","editedbar","editedtoggle","editedsearch",function(){editedOpen=false;renderEditedPanel();}],
["quoted","quotedbar","quotedtoggle","quotedsearch",function(){quotedOpen=false;renderQuotedPanel();}],
["voice","voicebar","voicetoggle","voicesearch",function(){voiceOpen=false;renderVoicePanel();}],
["documents","documentsbar","documentstoggle","documentssearch",function(){documentsOpen=false;renderDocumentsPanel();}],
["images","imagesbar","imagestoggle","imagessearch",function(){imagesOpen=false;renderImagesPanel();}],
["video","videobar","videotoggle","videosearch",function(){videoOpen=false;renderVideoPanel();}],
["home","homebar","hometoggle","homesearch",function(){homeOpen=false;renderHomeOverview();}],
["attachments","attachmentsbar","attachmentstoggle","attachmentssearch",function(){attachmentsOpen=false;renderAttachmentsOverview();}],
["activity","activitybar","activitytoggle","activitysearch",function(){activityOpen=false;renderActivityOverview();}],
["pending","pendingbar","pendingtoggle","pendingsearch",function(){pendingOpen=false;renderPendingOverview();}],
["marks","marksbar","markstoggle","markssearch",function(){marksOpen=false;renderMarksOverview();}],
["conversation","conversationbar","conversationtoggle","conversationsearch",function(){conversationOpen=false;renderConversationOverview();}],
["content","contentbar","contenttoggle","contentsearch",function(){contentOpen=false;renderContentOverview();}],
["stats","statsbar","statstoggle","statsclose",function(){statsOpen=false;renderStats();}]];
var panelNavStack = [];
var panelNavFocusBefore = null;
function panelNavEntry(key) {
  for (var i = 0; i < PANEL_NAV.length; i++) {
    if (PANEL_NAV[i][0] === key) return PANEL_NAV[i];
  }
  return null;
}
function panelNavOpenKeys() {
  var out = [];
  PANEL_NAV.forEach(function (e) {
    var bar = document.getElementById(e[1]);
    if (bar && !bar.hidden) out.push(e[0]);
  });
  return out;
}
function panelNavFocusKey() {
  var a = document.activeElement;
  if (!a) return null;
  for (var i = 0; i < PANEL_NAV.length; i++) {
    var e = PANEL_NAV[i];
    var bar = document.getElementById(e[1]);
    var focusEl = document.getElementById(e[3]);
    if ((bar && bar.contains && bar.contains(a)) ||
        a === focusEl) return e[0];
  }
  return null;
}
function panelNavSyncButton() {
  var btn = document.getElementById("panelcloseall");
  if (!btn) return;
  btn.disabled = !panelNavStack.length;
  btn.textContent = panelNavStack.length
    ? "Close panels (" + panelNavStack.length + ")"
    : "Close panels";
  btn.title = panelNavLabel(panelNavStack);
}
function panelNavApplyFocus(focus) {
  if (!focus) return;
  var i = focus.indexOf(":");
  var e = panelNavEntry(focus.slice(i + 1));
  if (!e) return;
  var el = document.getElementById(focus.slice(0, i) === "panel" ? e[3] : e[2]);
  if (el && el.focus) el.focus();
}
function panelNavEscape(typing) {
  var r = panelNavEscapeTarget(panelNavStack,
    {typing: typing, focusKey: panelNavFocusKey()});
  if (!r) return false;
  panelNavStack = r.stack;
  var e = panelNavEntry(r.key);
  if (e) e[4]();
  panelNavSyncButton();
  panelNavApplyFocus(r.focus);
  panelDeepLinkSync();
  return true;
}
function panelNavCloseAll() {
  if (!panelNavStack.length) return;
  panelNavOpenKeys().forEach(function (key) {
    var e = panelNavEntry(key);
    if (e) e[4]();
  });
  panelNavStack = [];
  panelNavSyncButton();
  panelNavApplyFocus("toggle:home");
  panelDeepLinkSync();
}
PANEL_NAV.forEach(function (e) {
  var bar = document.getElementById(e[1]);
  if (bar && !bar.getAttribute("role")) {
    bar.setAttribute("role", "region");
  }
});
/* Panel deep links: the hash mirrors the open stack
   (#/chat/panel/home,pending) — a discrete toggle
   pushes a history entry so Back/Forward step
   through panels, search typing only replaces,
   applying a hash never pushes, and
   the query string is dropped so a credential can
   never ride along in a copied link. Loading or
   pasting such a link opens exactly those panels;
   unknown keys are dropped and the hash normalised.
   The plain #/chat hash closes panels: the URL is
   the truth. */
var panelDeepLinkApplying = false;
var msgDeepLinkId = "";
var msgDeepLinkPending = "";
var threadDeepLinkId = "";
var threadDeepLinkPending = "";
var searchDeepLinkQuery = "";
var searchDeepLinkFilters = null;
function searchDeepLinkMirror() {
  var input = document.getElementById("search");
  searchDeepLinkQuery = input ? input.value : "";
  searchDeepLinkFilters = currentSearchFilters();
  panelDeepLinkSync("replace");
}
function searchDeepLinkApplyControls(parsed) {
  var input = document.getElementById("search");
  if (input) input.value = parsed.query;
  var f = parsed.filters;
  var role = document.getElementById("searchrole");
  if (role) role.value = f.role;
  var media = document.getElementById("searchmedia");
  if (media) media.checked = f.media;
  var saved = document.getElementById("searchsaved");
  if (saved) saved.checked = f.saved;
  var pinned = document.getElementById("searchpinned");
  if (pinned) pinned.checked = f.pinned;
  var when = document.getElementById("searchdate");
  if (when) when.value = f.date;
  var from = document.getElementById("searchfrom");
  if (from) from.value = f.from;
  var to = document.getElementById("searchto");
  if (to) to.value = f.to;
  searchDeepLinkQuery = parsed.query;
  searchDeepLinkFilters = f;
  searchPos = -1;
  applyTranscriptSearch(true);
}
function threadDeepLinkPaint() {
  if (typeof threadDeepLinkPending !== "string" ||
      !threadDeepLinkPending) return false;
  var found = null;
  transcript.forEach(function (e) {
    if (e.id === threadDeepLinkPending) found = e;
  });
  if (!found) return false;
  threadDeepLinkPending = "";
  openThread(found);
  return found;
}
function msgDeepLinkPaint() {
  if (typeof msgDeepLinkId !== "string" ||
      !msgDeepLinkId) return false;
  var found = null;
  transcript.forEach(function (e) {
    if (e._node) e._node.classList.remove("msgcurrent");
    if (e.id === msgDeepLinkId && e._node) found = e;
  });
  if (!found) return false;
  found._node.classList.add("msgcurrent");
  if (msgDeepLinkPending === msgDeepLinkId) {
    msgDeepLinkPending = "";
    if (found._node.scrollIntoView) {
      found._node.scrollIntoView({ block: "center",
        behavior: "smooth" });
    }
  }
  return found;
}
function msgDeepLinkSet(id) {
  msgDeepLinkId = msgDeepLinkCleanId(id);
  msgDeepLinkPending = "";
  msgDeepLinkPaint();
  panelDeepLinkSync();
}
function panelDeepLinkSync(mode) {
  if (panelDeepLinkApplying) return;
  if (typeof location === "undefined" ||
      typeof history === "undefined") return;
  var want = searchDeepLinkHash(panelNavStack,
    msgDeepLinkId, threadDeepLinkId,
    searchDeepLinkQuery, searchDeepLinkFilters);
  hashHistoryWrite(want, mode || "navigate");
}
function panelDeepLinkApply() {
  var wasApplying = hashHistoryApplying;
  hashHistoryApplying = true;
  try { panelDeepLinkApplyHash(); }
  finally { hashHistoryApplying = wasApplying; }
}
function panelDeepLinkApplyHash() {
  if (typeof location === "undefined") return;
  var viewParsed = viewDeepLinkParse(location.hash);
  var browserParsed =
    browserDeepLinkParse(location.hash);
  var pairParsed =
    pairDeepLinkParse(location.hash);
  var statusParsed =
    statusDeepLinkParse(location.hash);
  if (viewParsed.view !== "chat" ||
      viewParsed.viewDropped) {
    meta.textContent =
      (statusParsed.part || statusParsed.statusDropped)
        ? statusDeepLinkConsoleText()
        : (pairParsed.account || pairParsed.pairDropped)
          ? pairDeepLinkConsoleText()
          : (browserParsed.session ||
              browserParsed.browserDropped)
            ? browserDeepLinkConsoleText()
            : viewDeepLinkConsoleText();
    panelDeepLinkSync("replace");
    return;
  }
  var parsed = panelDeepLinkParse(location.hash);
  if (parsed.view !== "chat") return;
  var msgParsed = msgDeepLinkParse(location.hash);
  var threadParsed =
    threadDeepLinkParse(location.hash);
  var searchParsed =
    searchDeepLinkParse(location.hash);
  var target = parsed.panels;
  if (!(panelDeepLinkSame(target, panelNavOpenKeys()) &&
      panelDeepLinkSame(target, panelNavStack))) {
  panelDeepLinkApplying = true;
  try {
    panelNavOpenKeys().forEach(function (key) {
      if (target.indexOf(key) < 0) {
        var e = panelNavEntry(key);
        var t = e && document.getElementById(e[2]);
        if (t) t.click();
      }
    });
    target.forEach(function (key) {
      if (panelNavOpenKeys().indexOf(key) < 0) {
        var e = panelNavEntry(key);
        var t = e && document.getElementById(e[2]);
        if (t) t.click();
      }
    });
  } finally {
    panelDeepLinkApplying = false;
  }
  panelNavStack = panelNavSync(target,
    panelNavOpenKeys());
  panelNavSyncButton();
  if (panelNavStack.length) {
    panelNavApplyFocus("panel:" +
      panelNavStack[panelNavStack.length - 1]);
  }
  }
  msgDeepLinkId = msgParsed.msg;
  msgDeepLinkPending = msgParsed.msg;
  var msgFound = msgDeepLinkPaint();
  if (msgParsed.msgDropped) {
    meta.textContent = msgDeepLinkInvalidText();
  } else if (msgParsed.msg && !msgFound) {
    meta.textContent = msgDeepLinkMissingText();
  } else if (msgFound && msgFound.deleted) {
    meta.textContent = "That message was deleted.";
  }
  if (threadParsed.thread) {
    threadDeepLinkId = threadParsed.thread;
    threadDeepLinkPending = threadParsed.thread;
    if (!threadDeepLinkPaint()) {
      openThread({ id: threadParsed.thread });
      meta.textContent = threadDeepLinkMissingText();
    }
  } else {
    if (threadDeepLinkId) closeThread();
    threadDeepLinkId = "";
    threadDeepLinkPending = "";
    if (threadParsed.threadDropped) {
      meta.textContent = threadDeepLinkInvalidText();
    }
  }
  var searchInputNow = document.getElementById("search");
  if (!searchDeepLinkSame(
      searchInputNow ? searchInputNow.value : "",
      currentSearchFilters(),
      searchParsed.query, searchParsed.filters)) {
    panelDeepLinkApplying = true;
    try {
      searchDeepLinkApplyControls(searchParsed);
    } finally {
      panelDeepLinkApplying = false;
    }
  }
  if (searchParsed.searchDropped) {
    meta.textContent = searchDeepLinkInvalidText();
  }
  var settingsParsed =
    settingsDeepLinkParse(location.hash);
  if (settingsParsed.section ||
      settingsParsed.settingsDropped) {
    meta.textContent = settingsDeepLinkConsoleText();
  }
  if (browserParsed.session ||
      browserParsed.browserDropped) {
    meta.textContent = browserDeepLinkConsoleText();
  }
  if (pairParsed.account || pairParsed.pairDropped) {
    meta.textContent = pairDeepLinkConsoleText();
  }
  if (statusParsed.part || statusParsed.statusDropped) {
    meta.textContent = statusDeepLinkConsoleText();
  }
  panelDeepLinkSync("replace");
  breadcrumbRender();
}
panelNavStack = panelNavSync([], panelNavOpenKeys());
panelNavSyncButton();
panelDeepLinkApply();
window.addEventListener("hashchange", panelDeepLinkApply);
var panelNavCloseAllBtn = document.getElementById("panelcloseall");
if (panelNavCloseAllBtn) {
  panelNavCloseAllBtn.addEventListener("click",
    panelNavCloseAll);
}
document.addEventListener("click", function () {
  panelNavFocusBefore = panelNavFocusKey();
}, true);
document.addEventListener("click", function () {
  var r = panelNavReconcile(panelNavStack,
    panelNavOpenKeys(), panelNavFocusBefore);
  panelNavStack = r.stack;
  panelNavFocusBefore = null;
  panelNavSyncButton();
  panelNavApplyFocus(r.focus);
  panelDeepLinkSync();
});
/* Keyboard shortcuts: Ctrl/Cmd+K focuses transcript search,
   Ctrl/Cmd+/ (or ? outside text fields) toggles the shortcuts
   list, and Escape closes only the topmost open layer.
   Local handlers (slash, emoji, lightbox, search) run first
   and preventDefault, so this document listener never
   double-closes. Enter sends / Shift+Enter newline in the
   composer are untouched. */
var shortcutsReturnFocus=null;
function shortcutsOpen(){
return !document.getElementById("shortcutsmodal").hidden;}
function renderShortcutsList(){
var list=document.getElementById("shortcutslist");
list.textContent="";
SHORTCUT_BINDINGS.forEach(function(pair){
var dt=document.createElement("dt");
var kbd=document.createElement("kbd");
kbd.textContent=pair[0];dt.appendChild(kbd);
var dd=document.createElement("dd");
dd.textContent=pair[1];
list.appendChild(dt);list.appendChild(dd);});}
function setShortcutsOpen(open){
var modal=document.getElementById("shortcutsmodal");
if(open===!modal.hidden)return;
if(open){renderShortcutsList();
shortcutsReturnFocus=document.activeElement;
modal.hidden=false;
document.getElementById("shortcutsbtn")
.setAttribute("aria-expanded","true");
document.getElementById("shortcutsclose").focus();}
else{modal.hidden=true;
document.getElementById("shortcutsbtn")
.setAttribute("aria-expanded","false");
if(shortcutsReturnFocus&&
document.contains(shortcutsReturnFocus))
shortcutsReturnFocus.focus();
shortcutsReturnFocus=null;}}
function lightboxIsOpen(){
var box=document.getElementById("lightbox");
return !!(box&&!box.hidden);}
(function wireShortcuts(){
document.getElementById("shortcutsbtn")
.addEventListener("click",function(){
setShortcutsOpen(!shortcutsOpen());});
document.getElementById("shortcutsclose")
.addEventListener("click",function(){
setShortcutsOpen(false);});
document.getElementById("shortcutsmodal")
.addEventListener("click",function(ev){
if(ev.target===document.getElementById("shortcutsmodal"))
setShortcutsOpen(false);});
document.addEventListener("keydown",function(ev){
if(ev.defaultPrevented)return;
var target=ev.target||{};
var typing=shortcutTypingTarget(target.tagName,
target.isContentEditable);
var overlay=shortcutsOpen()||lightboxIsOpen();
var action=shortcutAction(ev,{typing:typing,
composing:!!ev.isComposing,overlay:overlay,
blocked:lightboxIsOpen()});
if(!action)return;
if(action==="search"){ev.preventDefault();
var search=document.getElementById("search");
search.focus();search.select();return;}
if(action==="help"){ev.preventDefault();
setShortcutsOpen(!shortcutsOpen());return;}
if(shortcutsOpen()){ev.preventDefault();
setShortcutsOpen(false);}
else if(lightboxIsOpen()){ev.preventDefault();
closeLightbox();}
else if(emojiState.open){ev.preventDefault();
emojiSetOpen(false,true);}
else if(panelNavEscape(typing)){ev.preventDefault();}
else if(!document.getElementById("replybar").hidden){
ev.preventDefault();clearReply();}
else if(!typing&&
document.getElementById("search").value){
ev.preventDefault();clearTranscriptSearch();}
});})();
restoreDraft();
loadOutbox();ensureQueuedEntries();
if(outbox.length)renderAll();
scheduleOutbox(0);
poll();setInterval(poll,1500);
</script></body></html>
"""

# Secret-free service worker for progressive media: the media element
# issues its own Range requests, which cannot carry a header, so this
# worker (registered by the console page, token held in worker memory
# only, posted by the page, never persisted or put in a URL) adds the
# X-Console-Token header to /console/media requests and forwards them
# untouched otherwise -- Range included, response streamed back.
_MEDIA_SW_JS = """'use strict';
var consoleToken = '';
self.addEventListener('install', function (e) { self.skipWaiting(); });
self.addEventListener('activate', function (e) {
  e.waitUntil(self.clients.claim());
});
self.addEventListener('message', function (e) {
  var d = e.data || {};
  if (d.type === 'devon-console-media-token') {
    consoleToken = String(d.token || '');
  }
});
self.addEventListener('fetch', function (e) {
  var url = new URL(e.request.url);
  if (url.origin !== self.location.origin ||
      url.pathname !== '/console/media') return;
  var headers = new Headers(e.request.headers);
  if (consoleToken) headers.set('X-Console-Token', consoleToken);
  e.respondWith(fetch(new Request(e.request, { headers: headers })));
});
"""


_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_log = get_logger(__name__)

#: Largest console request body accepted (1 MiB, the webhook adapter's bound).
#: Registered cap (slice 28), protective; 0 = accept bodies of any
#: size (the empty-body refusal below still applies).
_MAX_BODY_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_BODY_BYTES",
    1_000_000,
    area="social",
    what="largest web-console request body accepted, bytes (0 = unlimited)",
    protective=True,
)

#: Reply-capture bounds. The per-chat parts log is trimmed to this many
#: newest parts; a session that falls further behind is told how many
#: parts it dropped instead of silently losing them.
_MAX_PARTS_RETAINED = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_PARTS_RETAINED",
    500,
    area="social",
    what="reply parts retained per web-console chat for session cursors",
    protective=True,
)

#: Browser sessions tracked per adapter; the least recently seen are
#: evicted past this, and idle sessions expire after the TTL below.
_MAX_SESSIONS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_SESSIONS",
    64,
    area="social",
    what="browser sessions tracked for web-console reply cursors",
    protective=True,
)

_SESSION_TTL_SECONDS = register_cap(
    "NM_SOCIAL_CHAT_WEB_SESSION_TTL_SECONDS",
    3600,
    area="social",
    what="idle seconds before a web-console browser session expires",
    protective=True,
)

#: Media reply bounds. A media part carries only an opaque id; the
#: bytes stay server-side in a bounded registry until the browser
#: fetches them with its token header. Oversized, expired, evicted or
#: vanished media renders an honest unavailable note, never a blank.
_MAX_MEDIA_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_MEDIA_BYTES",
    25_000_000,
    area="social",
    what="largest media reply served to the web console, bytes",
    protective=True,
)

_MAX_MEDIA_ITEMS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_MEDIA_ITEMS",
    128,
    area="social",
    what="media replies retained for web-console fetching",
    protective=True,
)

_MEDIA_TTL_SECONDS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MEDIA_TTL_SECONDS",
    3600,
    area="social",
    what="seconds a web-console media reply stays fetchable",
    protective=True,
)

#: Total bytes the persisted media store may hold. Per-item and item
#: caps alone would let 128 x 25 MB of copies accumulate on disk;
#: the store evicts oldest-first past this bound instead.
_MEDIA_STORE_MAX_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MEDIA_STORE_MAX_BYTES",
    256_000_000,
    area="social",
    what="total bytes retained in the persisted web-console media store",
    protective=True,
)

#: Synced transcript bounds. The adapter records every owner
#: message and reply part for the owner seat so any device shows
#: the same conversation; retention is capped by entries and by
#: serialized bytes (oldest trimmed first), each entry's text by
#: the same bound the UIs apply to local history.
_TRANSCRIPT_MAX_ENTRIES = register_cap(
    "NM_SOCIAL_CHAT_WEB_TRANSCRIPT_MAX_ENTRIES",
    500,
    area="social",
    what="synced web-console transcript entries retained",
    protective=True,
)

_TRANSCRIPT_MAX_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_TRANSCRIPT_MAX_BYTES",
    800_000,
    area="social",
    what="serialized bytes retained in the synced web-console "
         "transcript",
    protective=True,
)

#: Pinned-entry bound. Pins are server-held entry ids; the
#: snapshot is rebuilt from the current entry on every sync,
#: so a pin never carries stale words. Over the cap, pinning
#: refuses in words naming the bound — never a silent evict
#: of someone else's pin.
_MAX_PINS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_PINS",
    20,
    area="social",
    what="pinned web-console transcript entries retained",
    protective=True,
)

#: Saved-message bound. Saved entries are server-held ids
#: like pins, but the keep-for-later list is larger and sits
#: behind a toggle; snapshots rebuild from the current
#: entry on every sync, so a saved message never carries
#: stale words. Over the cap, saving refuses in words
#: naming the bound — never a silent evict.
_MAX_SAVED = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_SAVED",
    200,
    area="social",
    what="saved web-console transcript entries retained",
    protective=True,
)

#: The bounded reaction set for the web console — a subset of
#: the Telegram Bot API standard set (expression.REACTION_SETS),
#: so a reaction placed here is one Devon could place anywhere.
#: One owner-seat reaction per entry; anything outside this set
#: refuses server-side, never stored or rendered.
_REACTION_EMOJIS = ("👍", "❤️", "😂", "🎉", "🤔", "😢", "🔥", "👀")

#: Reaction bound: at most this many entries carry the owner
#: seat's reaction at once (the transcript window itself is
#: bounded at 500 entries). Over the cap, reacting to a new
#: entry refuses naming the bound — never a silent evict.
_MAX_REACTIONS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_REACTIONS",
    500,
    area="social",
    what="web-console transcript entries carrying a reaction",
    protective=True,
)

#: Owner attachment upload bound (decoded bytes). Matches the
#: chat media download cap default (chat.media_max_mb = 20) so a
#: photo/file/voice note the owner could send on Telegram fits
#: here too; the base64 JSON body bound derives from it.
_MAX_UPLOAD_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_UPLOAD_BYTES",
    20_000_000,
    area="social",
    what="largest owner attachment upload accepted by the web "
         "console, decoded bytes",
    protective=True,
)

#: Multi-attachment batch bounds: at most this many files ride one
#: message, and their decoded bytes together stay under the total
#: cap (each file still under _MAX_UPLOAD_BYTES). The batch is
#: atomic — one invalid file refuses the whole message naming it.
_MAX_ATTACHMENTS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_ATTACHMENTS_PER_MESSAGE",
    10,
    area="social",
    what="attachments accepted on one web-console message",
    protective=True,
)
_MAX_UPLOAD_TOTAL_BYTES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_UPLOAD_TOTAL_BYTES",
    50_000_000,
    area="social",
    what="total decoded bytes of attachments on one web-console "
         "message",
    protective=True,
)

#: Exactly-once dedupe bound: client_ids of delivered sends
#: retained (persisted with the transcript) so an offline-outbox
#: retry after a lost response answers the original entry
#: instead of delivering twice. Oldest records trim first; a
#: retry older than the retained window is a new send, which
#: the bounded outbox (20 items) cannot outlive in practice.
_MAX_DEDUPE_IDS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_DEDUPE_IDS",
    500,
    area="social",
    what="delivered web-console client_ids retained for "
         "exactly-once outbox retries",
    protective=True,
)

#: Scheduled-send bound: pending owner messages held
#: server-side for a chosen future time. Over the cap,
#: scheduling refuses naming the bound - never a silent
#: drop of an already-scheduled message.
_MAX_SCHEDULED = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_SCHEDULED",
    50,
    area="social",
    what="pending scheduled web-console messages retained",
    protective=True,
)

#: A scheduled send may be at most this far ahead; further
#: refuses in words. A time already past at fire moment
#: (bot was down) fires late on the next tick, labelled
#: with its lateness - never silently dropped.
_SCHEDULED_MAX_AHEAD_SECONDS = 366 * 24 * 3600
_SCHEDULED_MIN_LEAD_SECONDS = 4

#: Remind-me bound: pending reminders held server-side as
#: entry ids + due times. Over the cap, setting a reminder
#: refuses naming the bound - never a silent drop of an
#: already-set reminder.
_MAX_REMINDERS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_REMINDERS",
    50,
    area="social",
    what="pending web-console message reminders retained",
    protective=True,
)

_TRANSCRIPT_MAX_TEXT = 20_000
_TRANSCRIPT_IMPORT_MAX = 100
_ENTRY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_DESCRIPTOR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

#: Content types the console will serve under their own name. Anything
#: else (including a caller-asserted type outside this set) is served
#: as an opaque download — never as HTML/script the browser would run.
_MEDIA_MIME_ALLOW = frozenset({
    "image/png", "image/jpeg", "image/gif", "image/webp",
    "image/avif", "image/bmp",
    "audio/mpeg", "audio/ogg", "audio/wav", "audio/x-wav",
    "audio/webm", "audio/mp4", "audio/aac", "audio/flac",
    "video/mp4", "video/webm", "video/ogg", "video/quicktime",
    "application/pdf", "text/plain", "application/zip",
    "application/octet-stream",
})

_MEDIA_KIND_BY_MIME = (
    ("image/", "image"), ("audio/", "audio"), ("video/", "video"),
)



#: Favourite-place bound: pinned places synced
#: through Devon as canonical hashes only.
_MAX_FAVOURITES = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_FAVOURITES",
    12,
    area="social",
    what="pinned favourite places synced through "
         "the web console",
    protective=True,
)

#: Recent-place bound: visited places synced
#: through Devon as canonical hashes only.
_MAX_RECENTS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_RECENTS",
    8,
    area="social",
    what="recent places synced through the web "
         "console",
    protective=True,
)

#: Recent-emoji bound: picker picks synced
#: through Devon, catalog emoji only.
_MAX_EMOJI_RECENTS = register_cap(
    "NM_SOCIAL_CHAT_WEB_MAX_EMOJI_RECENTS",
    16,
    area="social",
    what="recent emoji synced through the web "
         "console",
    protective=True,
)

#: The picker catalog, mirrored server-side:
#: only these emoji may be held as recents,
#: so claimed names or arbitrary text refuse
#: and are never stored. Kept in step with
#: EMOJI_CATALOG in both UIs by test.
_EMOJI_CATALOG = frozenset({
    "😀", "😁", "😂", "🤣", "😊", "😍", "😘", "😎",
    "🤩", "🥳", "😏", "😌", "😴", "🤔", "🤨", "😐",
    "😑", "🙄", "😬", "🤐", "🤫", "🫡", "🤯", "🥺",
    "😢", "😭", "😱", "😤", "😡", "🤬", "😈", "💀",
    "💩", "🤡", "👻", "👽", "🤖", "🎃", "😺", "🙈",
    "🙉", "🙊", "👍", "👎", "👏", "🙌", "🙏", "🤝",
    "💪", "👌", "✌️", "🤞", "🤙", "👀", "🧠", "❤️",
    "🧡", "💛", "💚", "💙", "💜", "🖤", "💔", "💯",
    "💥", "💫", "💦", "🔥", "✨", "⭐", "🌟", "⚡",
    "☀️", "🌙", "🌈", "❄️", "🌊", "🍎", "🍌", "🍇",
    "🍓", "🍕", "🍔", "🌮", "🍣", "🍰", "☕", "🍺",
    "🥂", "⚽", "🏀", "🎮", "🎲", "🎯", "🏆", "🥇",
    "🎉", "🎊", "🎁", "🎂", "🎵", "🎧", "🎤", "📸",
    "📱", "💻", "⌨️", "🖥️", "🔧", "🔨", "⚙️", "🔒",
    "🔓", "🔑", "💡", "📌", "📎", "✂️", "📚", "✏️",
    "📝", "💰", "💸", "📈", "📉", "🚀", "✈️", "🚗",
    "🏠", "🌍", "🐶", "🐱", "🦁", "🐸", "🦋", "🌸",
    "🌹", "🌻", "🍀", "✅", "❌", "⚠️", "❓", "❗",
    "💤", "👋", "🫶", "🤷", "🤦", "🏃", "🧘", "👑",
    "💎", "🛡️", "⚔️", "🎭", "🃏",
})


def _clean_emoji_recent(raw: Any) -> str:
    """One catalog emoji, or empty: anything
    else (claimed names, junk, credential-
    shaped text) is not a recent pick."""
    return raw if isinstance(raw, str) and \
        raw in _EMOJI_CATALOG else ""


#: Synced preference whitelists, mirrored
#: from both UIs: only these choices may be
#: held server-side, so junk or credential-
#: shaped text refuses and is never stored.
_PREFERENCE_THEMES = frozenset(
    {"auto", "light", "dark"})
_PREFERENCE_TEXT_SIZES = frozenset(
    {"small", "default", "large", "xlarge"})
_PREFERENCE_AUDIO_SPEEDS = frozenset(
    {0.75, 1, 1.25, 1.5, 2})
_PREFERENCE_DEFAULTS = {
    "theme": "auto", "text_size": "default",
    "audio_speed": 1}


def _clean_preference_partial(
        raw: Any) -> dict[str, Any] | None:
    """One partial preference update, or None.

    Every field present must be a whitelisted
    choice (audio speed a real number, never
    a bool or a numeric string); unknown
    fields are ignored by the caller, never
    stored."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    if "theme" in raw:
        if raw["theme"] not in _PREFERENCE_THEMES:
            return None
        out["theme"] = raw["theme"]
    if "text_size" in raw:
        if raw["text_size"] not in \
                _PREFERENCE_TEXT_SIZES:
            return None
        out["text_size"] = raw["text_size"]
    if "audio_speed" in raw:
        speed = raw["audio_speed"]
        if isinstance(speed, bool) or \
                not isinstance(speed, (int, float)) or \
                speed not in _PREFERENCE_AUDIO_SPEEDS:
            return None
        out["audio_speed"] = (
            int(speed) if float(speed).is_integer()
            else float(speed))
    return out or None


def _clean_read_seq(raw: Any) -> int | None:
    """A synced read seq, or None for unset
    / malformed persisted state. A whole
    number only — never a bool, a numeric
    string or a fraction."""
    if isinstance(raw, bool) or \
            not isinstance(raw, int) or raw < 0 or \
            raw > 9007199254740991:
        return None
    return raw


def _clean_synced_draft(
        raw: Any) -> dict[str, Any] | None:
    """A synced composer draft, or None.

    Mirrors the UIs' ``cleanDraft``: text
    bounded at 20000, quote shape-checked
    (id, role, bounded snapshot — sending
    still resolves by id server-side),
    attachment count only, never bytes.
    Anything malformed returns None so the
    caller can refuse; an empty draft also
    returns None (it is a clear)."""
    if not isinstance(raw, dict):
        return None
    text = raw.get("text", "")
    if not isinstance(text, str) or \
            len(text) > 20000:
        return None
    attach = raw.get("attach", 0)
    if isinstance(attach, bool) or \
            not isinstance(attach, int) or \
            not 0 <= attach <= 10:
        return None
    quote = None
    raw_quote = raw.get("quote")
    if raw_quote is not None:
        if not isinstance(raw_quote, dict):
            return None
        quote_id = raw_quote.get("id")
        if not isinstance(quote_id, str) or \
                not _ENTRY_ID_RE.match(quote_id):
            return None
        if raw_quote.get("unresolved") is True:
            quote = {"id": quote_id,
                     "unresolved": True}
        elif raw_quote.get("deleted") is True:
            quote = {"id": quote_id,
                     "deleted": True}
        else:
            role = raw_quote.get("role")
            if role == "user":
                role = "you"
            quote_text = raw_quote.get("text")
            if role not in ("you", "devon") or \
                    not isinstance(quote_text, str):
                return None
            quote = {"id": quote_id, "role": role,
                     "text": quote_text[:1000]}
            if len(quote_text) > 1000 or \
                    raw_quote.get("text_truncated") is True:
                quote["text_truncated"] = True
            if raw_quote.get("edited") is True:
                quote["edited"] = True
            device = raw_quote.get("device")
            if role == "you" and isinstance(
                    device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                quote["device"] = device
    if not text and not quote and not attach:
        return None
    out: dict[str, Any] = {
        "text": text, "attach": attach}
    if quote:
        out["quote"] = quote
    ts = raw.get("ts")
    if isinstance(ts, (int, float)) and \
            not isinstance(ts, bool) and \
            0 < ts < 4102444800:
        out["ts"] = int(ts)
    if raw.get("truncated") is True:
        out["truncated"] = True
    return out


def _clean_composer_draft(
        raw: Any) -> dict[str, Any]:
    """Persisted ``{rev, draft, device?}``.

    Re-validated; only the random device tag
    is kept, claimed names strip. Corrupt
    state reads as unset (rev 0, no draft),
    never a guess."""
    if isinstance(raw, dict):
        rev = raw.get("rev")
        if isinstance(rev, int) and \
                not isinstance(rev, bool) and \
                rev >= 0:
            device = raw.get("device")
            tag = device if isinstance(
                device, str) and \
                _PLACE_DEVICE_RE.match(device) \
                else ""
            draft = raw.get("draft")
            if draft is None:
                out: dict[str, Any] = {
                    "rev": rev, "draft": None}
                if tag:
                    out["device"] = tag
                return out
            clean = _clean_synced_draft(draft)
            if clean is not None:
                out = {"rev": rev, "draft": clean}
                if tag:
                    out["device"] = tag
                return out
    return {"rev": 0, "draft": None}


def _composer_draft_snapshot(
        held: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "rev": held["rev"],
        "draft": held["draft"]}
    device = held.get("device")
    if isinstance(device, str) and \
            _PLACE_DEVICE_RE.match(device):
        out["device"] = device
    return out


_OUTBOX_SYNC_MAX_ITEMS = 60
_OUTBOX_CANCELLED_MAX = 500


def _clean_synced_outbox_item(
        raw: Any) -> dict[str, Any] | None:
    """One queued-send preview, or None.

    Capped words + attachment descriptors
    plus the random origin-device tag only —
    payload bytes and claimed labels are
    stripped, never stored; the tag lets
    another device name where it queued from
    the label already synced with presence.
    Mirrors the UIs'
    ``cleanSyncedOutboxItem``."""
    if not isinstance(raw, dict):
        return None
    client_id = raw.get("client_id")
    preview = raw.get("preview")
    if not isinstance(client_id, str) or \
            not _ENTRY_ID_RE.match(client_id) or \
            not isinstance(preview, str) or \
            len(preview) > 500:
        return None
    atts: list[dict[str, Any]] = []
    raw_atts = raw.get("attachments")
    if raw_atts is not None:
        if not isinstance(raw_atts, list) or \
                len(raw_atts) > 10:
            return None
        for att in raw_atts:
            if not isinstance(att, dict):
                return None
            atts.append({
                "name": str(
                    att.get("name") or "file")[:200],
                "mime": str(
                    att.get("mime") or "")[:100],
                "voice": att.get("voice") is True})
    if not preview.strip() and not atts:
        return None
    attempts = raw.get("attempts")
    queued_ts = raw.get("queued_ts")
    item: dict[str, Any] = {
        "client_id": client_id,
        "preview": preview,
        "attempts": attempts if isinstance(
            attempts, int) and not isinstance(
            attempts, bool) and
            0 <= attempts <= 9007199254740991 else 0,
        "queued_ts": float(queued_ts) if isinstance(
            queued_ts, (int, float)) and not isinstance(
            queued_ts, bool) and
            0 < queued_ts < 4102444800000 else 0,
        "reply": raw.get("reply") is True}
    device = raw.get("device")
    if isinstance(device, str) and \
            _PLACE_DEVICE_RE.match(device):
        item["device"] = device
    if atts:
        item["attachments"] = atts
    return item


def _clean_synced_outbox(
        raw: Any) -> list[dict[str, Any]]:
    """Persisted previews, re-validated."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for entry in raw:
            item = _clean_synced_outbox_item(entry)
            if item and item["client_id"] not in seen \
                    and len(out) < \
                    _OUTBOX_SYNC_MAX_ITEMS:
                seen.add(item["client_id"])
                out.append(item)
    return out


def _clean_outbox_cancelled(raw: Any) -> list[str]:
    """Persisted cancel tombstones, re-validated."""
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and \
                    _ENTRY_ID_RE.match(entry) and \
                    entry not in seen and \
                    len(out) < _OUTBOX_CANCELLED_MAX:
                seen.add(entry)
                out.append(entry)
    return out


_UNDELIVERED_SYNC_MAX_ITEMS = 60
_UNDELIVERED_SYNC_MAX_TEXT = 4000


def _clean_synced_undelivered_item(
        raw: Any) -> dict[str, Any] | None:
    """One failed-send record, or None.

    Capped words + attachment descriptors
    plus the random origin-device tag only —
    payload bytes and claimed labels are
    stripped, never stored; the tag lets
    another device name where it failed from
    the label already synced with presence.
    Mirrors the UIs'
    ``cleanSyncedUndeliveredItem``."""
    if not isinstance(raw, dict):
        return None
    client_id = raw.get("client_id")
    text = raw.get("text")
    if not isinstance(client_id, str) or \
            not _ENTRY_ID_RE.match(client_id) or \
            not isinstance(text, str) or \
            len(text) > _UNDELIVERED_SYNC_MAX_TEXT:
        return None
    atts: list[dict[str, Any]] = []
    raw_atts = raw.get("attachments")
    if raw_atts is not None:
        if not isinstance(raw_atts, list) or \
                len(raw_atts) > 10:
            return None
        for att in raw_atts:
            if not isinstance(att, dict):
                return None
            atts.append({
                "name": str(
                    att.get("name") or "file")[:200],
                "mime": str(
                    att.get("mime") or "")[:100],
                "voice": att.get("voice") is True})
    if not text.strip() and not atts:
        return None
    ts = raw.get("ts")
    item: dict[str, Any] = {
        "client_id": client_id,
        "text": text,
        "truncated": raw.get("truncated") is True,
        "ts": float(ts) if isinstance(
            ts, (int, float)) and not isinstance(
            ts, bool) and 0 < ts < 4102444800 else 0,
        "reply": raw.get("reply") is True}
    quote_id = raw.get("quote_id")
    if isinstance(quote_id, str) and \
            _ENTRY_ID_RE.match(quote_id):
        item["quote_id"] = quote_id
    device = raw.get("device")
    if isinstance(device, str) and \
            _PLACE_DEVICE_RE.match(device):
        item["device"] = device
    if atts:
        item["attachments"] = atts
    return item


def _clean_synced_undelivered(
        raw: Any) -> list[dict[str, Any]]:
    """Persisted failed sends, re-validated."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for entry in raw:
            item = _clean_synced_undelivered_item(entry)
            if item and item["client_id"] not in seen \
                    and len(out) < \
                    _UNDELIVERED_SYNC_MAX_ITEMS:
                seen.add(item["client_id"])
                out.append(item)
    return out


def _clean_preferences(
        raw: Any) -> dict[str, Any] | None:
    """A full synced choice, or None for unset
    / malformed persisted state."""
    partial = _clean_preference_partial(raw)
    if not partial or len(partial) != 3:
        return None
    return partial


_FAVOURITE_PANELS = frozenset({
    "saved", "remind", "gallery", "links", "code",
    "reactions", "threads", "outbox", "undelivered",
    "edited", "quoted", "voice", "documents",
    "images", "video", "home", "attachments",
    "activity", "pending", "marks", "conversation",
    "content", "stats"})
_FAVOURITE_CREDENTIAL_RE = re.compile(
    r"(token|password|passwd|secret|api[_ -]?key|"
    r"bearer|authorization|cookie|"
    r"pairing[_ -]?code|login[_ -]?code)\s*[:=]",
    re.IGNORECASE)
_FAVOURITE_PHONE_RE = re.compile(
    r"^[+0-9][0-9 .()-]{6,}$")


def _favourite_label(raw: str, *, cap: int,
                     extra_bad: str = "") -> str:
    """Mirror the browser/session + pairing label
    cleaners: trimmed, bounded, no separators,
    URLs, phone shapes (pairing) or
    credential-shaped text."""
    label = raw.strip()
    if not label or len(label) > cap:
        return ""
    for ch in label:
        code = ord(ch)
        if code <= 31 or code == 127 or \
                ch in "/?#" + extra_bad or code == 92:
            return ""
    if "://" in label:
        return ""
    if extra_bad and _FAVOURITE_PHONE_RE.match(label):
        return ""
    if _FAVOURITE_CREDENTIAL_RE.search(label):
        return ""
    return label


def _favourite_segment(raw: str, *, cap: int,
                       extra_bad: str = "") -> str:
    """One percent-encoded label segment, accepted
    only in its exact canonical encoding (the
    same bytes encodeURIComponent writes)."""
    if not raw or len(raw) > cap * 3:
        return ""
    try:
        decoded = urllib.parse.unquote_to_bytes(
            raw).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""
    label = _favourite_label(
        decoded, cap=cap, extra_bad=extra_bad)
    if not label:
        return ""
    encoded = urllib.parse.quote(
        label, safe="-_.!~*'()")
    return encoded if encoded == raw else ""


def _clean_favourite_hash(raw: Any) -> str:
    """A canonical pinned-place hash, or "".

    The server re-validates the exact grammar the
    UIs rebuild from the breadcrumb trail —
    view, then that view's segments in composed
    order, then an optional settings section —
    so search words, message words, claimed
    labels, junk or credential-shaped segments
    can never be stored or synced. Only the hash
    is held; labels rebuild per device."""
    if not isinstance(raw, str) or len(raw) > 800:
        return ""
    if not raw.startswith("#/"):
        return ""
    parts = raw[2:].split("/")
    if any(not part for part in parts):
        return ""
    view = parts[0]
    if view not in ("chat", "status", "browser",
                    "pair"):
        return ""
    rest = parts[1:]
    if len(rest) % 2:
        return ""
    pairs = [(rest[i], rest[i + 1])
             for i in range(0, len(rest), 2)]
    keys = [key for key, _value in pairs]
    allowed = {
        "chat": ["panel", "msg", "thread"],
        "status": ["part"],
        "browser": ["session"],
        "pair": ["account"],
    }[view] + ["settings"]
    order = [allowed.index(key) if key in allowed
             else -1 for key in keys]
    if -1 in order or order != sorted(order) or \
            len(set(keys)) != len(keys):
        return ""
    for key, value in pairs:
        if key == "panel":
            panels = value.split(",")
            if not panels or len(set(panels)) != \
                    len(panels) or any(
                        panel not in _FAVOURITE_PANELS
                        for panel in panels):
                return ""
        elif key in ("msg", "thread"):
            if not _ENTRY_ID_RE.match(value):
                return ""
        elif key == "part":
            if value not in ("health", "database",
                             "activity", "tools",
                             "pages"):
                return ""
        elif key == "session":
            if not _favourite_segment(value, cap=120):
                return ""
        elif key == "account":
            platform, sep, label = value.partition("~")
            if not sep or platform not in (
                    "whatsapp", "telegram") or \
                    not _favourite_segment(
                        label, cap=80, extra_bad="~"):
                return ""
        elif key == "settings":
            if value not in ("connection", "token",
                             "mode"):
                return ""
    return raw

_PLACE_DEVICE_RE = re.compile(
    r"^[A-Za-z0-9_-]{8,64}$")

def _clean_current_place(
        raw: Any) -> dict[str, Any] | None:
    """A synced current-place record, or None.

    Canonical search-free hash (same grammar as
    favourites/recents), a random per-browser
    device tag and a bounded arrival time.
    Anything else — claimed labels, search
    words, junk devices, impossible times —
    reads as unset, never echoed."""
    if not isinstance(raw, dict):
        return None
    clean_hash = _clean_favourite_hash(
        raw.get("hash"))
    device = raw.get("device")
    ts = raw.get("ts")
    if not clean_hash or \
            not isinstance(device, str) or \
            not _PLACE_DEVICE_RE.match(device) or \
            not isinstance(ts, (int, float)) or \
            isinstance(ts, bool) or \
            not (0 < ts < 4102444800):
        return None
    return {"hash": clean_hash,
            "device": device, "ts": float(ts)}

_PRESENCE_CAP = 12
_PRESENCE_FRESH_SECONDS = 30 * 24 * 3600
_DEVICE_LABEL_MAX = 24

def _clean_device_label(raw: Any) -> str:
    """An owner-chosen device label, or "".

    Short display words only: whitespace
    collapsed, capped, and anything shaped
    like markup, an address, a URL, a long
    digit run or a single long token reads
    as no label — a name the owner chose is
    the only identity that ever rides, and
    it is never echoed back as an error."""
    if not isinstance(raw, str):
        return ""
    label = " ".join(raw.split())
    if not label or \
            len(label) > _DEVICE_LABEL_MAX or \
            any(c in label for c in "<>&@\\") or \
            "://" in label or \
            re.search(r"\d{7,}", label) or \
            re.fullmatch(r"\S{20,}", label):
        return ""
    return label

def _clean_presence(
        raw: Any,
        now: float | None = None,
) -> list[dict[str, Any]]:
    """A synced presence registry, cleaned.

    Random per-browser device tag, a
    whitelisted UI kind, a bounded server
    last-seen time and an owner-chosen label
    only — browsers, locations or junk read
    as absent, never echoed. Deduped by device
    keeping the freshest beat, most recent
    first, capped; with ``now``, future and
    thirty-day-stale rows drop."""
    if not isinstance(raw, list):
        return []
    by_device: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        device = entry.get("device")
        ui = entry.get("ui")
        ts = entry.get("last_seen")
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(ts, (int, float)) or \
                isinstance(ts, bool) or \
                not (0 < ts < 4102444800):
            continue
        if now is not None and (
                float(ts) - now > 300 or
                now - float(ts) >
                _PRESENCE_FRESH_SECONDS):
            continue
        label = _clean_device_label(
            entry.get("label"))
        kept = by_device.get(device)
        if kept is None or float(ts) > \
                kept["last_seen"]:
            row = {"device": device, "ui": ui,
                   "last_seen": float(ts)}
            if label:
                row["label"] = label
            elif kept is not None and \
                    kept.get("label"):
                row["label"] = kept["label"]
            by_device[device] = row
        elif label and not kept.get("label"):
            kept["label"] = label
    rows = sorted(by_device.values(),
                  key=lambda r: -r["last_seen"])
    return rows[:_PRESENCE_CAP]

_OWNER_TYPING_CAP = 12
_OWNER_TYPING_SECONDS = 12.0

def _clean_owner_typing(
        raw: Any,
        now: float | None = None,
) -> list[dict[str, Any]]:
    """Ephemeral owner-typing rows, cleaned.

    Random device tag, whitelisted UI kind
    and a bounded expiry only — words or
    claimed labels read as absent. With
    ``now``, expired and far-future rows
    drop; deduped keeping the latest."""
    if not isinstance(raw, list):
        return []
    by_device: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        device = entry.get("device")
        ui = entry.get("ui")
        until = entry.get("until")
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(until, (int, float)) or \
                isinstance(until, bool) or \
                not (0 < until < 4102444800):
            continue
        if now is not None and (
                float(until) <= now or
                float(until) - now > 30):
            continue
        kept = by_device.get(device)
        if kept is None or float(until) > \
                kept["until"]:
            by_device[device] = {
                "device": device, "ui": ui,
                "until": float(until)}
    rows = sorted(by_device.values(),
                  key=lambda r: -r["until"])
    return rows[:_OWNER_TYPING_CAP]

_OWNER_RECORDING_CAP = 12
_OWNER_RECORDING_SECONDS = 12.0

def _clean_owner_recording(
        raw: Any,
        now: float | None = None,
) -> list[dict[str, Any]]:
    """Ephemeral owner-recording rows, cleaned.

    Random device tag, whitelisted UI kind
    and a bounded expiry only — audio or
    claimed labels read as absent. With
    ``now``, expired and far-future rows
    drop; deduped keeping the latest."""
    if not isinstance(raw, list):
        return []
    by_device: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        device = entry.get("device")
        ui = entry.get("ui")
        until = entry.get("until")
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(until, (int, float)) or \
                isinstance(until, bool) or \
                not (0 < until < 4102444800):
            continue
        if now is not None and (
                float(until) <= now or
                float(until) - now > 30):
            continue
        kept = by_device.get(device)
        if kept is None or float(until) > \
                kept["until"]:
            by_device[device] = {
                "device": device, "ui": ui,
                "until": float(until)}
    rows = sorted(by_device.values(),
                  key=lambda r: -r["until"])
    return rows[:_OWNER_RECORDING_CAP]

_OWNER_DICTATING_CAP = 12
_OWNER_DICTATING_SECONDS = 12.0

def _clean_owner_dictating(
        raw: Any,
        now: float | None = None,
) -> list[dict[str, Any]]:
    """Ephemeral owner-dictating rows, cleaned.

    Random device tag, whitelisted UI kind
    and a bounded expiry only — words or
    claimed labels read as absent. With
    ``now``, expired and far-future rows
    drop; deduped keeping the latest."""
    if not isinstance(raw, list):
        return []
    by_device: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        device = entry.get("device")
        ui = entry.get("ui")
        until = entry.get("until")
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(until, (int, float)) or \
                isinstance(until, bool) or \
                not (0 < until < 4102444800):
            continue
        if now is not None and (
                float(until) <= now or
                float(until) - now > 30):
            continue
        kept = by_device.get(device)
        if kept is None or float(until) > \
                kept["until"]:
            by_device[device] = {
                "device": device, "ui": ui,
                "until": float(until)}
    rows = sorted(by_device.values(),
                  key=lambda r: -r["until"])
    return rows[:_OWNER_DICTATING_CAP]

def _console_timezone_name() -> str:
    """Configured chat timezone for web timestamps, or "".

    Same source as the menu masthead (``NM_OWNER_TZ`` then
    ``NM_PULSE_TIMEZONE``); an unresolvable zone is ignored
    (clients render browser-local and say so), never a silent
    UTC stamp.
    """
    for key in ("NM_OWNER_TZ", "NM_PULSE_TIMEZONE"):
        zone = " ".join(str(os.environ.get(key) or "").split())[:80]
        if not zone:
            continue
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(zone)
        except Exception:  # noqa: BLE001 - bad zone: local
            continue
        return zone
    return ""


_COMMAND_QUERY_RE = re.compile(r"^[A-Za-z0-9_-]{0,40}$")
#: Front-door commands first on an empty query — presentation
#: order only; every name must exist in the real registry.
_COMMAND_FRONT_DOOR = ("menu", "help", "status", "settings",
                       "list", "ping")


def _command_suggestions(query: str, limit: int = 8) -> dict[str, Any]:
    """Bounded slash suggestions from the real command registry.

    The registry is ``CONTROL_COMMANDS`` (what ``parse_control``
    actually accepts) described by ``COMMAND_DETAILS`` (what
    ``/help`` shows) — one source of truth, so a suggestion can
    never name a command Devon would not run. Ranking is
    exact, then prefix, then substring; an empty query leads
    with the front-door commands, then alphabetical. Raises
    ``ValueError`` for a query outside the command-name
    alphabet — the handler turns that into an honest 400.
    """
    q = str(query or "").strip().lstrip("/").lower()
    if not _COMMAND_QUERY_RE.match(q):
        raise ValueError("invalid command query")
    limit = max(1, min(int(limit), 25))
    from .control import COMMAND_DETAILS, CONTROL_COMMANDS

    def rank(name: str) -> tuple[int, int, str]:
        if not q:
            front = (_COMMAND_FRONT_DOOR.index(name)
                     if name in _COMMAND_FRONT_DOOR
                     else len(_COMMAND_FRONT_DOOR))
            return (0, front, name)
        if name == q:
            return (0, 0, name)
        if name.startswith(q):
            return (1, 0, name)
        return (2, 0, name)

    matches = [name for name in CONTROL_COMMANDS if q in name]
    matches.sort(key=rank)
    commands = []
    for name in matches[:limit]:
        detail = COMMAND_DETAILS.get(name) or {}
        description = " ".join(
            str(detail.get("what") or "").split())
        if len(description) > 140:
            description = description[:139].rstrip() + "…"
        usage = " ".join(str(detail.get("usage") or "").split())
        commands.append({
            "name": name,
            "description": description,
            "usage": usage[:120],
            "needs_args": CONTROL_COMMANDS[name][0] > 0,
        })
    return {"commands": commands, "total": len(matches),
            "registry_total": len(CONTROL_COMMANDS)}


def _media_mime(media: MediaRef) -> str:
    """The served content type: asserted/guessed, allowlisted only."""
    asserted = str(media.mime or "").split(";", 1)[0].strip().lower()
    if asserted in _MEDIA_MIME_ALLOW:
        return asserted
    guessed, _enc = mimetypes.guess_type(
        str(media.name or media.path or ""))
    guessed = (guessed or "").lower()
    if guessed in _MEDIA_MIME_ALLOW:
        return guessed
    return "application/octet-stream"


def _media_kind(media: MediaRef, mime: str) -> str:
    kind = str(media.kind or "").strip().lower()
    if kind in ("voice",):
        kind = "audio"
    if kind in ("video_note",):
        kind = "video"
    if kind in ("image", "audio", "video"):
        # Trust the bytes' type over the label when they disagree:
        # an "image" that is really audio must not render as <img>.
        for prefix, by_mime in _MEDIA_KIND_BY_MIME:
            if mime.startswith(prefix):
                return by_mime
        return "document"
    return "document"


def _media_name(media: MediaRef, mime: str) -> str:
    """A display/download name with no path, quotes or controls."""
    raw = os.path.basename(str(media.name or media.path or ""))
    name = "".join(c for c in raw if c.isprintable() and c not in '"\\/')
    name = name.strip(" .")[:120]
    if not name:
        ext = mimetypes.guess_extension(mime) or ""
        name = "media" + ext
    return name


def _clean_media_descriptor(raw: Any) -> dict[str, Any] | None:
    """A transcript media descriptor, rebuilt from safe fields only.

    Mirrors the UIs' local-entry validation: opaque id shape, kind
    from the known set, sanitized display name, capped caption and
    mime. Smuggled path/token fields never survive the rebuild.
    """
    if not isinstance(raw, dict):
        return None
    media_id = str(raw.get("id") or "")
    if not _DESCRIPTOR_ID_RE.match(media_id):
        return None
    kind = str(raw.get("kind") or raw.get("media_kind") or "")
    if kind not in ("image", "audio", "video", "document"):
        kind = "document"
    name = "".join(
        c for c in os.path.basename(str(raw.get("name") or "file"))
        if c.isprintable() and c not in '"\\/').strip(" .")[:120]
    caption = str(raw.get("caption") or "")
    descriptor = {
        "id": media_id, "kind": kind, "name": name or "file",
        "caption": caption[:2000],
        "mime": str(raw.get("mime") or "")[:100],
    }
    # A cut caption is named, never presented whole; a
    # claimed flag under the cap strips, exact cap with
    # the flag (persisted cut) keeps it.
    if len(caption) > 2000 or (
            len(caption) == 2000
            and raw.get("caption_truncated") is True):
        descriptor["caption_truncated"] = True
    if raw.get("voice") is True and kind == "audio":
        descriptor["voice"] = True
    return descriptor


def _clean_media_list(raw: Any) -> list[dict[str, Any]]:
    """A bounded list of transcript media descriptors.

    Accepts the multi-attachment ``attachments`` list; invalid
    entries are dropped by the same rebuild as a single descriptor
    and duplicates by id collapse, so a smuggled path/token or a
    repeated descriptor never survives into synced history.
    """
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw[:_MAX_ATTACHMENTS or 10]:
        descriptor = _clean_media_descriptor(item)
        if descriptor is None or descriptor["id"] in seen:
            continue
        seen.add(descriptor["id"])
        out.append(descriptor)
    return out


_QUOTE_MAX_TEXT = 1000


def _clean_quote(raw: Any) -> dict[str, Any] | None:
    """One reply-quote snapshot, rebuilt from safe fields only.

    Shape: ``{id, role, text}`` for a resolved quote, or
    ``{id, unresolved: True}`` when the target could not be
    resolved server-side (an imported legacy quote whose entry is
    not in the synced transcript) — the label is honest instead of
    carrying client-claimed words as if Devon had said them.
    Anything else (bad id shape, unknown role, non-string text)
    is dropped, never repaired into a plausible quote.
    """
    if not isinstance(raw, dict):
        return None
    quote_id = str(raw.get("id") or "")
    if not _ENTRY_ID_RE.match(quote_id):
        return None
    if raw.get("unresolved") is True:
        return {"id": quote_id, "unresolved": True}
    if raw.get("deleted") is True:
        return {"id": quote_id, "deleted": True}
    role = str(raw.get("role") or "")
    if role == "user":
        role = "you"
    if role not in ("you", "devon"):
        return None
    text = raw.get("text")
    if not isinstance(text, str):
        return None
    out = {"id": quote_id, "role": role,
           "text": text[:_QUOTE_MAX_TEXT]}
    # Snapshot-truncation honesty: derived from actual
    # length; a server flag at exactly the cap survives
    # persisted reload (import re-resolves quotes, so a
    # claimed flag never enters synced history as fact).
    if len(text) > _QUOTE_MAX_TEXT or \
            raw.get("text_truncated") is True:
        out["text_truncated"] = True
    if raw.get("edited") is True:
        out["edited"] = True
    device = raw.get("device")
    if role == "you" and isinstance(device, str) and \
            _PLACE_DEVICE_RE.match(device):
        out["device"] = device
    return out


def _quote_snapshot(entry: dict[str, Any]) -> dict[str, Any]:
    """The server-built quote for one synced transcript entry.

    A deleted target quotes wordlessly (``deleted: True``) — its
    words are gone from the shared record, so no snapshot may
    keep carrying them. An edited target's snapshot carries the
    current text marked edited, never the stale original.
    """
    if entry.get("deleted") is True:
        return {"id": str(entry.get("id") or ""), "deleted": True}
    full = str(entry.get("text") or "")
    out = {"id": str(entry.get("id") or ""),
           "role": str(entry.get("role") or ""),
           "text": full[:_QUOTE_MAX_TEXT]}
    if len(full) > _QUOTE_MAX_TEXT or \
            entry.get("text_truncated") is True:
        # Never present the first bound as the whole
        # quoted/pinned/saved/reminded message.
        out["text_truncated"] = True
    if entry.get("edited") is True:
        out["edited"] = True
    device = entry.get("sent_device")
    if out["role"] == "you" and isinstance(
            device, str) and _PLACE_DEVICE_RE.match(device):
        out["device"] = device
    return out


def _pin_snapshot(
        entry: dict[str, Any] | None,
        record: dict[str, Any]) -> dict[str, Any]:
    """The server-built snapshot for one pinned entry id.

    Rebuilt from the current entry on every read: an edited
    target shows current text marked edited, a deleted target
    is wordless, and a target trimmed from the retained window
    is wordless ``unavailable`` — a pin never carries stale
    words the shared record no longer holds.
    """
    pin_id = str(record.get("id") or "")
    seq = int(record.get("seq") or 0)
    device = record.get("device")
    if not isinstance(device, str) or \
            not _PLACE_DEVICE_RE.match(device):
        device = ""
    if entry is None:
        out: dict[str, Any] = {"id": pin_id, "unavailable": True}
        if seq > 0:
            out["seq"] = seq
        if device:
            out["device"] = device
        return out
    out = _quote_snapshot(entry)
    if device:
        out["device"] = device
    entry_seq = int(entry.get("seq") or 0)
    if entry_seq > 0:
        out["seq"] = entry_seq
    if entry.get("deleted") is not True:
        attachments = entry.get("attachments") or []
        clean = [a for a in attachments
                 if isinstance(a, dict)]
        if clean:
            name = str(clean[0].get("name") or "")[:200]
            if name:
                out["attachment_name"] = name
            kind = str(clean[0].get("kind") or "")
            if clean[0].get("voice") is True and \
                    kind == "audio":
                kind = "voice"
            if kind not in ("image", "audio", "video",
                            "document", "voice", "file"):
                kind = "file"
            out["attachment_kind"] = kind
            out["attachment_count"] = min(10, len(clean))
    return out


def _saved_snapshot(
        entry: dict[str, Any] | None,
        record: dict[str, Any]) -> dict[str, Any]:
    """The server-built snapshot for one saved entry id.

    Same honesty as pins (rebuilt current, edited marked,
    deleted/aged-out wordless), plus when it was saved so
    the list can show newest saved first.
    """
    out = _pin_snapshot(entry, record)
    try:
        saved_ts = float(record.get("saved_ts") or 0)
    except (TypeError, ValueError, OverflowError):
        saved_ts = 0.0
    if 0 < saved_ts < 4102444800:
        out["saved_ts"] = saved_ts
    return out


def _reminder_snapshot(
        entry: dict[str, Any] | None,
        record: dict[str, Any]) -> dict[str, Any]:
    """The server-built snapshot for one pending reminder.

    Same honesty as pins/saved (rebuilt current, edited
    marked, deleted/aged-out wordless), plus the reminder
    id and due time so the list can show soonest first and
    cancel by reminder id. The record itself is ids + times
    only — no words ever persist in the reminder store.
    """
    out = _pin_snapshot(entry, record)
    out["reminder_id"] = str(record.get("reminder_id") or "")
    device = record.get("device")
    if isinstance(device, str) and \
            _PLACE_DEVICE_RE.match(device):
        out["device"] = device
    try:
        remind_at = float(record.get("remind_at") or 0)
    except (TypeError, ValueError, OverflowError):
        remind_at = 0.0
    out["remind_at"] = (
        remind_at if 0 < remind_at < 4102444800 else 0.0)
    try:
        created = float(record.get("created_ts") or 0)
    except (TypeError, ValueError, OverflowError):
        created = 0.0
    if 0 < created < 4102444800:
        out["created_ts"] = created
    return out


def _clean_transcript_entry(
        raw: Any, *, allow_deleted: bool = False,
) -> dict[str, Any] | None:
    """One synced transcript entry, rebuilt from safe fields only.

    Role is ``you``/``devon`` (the Vercel UI's ``user`` normalizes
    to ``you``); undelivered entries are refused outright — they
    never reached Devon, so syncing them would falsify the shared
    history. Returns None for anything malformed.
    """
    if not isinstance(raw, dict) or raw.get("undelivered") is True:
        return None
    role = str(raw.get("role") or "")
    if role == "user":
        role = "you"
    if role not in ("you", "devon"):
        return None
    text = raw.get("text")
    if not isinstance(text, str):
        return None
    entry_id = str(raw.get("id") or "")
    if raw.get("deleted") is True:
        # Tombstones only ever come from this adapter's own
        # persisted store (allow_deleted) — an import claiming a
        # deletion is refused, so a browser cannot tombstone
        # history by importing one. Text/media never survive.
        if not allow_deleted or not _ENTRY_ID_RE.match(entry_id):
            return None
        tombstone: dict[str, Any] = {
            "role": role, "text": "", "deleted": True,
            "id": entry_id}
        # The deleting-device tag only ever comes from
        # this adapter's own persisted store; an import
        # claiming a deletion is refused above, so a
        # browser cannot attribute a delete either.
        deleted_device = raw.get("deleted_device")
        if isinstance(deleted_device, str) and \
                _PLACE_DEVICE_RE.match(deleted_device):
            tombstone["deleted_device"] = deleted_device
        return tombstone
    entry: dict[str, Any] = {
        "role": role, "text": text[:_TRANSCRIPT_MAX_TEXT]}
    # Truncation honesty: derived from the actual length on
    # import; a claimed flag at/under the cap only survives
    # from this adapter's own persisted store, so a browser
    # cannot forge a cut that never happened.
    if len(text) > _TRANSCRIPT_MAX_TEXT or (
            allow_deleted
            and raw.get("text_truncated") is True):
        entry["text_truncated"] = True
    # The sending-device tag only ever comes from this
    # adapter's own persisted store (allow_deleted) on an
    # owner entry; an import claiming one is stripped, so
    # a browser cannot attribute a send to another device.
    sent_device = raw.get("sent_device")
    if allow_deleted and role == "you" and \
            isinstance(sent_device, str) and \
            _PLACE_DEVICE_RE.match(sent_device):
        entry["sent_device"] = sent_device
    if raw.get("edited") is True:
        entry["edited"] = True
        # The origin-device tag only ever comes from this
        # adapter's own persisted store (allow_deleted);
        # an import claiming one is stripped, so a browser
        # cannot attribute an edit to another device.
        edited_device = raw.get("edited_device")
        if allow_deleted and \
                isinstance(edited_device, str) and \
                _PLACE_DEVICE_RE.match(edited_device):
            entry["edited_device"] = edited_device
    attachments = _clean_media_list(raw.get("attachments"))
    if not attachments:
        media = _clean_media_descriptor(raw.get("media"))
        if media is not None:
            attachments = [media]
    if attachments:
        if role == "you" and raw.get("edited") is True:
            # The first caption mirrors the message words
            # on send, so an edited entry's caption is
            # rewritten from its edited text - stale
            # edited-out words never survive a reload or
            # import in the descriptor.
            caption_text = entry["text"]
            synthetic = " ".join(
                f"[{d['kind']}: {d['name']}]"
                for d in attachments)
            if caption_text == synthetic:
                caption_text = ""
            first = attachments[0]
            first["caption"] = caption_text[:2000]
            if len(caption_text) > 2000:
                first["caption_truncated"] = True
            else:
                first.pop("caption_truncated", None)
        # ``media`` stays the first descriptor for older clients;
        # ``attachments`` carries the whole batch for current ones.
        entry["media"] = attachments[0]
        entry["attachments"] = attachments
    if entry_id:
        if not _ENTRY_ID_RE.match(entry_id):
            return None
        entry["id"] = entry_id
    quote = _clean_quote(raw.get("quote"))
    if quote is not None and quote["id"] != entry_id:
        entry["quote"] = quote
    return entry


def _upload_body_bound() -> int:
    """Largest ``POST /console/message`` body: base64 of the total
    attachment cap plus per-file JSON overhead (caption, names,
    session id)."""
    total = _MAX_UPLOAD_TOTAL_BYTES or _MAX_UPLOAD_BYTES
    if not total:
        return _MAX_BODY_BYTES
    return 4 * ((total + 2) // 3) + 131_072 * (
        (_MAX_ATTACHMENTS or 1) + 1)


def _decode_attachment(raw: Any) -> tuple[Any, ...]:
    """Validate one owner attachment payload.

    Returns ``(body, name, mime, kind, voice)`` on success or
    ``(status, error_payload)`` on refusal. The asserted mime is
    only honoured inside the serve allowlist (an ``image/svg+xml``
    or ``text/html`` upload downgrades to an opaque document,
    never inline script); kind follows the honoured mime, so a
    mislabelled file cannot render as the wrong element. Voice
    notes are audio only — a voice flag on anything else is a
    client bug refused in words, not silently reinterpreted.
    """
    if not isinstance(raw, dict):
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "attachment must be an object with "
                              "name, mime and data_b64"}
    data_b64 = raw.get("data_b64")
    if not isinstance(data_b64, str) or not data_b64:
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "attachment.data_b64 is required"}
    if _MAX_UPLOAD_BYTES and len(data_b64) > \
            4 * ((_MAX_UPLOAD_BYTES + 2) // 3) + 4:
        return 413, {"ok": False, "code": "attachment_too_large",
                     "error": "attachment exceeds the "
                              f"{_MAX_UPLOAD_BYTES} byte upload limit"}
    try:
        body = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError):
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "attachment.data_b64 is not valid "
                              "base64"}
    if not body:
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "attachment is empty"}
    if _MAX_UPLOAD_BYTES and len(body) > _MAX_UPLOAD_BYTES:
        return 413, {"ok": False, "code": "attachment_too_large",
                     "error": "attachment exceeds the "
                              f"{_MAX_UPLOAD_BYTES} byte upload limit"}
    asserted = str(raw.get("mime") or "").split(";", 1)[0] \
        .strip().lower()
    raw_name = str(raw.get("name") or "file")
    if asserted in _MEDIA_MIME_ALLOW:
        mime = asserted
    else:
        guessed, _enc = mimetypes.guess_type(raw_name)
        guessed = (guessed or "").lower()
        mime = guessed if guessed in _MEDIA_MIME_ALLOW \
            else "application/octet-stream"
    kind = "document"
    for prefix, by_mime in _MEDIA_KIND_BY_MIME:
        if mime.startswith(prefix):
            kind = by_mime
            break
    voice = raw.get("voice") is True
    if voice and kind != "audio":
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "a voice note must be audio"}
    name = _media_name(MediaRef(path="", name=raw_name), mime)
    return body, name, mime, kind, voice


def _decode_attachments(
        payload: dict[str, Any]) -> tuple[Any, ...]:
    """Validate the attachment batch on one message, atomically.

    Accepts ``attachments: [...]`` (current clients) or the legacy
    singular ``attachment: {...}``. Returns ``(decoded_list,)`` —
    possibly empty — or ``(status, error_payload)``. Every file is
    validated before the caller stores, records or delivers
    anything, so one bad file refuses the whole message naming
    that file (index + name + reason) and nothing is silently
    dropped or half-sent; the client keeps its picks so the owner
    can remove the bad one and resend.
    """
    raw_list = payload.get("attachments")
    legacy = payload.get("attachment")
    if raw_list is not None and legacy is not None:
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "send attachments or attachment, "
                              "not both; nothing was sent"}
    if raw_list is None:
        raw_list = [legacy] if legacy is not None else []
    if not isinstance(raw_list, list):
        return 400, {"ok": False, "code": "invalid_attachment",
                     "error": "attachments must be a list of "
                              "attachment objects; nothing was sent"}
    if _MAX_ATTACHMENTS and len(raw_list) > _MAX_ATTACHMENTS:
        return 400, {"ok": False, "code": "too_many_attachments",
                     "error": f"at most {_MAX_ATTACHMENTS} "
                              "attachments per message; "
                              "nothing was sent"}
    decoded_list = []
    total = 0
    for index, raw in enumerate(raw_list):
        decoded = _decode_attachment(raw)
        if len(decoded) == 2:
            status, refusal = decoded
            name = ""
            if isinstance(raw, dict):
                name = str(raw.get("name") or "")[:80]
            label = f"attachment {index + 1}" + (
                f" ({name})" if name else "")
            return status, {
                "ok": False, "code": refusal.get("code",
                                                "invalid_attachment"),
                "error": f"{label}: {refusal.get('error', '')} "
                         "— nothing was sent; remove that file "
                         "and resend",
                "attachment_index": index,
            }
        total += len(decoded[0])
        if _MAX_UPLOAD_TOTAL_BYTES and \
                total > _MAX_UPLOAD_TOTAL_BYTES:
            return 413, {
                "ok": False, "code": "attachments_too_large",
                "error": "attachments together exceed the "
                         f"{_MAX_UPLOAD_TOTAL_BYTES} byte total "
                         "limit — nothing was sent; remove a file "
                         "and resend"}
        decoded_list.append(decoded)
    return (decoded_list,)


class _ConsoleHandler(BaseHTTPRequestHandler):
    adapter: WebAdapter  # set per server instance

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet stdlib chatter
        _log.debug("web console http: " + fmt, *args)

    def _send_page(self) -> None:
        body = _CONSOLE_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; connect-src 'self'; "
            "worker-src 'self'; "
            "img-src blob: 'self'; media-src blob: 'self'; "
            "base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _query_token_refusal(self) -> dict[str, Any] | None:
        """Refusal payload when a credential rides the URL, else None.

        Checked before everything else on every console surface
        (page, health, message, parts, typing, media): a ``token``
        query parameter is never accepted as auth and never echoed
        back, even when a valid header rides alongside it — the
        client must move the credential into the header so it stops
        leaking into logs and browser history.
        """
        query = urllib.parse.parse_qs(
            urllib.parse.urlparse(self.path).query,
            keep_blank_values=True)
        if "token" not in query:
            return None
        return {"ok": False, "code": "token_in_query",
                "error": "credentials in the URL are refused: remove "
                         "?token= and send the X-Console-Token header "
                         "instead (the console page takes the token "
                         "in its token field)"}

    def _authorized(self) -> bool:
        adapter = self.adapter
        if not adapter.token:
            return True
        given = self.headers.get("X-Console-Token", "")
        # Bytes compare: compare_digest on str raises TypeError for
        # non-ASCII header values, which would kill the handler.
        return hmac.compare_digest(
            given.encode("utf-8", "surrogatepass"),
            adapter.token.encode("utf-8", "surrogatepass"))

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path not in ("/console/message",
                        "/console/transcript/import",
                        "/console/transcript/clear",
                        "/console/transcript/edit",
                        "/console/transcript/delete",
                        "/console/transcript/pin",
                        "/console/transcript/save",
                        "/console/transcript/react",
                        "/console/favourites",
                        "/console/recents",
                        "/console/current-place",
                        "/console/presence",
                        "/console/owner-typing",
                        "/console/owner-recording",
                        "/console/owner-dictating",
                        "/console/emoji-recents",
                        "/console/preferences",
                        "/console/notify-preference",
                        "/console/read-state",
                        "/console/draft",
                        "/console/outbox",
                        "/console/undelivered",
                        "/console/scheduled",
                        "/console/scheduled/cancel",
                        "/console/scheduled/reschedule",
                        "/console/reminders",
                        "/console/reminders/cancel",
                        "/console/reminders/snooze"):
            self._send_json(404, {"ok": False,
                                  "error": "want POST /console/message"})
            return
        refusal = self._query_token_refusal()
        if refusal is not None:
            self._send_json(403, refusal)
            return
        if not self._authorized():
            self._send_json(403, {"ok": False, "code": "bad_token",
                                  "error": "bad token: send the "
                                           "X-Console-Token header"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        bound = _MAX_BODY_BYTES
        if path == "/console/message":
            bound = max(bound, _upload_body_bound())
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "empty or oversized body"})
            return
        if bound and length > bound:
            self._send_json(413, {
                "ok": False, "code": "body_too_large",
                "error": "request body exceeds the console limit "
                         f"({bound} bytes); attachments are capped "
                         f"at {_MAX_UPLOAD_BYTES} decoded bytes "
                         f"each, {_MAX_UPLOAD_TOTAL_BYTES} total"})
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except (ValueError, OSError):
            self._send_json(400, {"ok": False, "error": "invalid JSON"})
            return
        if not isinstance(payload, dict):
            # A JSON array / string / number has no .get — reject honestly
            # instead of raising AttributeError into the handler thread.
            self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
            return
        adapter = self.adapter
        if path == "/console/reminders/cancel":
            reminder_id = payload.get("id")
            if not isinstance(reminder_id, str) or \
                    not _ENTRY_ID_RE.match(reminder_id):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_reminder_id",
                    "error": "id must be a reminder id; "
                             "nothing was changed"})
                return
            status, result = adapter.cancel_reminder(
                reminder_id)
            self._send_json(status, result)
            return
        if path == "/console/reminders/snooze":
            # Only the reminder id + new due time cross
            # into the adapter; claimed words/role are
            # ignored - the snapshot resolves server-side.
            reminder_id = payload.get("id")
            if not isinstance(reminder_id, str) or \
                    not _ENTRY_ID_RE.match(reminder_id):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_reminder_id",
                    "error": "id must be a reminder id; "
                             "nothing was changed"})
                return
            remind_at = payload.get("remind_at")
            if isinstance(remind_at, bool) or \
                    not isinstance(remind_at, (int, float)):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_remind_at",
                    "error": "remind_at must be a unix "
                             "timestamp; nothing was "
                             "changed"})
                return
            status, result = adapter.snooze_reminder(
                reminder_id, float(remind_at))
            self._send_json(status, result)
            return
        if path == "/console/reminders":
            # Only id + remind_at cross into the adapter;
            # claimed words/role are ignored - the snapshot
            # and the due quote resolve server-side from the
            # synced transcript entry.
            entry_id = payload.get("id")
            if not isinstance(entry_id, str) or \
                    not _ENTRY_ID_RE.match(entry_id):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_entry_id",
                    "error": "id must be a transcript "
                             "entry id; nothing was set"})
                return
            remind_at = payload.get("remind_at")
            if isinstance(remind_at, bool) or \
                    not isinstance(remind_at, (int, float)):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_remind_at",
                    "error": "remind_at must be a unix "
                             "timestamp; nothing was set"})
                return
            status, result = adapter.add_reminder(
                entry_id, float(remind_at),
                device=payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/scheduled/cancel":
            sched_id = payload.get("id")
            if not isinstance(sched_id, str) or \
                    not _ENTRY_ID_RE.match(sched_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_scheduled_id",
                    "error": "id must be a scheduled message "
                             "id; nothing was changed"})
                return
            status, result = adapter.cancel_scheduled(sched_id)
            self._send_json(status, result)
            return
        if path == "/console/scheduled/reschedule":
            # Only the scheduled id + new send time cross
            # into the adapter; claimed words are ignored -
            # the held message itself never changes here.
            sched_id = payload.get("id")
            if not isinstance(sched_id, str) or \
                    not _ENTRY_ID_RE.match(sched_id):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_scheduled_id",
                    "error": "id must be a scheduled "
                             "message id; nothing was "
                             "changed"})
                return
            send_at = payload.get("send_at")
            if isinstance(send_at, bool) or \
                    not isinstance(send_at, (int, float)):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_send_at",
                    "error": "send_at must be a unix "
                             "timestamp; nothing was "
                             "changed"})
                return
            status, result = adapter.reschedule_scheduled(
                sched_id, float(send_at))
            self._send_json(status, result)
            return
        if path == "/console/scheduled":
            # Only text + send_at + reply_to cross into the
            # adapter; claimed identity/words-to-quote are
            # ignored - the quote resolves server-side like
            # a normal send, attachments are refused in
            # words (media TTL would expire before firing).
            if payload.get("attachments") or \
                    payload.get("attachment"):
                self._send_json(400, {
                    "ok": False,
                    "code": "scheduled_text_only",
                    "error": "scheduled send is text-only "
                             "for now - remove the "
                             "attachments and schedule the "
                             "words, or Send now with them "
                             "attached; nothing was "
                             "scheduled"})
                return
            sched_text = payload.get("text")
            if not isinstance(sched_text, str) or \
                    not sched_text.strip():
                self._send_json(400, {
                    "ok": False, "code": "text_required",
                    "error": "write the message first, "
                             "then schedule it; nothing "
                             "was scheduled"})
                return
            send_at = payload.get("send_at")
            if isinstance(send_at, bool) or \
                    not isinstance(send_at, (int, float)):
                self._send_json(400, {
                    "ok": False, "code": "invalid_send_at",
                    "error": "send_at must be a unix "
                             "timestamp; nothing was "
                             "scheduled"})
                return
            reply_to = payload.get("reply_to")
            quote = None
            if reply_to is not None and reply_to != "":
                if not isinstance(reply_to, str) or \
                        not _ENTRY_ID_RE.match(reply_to):
                    self._send_json(400, {
                        "ok": False,
                        "code": "invalid_reply_to",
                        "error": "reply_to must be a "
                                 "transcript entry id; "
                                 "nothing was scheduled"})
                    return
                quote = adapter.resolve_quote(reply_to)
                if quote is None or \
                        quote.get("deleted") is True:
                    self._send_json(400, {
                        "ok": False,
                        "code": "reply_target_unknown",
                        "error": "the message you are "
                                 "replying to is not in the "
                                 "synced transcript - cancel "
                                 "the reply and schedule "
                                 "again; nothing was "
                                 "scheduled"})
                    return
            status, result = adapter.schedule_message(
                sched_text, float(send_at), quote=quote,
                device=payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/transcript/clear":
            self._send_json(200, {"ok": True,
                                  **adapter.clear_transcript()})
            return
        if path == "/console/transcript/pin":
            entry_id = payload.get("id")
            if not isinstance(entry_id, str) or \
                    not _ENTRY_ID_RE.match(entry_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_entry_id",
                    "error": "id must be a transcript entry id; "
                             "nothing was changed"})
                return
            pinned = payload.get("pinned")
            if not isinstance(pinned, bool):
                self._send_json(400, {
                    "ok": False, "code": "invalid_pinned",
                    "error": "pinned must be true or false; "
                             "nothing was changed"})
                return
            # Only id + pinned + the random device tag
            # cross into the adapter; any client-claimed
            # words/role/label are ignored — the pin
            # snapshot is rebuilt server-side from the entry.
            status, result = adapter.set_pin(
                entry_id, pinned,
                device=payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/transcript/save":
            entry_id = payload.get("id")
            if not isinstance(entry_id, str) or \
                    not _ENTRY_ID_RE.match(entry_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_entry_id",
                    "error": "id must be a transcript entry id; "
                             "nothing was changed"})
                return
            saved = payload.get("saved")
            if not isinstance(saved, bool):
                self._send_json(400, {
                    "ok": False, "code": "invalid_saved",
                    "error": "saved must be true or false; "
                             "nothing was changed"})
                return
            # Only id + saved + the random device tag
            # cross into the adapter; any client-claimed
            # words/role/label are ignored — the saved
            # snapshot is rebuilt server-side.
            status, result = adapter.set_saved(
                entry_id, saved,
                device=payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/favourites":
            fav_hash = payload.get("hash")
            if not _clean_favourite_hash(fav_hash):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_favourite",
                    "error": "hash must be a "
                             "canonical pinned-place "
                             "link; nothing was "
                             "changed"})
                return
            pinned = payload.get("pinned")
            if not isinstance(pinned, bool):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_pinned",
                    "error": "pinned must be true or "
                             "false; nothing was "
                             "changed"})
                return
            # Only hash + pinned cross into the
            # adapter; a claimed label is ignored —
            # labels rebuild from the hash per
            # device, so forged words cannot ride.
            status, result = adapter.set_favourite(
                fav_hash, pinned)
            self._send_json(status, result)
            return
        if path == "/console/recents":
            recent_hash = payload.get("hash")
            if not _clean_favourite_hash(recent_hash):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_recent",
                    "error": "hash must be a "
                             "canonical recent-place "
                             "link; nothing was "
                             "changed"})
                return
            clear = payload.get("clear")
            if not isinstance(clear, bool):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_clear",
                    "error": "clear must be true or "
                             "false; nothing was "
                             "changed"})
                return
            # Only hash + clear cross into the
            # adapter; a claimed label is ignored —
            # labels rebuild from the hash per
            # device, so forged words cannot ride.
            status, result = adapter.set_recent(
                recent_hash, clear)
            self._send_json(status, result)
            return
        if path == "/console/current-place":
            # Only hash + device tag cross into
            # the adapter; a claimed label or
            # search words are ignored — labels
            # rebuild from the hash per device.
            status, result = \
                adapter.set_current_place(
                    payload.get("hash"),
                    payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/presence":
            # Only device tag + UI kind + the
            # owner-chosen label cross into the
            # adapter; a claimed name under any
            # other key, browser or location is
            # ignored.
            status, result = \
                adapter.set_presence(
                    payload.get("device"),
                    payload.get("ui"),
                    payload.get("label"))
            self._send_json(status, result)
            return
        if path == "/console/owner-typing":
            # Only tag + UI kind + boolean cross;
            # composer words cannot ride along.
            status, result = \
                adapter.set_owner_typing(
                    payload.get("device"),
                    payload.get("ui"),
                    payload.get("typing"))
            self._send_json(status, result)
            return
        if path == "/console/owner-recording":
            # Only tag + UI kind + boolean cross;
            # audio cannot ride along.
            status, result = \
                adapter.set_owner_recording(
                    payload.get("device"),
                    payload.get("ui"),
                    payload.get("recording"))
            self._send_json(status, result)
            return
        if path == "/console/owner-dictating":
            # Only tag + UI kind + boolean cross;
            # words cannot ride along.
            status, result = \
                adapter.set_owner_dictating(
                    payload.get("device"),
                    payload.get("ui"),
                    payload.get("dictating"))
            self._send_json(status, result)
            return
        if path == "/console/emoji-recents":
            emoji = payload.get("emoji")
            if not _clean_emoji_recent(emoji):
                self._send_json(400, {
                    "ok": False,
                    "code": "invalid_emoji_recent",
                    "error": "emoji must be one "
                             "of the picker "
                             "catalog; nothing "
                             "was changed"})
                return
            # Only the emoji crosses into the
            # adapter; a claimed name is ignored
            # — names rebuild from the catalog
            # per device.
            status, result = adapter.set_emoji_recent(
                emoji)
            self._send_json(status, result)
            return
        if path == "/console/preferences":
            # Only the three choice fields cross
            # into the adapter; claimed labels or
            # identity are ignored, and the
            # adapter re-validates atomically.
            partial = {
                key: payload[key]
                for key in ("theme", "text_size",
                            "audio_speed")
                if key in payload}
            status, result = adapter.set_preferences(
                partial)
            self._send_json(status, result)
            return
        if path == "/console/notify-preference":
            # Only the boolean crosses into the
            # adapter; a claimed label, device
            # or permission state is ignored —
            # permission is per-browser and
            # never syncs or is claimed.
            status, result = adapter.set_notify_want(
                payload.get("notify"))
            self._send_json(status, result)
            return
        if path == "/console/read-state":
            # Only the number crosses into the
            # adapter; claimed words, devices
            # or counts are ignored — the
            # adapter re-validates and
            # max-merges, so a stale device
            # cannot unread anything.
            status, result = adapter.set_read_seq(
                payload.get("read_seq"))
            self._send_json(status, result)
            return
        if path == "/console/draft":
            # Only the draft + its base revision
            # + the random device tag cross into
            # the adapter; claimed labels are
            # ignored — the adapter re-validates
            # the tag and guards the revision, so
            # a stale device cannot overwrite a
            # newer draft.
            status, result = adapter.set_draft(
                payload.get("draft"),
                payload.get("base_rev"),
                payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/outbox":
            # Only action + client_id + preview
            # cross into the adapter; claimed
            # labels/devices/payload bytes are
            # stripped or ignored — the adapter
            # re-validates descriptors only.
            status, result = adapter.set_outbox(
                payload.get("action"),
                payload.get("client_id"),
                payload.get("item"))
            self._send_json(status, result)
            return
        if path == "/console/undelivered":
            # Only action + client_id + capped
            # words cross into the adapter;
            # claimed labels/devices/payload
            # bytes are stripped or ignored.
            status, result = adapter.set_undelivered(
                payload.get("action"),
                payload.get("client_id"),
                payload.get("item"))
            self._send_json(status, result)
            return
        if path == "/console/transcript/react":
            entry_id = payload.get("id")
            if not isinstance(entry_id, str) or \
                    not _ENTRY_ID_RE.match(entry_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_entry_id",
                    "error": "id must be a transcript entry id; "
                             "nothing was changed"})
                return
            emoji = payload.get("emoji")
            if not isinstance(emoji, str) or \
                    (emoji != "" and emoji not in _REACTION_EMOJIS):
                self._send_json(400, {
                    "ok": False, "code": "invalid_emoji",
                    "error": "emoji must be one of " +
                             " ".join(_REACTION_EMOJIS) +
                             " (or empty to clear); nothing "
                             "was changed"})
                return
            # Only id + emoji + the random device tag cross
            # into the adapter; claimed words/role/person/label
            # are ignored — the reaction is resolved against
            # the server transcript.
            status, result = adapter.set_reaction(
                entry_id, emoji,
                device=payload.get("device"))
            self._send_json(status, result)
            return
        if path in ("/console/transcript/edit",
                    "/console/transcript/delete"):
            entry_id = payload.get("id")
            if not isinstance(entry_id, str) or \
                    not _ENTRY_ID_RE.match(entry_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_entry_id",
                    "error": "id must be a transcript entry id; "
                             "nothing was changed"})
                return
            if path == "/console/transcript/delete":
                # Only id + the random device tag cross
                # into the adapter; claimed
                # names/labels are ignored.
                status, result = adapter.delete_transcript_entry(
                    entry_id,
                    device=payload.get("device"))
            else:
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip():
                    self._send_json(400, {
                        "ok": False, "code": "text_required",
                        "error": "edited text cannot be empty — "
                                 "delete the message instead; "
                                 "nothing was changed"})
                    return
                # Only id + text + the random device tag
                # cross into the adapter; claimed
                # names/labels are ignored.
                status, result = adapter.edit_transcript_entry(
                    entry_id, text,
                    device=payload.get("device"))
            self._send_json(status, result)
            return
        if path == "/console/transcript/import":
            entries = payload.get("entries")
            if not isinstance(entries, list) or \
                    len(entries) > _TRANSCRIPT_IMPORT_MAX:
                self._send_json(400, {
                    "ok": False, "code": "invalid_entries",
                    "error": "entries must be a list of at most "
                             f"{_TRANSCRIPT_IMPORT_MAX}"})
                return
            self._send_json(200, {"ok": True,
                                  **adapter.import_transcript(entries)})
            return
        text = str(payload.get("text", "") or "")
        # Offline-outbox exactly-once: the client mints a
        # client_id per send and retries with the same id when
        # the response is lost. A known id answers the original
        # entry without recording/delivering/storing again —
        # checked before quote resolution and attachment
        # decoding, so a retry is cheap and cannot half-send.
        client_id = payload.get("client_id")
        if client_id is not None and client_id != "":
            if not isinstance(client_id, str) or \
                    not _ENTRY_ID_RE.match(client_id):
                self._send_json(400, {
                    "ok": False, "code": "invalid_client_id",
                    "error": "client_id must be a send id; "
                             "nothing was sent"})
                return
            if adapter.outbox_cancelled(client_id):
                self._send_json(409, {
                    "ok": False,
                    "code": "outbox_cancelled",
                    "error": "that queued message "
                             "was cancelled on "
                             "another device — it "
                             "was not sent"})
                return
            duplicate = adapter.delivered_reply(client_id)
            if duplicate is not None:
                session_id = str(
                    payload.get("session_id", "") or "")
                if session_id and \
                        _SESSION_ID_RE.match(session_id):
                    adapter.note_session(
                        adapter.chat.key, session_id)
                self._send_json(200, duplicate)
                return
        else:
            client_id = ""
        session_id = str(payload.get("session_id", "") or "")
        if session_id and not _SESSION_ID_RE.match(session_id):
            self._send_json(400, {"ok": False,
                                  "error": "invalid session_id"})
            return
        # Reply-to quoting: the client sends only the transcript
        # entry id it is answering. Quoted words are never taken
        # from the client (a smuggled quoted_text/quote field is
        # ignored); the snapshot is resolved from the adapter's
        # own synced transcript before anything is stored, so an
        # unresolvable id refuses the whole message atomically —
        # attachments included — instead of half-sending.
        reply_to = payload.get("reply_to")
        quote: dict[str, Any] | None = None
        if reply_to is not None and reply_to != "":
            if not isinstance(reply_to, str) or \
                    not _ENTRY_ID_RE.match(reply_to):
                self._send_json(400, {
                    "ok": False, "code": "invalid_reply_to",
                    "error": "reply_to must be a transcript entry "
                             "id; nothing was sent"})
                return
            quote = adapter.resolve_quote(reply_to)
            if quote is not None and quote.get("deleted") is True:
                self._send_json(400, {
                    "ok": False, "code": "reply_target_deleted",
                    "error": "the message you are replying to "
                             "was deleted — cancel the reply "
                             "and resend; nothing was sent"})
                return
            if quote is None:
                self._send_json(400, {
                    "ok": False, "code": "reply_target_unknown",
                    "error": "the message you are replying to is "
                             "not in the synced transcript (it may "
                             "have been cleared or aged out) — "
                             "cancel the reply and resend; "
                             "nothing was sent"})
                return
        batch = _decode_attachments(payload)
        if len(batch) == 2:
            self._send_json(batch[0], batch[1])
            return
        decoded_list = batch[0]
        if not text.strip() and not decoded_list:
            self._send_json(400, {"ok": False,
                                  "code": "text_required",
                                  "error": "text is required"})
            return
        # Meta is built here, never taken from the client: a browser
        # cannot assert a person_id or any other identity claim. The
        # runtime recomputes identity from the operator seat
        # (web:console) and applies that person's settings.
        meta: dict[str, Any] = {"surface": "web-console"}
        if client_id:
            meta["web_client_id"] = client_id
        if session_id:
            meta["web_session_id"] = session_id
        if quote is not None:
            # Same inbound shape Telegram/WhatsApp replies take:
            # ChatMessage.reply_to names the target and the quoted
            # words ride meta (quoted_text / reply_to_text, phone
            # numbers redacted as on those platforms) with the
            # quoted author in reply_to_sender — resolved here
            # from the server transcript, never client-claimed.
            from .notification_ledger import redact_phones

            quoted_text = redact_phones(quote["text"])
            if quote.get("text_truncated") is True:
                # Devon sees the cut, not a silent tail loss.
                quoted_text += "…"
                meta["quoted_text_truncated"] = True
            meta["quoted_text"] = quoted_text
            meta["reply_to_text"] = quoted_text
            meta["reply_to_sender"] = {
                "id": quote["role"],
                "name": "Devon" if quote["role"] == "devon"
                        else "you",
            }
        media_refs: list[MediaRef] = []
        descriptors: list[dict[str, Any]] = []
        for position, (body, name, mime, kind, voice) in \
                enumerate(decoded_list):
            try:
                descriptor, stored_path = adapter.register_upload(
                    body, name=name, mime=mime, kind=kind,
                    caption=text if position == 0 else "")
            except OSError:
                # Atomic batch: files already stored for this
                # message are dropped again — nothing half-sent.
                for stored in descriptors:
                    adapter._drop_media_entry(stored["id"])
                self._send_json(503, {
                    "ok": False, "code": "upload_store_unavailable",
                    "error": "Devon could not store those "
                             "attachments; nothing was sent"})
                return
            if voice:
                descriptor["voice"] = True
            descriptors.append(descriptor)
            # Same inbound shape Telegram/WhatsApp media takes:
            # caption in text, bytes on local disk behind a
            # MediaRef, voice notes flagged for STT. The stored
            # path stays server-side; the browser only ever sees
            # the opaque descriptor id.
            media_refs.append(MediaRef(
                path=stored_path, mime=mime,
                kind="voice" if voice else kind, name=name,
                is_voice=voice, voice_note=voice))
        if descriptors:
            meta["web_attachment_id"] = descriptors[0]["id"]
            meta["web_attachment_ids"] = [
                d["id"] for d in descriptors]
        message = ChatMessage(
            chat=adapter.chat,
            incoming=True,
            text=text,
            sender="you",
            media=media_refs,
            reply_to=quote["id"] if quote is not None else "",
            message_id=f"web-{int(time.time() * 1000)}",
            meta=meta,
        )
        if session_id:
            # Register before delivery: the session cursor starts at
            # the current end of the log, so the reply this message
            # earns is always ahead of it, never replayed or missed.
            adapter.note_session(adapter.chat.key, session_id)
        # Record before delivery so the owner entry's seq precedes
        # every reply part it earns; the id/seq let the sending
        # browser tag its local copy for sync dedupe.
        entry_text = text
        if descriptors and not entry_text.strip():
            entry_text = " ".join(
                f"[{d['kind']}: {d['name']}]" for d in descriptors)
        entry = adapter.record_transcript(
            "you", entry_text, media=descriptors or None,
            quote=quote, device=payload.get("device"))
        # Remember before delivery: the recorded entry is the
        # delivery claim a retry dedupes against, and _deliver
        # isolates handler errors rather than raising here.
        adapter.remember_delivered(
            client_id, entry, descriptors, quote)
        adapter._deliver(adapter._handler, message)
        reply: dict[str, Any] = {"ok": True,
                                 "chat": message.chat.key,
                                 "entry_id": entry["id"],
                                 "seq": entry["seq"],
                                 "ts": entry["ts"]}
        if descriptors:
            reply["media"] = descriptors[0]
            reply["attachments"] = descriptors
        if quote is not None:
            reply["reply_to"] = quote["id"]
            reply["quote"] = quote
        self._send_json(200, reply)

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        refusal = self._query_token_refusal()
        if refusal is not None:
            self._send_json(403, refusal)
            return
        if path == "/health":
            self._send_json(200, {"ok": True, "platform": "web"})
            return
        if path in ("", "/console"):
            # The page carries no secret and no user data; the token
            # is entered into it and sent back as a header only.
            self._send_page()
            return
        if path == "/console/media-sw.js":
            # Secret-free worker script; the token reaches it only
            # via postMessage from the page and lives in worker
            # memory. Service-Worker-Allowed lets it control the
            # console page at /console (outside /console/).
            body = _MEDIA_SW_JS.encode()
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Service-Worker-Allowed", "/")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self._authorized():
            self._send_json(403, {"ok": False, "code": "bad_token",
                                  "error": "bad token: send the "
                                           "X-Console-Token header"})
            return
        adapter = self.adapter
        if path == "/console/media":
            query = urllib.parse.parse_qs(parsed.query)
            media_id = query.get("id", [""])[0]
            if not _MEDIA_ID_RE.match(media_id):
                self._send_json(400, {"ok": False,
                                      "error": "invalid media id",
                                      "code": "invalid_media_id"})
                return
            found = adapter.media_stream(media_id)
            if found is None:
                self._send_json(410, {
                    "ok": False, "code": "media_unavailable",
                    "error": "this media expired or is no longer "
                             "available"})
                return
            handle, total, mime, name, kind = found
            try:
                self._serve_media(handle, total, mime, name, kind)
            finally:
                handle.close()
            return
        if path == "/console/commands":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                limit = int(query.get("limit", ["8"])[0])
            except ValueError:
                self._send_json(400, {"ok": False,
                                      "code": "invalid_limit",
                                      "error": "limit must be an "
                                               "integer"})
                return
            try:
                payload = _command_suggestions(
                    query.get("q", [""])[0], limit)
            except ValueError:
                self._send_json(400, {
                    "ok": False, "code": "invalid_command_query",
                    "error": "q must be a command-name prefix "
                             "(letters, digits, _ or -)"})
                return
            self._send_json(200, {"ok": True, **payload})
            return
        if path == "/console/scheduled":
            self._send_json(200, {"ok": True,
                                  "scheduled":
                                  adapter.list_scheduled()})
            return
        if path == "/console/reminders":
            self._send_json(200, {"ok": True,
                                  "reminders":
                                  adapter.list_reminders()})
            return
        if path == "/console/transcript":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                after = int(query.get("after", ["0"])[0])
                limit = int(query.get("limit", ["200"])[0])
            except ValueError:
                self._send_json(400, {"ok": False,
                                      "code": "invalid_cursor",
                                      "error": "after/limit must be "
                                               "integers"})
                return
            if after < 0 or limit < 1:
                self._send_json(400, {"ok": False,
                                      "code": "invalid_cursor",
                                      "error": "after must be >= 0 and "
                                               "limit >= 1"})
                return
            self._send_json(200, {"ok": True, **adapter.transcript(
                after=after, limit=min(limit, 200))})
            return
        self._serve_parts_typing(parsed, path)

    def _serve_media(self, handle: Any, total: int, mime: str,
                     name: str, kind: str) -> None:
        """Stream one media reply (or its requested byte range).

        Reads from disk in bounded chunks and writes each chunk as
        it goes -- a 25 MB video is never held whole in memory, and
        a Range request seeks instead of slicing a loaded body.
        Malformed or unsatisfiable ranges answer an honest 416
        with ``Content-Range: bytes */total``.
        """
        if True:
            start, end, status = 0, total - 1, 200
            range_header = self.headers.get("Range", "")
            if range_header:
                match = re.match(r"^bytes=(\d*)-(\d*)$",
                                 range_header.strip())
                if not match or not (match.group(1)
                                     or match.group(2)) or \
                        (not match.group(1)
                         and int(match.group(2)) == 0):
                    self.send_response(416)
                    self.send_header(
                        "Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Accept-Ranges", "bytes")
                    self.end_headers()
                    return
                if match and (match.group(1) or match.group(2)):
                    if match.group(1):
                        start = int(match.group(1))
                        end = (int(match.group(2))
                               if match.group(2) else total - 1)
                    else:  # suffix range: last N bytes
                        start = max(0, total - int(match.group(2)))
                    if start > end or start >= total:
                        self.send_response(416)
                        self.send_header(
                            "Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    end = min(end, total - 1)
                    status = 206
            length = max(0, end - start + 1) if total else 0
            disposition = ("inline" if kind in ("image", "audio",
                                                "video")
                           or mime == "application/pdf"
                           else "attachment")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            self.send_header(
                "Content-Disposition",
                f'{disposition}; filename="{name}"')
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header(
                    "Content-Range",
                    f"bytes {start}-{end}/{total}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
            return

    def _serve_parts_typing(self, parsed: Any, path: str) -> None:
        adapter = self.adapter
        if path in ("/console/parts", "/console/typing"):
            query = urllib.parse.parse_qs(parsed.query)
            session_id = query.get("session_id", [""])[0]
            if session_id and not _SESSION_ID_RE.match(session_id):
                self._send_json(400, {"ok": False,
                                      "error": "invalid session_id"})
                return
            if path == "/console/parts":
                parts, dropped, entry_ids, entry_seqs, \
                    entry_ts = adapter.drain_parts_tagged(
                        adapter.chat.key, session_id)
                self._send_json(200, {
                    "ok": True, "parts": parts, "dropped": dropped,
                    "entry_ids": entry_ids,
                    "entry_seqs": entry_seqs,
                    "entry_ts": entry_ts})
            else:
                self._send_json(200, {"ok": True, "typing":
                                      adapter.typing_active(
                                          adapter.chat.key, session_id)})
        else:
            self._send_json(404, {"ok": False})


class WebAdapter(ChatAdapter):
    name = "web"
    supported_kinds = (ChatKind.DM,)

    def __init__(
        self,
        *,
        chat_id: str = "console",
        title: str = "Web Console",
        peer: str = "you",
        host: str = "127.0.0.1",
        port: int = 8791,
        token: str = "",
        media_dir: str = "",
        transcript_dir: str = "",
    ) -> None:
        super().__init__()
        # chat_id "console" matters: PartnerRuntime._is_operator() treats
        # every "*:console" chat as the owner's, so slash commands work.
        self.chat = ChatRef(platform="web", chat_id=chat_id,
                            kind=ChatKind.DM, title=title, peer=peer)
        self.host = host
        self.port = port
        self.token = token
        #: Directory for the persisted media store (bytes + index).
        #: Empty = in-memory registry only (direct construction,
        #: tests); the adapter factory wires Devon's data home so
        #: media ids survive a bot restart inside their TTL.
        self.media_dir = str(media_dir or "")
        #: Directory for the synced transcript file. Empty falls
        #: back to the media store directory; both empty keeps the
        #: transcript in-process only (direct construction, tests).
        #: The factory wires Devon's data home so the conversation
        #: survives a bot restart and syncs across devices.
        self.transcript_dir = str(transcript_dir or "") or self.media_dir
        self._transcript_error = ""
        self._transcript: list[dict[str, Any]] = []
        #: Edit/delete updates past a client's cursor:
        #: [{seq, kind, entry}] — entry keeps its original seq
        #: (order), the update seq is what sync cursors advance
        #: past, so already-synced devices still honour changes.
        self._transcript_updates: list[dict[str, Any]] = []
        #: Pinned entry records [{id, seq, pinned_ts}], ids
        #: only — snapshots rebuild from current entries on
        #: every sync, so pins never carry stale words.
        self._pins: list[dict[str, Any]] = []
        #: Saved entry records [{id, seq, saved_ts}], ids
        #: only — snapshots rebuild from current entries on
        #: every sync, newest saved first, so saved messages
        #: never carry stale words.
        self._saved: list[dict[str, Any]] = []
        #: Favourite-place records [{hash,
        #: pinned_ts}], most recently pinned first,
        #: canonical hashes only — labels rebuild
        #: per device, so no claimed words sync.
        self._favourites: list[dict[str, Any]] = []
        #: Recent-place records [{hash,
        #: visited_ts}], most recently visited
        #: first, canonical hashes only — labels
        #: rebuild per device, so no claimed
        #: words sync.
        self._recents: list[dict[str, Any]] = []
        #: Current-place record {hash, device,
        #: ts} or None while unset: where the
        #: owner currently is, canonical
        #: search-free hash only, so another
        #: device can show it as Elsewhere.
        self._current_place: \
            dict[str, Any] | None = None
        #: Presence registry [{device, ui,
        #: last_seen}]: random per-browser tag
        #: + whitelisted UI kind + server
        #: heartbeat time only, so every
        #: device shows online / last seen
        #: without a name or address riding.
        self._presence: list[dict[str, Any]] = []
        #: Ephemeral owner-typing rows; never
        #: persisted, expires in seconds.
        self._owner_typing: list[dict[str, Any]] = []
        #: Ephemeral owner-recording rows;
        #: never persisted, expires in seconds.
        self._owner_recording: list[dict[str, Any]] = []
        #: Ephemeral owner-dictating rows;
        #: never persisted, expires in seconds.
        self._owner_dictating: list[dict[str, Any]] = []
        #: Recent-emoji records [{emoji,
        #: picked_ts}], most recently picked
        #: first, catalog emoji only — names
        #: rebuild per device from the catalog.
        self._emoji_recents: list[dict[str, Any]] = []
        #: Synced theme/text-size/audio-speed
        #: choice, or None while unset — unset
        #: is distinct from explicit defaults,
        #: so a browser that never chose cannot
        #: overwrite another device's choices.
        self._preferences: dict[str, Any] | None = None
        #: Synced notification want, or None
        #: while unset — unset is distinct from
        #: an explicit off, so a browser that
        #: never chose cannot turn another
        #: device off. Permission never syncs.
        self._notify_want: bool | None = None
        #: Synced read seq (newest entry the
        #: owner has seen on any device), or
        #: None while unset. Only ever moves
        #: forward; seq keeps climbing across
        #: clear-everywhere, so keeping it
        #: there can never wrongly read a new
        #: message.
        self._read_seq: int | None = None
        #: Synced composer draft {rev, draft}:
        #: rev 0 + null draft while unset, so a
        #: browser that never typed cannot clear
        #: another device's half-written message.
        #: Edits land only on their base rev.
        self._composer_draft: dict[str, Any] = {
            "rev": 0, "draft": None}
        #: Synced queued-send previews
        #: [{client_id, preview, attempts,
        #: queued_ts, reply, attachments?}] —
        #: descriptors only, never payload
        #: bytes; the send retries only from
        #: the browser that queued it.
        self._outbox_items: list[dict[str, Any]] = []
        #: Cancel tombstones [client_id]: a
        #: send cancelled from another device
        #: is refused at message intake, so a
        #: late retry cannot deliver it.
        self._outbox_cancelled: list[str] = []
        #: Synced failed-send records
        #: [{client_id, text, truncated, ts,
        #: reply, quote_id?, attachments?}] —
        #: capped words + descriptors only,
        #: so another device can resend or
        #: dismiss a send that never reached
        #: Devon.
        self._undelivered_items: list[dict[str, Any]] = []
        #: Resolve tombstones [client_id]: a
        #: failed send dismissed/resent on
        #: another device cannot be
        #: resurrected by a stale browser.
        self._undelivered_resolved: list[str] = []
        #: Owner-seat reaction records [{id, seq, emoji,
        #: reacted_ts}], at most one per entry — they ride
        #: every sync like pins, so no cursor can miss them.
        self._reactions: list[dict[str, Any]] = []
        #: Delivered-send dedupe records [{client_id, entry_id,
        #: seq, ts, attachments?, quote?}] for exactly-once
        #: offline-outbox retries; bounded, persisted with the
        #: transcript, descriptors only (never bytes/paths).
        self._delivered: list[dict[str, Any]] = []
        #: Pending scheduled sends [{id, text, send_at,
        #: created_ts, quote?}] held server-side until due,
        #: persisted beside the transcript so a restart
        #: neither loses nor duplicates them.
        self._scheduled: list[dict[str, Any]] = []
        self._scheduled_firing: set[str] = set()
        self._scheduled_stop = threading.Event()
        self._scheduled_error = ""
        #: Pending reminders [{reminder_id, id, seq,
        #: remind_at, created_ts}] held server-side as ids
        #: + times only, persisted beside the transcript so
        #: a restart neither loses nor duplicates them.
        self._reminders: list[dict[str, Any]] = []
        self._reminders_firing: set[str] = set()
        self._reminders_error = ""
        self._transcript_seq = 0
        self._transcript_epoch = 0
        self._media_store_error = ""
        self._server: ThreadingHTTPServer | None = None
        self._handler: IncomingHandler | None = None
        #: Bounded reply log per chat key: (sequence, part,
        #: transcript entry id, transcript seq) oldest first.
        #: Sessions drain from their own cursor into this log, so
        #: concurrent tabs cannot steal parts from each other; the
        #: entry tags let a browser dedupe live parts against the
        #: synced transcript instead of rendering them twice.
        self._parts_log: dict[str, list[tuple[int, Any, str, int]]] = {}
        #: Opaque media id -> fetchable reply bytes metadata. The
        #: server path lives only here, never in a part or response.
        self._media: dict[str, dict[str, Any]] = {}
        #: Media ids whose last retained entry was deleted,
        #: cleared or trimmed before their bytes were loaded
        #: (e.g. a load-time trim runs before the media store
        #: loads): dropped on the next store load instead of
        #: resurrecting. Bounded; ids only.
        self._media_drop_pending: list[str] = []
        self._parts_seq: dict[str, int] = {}
        #: (chat key, session id) -> {"cursor": last delivered seq,
        #: "seen": last activity}. Session id "" is the legacy shared
        #: cursor for clients that send none.
        self._sessions: dict[tuple[str, str], dict[str, float]] = {}
        self._lock = threading.Lock()
        if self.transcript_dir:
            with self._lock:
                self._load_transcript_locked()
                self._load_scheduled_locked()
                self._load_reminders_locked()
        if self.media_dir:
            with self._lock:
                self._load_media_store_locked(sweep_orphans=True)
        self._last_send: dict[str, float] = {}
        #: Typing indicator state per chat key: unix timestamp until which
        #: "she is typing…" should render. The browser poll loop reads it
        #: via :meth:`typing_active`; ``typing()`` sets it for the full
        #: requested (length-scaled) window.
        self._typing_until: dict[str, float] = {}

    # ── lifecycle ────────────────────────────────────────────────────────────

    def run(self, handler: IncomingHandler) -> None:
        # The console server, in-process: the API server is a separate
        # process with no runtime handle, so the bot process itself must
        # serve the console — the webhook adapter's proven shape.
        self._handler = handler
        console_handler = type("_BoundConsoleHandler", (_ConsoleHandler,),
                               {"adapter": self})
        self._server = ThreadingHTTPServer((self.host, self.port),
                                           console_handler)
        self.port = self._server.server_address[1]
        if not self.token:
            _log.warning(
                "web console listening on %s:%d with NO token configured; "
                "requests resolve to localhost only — set "
                "chat.web_console_token to require one", self.host, self.port)
        _log.info("web console adapter listening on %s:%d", self.host, self.port)
        # Scheduled sends fire from this thread through the
        # same intake as a typed message; overdue items
        # (bot was down at their time) fire late on the
        # first tick, labelled with their lateness.
        self._scheduled_stop.clear()
        threading.Thread(target=self._scheduled_loop,
                         daemon=True,
                         name="web-scheduled-send").start()
        self._server.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        self._scheduled_stop.set()
        super().stop()
        server, self._server = self._server, None
        if server is None:
            return

        def _close() -> None:
            server.shutdown()
            server.server_close()

        threading.Thread(target=_close, daemon=True).start()

    # ── sending (reply capture) ──────────────────────────────────────────────

    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False,
             origin_command: str | None = None,
             output_kind: str | None = None,
             output_meta: dict | None = None) -> SendResult:
        # Buttons ride the captured text as action lines (the web
        # console renders no keyboard yet; dropping them lost
        # authored per-item actions). Undeclared buttons derive
        # by the owner chain.
        if buttons is None and origin_command:
            from .content_buttons import owner_buttons_for

            buttons = owner_buttons_for(
                text, origin_command, output_kind=output_kind,
                output_meta=output_meta)
            if not buttons:
                from .tgbot_buttons import mined_command_buttons

                buttons = mined_command_buttons(text)
        if buttons:
            from .numbered_actions import render_numbered

            text = render_numbered(text, buttons, chat.key)
        self._append_part(chat, text)
        self.stats["sent"] += 1
        return SendResult(ok=True, platform=self.name,
                          message_id=f"web-{int(time.time() * 1000)}")

    def _append_part(self, chat: ChatRef, part: Any) -> None:
        """One captured reply part (text string or media dict).

        Owner-seat parts also land in the synced transcript (media
        as its opaque descriptor only), so a device that was not
        polling still sees the reply on next sync.
        """
        entry_id, entry_seq, entry_ts = "", 0, 0.0
        if chat.key == self.chat.key:
            if isinstance(part, dict) and part.get("kind") == "media":
                descriptor = _clean_media_descriptor(
                    part.get("media") or {})
                caption = str((part.get("media") or {}).get(
                    "caption") or "")
                kind = (descriptor or {}).get("kind", "document")
                name = (descriptor or {}).get("name", "file")
                entry = self.record_transcript(
                    "devon",
                    (caption + " " if caption else "")
                    + f"[{kind}: {name}]",
                    media=descriptor)
            else:
                entry = self.record_transcript("devon", str(part))
            entry_id, entry_seq = entry["id"], int(entry["seq"])
            entry_ts = float(entry["ts"])
        with self._lock:
            seq = self._parts_seq.get(chat.key, 0) + 1
            self._parts_seq[chat.key] = seq
            log = self._parts_log.setdefault(chat.key, [])
            log.append((seq, part, entry_id, entry_seq,
                        entry_ts))
            if _MAX_PARTS_RETAINED and len(log) > _MAX_PARTS_RETAINED:
                del log[:len(log) - _MAX_PARTS_RETAINED]
            self._last_send[chat.key] = time.time()

    def _session_locked(self, key: str, session_id: str,
                        now: float) -> dict[str, float]:
        """The session's cursor entry, registering it if new.

        Caller holds the lock. A named session starts at the current
        end of the log (a fresh tab gets no replay; its POST registers
        it before the reply exists). The legacy "" session starts at
        the beginning, preserving the old drain-everything-pending
        shape for clients that send no session id. Idle sessions past
        the TTL expire and the registry is capped, evicting the least
        recently seen — bounded memory however many tabs come and go.
        """
        if _SESSION_TTL_SECONDS:
            stale = [k for k, v in self._sessions.items()
                     if now - v["seen"] > _SESSION_TTL_SECONDS]
            for k in stale:
                del self._sessions[k]
        entry = self._sessions.get((key, session_id))
        if entry is None:
            cursor = 0 if not session_id else self._parts_seq.get(key, 0)
            entry = {"cursor": float(cursor), "seen": now}
            self._sessions[(key, session_id)] = entry
            if _MAX_SESSIONS and len(self._sessions) > _MAX_SESSIONS:
                oldest = sorted(
                    self._sessions.items(), key=lambda kv: kv[1]["seen"])
                for k, _v in oldest[:len(self._sessions) - _MAX_SESSIONS]:
                    if k != (key, session_id):
                        del self._sessions[k]
        else:
            entry["seen"] = now
        return entry

    def note_session(self, key: str, session_id: str) -> None:
        """Register/refresh a browser session without draining."""
        if not session_id:
            return
        with self._lock:
            self._session_locked(key, session_id, time.time())

    def drain_parts(self, key: str,
                    session_id: str = "") -> tuple[list[Any], int]:
        """Parts past this session's cursor, plus how many expired."""
        parts, dropped, _ids, _seqs, _ts = \
            self.drain_parts_tagged(
            key, session_id)
        return parts, dropped

    def drain_parts_tagged(
            self, key: str, session_id: str = "",
    ) -> tuple[list[Any], int, list[str], list[int],
               list[float]]:
        """Drain with each part's synced-transcript id/seq/ts.

        Each session advances only its own cursor: two tabs polling
        the same chat both receive every part exactly once.
        ``dropped`` counts parts trimmed from the bounded log before
        this session read them — reported, never silently lost (and
        recoverable from the synced transcript, which retains its
        own bounded window). The tags let the browser merge live
        parts with synced history by id, never twice.
        """
        with self._lock:
            entry = self._session_locked(key, session_id, time.time())
            cursor = int(entry["cursor"])
            log = self._parts_log.get(key, [])
            fresh = [item for item in log if item[0] > cursor]
            # Every seq past the cursor that is no longer in
            # the log was dropped before this session read
            # it — trimmed from the bounded log or purged
            # with its aged-out transcript entry.
            dropped = max(
                0, self._parts_seq.get(key, 0) - cursor
                - len(fresh))
            entry["cursor"] = float(self._parts_seq.get(key, 0))
            return ([item[1] for item in fresh], dropped,
                    [item[2] for item in fresh],
                    [item[3] for item in fresh],
                    [item[4] for item in fresh])

    def take_parts(self, key: str, session_id: str = "") -> list[Any]:
        """Drain captured reply parts for one session (oldest first)."""
        return self.drain_parts(key, session_id)[0]

    def pending_parts(self, key: str,
                      session_id: str = "") -> list[Any]:
        """Peek at what this session would drain, without advancing."""
        with self._lock:
            entry = self._sessions.get((key, session_id))
            if entry is None:
                # Unregistered named session would start at the end;
                # legacy would start at the beginning. Peek must not
                # register (it would pin a cursor nobody owns).
                if session_id:
                    return []
                cursor = 0
            else:
                cursor = int(entry["cursor"])
            return [item[1] for item in self._parts_log.get(key, [])
                    if item[0] > cursor]

    def last_send_age(self, key: str) -> float | None:
        """Seconds since the last reply part for this chat (None = never)."""
        with self._lock:
            ts = self._last_send.get(key)
            return None if ts is None else time.time() - ts

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        # The web console has no push channel for a typing event — the
        # browser renders "typing…" from the poll loop, which reads
        # typing_active(key). Record the full length-scaled window so the
        # indicator, when the frontend consumes it, lasts as long as the
        # message takes to type.
        if seconds <= 0:
            return False
        with self._lock:
            self._typing_until[chat.key] = time.time() + float(seconds)
        return True

    def typing_active(self, key: str, session_id: str = "") -> bool:
        """True while a typing indicator should render for this chat.

        Consumed by the web console's poll loop. Typing is
        conversation-level (the runtime's typing signal carries no
        session), so every tab of the operator seat sees it; passing
        a session id only keeps that session's cursor registration
        alive while the tab is open. False when no typing window is
        open or it has expired.
        """
        now = time.time()
        with self._lock:
            if session_id:
                self._session_locked(key, session_id, now)
            until = self._typing_until.get(key, 0.0)
        return now < until

    # ── synced transcript ───────────────────────────────────────────────────
    #
    # The owner-seat conversation, recorded server-side: owner
    # messages at POST /console/message, reply parts at capture.
    # Entries {id, seq, role, text, media?, ts} merge into any
    # browser by id; seq is monotonic across clears (epoch bumps
    # instead), so a stale cursor can never alias new entries.
    # Persisted as one atomic JSON file in ``transcript_dir``
    # (0o700/0o600, no credential or server path inside — media is
    # the opaque descriptor only). A corrupt file quarantines and
    # starts empty; an unwritable store degrades to in-process,
    # named in health. One bot process owns the store, like the
    # media registry.

    def _transcript_path(self) -> str:
        return os.path.join(self.transcript_dir, "transcript.json")

    def _purge_parts_locked(
            self, entry_ids: Any, *,
            advance_cursors: bool = False) -> None:
        """Drop owner reply parts for removed entries. Lock held.

        The parts log is its own copy of every Devon reply: a
        tab that registered before the reply and has not yet
        polled (or a legacy no-session drain) would otherwise
        still receive words/media descriptors whose transcript
        entry was cleared everywhere or trimmed past the
        retained window, resurrecting them locally. Only
        owner-chat parts tagged with a removed entry id go;
        non-owner chat parts are untouched. A clear advances
        owner session cursors past the purged seqs so no false
        "expired" notice fires for words the owner removed;
        a trim leaves cursors, so purged parts count as
        dropped honestly on the next drain.
        """
        ids = {str(i) for i in entry_ids if i}
        if ids:
            log = self._parts_log.get(self.chat.key, [])
            if log:
                self._parts_log[self.chat.key] = [
                    item for item in log
                    if item[2] not in ids]
        if advance_cursors:
            seq = float(self._parts_seq.get(
                self.chat.key, 0))
            for (key, _session), entry in \
                    self._sessions.items():
                if key == self.chat.key and \
                        entry["cursor"] < seq:
                    entry["cursor"] = seq

    @staticmethod
    def _entry_media_ids(
            entry: dict[str, Any]) -> list[str]:
        """Descriptor ids one transcript entry references."""
        ids: list[str] = []
        attachments = entry.get("attachments")
        if isinstance(attachments, list):
            for descriptor in attachments:
                if isinstance(descriptor, dict):
                    media_id = str(descriptor.get("id") or "")
                    if _DESCRIPTOR_ID_RE.match(media_id) and \
                            media_id not in ids:
                        ids.append(media_id)
        media = entry.get("media")
        if isinstance(media, dict):
            media_id = str(media.get("id") or "")
            if _DESCRIPTOR_ID_RE.match(media_id) and \
                    media_id not in ids:
                ids.append(media_id)
        return ids

    def _drop_unreferenced_media_locked(
            self, candidates: list[str]) -> None:
        """Drop media no retained entry references. Lock held.

        Deleting a media message, clearing everywhere, or
        trimming past the retained window removes the
        descriptor from every record; the bytes must go too,
        or a deleted photo stays fetchable by id until the
        TTL on any device that saw the descriptor. Only ids
        a removed entry referenced are candidates, so
        in-flight uploads and non-owner parts are untouched;
        a descriptor another retained entry still references
        stays fetchable. Ids whose bytes are not loaded yet
        (a load-time trim runs before the media store loads)
        pend for the next store load instead of resurrecting.
        """
        if not candidates:
            return
        retained: set[str] = set()
        for entry in self._transcript:
            if entry.get("deleted") is not True:
                retained.update(self._entry_media_ids(entry))
        dropped_stored = False
        for media_id in candidates:
            if media_id in retained:
                continue
            if media_id in self._media:
                dropped_stored = self._drop_media_locked(
                    media_id) or dropped_stored
            elif media_id not in self._media_drop_pending:
                self._media_drop_pending.append(media_id)
                del self._media_drop_pending[:-1024]
        if dropped_stored:
            self._persist_media_index_locked()

    def _trim_transcript_locked(self) -> None:
        """Enforce entry/byte bounds, oldest first. Lock held."""
        trimmed_media: list[str] = []
        trimmed_ids: list[str] = []
        if _TRANSCRIPT_MAX_ENTRIES and \
                len(self._transcript) > _TRANSCRIPT_MAX_ENTRIES:
            cut = len(self._transcript) - \
                _TRANSCRIPT_MAX_ENTRIES
            for entry in self._transcript[:cut]:
                trimmed_media.extend(
                    self._entry_media_ids(entry))
                trimmed_ids.append(str(entry.get("id") or ""))
            del self._transcript[:cut]
        if _TRANSCRIPT_MAX_BYTES:
            while self._transcript and len(json.dumps(
                    self._transcript).encode()) > \
                    _TRANSCRIPT_MAX_BYTES:
                gone = self._transcript.pop(0)
                trimmed_media.extend(
                    self._entry_media_ids(gone))
                trimmed_ids.append(str(gone.get("id") or ""))
        # Updates for trimmed entries (and past the update cap)
        # go too — a device that far behind gets `truncated`
        # honesty from transcript(), not a partial replay.
        retained = {e["id"] for e in self._transcript}
        self._transcript_updates = [
            u for u in self._transcript_updates
            if u["entry"]["id"] in retained]
        cap = _TRANSCRIPT_MAX_ENTRIES or 500
        if len(self._transcript_updates) > cap:
            del self._transcript_updates[
                :len(self._transcript_updates) - cap]
        # Dedupe copies of trimmed entries go wordless too:
        # a quote/descriptor copy must not outlive the entry
        # it was copied from.
        self._rebuild_delivered_locked()
        # Media bytes of trimmed entries go too, unless a
        # retained entry still references the descriptor.
        self._drop_unreferenced_media_locked(trimmed_media)
        # Reply parts of trimmed entries go too: a lagging
        # tab must not drain aged-out words the retained
        # window no longer holds (counted dropped honestly).
        self._purge_parts_locked(trimmed_ids)

    def _persist_transcript_locked(self) -> None:
        """Write the transcript atomically. Lock held.

        Failure degrades to in-process sync (logged, surfaced in
        health); it never breaks a send already captured.
        """
        if not self.transcript_dir:
            return
        payload = json.dumps({
            "version": 1, "seq": self._transcript_seq,
            "epoch": self._transcript_epoch,
            "entries": self._transcript,
            "updates": self._transcript_updates,
            "pins": self._pins,
            "saved": self._saved,
            "favourites": self._favourites,
            "recents": self._recents,
            "current_place": self._current_place,
            "presence": self._presence,
            "emoji_recents": self._emoji_recents,
            "preferences": self._preferences,
            "notify_want": self._notify_want,
            "read_seq": self._read_seq,
            "composer_draft": self._composer_draft,
            "outbox_items": self._outbox_items,
            "outbox_cancelled": self._outbox_cancelled,
            "undelivered_items": self._undelivered_items,
            "undelivered_resolved":
                self._undelivered_resolved,
            "reactions": self._reactions,
            "delivered": self._delivered,
        }, sort_keys=True).encode()
        try:
            os.makedirs(self.transcript_dir, mode=0o700, exist_ok=True)
            try:
                os.chmod(self.transcript_dir, 0o700)
            except OSError:
                pass
            self._atomic_write(self._transcript_path(), payload)
            self._transcript_error = ""
        except OSError as exc:
            self._transcript_error = type(exc).__name__
            _log.warning("web transcript write failed (%s); sync "
                         "stays in-process only", type(exc).__name__)

    def _load_transcript_locked(self) -> None:
        """Load + re-validate the persisted transcript. Lock held."""
        if not self.transcript_dir:
            return
        try:
            with open(self._transcript_path(), "rb") as handle:
                raw = handle.read(4_000_001)
        except FileNotFoundError:
            return
        except OSError as exc:
            self._transcript_error = type(exc).__name__
            _log.warning("web transcript unreadable (%s); starting "
                         "empty", type(exc).__name__)
            return
        try:
            parsed = json.loads(raw)
            if (not isinstance(parsed, dict)
                    or parsed.get("version") != 1
                    or not isinstance(parsed.get("entries"), list)):
                raise ValueError("bad transcript shape")
            seq = int(parsed.get("seq") or 0)
            epoch = int(parsed.get("epoch") or 0)
        except (ValueError, TypeError):
            self._transcript_error = "corrupt_transcript"
            _log.warning("web transcript corrupt; quarantining it "
                         "and starting empty")
            try:
                os.replace(self._transcript_path(),
                           f"{self._transcript_path()}.corrupt-"
                           f"{int(time.time())}")
            except OSError:
                pass
            return
        seen_ids: set[str] = set()
        entries: list[dict[str, Any]] = []
        for raw_entry in parsed["entries"]:
            entry = _clean_transcript_entry(
                raw_entry, allow_deleted=True)
            if entry is None or not entry.get("id") \
                    or entry["id"] in seen_ids:
                continue
            try:
                entry_seq = int(raw_entry.get("seq"))
                ts = float(raw_entry.get("ts") or 0)
            except (TypeError, ValueError, AttributeError,
                        OverflowError):
                continue
            if entry_seq <= 0 or \
                    entry_seq > 9007199254740991:
                continue
            entry["seq"] = entry_seq
            entry["ts"] = (
                ts if 0 <= ts < 4102444800 else 0.0)
            seen_ids.add(entry["id"])
            entries.append(entry)
        entries.sort(key=lambda e: int(e["seq"]))
        self._transcript = entries
        updates: list[dict[str, Any]] = []
        raw_updates = parsed.get("updates")
        if isinstance(raw_updates, list):
            for raw_update in raw_updates:
                if not isinstance(raw_update, dict):
                    continue
                kind = str(raw_update.get("kind") or "")
                if kind not in ("edit", "delete"):
                    continue
                cleaned = _clean_transcript_entry(
                    raw_update.get("entry"), allow_deleted=True)
                if cleaned is None or not cleaned.get("id"):
                    continue
                try:
                    useq = int(raw_update.get("seq"))
                    entry_seq = int(
                        raw_update["entry"].get("seq"))
                    ts = float(
                        raw_update["entry"].get("ts") or 0)
                except (TypeError, ValueError, AttributeError,
                        OverflowError):
                    continue
                if useq <= 0 or entry_seq <= 0 or \
                        useq > 9007199254740991 or \
                        entry_seq > 9007199254740991:
                    continue
                cleaned["seq"] = entry_seq
                cleaned["ts"] = (
                    ts if 0 <= ts < 4102444800 else 0.0)
                updates.append({"seq": useq, "kind": kind,
                                "entry": cleaned})
        updates.sort(key=lambda u: int(u["seq"]))
        self._transcript_updates = updates
        pins: list[dict[str, Any]] = []
        raw_pins = parsed.get("pins")
        if isinstance(raw_pins, list):
            seen_pins: set[str] = set()
            for raw_pin in raw_pins:
                if not isinstance(raw_pin, dict):
                    continue
                pin_id = str(raw_pin.get("id") or "")
                if not _ENTRY_ID_RE.match(pin_id) or \
                        pin_id in seen_pins:
                    continue
                try:
                    pin_seq = int(raw_pin.get("seq") or 0)
                    pinned_ts = float(
                        raw_pin.get("pinned_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_pins.add(pin_id)
                pin_record: dict[str, Any] = {
                    "id": pin_id,
                    "seq": max(0, pin_seq),
                    "pinned_ts": pinned_ts}
                pin_device = raw_pin.get("device")
                if isinstance(pin_device, str) and \
                        _PLACE_DEVICE_RE.match(pin_device):
                    pin_record["device"] = pin_device
                pins.append(pin_record)
        self._pins = pins[:_MAX_PINS or 20]
        saved: list[dict[str, Any]] = []
        raw_saved = parsed.get("saved")
        if isinstance(raw_saved, list):
            seen_saved: set[str] = set()
            for raw_item in raw_saved:
                if not isinstance(raw_item, dict):
                    continue
                saved_id = str(raw_item.get("id") or "")
                if not _ENTRY_ID_RE.match(saved_id) or \
                        saved_id in seen_saved:
                    continue
                try:
                    saved_seq = int(raw_item.get("seq") or 0)
                    saved_ts = float(
                        raw_item.get("saved_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_saved.add(saved_id)
                saved_record: dict[str, Any] = {
                    "id": saved_id,
                    "seq": max(0, saved_seq),
                    "saved_ts": saved_ts}
                saved_device = raw_item.get("device")
                if isinstance(saved_device, str) and \
                        _PLACE_DEVICE_RE.match(saved_device):
                    saved_record["device"] = saved_device
                saved.append(saved_record)
        self._saved = saved[-(_MAX_SAVED or 200):]
        favourites: list[dict[str, Any]] = []
        raw_favourites = parsed.get("favourites")
        if isinstance(raw_favourites, list):
            seen_favourites: set[str] = set()
            for raw_item in raw_favourites:
                if not isinstance(raw_item, dict):
                    continue
                fav_hash = _clean_favourite_hash(
                    raw_item.get("hash"))
                if not fav_hash or \
                        fav_hash in seen_favourites:
                    continue
                try:
                    pinned_ts = float(
                        raw_item.get("pinned_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_favourites.add(fav_hash)
                favourites.append({
                    "hash": fav_hash,
                    "pinned_ts": pinned_ts})
        self._favourites = favourites[
            :_MAX_FAVOURITES or 12]
        recents: list[dict[str, Any]] = []
        raw_recents = parsed.get("recents")
        if isinstance(raw_recents, list):
            seen_recents: set[str] = set()
            for raw_item in raw_recents:
                if not isinstance(raw_item, dict):
                    continue
                recent_hash = _clean_favourite_hash(
                    raw_item.get("hash"))
                if not recent_hash or \
                        recent_hash in seen_recents:
                    continue
                try:
                    visited_ts = float(
                        raw_item.get("visited_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_recents.add(recent_hash)
                recents.append({
                    "hash": recent_hash,
                    "visited_ts": visited_ts})
        self._recents = recents[:_MAX_RECENTS or 8]
        self._current_place = \
            _clean_current_place(
                parsed.get("current_place"))
        self._presence = _clean_presence(
            parsed.get("presence"),
            now=time.time())
        emoji_recents: list[dict[str, Any]] = []
        raw_emoji = parsed.get("emoji_recents")
        if isinstance(raw_emoji, list):
            seen_emoji: set[str] = set()
            for raw_item in raw_emoji:
                if not isinstance(raw_item, dict):
                    continue
                emoji = _clean_emoji_recent(
                    raw_item.get("emoji"))
                if not emoji or emoji in seen_emoji:
                    continue
                try:
                    picked_ts = float(
                        raw_item.get("picked_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_emoji.add(emoji)
                emoji_recents.append({
                    "emoji": emoji,
                    "picked_ts": picked_ts})
        self._emoji_recents = emoji_recents[
            :_MAX_EMOJI_RECENTS or 16]
        self._preferences = _clean_preferences(
            parsed.get("preferences"))
        raw_notify = parsed.get("notify_want")
        self._notify_want = (
            raw_notify if isinstance(
                raw_notify, bool) else None)
        self._read_seq = _clean_read_seq(
            parsed.get("read_seq"))
        self._composer_draft = \
            _clean_composer_draft(
                parsed.get("composer_draft"))
        self._outbox_items = _clean_synced_outbox(
            parsed.get("outbox_items"))
        self._outbox_cancelled = \
            _clean_outbox_cancelled(
                parsed.get("outbox_cancelled"))
        self._undelivered_items = \
            _clean_synced_undelivered(
                parsed.get("undelivered_items"))
        self._undelivered_resolved = \
            _clean_outbox_cancelled(
                parsed.get("undelivered_resolved"))
        reactions: list[dict[str, Any]] = []
        raw_reactions = parsed.get("reactions")
        if isinstance(raw_reactions, list):
            seen_reactions: set[str] = set()
            for raw_reaction in raw_reactions:
                if not isinstance(raw_reaction, dict):
                    continue
                react_id = str(raw_reaction.get("id") or "")
                emoji = raw_reaction.get("emoji")
                if not _ENTRY_ID_RE.match(react_id) or \
                        react_id in seen_reactions or \
                        emoji not in _REACTION_EMOJIS:
                    continue
                try:
                    react_seq = int(raw_reaction.get("seq") or 0)
                    reacted_ts = float(
                        raw_reaction.get("reacted_ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_reactions.add(react_id)
                reaction_record: dict[str, Any] = {
                    "id": react_id, "seq": max(0, react_seq),
                    "emoji": emoji, "reacted_ts": reacted_ts}
                react_device = raw_reaction.get("device")
                if isinstance(react_device, str) and \
                        _PLACE_DEVICE_RE.match(react_device):
                    reaction_record["device"] = react_device
                reactions.append(reaction_record)
        self._reactions = reactions[:_MAX_REACTIONS or 500]
        delivered: list[dict[str, Any]] = []
        raw_delivered = parsed.get("delivered")
        if isinstance(raw_delivered, list):
            seen_delivered: set[str] = set()
            for raw_rec in raw_delivered:
                if not isinstance(raw_rec, dict):
                    continue
                cid = str(raw_rec.get("client_id") or "")
                entry_id = str(raw_rec.get("entry_id") or "")
                if not _ENTRY_ID_RE.match(cid) or \
                        cid in seen_delivered or \
                        not _ENTRY_ID_RE.match(entry_id):
                    continue
                try:
                    rec_seq = int(raw_rec.get("seq") or 0)
                    rec_ts = float(raw_rec.get("ts") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                seen_delivered.add(cid)
                rec: dict[str, Any] = {
                    "client_id": cid, "entry_id": entry_id,
                    "seq": max(0, rec_seq), "ts": rec_ts}
                atts = _clean_media_list(
                    raw_rec.get("attachments"))
                if atts:
                    rec["attachments"] = atts
                quote = _clean_quote(raw_rec.get("quote"))
                if quote is not None:
                    rec["quote"] = quote
                delivered.append(rec)
        self._delivered = delivered[-(_MAX_DEDUPE_IDS or 500):]
        self._transcript_seq = max(
            seq, entries[-1]["seq"] if entries else 0,
            updates[-1]["seq"] if updates else 0)
        self._transcript_epoch = max(0, epoch)
        self._trim_transcript_locked()

    def _rebuild_delivered_locked(self) -> bool:
        """Rewrite dedupe copies from the current entries.

        A delivered record froze its quote snapshot and
        attachment descriptors at delivery; the quoted entry
        (or the delivered entry itself) may since have been
        edited, deleted, cleared, or trimmed. Rebuild both
        copies from the retained transcript so an outbox
        retry never answers edited-out or deleted words or
        resurrects a deleted attachment: edited targets
        quote current text marked edited, deleted targets
        are wordless, unretained targets unresolved, and
        descriptors mirror the delivered entry or go when
        it is deleted/unretained. Exactly-once identity
        (client_id/entry_id/seq/ts) is untouched. Returns
        True when a record changed. Lock held.
        """
        if not self._delivered:
            return False
        by_id = {e["id"]: e for e in self._transcript}
        changed = False
        for rec in self._delivered:
            quote = rec.get("quote")
            if isinstance(quote, dict):
                clean = _clean_quote(quote)
                if clean is None:
                    rec.pop("quote", None)
                    changed = True
                else:
                    target = by_id.get(clean["id"])
                    rebuilt = (
                        _quote_snapshot(target)
                        if target is not None else
                        {"id": clean["id"],
                         "unresolved": True})
                    if rebuilt != quote:
                        rec["quote"] = rebuilt
                        changed = True
            if "attachments" in rec:
                entry = by_id.get(
                    str(rec.get("entry_id") or ""))
                descriptors: list[dict[str, Any]] = []
                if entry is not None and \
                        entry.get("deleted") is not True:
                    descriptors = _clean_media_list(
                        entry.get("attachments"))
                if descriptors:
                    if descriptors != rec["attachments"]:
                        rec["attachments"] = descriptors
                        changed = True
                else:
                    rec.pop("attachments", None)
                    changed = True
        return changed

    def delivered_reply(
            self, client_id: str) -> dict[str, Any] | None:
        """Original reply for an already-delivered client_id.

        The offline outbox retries with the same client_id
        after a lost response; answering the original entry
        (duplicate: true) instead of delivering again is what
        makes the retry exactly-once. None when this id was
        never delivered (or aged out of the bounded window).
        """
        with self._lock:
            if self._rebuild_delivered_locked():
                self._persist_transcript_locked()
            for rec in self._delivered:
                if rec["client_id"] == client_id:
                    reply: dict[str, Any] = {
                        "ok": True, "duplicate": True,
                        "chat": self.chat.key,
                        "entry_id": rec["entry_id"],
                        "seq": rec["seq"],
                        "ts": rec.get("ts", 0)}
                    atts = rec.get("attachments") or []
                    if atts:
                        reply["media"] = atts[0]
                        reply["attachments"] = atts
                    if rec.get("quote") is not None:
                        reply["reply_to"] = rec["quote"]["id"]
                        reply["quote"] = rec["quote"]
                    return reply
        return None

    def remember_delivered(
            self, client_id: str, entry: dict[str, Any],
            descriptors: list[dict[str, Any]],
            quote: dict[str, Any] | None) -> None:
        """Record a delivered client_id for dedupe. Bounded."""
        if not client_id:
            return
        with self._lock:
            self._delivered = [
                r for r in self._delivered
                if r["client_id"] != client_id]
            rec: dict[str, Any] = {
                "client_id": client_id,
                "entry_id": entry["id"],
                "seq": int(entry["seq"]),
                "ts": float(entry.get("ts") or time.time())}
            clean_descriptors = _clean_media_list(
                descriptors)
            if clean_descriptors:
                rec["attachments"] = clean_descriptors
            clean_quote = _clean_quote(quote)
            if clean_quote is not None:
                rec["quote"] = clean_quote
            self._delivered.append(rec)
            cap = _MAX_DEDUPE_IDS or 500
            if len(self._delivered) > cap:
                del self._delivered[:len(self._delivered) - cap]
            # Claimed snapshot words/descriptors are never
            # trusted: both copies rebuild from the current
            # entries before they are persisted.
            self._rebuild_delivered_locked()
            self._persist_transcript_locked()

    # ── scheduled send ──────────────────────────────────────
    # Owner text held server-side until a chosen time, then
    # fired through the same runtime intake as a typed
    # message (record + dedupe-claim + _deliver). Persisted
    # as scheduled.json beside the transcript (0o700/0o600,
    # no credential/path inside; a quote is the server-built
    # snapshot only). Exactly-once across restart: the
    # scheduled id doubles as the delivered client_id, so a
    # crash after delivery but before removal answers the
    # dedupe record on the next tick instead of delivering
    # twice. Overdue items fire late, labelled - never
    # silently dropped. Text-only: attachment bytes live
    # under a 1h media TTL and would expire before firing,
    # so the routes refuse them in words.

    def _scheduled_path(self) -> str:
        return os.path.join(self.transcript_dir,
                            "scheduled.json")

    def _persist_scheduled_locked(self) -> None:
        """Write pending scheduled sends atomically. Lock held."""
        if not self.transcript_dir:
            return
        payload = json.dumps({
            "version": 1, "scheduled": self._scheduled,
        }, sort_keys=True).encode()
        try:
            os.makedirs(self.transcript_dir, mode=0o700,
                        exist_ok=True)
            try:
                os.chmod(self.transcript_dir, 0o700)
            except OSError:
                pass
            self._atomic_write(self._scheduled_path(), payload)
            self._scheduled_error = ""
        except OSError as exc:
            self._scheduled_error = type(exc).__name__
            _log.warning("web scheduled write failed (%s); "
                         "pending sends stay in-process only",
                         type(exc).__name__)

    def _load_scheduled_locked(self) -> None:
        """Load + re-validate pending scheduled sends. Lock held."""
        if not self.transcript_dir:
            return
        try:
            with open(self._scheduled_path(), "rb") as handle:
                raw = handle.read(2_000_001)
        except FileNotFoundError:
            return
        except OSError as exc:
            self._scheduled_error = type(exc).__name__
            _log.warning("web scheduled unreadable (%s); "
                         "starting empty", type(exc).__name__)
            return
        try:
            parsed = json.loads(raw)
            if (not isinstance(parsed, dict)
                    or parsed.get("version") != 1
                    or not isinstance(
                        parsed.get("scheduled"), list)):
                raise ValueError("bad scheduled shape")
        except (ValueError, TypeError):
            self._scheduled_error = "corrupt_scheduled"
            _log.warning("web scheduled corrupt; quarantining "
                         "it and starting empty")
            try:
                os.replace(self._scheduled_path(),
                           f"{self._scheduled_path()}.corrupt-"
                           f"{int(time.time())}")
            except OSError:
                pass
            return
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw_item in parsed["scheduled"]:
            if not isinstance(raw_item, dict):
                continue
            sched_id = str(raw_item.get("id") or "")
            text = raw_item.get("text")
            if not _ENTRY_ID_RE.match(sched_id) or \
                    sched_id in seen or \
                    not isinstance(text, str) or \
                    not text.strip():
                continue
            try:
                send_at = float(raw_item.get("send_at"))
                created = float(
                    raw_item.get("created_ts") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if not 0 < send_at < 4102444800:
                continue
            if not 0 <= created < 4102444800:
                created = 0.0
            seen.add(sched_id)
            item: dict[str, Any] = {
                "id": sched_id,
                "text": text[:_TRANSCRIPT_MAX_TEXT],
                "send_at": send_at, "created_ts": created}
            quote = self._pending_quote_locked(
                raw_item.get("quote"))
            if quote is not None:
                item["quote"] = quote
            device = raw_item.get("device")
            if isinstance(device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                item["device"] = device
            items.append(item)
        items.sort(key=lambda i: i["send_at"])
        self._scheduled = items[:_MAX_SCHEDULED or 50]

    def list_scheduled(self) -> list[dict[str, Any]]:
        """Pending scheduled sends, soonest first (copies).

        Quote snapshots rebuild from the current entry, so
        the panel/search never match edited-out or deleted
        words while a send is still pending.
        """
        with self._lock:
            out = []
            for item in sorted(
                    self._scheduled,
                    key=lambda i: i["send_at"]):
                copy = dict(item)
                if isinstance(copy.get("quote"), dict):
                    rebuilt = self._pending_quote_locked(
                        copy["quote"])
                    if rebuilt is not None:
                        copy["quote"] = rebuilt
                out.append(copy)
            return out

    def schedule_message(
            self, text: str, send_at: float, *,
            quote: dict[str, Any] | None = None,
            device: Any = None,
            now: float | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Hold one owner message until ``send_at`` (unix)."""
        now = time.time() if now is None else now
        if not isinstance(text, str) or not text.strip():
            return 400, {"ok": False, "code": "text_required",
                         "error": "write the message first, "
                                  "then schedule it; nothing "
                                  "was scheduled"}
        if len(text) > _TRANSCRIPT_MAX_TEXT:
            # Never hold a silently truncated message: it
            # would fire to Devon with its tail missing.
            return 400, {"ok": False, "code": "text_too_long",
                         "error": "that message is over "
                                  f"{_TRANSCRIPT_MAX_TEXT} "
                                  "characters - shorten it "
                                  "or send it now in parts; "
                                  "nothing was scheduled"}
        if send_at != send_at or \
                send_at in (float("inf"), float("-inf")):
            return 400, {"ok": False,
                         "code": "invalid_send_at",
                         "error": "that is not a real time; "
                                  "nothing was scheduled"}
        if send_at <= now + _SCHEDULED_MIN_LEAD_SECONDS:
            return 400, {"ok": False,
                         "code": "send_at_in_past",
                         "error": "that time is in the past "
                                  "(or too close to now) - "
                                  "pick a future time, or "
                                  "just Send; nothing was "
                                  "scheduled"}
        if send_at > now + _SCHEDULED_MAX_AHEAD_SECONDS:
            return 400, {"ok": False,
                         "code": "send_at_too_far",
                         "error": "that is more than a year "
                                  "ahead - pick a time "
                                  "within the next year; "
                                  "nothing was scheduled"}
        with self._lock:
            cap = _MAX_SCHEDULED or 50
            if len(self._scheduled) >= cap:
                return 409, {
                    "ok": False, "code": "scheduled_limit",
                    "error": f"at most {cap} messages can "
                             "be scheduled at once - cancel "
                             "one below first; nothing was "
                             "scheduled"}
            item: dict[str, Any] = {
                "id": "sched-" + secrets.token_hex(8),
                "text": text[:_TRANSCRIPT_MAX_TEXT],
                "send_at": float(send_at),
                "created_ts": now}
            clean_quote = self._pending_quote_locked(quote)
            if clean_quote is not None:
                item["quote"] = clean_quote
            # Only the random origin-device tag is
            # kept (re-validated; claimed labels
            # never ride, junk strips) so other
            # devices can name where it was set
            # from the label synced with presence.
            if isinstance(device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                item["device"] = device
            self._scheduled.append(item)
            self._scheduled.sort(key=lambda i: i["send_at"])
            self._persist_scheduled_locked()
            return 200, {"ok": True, "scheduled_item": dict(item),
                         "scheduled": [dict(i) for i in
                                       self._scheduled]}

    def cancel_scheduled(
            self, sched_id: str) -> tuple[int, dict[str, Any]]:
        """Cancel one pending scheduled send by id."""
        with self._lock:
            kept = [i for i in self._scheduled
                    if i["id"] != sched_id]
            if len(kept) == len(self._scheduled):
                return 404, {
                    "ok": False,
                    "code": "scheduled_unknown",
                    "error": "that scheduled message is "
                             "not pending (it may already "
                             "have been sent or cancelled); "
                             "nothing was changed"}
            self._scheduled = kept
            self._persist_scheduled_locked()
            return 200, {"ok": True,
                         "scheduled": [dict(i) for i in kept]}

    def reschedule_scheduled(
            self, sched_id: str, send_at: float, *,
            now: float | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Move one pending scheduled send to a new time.

        The scheduled id (and so the exactly-once dedupe
        identity) and the held words/quote are unchanged;
        only the send time moves. Past/too-far times, a
        forged id, and a message firing right now refuse
        in words with nothing changed. Rescheduling to
        the time it already has answers the existing
        item. The cap is untouched: reschedule never
        creates a scheduled message.
        """
        now = time.time() if now is None else now
        if send_at != send_at or \
                send_at in (float("inf"), float("-inf")):
            return 400, {"ok": False,
                         "code": "invalid_send_at",
                         "error": "that is not a real time; "
                                  "nothing was changed"}
        if send_at <= now + _SCHEDULED_MIN_LEAD_SECONDS:
            return 400, {
                "ok": False, "code": "send_at_in_past",
                "error": "that time is in the past "
                         "(or too close to now) - "
                         "pick a future time; "
                         "nothing was changed"}
        if send_at > now + _SCHEDULED_MAX_AHEAD_SECONDS:
            return 400, {
                "ok": False, "code": "send_at_too_far",
                "error": "that is more than a year "
                         "ahead - pick a time "
                         "within the next year; "
                         "nothing was changed"}
        with self._lock:
            record = None
            for item in self._scheduled:
                if item["id"] == sched_id:
                    record = item
                    break
            if record is None:
                return 404, {
                    "ok": False,
                    "code": "scheduled_unknown",
                    "error": "that scheduled message is "
                             "not pending (it may already "
                             "have been sent or cancelled); "
                             "nothing was changed"}
            if sched_id in self._scheduled_firing:
                return 409, {
                    "ok": False,
                    "code": "scheduled_firing",
                    "error": "that scheduled message is "
                             "sending right now; nothing "
                             "was changed"}
            if float(record.get("send_at") or 0) == \
                    float(send_at):
                return 200, {
                    "ok": True, "already_set": True,
                    "scheduled_item": dict(record),
                    "scheduled": [dict(i) for i in
                                  self._scheduled]}
            record["send_at"] = float(send_at)
            self._scheduled.sort(
                key=lambda i: i["send_at"])
            self._persist_scheduled_locked()
            return 200, {
                "ok": True,
                "scheduled_item": dict(record),
                "scheduled": [dict(i) for i in
                              self._scheduled]}

    def fire_due_scheduled(
            self, now: float | None = None) -> int:
        """Deliver every due scheduled send exactly once.

        Returns how many fired. With no runtime handler yet
        (adapter not running) items stay pending - they fire
        on the first tick after run(), late and labelled.
        """
        now = time.time() if now is None else now
        if self._handler is None:
            return 0
        with self._lock:
            due = [dict(i) for i in self._scheduled
                   if i["send_at"] <= now
                   and i["id"] not in self._scheduled_firing]
            for item in due:
                self._scheduled_firing.add(item["id"])
        fired = 0
        for item in due:
            try:
                if self.delivered_reply(item["id"]) is not None:
                    # Delivered before a crash that lost the
                    # removal: dedupe record is the proof,
                    # never deliver twice.
                    with self._lock:
                        self._scheduled = [
                            i for i in self._scheduled
                            if i["id"] != item["id"]]
                        self._persist_scheduled_locked()
                    continue
                with self._lock:
                    quote = self._pending_quote_locked(
                        item.get("quote"))
                meta: dict[str, Any] = {
                    "surface": "web-console",
                    "web_client_id": item["id"],
                    "scheduled_send_at": item["send_at"],
                    "scheduled_late_seconds": max(
                        0.0, now - item["send_at"]),
                }
                if quote is not None and \
                        isinstance(quote.get("text"), str):
                    from .notification_ledger import (
                        redact_phones)
                    quoted_text = redact_phones(quote["text"])
                    if quote.get("text_truncated") is True:
                        quoted_text += "…"
                        meta["quoted_text_truncated"] = True
                    meta["quoted_text"] = quoted_text
                    meta["reply_to_text"] = quoted_text
                    meta["reply_to_sender"] = {
                        "id": quote["role"],
                        "name": "Devon" if
                        quote["role"] == "devon" else "you",
                    }
                message = ChatMessage(
                    chat=self.chat, incoming=True,
                    text=item["text"], sender="you",
                    media=[],
                    reply_to=quote["id"] if quote else "",
                    message_id=f"web-{int(now * 1000)}",
                    meta=meta)
                entry = self.record_transcript(
                    "you", item["text"], quote=quote,
                    device=item.get("device"))
                self.remember_delivered(
                    item["id"], entry, [], quote)
                self._deliver(self._handler, message)
                with self._lock:
                    self._scheduled = [
                        i for i in self._scheduled
                        if i["id"] != item["id"]]
                    self._persist_scheduled_locked()
                fired += 1
            finally:
                with self._lock:
                    self._scheduled_firing.discard(item["id"])
        return fired

    def _scheduled_loop(self) -> None:
        while not self._scheduled_stop.wait(2.0):
            try:
                self.fire_due_scheduled()
            except Exception:  # noqa: BLE001 - keep ticking
                _log.exception("scheduled send tick failed")
            try:
                self.fire_due_reminders()
            except Exception:  # noqa: BLE001 - keep ticking
                _log.exception("reminder tick failed")


    # ── remind-me ───────────────────────────────────────────
    # A reminder holds one synced entry id + due time
    # server-side (ids + times only, no words persist in
    # the store); snapshots rebuild from the current entry
    # on every sync like pins/saved. When due, Devon
    # surfaces a Devon-side transcript entry quoting the
    # original honestly (edited marked, deleted/aged-out
    # wordless, late labelled). Exactly-once across
    # restart: the reminder id doubles as the delivered
    # dedupe client_id and the surfaced entry id, so a
    # crash after surfacing but before removal answers the
    # dedupe record on the next tick instead of surfacing
    # twice. Overdue reminders fire late, labelled - never
    # silently dropped.

    def _reminders_path(self) -> str:
        return os.path.join(self.transcript_dir,
                            "reminders.json")

    def _persist_reminders_locked(self) -> None:
        """Write pending reminders atomically. Lock held."""
        if not self.transcript_dir:
            return
        payload = json.dumps({
            "version": 1, "reminders": self._reminders,
        }, sort_keys=True).encode()
        try:
            os.makedirs(self.transcript_dir, mode=0o700,
                        exist_ok=True)
            try:
                os.chmod(self.transcript_dir, 0o700)
            except OSError:
                pass
            self._atomic_write(self._reminders_path(), payload)
            self._reminders_error = ""
        except OSError as exc:
            self._reminders_error = type(exc).__name__
            _log.warning("web reminders write failed (%s); "
                         "pending reminders stay in-process "
                         "only", type(exc).__name__)

    def _load_reminders_locked(self) -> None:
        """Load + re-validate pending reminders. Lock held."""
        if not self.transcript_dir:
            return
        try:
            with open(self._reminders_path(), "rb") as handle:
                raw = handle.read(2_000_001)
        except FileNotFoundError:
            return
        except OSError as exc:
            self._reminders_error = type(exc).__name__
            _log.warning("web reminders unreadable (%s); "
                         "starting empty", type(exc).__name__)
            return
        try:
            parsed = json.loads(raw)
            if (not isinstance(parsed, dict)
                    or parsed.get("version") != 1
                    or not isinstance(
                        parsed.get("reminders"), list)):
                raise ValueError("bad reminders shape")
        except (ValueError, TypeError):
            self._reminders_error = "corrupt_reminders"
            _log.warning("web reminders corrupt; quarantining "
                         "it and starting empty")
            try:
                os.replace(self._reminders_path(),
                           f"{self._reminders_path()}.corrupt-"
                           f"{int(time.time())}")
            except OSError:
                pass
            return
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw_item in parsed["reminders"]:
            if not isinstance(raw_item, dict):
                continue
            reminder_id = str(
                raw_item.get("reminder_id") or "")
            entry_id = str(raw_item.get("id") or "")
            if not _ENTRY_ID_RE.match(reminder_id) or \
                    reminder_id in seen or \
                    not _ENTRY_ID_RE.match(entry_id):
                continue
            try:
                remind_at = float(raw_item.get("remind_at"))
                seq = int(raw_item.get("seq") or 0)
                created = float(
                    raw_item.get("created_ts") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if not 0 < remind_at < 4102444800:
                continue
            if not 0 <= created < 4102444800:
                created = 0.0
            seen.add(reminder_id)
            record: dict[str, Any] = {
                "reminder_id": reminder_id, "id": entry_id,
                "seq": max(0, seq), "remind_at": remind_at,
                "created_ts": created}
            device = raw_item.get("device")
            if isinstance(device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                record["device"] = device
            items.append(record)
        items.sort(key=lambda i: i["remind_at"])
        self._reminders = items[:_MAX_REMINDERS or 50]

    def _reminder_snapshots_locked(
            self) -> list[dict[str, Any]]:
        """Current reminder snapshots, soonest first.

        Lock held. Rebuilt from the current entry, so an
        edited target shows current words marked edited and
        a deleted/aged-out one shows no words at all.
        """
        by_id = {e["id"]: e for e in self._transcript}
        records = sorted(
            self._reminders,
            key=lambda r: float(r.get("remind_at") or 0))
        return [_reminder_snapshot(
            by_id.get(str(r.get("id") or "")), r)
            for r in records]

    def list_reminders(self) -> list[dict[str, Any]]:
        """Pending reminders, soonest first (snapshots)."""
        with self._lock:
            return self._reminder_snapshots_locked()

    def add_reminder(
            self, entry_id: str, remind_at: float, *,
            device: Any = None,
            now: float | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Remind about one synced entry at ``remind_at``.

        Any role may be reminded about. The client sends
        only the id + time: a forged id refuses as unknown,
        a deleted entry cannot be newly reminded about,
        past/too-far times refuse in words, and over the
        bounded cap setting refuses naming the bound
        (never a silent drop). The exact same entry + time
        twice answers the existing reminder.
        """
        now = time.time() if now is None else now
        if remind_at != remind_at or \
                remind_at in (float("inf"), float("-inf")):
            return 400, {"ok": False,
                         "code": "invalid_remind_at",
                         "error": "that is not a real time; "
                                  "nothing was set"}
        if remind_at <= now + _SCHEDULED_MIN_LEAD_SECONDS:
            return 400, {"ok": False,
                         "code": "remind_at_in_past",
                         "error": "that time is in the past "
                                  "(or too close to now) - "
                                  "pick a future time; "
                                  "nothing was set"}
        if remind_at > now + _SCHEDULED_MAX_AHEAD_SECONDS:
            return 400, {"ok": False,
                         "code": "remind_at_too_far",
                         "error": "that is more than a year "
                                  "ahead - pick a time "
                                  "within the next year; "
                                  "nothing was set"}
        with self._lock:
            target = None
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    target = entry
                    break
            if target is None:
                return 404, {
                    "ok": False, "code": "entry_unknown",
                    "error": "that message is not in the "
                             "synced transcript (it may "
                             "have been cleared or aged "
                             "out); nothing was set"}
            if target.get("deleted") is True:
                return 409, {
                    "ok": False, "code": "entry_deleted",
                    "error": "that message was deleted; "
                             "a reminder cannot be set "
                             "on it"}
            for record in self._reminders:
                if record.get("id") == entry_id and \
                        float(record.get("remind_at")
                              or 0) == float(remind_at):
                    return 200, {
                        "ok": True, "already_set": True,
                        "reminder": _reminder_snapshot(
                            target, record),
                        "reminders":
                            self._reminder_snapshots_locked()}
            cap = _MAX_REMINDERS or 50
            if len(self._reminders) >= cap:
                return 409, {
                    "ok": False,
                    "code": "reminder_limit_reached",
                    "error": f"at most {cap} reminders can "
                             "be pending at once - cancel "
                             "one first; nothing was set"}
            record = {
                "reminder_id": "remind-" + secrets.token_hex(8),
                "id": entry_id,
                "seq": int(target.get("seq") or 0),
                "remind_at": float(remind_at),
                "created_ts": now}
            if isinstance(device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                record["device"] = device
            self._reminders.append(record)
            self._reminders.sort(
                key=lambda r: r["remind_at"])
            self._persist_reminders_locked()
            return 200, {
                "ok": True,
                "reminder": _reminder_snapshot(target, record),
                "reminders":
                    self._reminder_snapshots_locked()}

    def cancel_reminder(
            self, reminder_id: str,
    ) -> tuple[int, dict[str, Any]]:
        """Cancel one pending reminder by reminder id."""
        with self._lock:
            kept = [r for r in self._reminders
                    if r["reminder_id"] != reminder_id]
            if len(kept) == len(self._reminders):
                return 404, {
                    "ok": False,
                    "code": "reminder_unknown",
                    "error": "that reminder is not pending "
                             "(it may already have fired "
                             "or been cancelled); nothing "
                             "was changed"}
            self._reminders = kept
            self._persist_reminders_locked()
            return 200, {
                "ok": True,
                "reminders":
                    self._reminder_snapshots_locked()}

    def snooze_reminder(
            self, reminder_id: str, remind_at: float, *,
            now: float | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Move one pending reminder to a new due time.

        The reminder id (and so the exactly-once dedupe
        identity) is unchanged; only its due time moves.
        Past/too-far times, a forged id, a reminder that
        is firing right now, and a new time that would
        duplicate another pending reminder for the same
        entry all refuse in words with nothing changed.
        Snoozing to the time it already has answers the
        existing reminder. The cap is untouched: snooze
        never creates a reminder.
        """
        now = time.time() if now is None else now
        if remind_at != remind_at or \
                remind_at in (float("inf"), float("-inf")):
            return 400, {"ok": False,
                         "code": "invalid_remind_at",
                         "error": "that is not a real time; "
                                  "nothing was changed"}
        if remind_at <= now + _SCHEDULED_MIN_LEAD_SECONDS:
            return 400, {
                "ok": False,
                "code": "remind_at_in_past",
                "error": "that time is in the past "
                         "(or too close to now) - "
                         "pick a future time; "
                         "nothing was changed"}
        if remind_at > now + _SCHEDULED_MAX_AHEAD_SECONDS:
            return 400, {
                "ok": False,
                "code": "remind_at_too_far",
                "error": "that is more than a year "
                         "ahead - pick a time "
                         "within the next year; "
                         "nothing was changed"}
        with self._lock:
            record = None
            for item in self._reminders:
                if item["reminder_id"] == reminder_id:
                    record = item
                    break
            if record is None:
                return 404, {
                    "ok": False,
                    "code": "reminder_unknown",
                    "error": "that reminder is not pending "
                             "(it may already have fired "
                             "or been cancelled); nothing "
                             "was changed"}
            if reminder_id in self._reminders_firing:
                return 409, {
                    "ok": False,
                    "code": "reminder_firing",
                    "error": "that reminder is firing "
                             "right now; nothing was "
                             "changed"}
            if float(record.get("remind_at") or 0) == \
                    float(remind_at):
                return 200, {
                    "ok": True, "already_set": True,
                    "reminders":
                        self._reminder_snapshots_locked()}
            for item in self._reminders:
                if item is not record and \
                        item.get("id") == record.get("id") \
                        and float(item.get("remind_at")
                                  or 0) == float(remind_at):
                    return 409, {
                        "ok": False,
                        "code": "reminder_already_set",
                        "error": "another reminder for "
                                 "that message is already "
                                 "set for that time; "
                                 "nothing was changed"}
            record["remind_at"] = float(remind_at)
            self._reminders.sort(
                key=lambda r: r["remind_at"])
            self._persist_reminders_locked()
            return 200, {
                "ok": True,
                "reminders":
                    self._reminder_snapshots_locked()}

    def fire_due_reminders(
            self, now: float | None = None) -> int:
        """Surface every due reminder exactly once.

        Returns how many fired. The surfaced entry is a
        Devon-side transcript entry quoting the original
        honestly; overdue reminders (bot was down) fire
        late and say so, never silently dropped.
        """
        now = time.time() if now is None else now
        with self._lock:
            due = [dict(r) for r in self._reminders
                   if r["remind_at"] <= now
                   and r["reminder_id"]
                   not in self._reminders_firing]
            for record in due:
                self._reminders_firing.add(
                    record["reminder_id"])
        fired = 0
        for record in due:
            try:
                if self.delivered_reply(
                        record["reminder_id"]) is not None:
                    # Surfaced before a crash that lost the
                    # removal: dedupe record is the proof,
                    # never surface twice.
                    with self._lock:
                        self._reminders = [
                            r for r in self._reminders
                            if r["reminder_id"]
                            != record["reminder_id"]]
                        self._persist_reminders_locked()
                    continue
                with self._lock:
                    target = None
                    for entry in self._transcript:
                        if entry.get("id") == record["id"]:
                            target = dict(entry)
                            break
                late = now - record["remind_at"] > 120
                late_note = (
                    " (This reminder fired late — Devon "
                    "was not running at the set time.)"
                    if late else "")
                if target is None:
                    quote: dict[str, Any] = {
                        "id": record["id"],
                        "unresolved": True}
                    text = (
                        "⏰ Reminder: the message you "
                        "asked about is no longer in the "
                        "synced transcript, so there is "
                        "nothing to show." + late_note)
                elif target.get("deleted") is True:
                    quote = {"id": record["id"],
                             "deleted": True}
                    text = (
                        "⏰ Reminder: the message you "
                        "asked about was deleted, so "
                        "there is nothing to show."
                        + late_note)
                else:
                    quote = _quote_snapshot(target)
                    words = str(
                        target.get("text") or "").strip()
                    if not words:
                        attachments = target.get(
                            "attachments") or []
                        name = ""
                        if attachments and isinstance(
                                attachments[0], dict):
                            name = str(attachments[0].get(
                                "name") or "")[:200]
                        words = (f"[{name}]" if name
                                 else "(no text)")
                    if len(words) > 500:
                        words = words[:500] + "…"
                    who = ("Devon" if target.get("role")
                           == "devon" else "you")
                    edited_note = (
                        " (edited since you set the "
                        "reminder)"
                        if target.get("edited") is True
                        else "")
                    text = (
                        f"⏰ Reminder about this message "
                        f"from {who}: “{words}”"
                        + edited_note + late_note)
                entry = self.record_transcript(
                    "devon", text,
                    entry_id=record["reminder_id"],
                    quote=quote)
                self.remember_delivered(
                    record["reminder_id"], entry, [], quote)
                with self._lock:
                    seq = self._parts_seq.get(
                        self.chat.key, 0) + 1
                    self._parts_seq[self.chat.key] = seq
                    log = self._parts_log.setdefault(
                        self.chat.key, [])
                    log.append((seq, text, entry["id"],
                                int(entry["seq"]),
                                float(entry["ts"])))
                    if _MAX_PARTS_RETAINED and \
                            len(log) > _MAX_PARTS_RETAINED:
                        del log[:len(log)
                                - _MAX_PARTS_RETAINED]
                    self._last_send[self.chat.key] = \
                        time.time()
                    self._reminders = [
                        r for r in self._reminders
                        if r["reminder_id"]
                        != record["reminder_id"]]
                    self._persist_reminders_locked()
                fired += 1
            finally:
                with self._lock:
                    self._reminders_firing.discard(
                        record["reminder_id"])
        return fired

    def _pending_quote_locked(
            self, quote: Any) -> dict[str, Any] | None:
        """A pending quote rebuilt from the current entry.

        Scheduled sends and the synced draft freeze a quote
        snapshot when they are set; the quoted entry may be
        edited or deleted (or cleared/aged out) before the
        pending words are used. Rebuild from the retained
        transcript so edited-out or deleted words never ride
        a pending quote: edited targets quote current text
        marked edited, deleted targets are wordless, and a
        target no longer retained is unresolved. Claimed
        snapshot words are never trusted. Lock held.
        """
        clean = _clean_quote(quote)
        if clean is None:
            return None
        for entry in self._transcript:
            if entry.get("id") == clean["id"]:
                return _quote_snapshot(entry)
        return {"id": clean["id"], "unresolved": True}

    def _rebuild_pending_quotes_locked(
            self, entry_id: str = "") -> bool:
        """Rewrite stored pending quotes from current state.

        Covers scheduled items and the composer draft, either
        for one mutated entry or (entry_id="") all of them,
        e.g. after clear-everywhere. Returns True when a
        scheduled item changed and its store needs writing.
        Lock held.
        """
        changed = False
        for item in self._scheduled:
            quote = item.get("quote")
            if not isinstance(quote, dict):
                continue
            if entry_id and quote.get("id") != entry_id:
                continue
            rebuilt = self._pending_quote_locked(quote)
            if rebuilt is not None and rebuilt != quote:
                item["quote"] = rebuilt
                changed = True
        held = self._composer_draft.get("draft")
        if isinstance(held, dict):
            quote = held.get("quote")
            if isinstance(quote, dict) and (
                    not entry_id
                    or quote.get("id") == entry_id):
                rebuilt = self._pending_quote_locked(quote)
                if rebuilt is not None:
                    held["quote"] = rebuilt
        return changed

    def _draft_snapshot_locked(self) -> dict[str, Any]:
        """Composer-draft snapshot, quote rebuilt current.

        Lock held.
        """
        self._rebuild_pending_quotes_locked()
        held = self._composer_draft
        draft = held.get("draft")
        snapshot_held = dict(held)
        if isinstance(draft, dict):
            snapshot_held["draft"] = dict(draft)
        return _composer_draft_snapshot(snapshot_held)

    def resolve_quote(
            self, entry_id: str) -> dict[str, Any] | None:
        """Server-built quote snapshot for a transcript entry id.

        None when the id is not in the retained synced transcript
        (forged, cleared everywhere, or trimmed past the bounded
        window) — the caller refuses honestly rather than quoting
        client-claimed words.
        """
        with self._lock:
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    return _quote_snapshot(entry)
        return None

    def record_transcript(
            self, role: str, text: str, *,
            media: dict[str, Any] | list[dict[str, Any]] | None = None,
            entry_id: str = "",
            quote: dict[str, Any] | None = None,
            device: Any = None) -> dict[str, Any]:
        """Append one entry with the next seq; returns a copy."""
        with self._lock:
            self._transcript_seq += 1
            full_text = str(text)
            entry: dict[str, Any] = {
                "id": entry_id or f"t-{self._transcript_seq}",
                "seq": self._transcript_seq,
                "role": role,
                "text": full_text[:_TRANSCRIPT_MAX_TEXT],
                "ts": time.time(),
            }
            if len(full_text) > _TRANSCRIPT_MAX_TEXT:
                # Devon got the whole message; this retained
                # record keeps only the first bound - named,
                # never presented as the whole text.
                entry["text_truncated"] = True
            attachments = _clean_media_list(
                media if isinstance(media, list)
                else [media] if media is not None else [])
            if attachments:
                entry["media"] = attachments[0]
                entry["attachments"] = attachments
            # Only the random sending-device tag is kept
            # on owner entries (re-validated; claimed
            # labels never ride, junk strips unnamed).
            if role == "you" and isinstance(device, str) \
                    and _PLACE_DEVICE_RE.match(device):
                entry["sent_device"] = device
            clean_quote = _clean_quote(quote)
            if clean_quote is not None and \
                    clean_quote["id"] != entry["id"]:
                entry["quote"] = clean_quote
            self._transcript.append(entry)
            self._trim_transcript_locked()
            self._persist_transcript_locked()
            return dict(entry)

    def transcript(self, *, after: int = 0,
                   limit: int = 200) -> dict[str, Any]:
        """Synced entries past ``after`` (oldest first, bounded).

        ``truncated`` says entries between the cursor and the
        retained window were trimmed — the client shows the window
        it got, never a silent gap presented as whole history.
        A page cut by ``limit`` carries ``has_more`` and
        ``next_after``: the furthest cursor that cannot skip
        an unreturned entry or update (the retained window
        outgrows one page, so noting ``latest_seq`` after a
        cut page would skip the rest forever). Clients keep
        fetching from ``next_after`` until ``has_more`` is
        false; re-returned items merge by id.
        """
        with self._lock:
            fresh = [dict(e) for e in self._transcript
                     if int(e["seq"]) > after]
            updates = [
                {"seq": u["seq"], "kind": u["kind"],
                 "entry": dict(u["entry"])}
                for u in self._transcript_updates
                if int(u["seq"]) > after]
            oldest = (int(self._transcript[0]["seq"])
                      if self._transcript else
                      self._transcript_seq + 1)
            page = max(1, limit)
            bounds = []
            if len(fresh) > page:
                bounds.append(int(fresh[page - 1]["seq"]))
            if len(updates) > page:
                bounds.append(int(updates[page - 1]["seq"]))
            next_after = (min(bounds) if bounds
                          else self._transcript_seq)
            return {
                "entries": fresh[:page],
                "updates": updates[:page],
                "has_more": bool(bounds),
                "next_after": next_after,
                "pins": self._pin_snapshots_locked(),
                "saved": self._saved_snapshots_locked(),
                "favourites":
                    self._favourite_hashes_locked(),
                "recents":
                    self._recent_hashes_locked(),
                "current_place":
                    self._current_place_locked(),
                "presence":
                    self._presence_locked(),
                "owner_typing":
                    self._owner_typing_locked(),
                "owner_recording":
                    self._owner_recording_locked(),
                "owner_dictating":
                    self._owner_dictating_locked(),
                "emoji_recents":
                    self._emoji_recent_list_locked(),
                "preferences":
                    self._preferences_locked(),
                "notify_want": self._notify_want,
                "read_seq": self._read_seq,
                "composer_draft":
                    self._draft_snapshot_locked(),
                "outbox_items": [
                    dict(i) for i in
                    self._outbox_items],
                "outbox_cancelled":
                    list(self._outbox_cancelled),
                "undelivered_items": [
                    dict(i) for i in
                    self._undelivered_items],
                "undelivered_resolved":
                    list(self._undelivered_resolved),
                "reminders":
                    self._reminder_snapshots_locked(),
                "reactions": self._reaction_snapshots_locked(),
                "latest_seq": self._transcript_seq,
                "timezone": _console_timezone_name(),
                "epoch": self._transcript_epoch,
                "truncated": after < oldest - 1,
            }

    def _mutate_transcript_entry(
            self, entry_id: str, kind: str,
            text: str = "",
            device: Any = None) -> tuple[int, dict[str, Any]]:
        """Edit/delete one own entry; (status, payload).

        Ownership is the role: this adapter is the owner seat,
        so ``you`` entries are the owner's to change and
        ``devon`` entries refuse — a forged id refuses as
        unknown, never as a guess. The entry keeps its seq
        (transcript order); a fresh update seq carries the
        change past other devices' cursors. Quote snapshots
        pointing here are rewritten from the new state.
        """
        with self._lock:
            target = None
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    target = entry
                    break
            if target is None:
                return 404, {
                    "ok": False, "code": "entry_unknown",
                    "error": "that message is not in the synced "
                             "transcript (it may have been "
                             "cleared or aged out); nothing "
                             "was changed"}
            if target.get("role") != "you":
                return 403, {
                    "ok": False, "code": "not_own_entry",
                    "error": "only your own messages can be "
                             "edited or deleted; nothing was "
                             "changed"}
            if kind == "delete" and \
                    target.get("deleted") is True:
                return 200, {
                    "ok": True, "entry": dict(target),
                    "already_deleted": True,
                    "latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if target.get("deleted") is True:
                return 409, {
                    "ok": False, "code": "entry_deleted",
                    "error": "that message was deleted; it "
                             "cannot be edited"}
            if kind == "edit":
                if len(text) > _TRANSCRIPT_MAX_TEXT:
                    # Never silently truncate an edit: the
                    # tail would vanish on every device
                    # while success was reported.
                    return 400, {
                        "ok": False, "code": "text_too_long",
                        "error": "edited text is over "
                                 f"{_TRANSCRIPT_MAX_TEXT} "
                                 "characters - shorten it; "
                                 "nothing was changed"}
                target["text"] = text
                target.pop("text_truncated", None)
                # The first attachment's caption mirrors
                # the message words on send; rewrite it
                # from the edited text so edited-out
                # words do not live on in the descriptor
                # (lightbox, panels, search, export).
                # Other attachments never carried the
                # words and stay untouched.
                attachments = target.get("attachments")
                if isinstance(attachments, list) \
                        and attachments:
                    caption_text = text
                    synthetic = " ".join(
                        f"[{d.get('kind')}: "
                        f"{d.get('name')}]"
                        for d in attachments
                        if isinstance(d, dict))
                    if caption_text == synthetic:
                        caption_text = ""
                    first = attachments[0]
                    if isinstance(first, dict):
                        first["caption"] = \
                            caption_text[:2000]
                        if len(caption_text) > 2000:
                            first["caption_truncated"] = \
                                True
                        else:
                            first.pop(
                                "caption_truncated", None)
                        if isinstance(
                                target.get("media"), dict):
                            target["media"] = first
                target["edited"] = True
                target["edited_ts"] = time.time()
                # Only the random origin-device tag is
                # kept (re-validated; claimed labels
                # never ride). A re-edit re-origins to
                # the editing device; a junk/missing tag
                # leaves it honestly unnamed rather than
                # claiming the previous device.
                if isinstance(device, str) and \
                        _PLACE_DEVICE_RE.match(device):
                    target["edited_device"] = device
                else:
                    target.pop("edited_device", None)
            else:
                deleted_media = self._entry_media_ids(target)
                for field in ("text", "media", "attachments",
                              "quote", "edited", "edited_ts",
                              "edited_device",
                              "deleted_device",
                              "text_truncated",
                              "sent_device"):
                    target.pop(field, None)
                target["text"] = ""
                target["deleted"] = True
                target["deleted_ts"] = time.time()
                # Only the random deleting-device tag is
                # kept (re-validated; claimed labels
                # never ride). A junk/missing tag leaves
                # the tombstone honestly unnamed; an
                # already-deleted re-delete returns above
                # and keeps the first deleter.
                if isinstance(device, str) and \
                        _PLACE_DEVICE_RE.match(device):
                    target["deleted_device"] = device
            snapshot = _quote_snapshot(target)
            quoting_changed: list[dict[str, Any]] = []
            for entry in self._transcript:
                quote = entry.get("quote")
                if isinstance(quote, dict) and \
                        quote.get("id") == entry_id:
                    if quote != snapshot and \
                            entry.get("deleted") is not True:
                        quoting_changed.append(entry)
                    entry["quote"] = dict(snapshot)
            # Earlier updates for this entry (and quotes of
            # it inside other updates) carry superseded
            # words; rewrite them to the current state so
            # sync payloads and the store stop carrying
            # edited-out or deleted text.
            for update in self._transcript_updates:
                uentry = update.get("entry")
                if not isinstance(uentry, dict):
                    continue
                if uentry.get("id") == entry_id:
                    update["entry"] = dict(target)
                elif isinstance(
                        uentry.get("quote"), dict) and \
                        uentry["quote"].get(
                            "id") == entry_id:
                    uentry["quote"] = dict(snapshot)
            # Pending quotes (scheduled sends, synced draft)
            # follow the same state: edited-out or deleted
            # words must not fire or restore later.
            if self._rebuild_pending_quotes_locked(
                    entry_id):
                self._persist_scheduled_locked()
            if kind == "delete":
                # A deleted entry carries no reaction: the
                # words are gone, so the gesture goes too.
                self._reactions = [
                    r for r in self._reactions
                    if r.get("id") != entry_id]
                # The media bytes go too, unless a retained
                # entry still references the descriptor: a
                # deleted photo must not stay fetchable by id.
                self._drop_unreferenced_media_locked(
                    deleted_media)
            self._transcript_seq += 1
            self._transcript_updates.append({
                "seq": self._transcript_seq, "kind": kind,
                "entry": dict(target)})
            # Quoting entries changed too: without their own
            # update seq, a device past their entry seq would
            # keep rendering the superseded quote words even
            # though this record was rewritten. Each changed
            # quoting entry rides sync as an update (both UIs
            # already apply updates by id in place).
            for entry in quoting_changed:
                self._transcript_seq += 1
                self._transcript_updates.append({
                    "seq": self._transcript_seq,
                    "kind": kind, "entry": dict(entry)})
            self._trim_transcript_locked()
            self._persist_transcript_locked()
            return 200, {
                "ok": True, "entry": dict(target),
                "latest_seq": self._transcript_seq,
                "epoch": self._transcript_epoch}

    def edit_transcript_entry(
            self, entry_id: str,
            text: str,
            device: Any = None) -> tuple[int, dict[str, Any]]:
        return self._mutate_transcript_entry(
            entry_id, "edit", text, device=device)

    def delete_transcript_entry(
            self, entry_id: str,
            device: Any = None) -> tuple[int, dict[str, Any]]:
        return self._mutate_transcript_entry(
            entry_id, "delete", device=device)

    def _pin_snapshots_locked(self) -> list[dict[str, Any]]:
        """Current pin snapshots, oldest pin first. Lock held."""
        by_id = {e["id"]: e for e in self._transcript}
        return [_pin_snapshot(by_id.get(str(r.get("id") or "")), r)
                for r in self._pins]

    def set_pin(
            self, entry_id: str,
            pinned: bool,
            device: Any = None) -> tuple[int, dict[str, Any]]:
        """Pin/unpin one synced entry; (status, payload).

        Any role may be pinned — this is the owner seat's own
        record. The client sends only the id: a forged id
        refuses as unknown, a deleted entry cannot be newly
        pinned, and over the bounded cap pinning refuses naming
        the bound (never a silent evict). Unpinning a pin whose
        target aged out still works, so a wordless tombstone
        pin can always be removed. Pins ride every transcript
        sync as rebuilt snapshots, so no cursor can miss them.
        """
        with self._lock:
            target = None
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    target = entry
                    break
            existing = None
            for record in self._pins:
                if record.get("id") == entry_id:
                    existing = record
                    break
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if pinned:
                if existing is not None:
                    return 200, {
                        "ok": True, "pinned": True,
                        "already_pinned": True,
                        "pins": self._pin_snapshots_locked(),
                        **base}
                if target is None:
                    return 404, {
                        "ok": False, "code": "entry_unknown",
                        "error": "that message is not in the "
                                 "synced transcript (it may "
                                 "have been cleared or aged "
                                 "out); nothing was pinned"}
                if target.get("deleted") is True:
                    return 409, {
                        "ok": False, "code": "entry_deleted",
                        "error": "that message was deleted; "
                                 "it cannot be pinned"}
                cap = _MAX_PINS or 20
                if len(self._pins) >= cap:
                    return 409, {
                        "ok": False, "code": "pin_limit_reached",
                        "error": f"at most {cap} messages can "
                                 "be pinned; unpin one first "
                                 "— nothing was pinned"}
                pin_record: dict[str, Any] = {
                    "id": entry_id,
                    "seq": int(target.get("seq") or 0),
                    "pinned_ts": time.time()}
                if isinstance(device, str) and \
                        _PLACE_DEVICE_RE.match(device):
                    pin_record["device"] = device
                self._pins.append(pin_record)
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "pinned": True,
                    "pins": self._pin_snapshots_locked(), **base}
            if existing is not None:
                self._pins = [r for r in self._pins
                              if r.get("id") != entry_id]
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "pinned": False,
                    "pins": self._pin_snapshots_locked(), **base}
            if target is None:
                return 404, {
                    "ok": False, "code": "entry_unknown",
                    "error": "that message is not in the synced "
                             "transcript (it may have been "
                             "cleared or aged out); nothing "
                             "was changed"}
            return 200, {
                "ok": True, "pinned": False,
                "already_unpinned": True,
                "pins": self._pin_snapshots_locked(), **base}

    def _saved_snapshots_locked(self) -> list[dict[str, Any]]:
        """Current saved snapshots, newest saved first.

        Lock held. Ties break by entry seq descending so the
        order is stable across restarts.
        """
        by_id = {e["id"]: e for e in self._transcript}
        records = sorted(
            self._saved,
            key=lambda r: (float(r.get("saved_ts") or 0),
                           int(r.get("seq") or 0)),
            reverse=True)
        return [_saved_snapshot(
            by_id.get(str(r.get("id") or "")), r)
            for r in records]

    def set_saved(
            self, entry_id: str,
            saved: bool,
            device: Any = None) -> tuple[int, dict[str, Any]]:
        """Save/unsave one synced entry; (status, payload).

        Any role may be saved — this is the owner seat's own
        keep-for-later list. The client sends only the id: a
        forged id refuses as unknown, a deleted entry cannot
        be newly saved, and over the bounded cap saving
        refuses naming the bound (never a silent evict).
        Unsaving a saved entry whose target aged out still
        works, so a wordless saved item can always be
        removed. Saved snapshots ride every transcript sync
        rebuilt current, so no cursor can miss them.
        """
        with self._lock:
            target = None
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    target = entry
                    break
            existing = None
            for record in self._saved:
                if record.get("id") == entry_id:
                    existing = record
                    break
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if saved:
                if existing is not None:
                    return 200, {
                        "ok": True, "saved": True,
                        "already_saved": True,
                        "saved_list":
                            self._saved_snapshots_locked(),
                        **base}
                if target is None:
                    return 404, {
                        "ok": False, "code": "entry_unknown",
                        "error": "that message is not in the "
                                 "synced transcript (it may "
                                 "have been cleared or aged "
                                 "out); nothing was saved"}
                if target.get("deleted") is True:
                    return 409, {
                        "ok": False, "code": "entry_deleted",
                        "error": "that message was deleted; "
                                 "it cannot be saved"}
                cap = _MAX_SAVED or 200
                if len(self._saved) >= cap:
                    return 409, {
                        "ok": False,
                        "code": "saved_limit_reached",
                        "error": f"at most {cap} messages can "
                                 "be saved; unsave one first "
                                 "— nothing was saved"}
                saved_record: dict[str, Any] = {
                    "id": entry_id,
                    "seq": int(target.get("seq") or 0),
                    "saved_ts": time.time()}
                if isinstance(device, str) and \
                        _PLACE_DEVICE_RE.match(device):
                    saved_record["device"] = device
                self._saved.append(saved_record)
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "saved": True,
                    "saved_list":
                        self._saved_snapshots_locked(), **base}
            if existing is not None:
                self._saved = [r for r in self._saved
                               if r.get("id") != entry_id]
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "saved": False,
                    "saved_list":
                        self._saved_snapshots_locked(), **base}
            if target is None:
                return 404, {
                    "ok": False, "code": "entry_unknown",
                    "error": "that message is not in the "
                             "synced transcript (it may have "
                             "been cleared or aged out); "
                             "nothing was changed"}
            return 200, {
                "ok": True, "saved": False,
                "already_unsaved": True,
                "saved_list": self._saved_snapshots_locked(),
                **base}

    def _favourite_hashes_locked(self) -> list[str]:
        """Synced favourite hashes, most recently
        pinned first. Lock held."""
        return [str(r.get("hash") or "")
                for r in self._favourites
                if _clean_favourite_hash(
                    r.get("hash"))]

    def set_favourite(
            self, fav_hash: str,
            pinned: bool) -> tuple[int, dict[str, Any]]:
        """Pin/unpin one favourite place.

        Hashes only, re-validated against the
        canonical deep-link grammar; over the
        bounded cap pinning refuses naming the
        bound (never a silent evict of a pin made
        on another device). Unpinning an unpinned
        place is idempotent. The list rides every
        transcript sync, so every device shows the
        same pinned places."""
        clean = _clean_favourite_hash(fav_hash)
        if not clean:
            return 400, {
                "ok": False,
                "code": "invalid_favourite",
                "error": "hash must be a canonical "
                         "pinned-place link; nothing "
                         "was changed"}
        with self._lock:
            existing = any(
                r.get("hash") == clean
                for r in self._favourites)
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if pinned:
                if existing:
                    return 200, {
                        "ok": True, "pinned": True,
                        "already_pinned": True,
                        "favourites":
                            self._favourite_hashes_locked(),
                        **base}
                cap = _MAX_FAVOURITES or 12
                if len(self._favourites) >= cap:
                    return 409, {
                        "ok": False,
                        "code":
                            "favourites_limit_reached",
                        "error": f"at most {cap} places "
                                 "can be pinned; "
                                 "unpin one first — "
                                 "nothing was pinned",
                        "favourites":
                            self._favourite_hashes_locked(),
                        **base}
                self._favourites.insert(0, {
                    "hash": clean,
                    "pinned_ts": time.time()})
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "pinned": True,
                    "favourites":
                        self._favourite_hashes_locked(),
                    **base}
            if existing:
                self._favourites = [
                    r for r in self._favourites
                    if r.get("hash") != clean]
                self._persist_transcript_locked()
            return 200, {
                "ok": True, "pinned": False,
                **({} if existing else
                   {"already_unpinned": True}),
                "favourites":
                    self._favourite_hashes_locked(),
                **base}

    def _recent_hashes_locked(self) -> list[str]:
        """Synced recent hashes, most recently
        visited first. Lock held."""
        return [str(r.get("hash") or "")
                for r in self._recents
                if _clean_favourite_hash(
                    r.get("hash"))]

    def set_recent(
            self, recent_hash: str,
            clear: bool) -> tuple[int, dict[str, Any]]:
        """Record one recent-place visit, or clear.

        Hashes only, re-validated against the
        canonical deep-link grammar. A visit
        moves the place to the front and evicts
        past the bound (recents are ephemeral by
        design); re-recording the current head
        is idempotent. Clear forgets every other
        place everywhere, keeping where the
        owner is now. The list rides every
        transcript sync, so every device shows
        the same recent places."""
        clean = _clean_favourite_hash(recent_hash)
        if not clean:
            return 400, {
                "ok": False,
                "code": "invalid_recent",
                "error": "hash must be a canonical "
                         "recent-place link; nothing "
                         "was changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if clear:
                self._recents = [{
                    "hash": clean,
                    "visited_ts": time.time()}]
                self._persist_transcript_locked()
                return 200, {
                    "ok": True, "cleared": True,
                    "recents":
                        self._recent_hashes_locked(),
                    **base}
            if self._recents and \
                    self._recents[0].get("hash") == clean:
                return 200, {
                    "ok": True,
                    "already_recent": True,
                    "recents":
                        self._recent_hashes_locked(),
                    **base}
            cap = _MAX_RECENTS or 8
            self._recents = [{
                "hash": clean,
                "visited_ts": time.time()}] + [
                r for r in self._recents
                if r.get("hash") != clean]
            self._recents = self._recents[:cap]
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "recents":
                    self._recent_hashes_locked(),
                **base}

    def _current_place_locked(
            self) -> dict[str, Any] | None:
        """Synced current place, or None while
        unset. Lock held."""
        clean = _clean_current_place(
            self._current_place)
        return dict(clean) if clean else None

    def set_current_place(
            self, place_hash: Any,
            device: Any) -> tuple[int, dict[str, Any]]:
        """Record where the owner currently is.

        Canonical search-free hash + random
        per-browser device tag only, re-validated
        server-side; junk refuses and is never
        stored or echoed. Re-recording the same
        place from the same device is idempotent
        (the arrival time stands, so the age
        another device shows stays honest). The
        record rides every transcript sync, so
        another device can show it as Elsewhere;
        nothing navigates by itself."""
        clean_hash = _clean_favourite_hash(
            place_hash)
        if not clean_hash or \
                not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device):
            return 400, {
                "ok": False,
                "code": "invalid_current_place",
                "error": "hash must be a canonical "
                         "place link and device a "
                         "browser tag; nothing "
                         "was changed"}
        with self._lock:
            base = {"latest_seq":
                        self._transcript_seq,
                    "epoch": self._transcript_epoch}
            current = _clean_current_place(
                self._current_place)
            if current and \
                    current["hash"] == clean_hash and \
                    current["device"] == device:
                return 200, {
                    "ok": True,
                    "already_current": True,
                    "current_place":
                        self._current_place_locked(),
                    **base}
            self._current_place = {
                "hash": clean_hash,
                "device": device,
                "ts": time.time()}
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "current_place":
                    self._current_place_locked(),
                **base}

    def _presence_locked(
            self) -> list[dict[str, Any]]:
        """Synced presence registry. Lock held."""
        return [dict(r) for r in _clean_presence(
            self._presence, now=time.time())]

    def set_presence(
            self, device: Any, ui: Any,
            label: Any = None,
    ) -> tuple[int, dict[str, Any]]:
        """Record one device heartbeat.

        Random per-browser tag + whitelisted UI
        kind + optional owner-chosen label,
        re-validated server-side; junk refuses
        and is never stored or echoed. Label
        absent (None) keeps the stored name,
        empty clears it, a valid short label
        replaces it. Last-seen is server time, so a
        device cannot claim to be fresher than
        its beat. The registry rides every
        transcript sync; online is a beat inside
        ninety seconds, past that the age is
        honest last-seen. Persisted at most
        every five minutes per device (a
        restart can only make last-seen older,
        never fresher than the truth)."""
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                (label is not None and
                 not isinstance(label, str)) or \
                (isinstance(label, str) and
                 label.strip() and
                 not _clean_device_label(label)):
            return 400, {
                "ok": False,
                "code": "invalid_presence",
                "error": "device must be a "
                         "browser tag, ui web or "
                         "console and label a "
                         "short chosen name; "
                         "nothing was changed"}
        with self._lock:
            base = {"latest_seq":
                        self._transcript_seq,
                    "epoch": self._transcript_epoch}
            now = time.time()
            rows = _clean_presence(
                self._presence, now=now)
            previous = next(
                (r for r in rows
                 if r["device"] == device), None)
            rows = [r for r in rows
                    if r["device"] != device]
            kept_label = (
                _clean_device_label(label)
                if isinstance(label, str)
                else (previous or {}).get(
                    "label", ""))
            row = {"device": device, "ui": ui,
                   "last_seen": now}
            if kept_label:
                row["label"] = kept_label
            rows.insert(0, row)
            self._presence = rows[:_PRESENCE_CAP]
            if previous is None or \
                    previous["ui"] != ui or \
                    previous.get("label", "") != \
                    kept_label or \
                    now - previous["last_seen"] >= 300:
                self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "presence": self._presence_locked(),
                **base}

    def _owner_typing_locked(
            self) -> list[dict[str, Any]]:
        """Live owner-typing rows. Lock held."""
        self._owner_typing = _clean_owner_typing(
            self._owner_typing, now=time.time())
        return [dict(r) for r in self._owner_typing]

    def set_owner_typing(
            self, device: Any, ui: Any,
            typing: Any) -> tuple[int, dict[str, Any]]:
        """Record one composer-activity beat.

        Tag + UI kind + boolean only, junk
        refuses unstored un-echoed. True sets
        a twelve-second server expiry, false
        removes at once. In memory only: a
        restart honestly shows nobody typing."""
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(typing, bool):
            return 400, {
                "ok": False,
                "code": "invalid_owner_typing",
                "error": "device must be a "
                         "browser tag, ui web or "
                         "console and typing a "
                         "boolean; nothing was "
                         "changed"}
        with self._lock:
            base = {"latest_seq":
                        self._transcript_seq,
                    "epoch": self._transcript_epoch}
            now = time.time()
            rows = [r for r in _clean_owner_typing(
                        self._owner_typing, now=now)
                    if r["device"] != device]
            if typing:
                rows.insert(0, {
                    "device": device, "ui": ui,
                    "until": now +
                        _OWNER_TYPING_SECONDS})
            self._owner_typing = \
                rows[:_OWNER_TYPING_CAP]
            return 200, {
                "ok": True,
                "owner_typing":
                    self._owner_typing_locked(),
                **base}

    def _owner_recording_locked(
            self) -> list[dict[str, Any]]:
        """Live owner-recording rows. Lock held."""
        self._owner_recording = \
            _clean_owner_recording(
                self._owner_recording,
                now=time.time())
        return [dict(r)
                for r in self._owner_recording]

    def set_owner_recording(
            self, device: Any, ui: Any,
            recording: Any) -> tuple[int, dict[str, Any]]:
        """Record one voice-recording beat.

        Tag + UI kind + boolean only, junk
        refuses unstored un-echoed. True sets
        a twelve-second server expiry, false
        removes at once. In memory only: a
        restart honestly shows nobody
        recording."""
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(recording, bool):
            return 400, {
                "ok": False,
                "code": "invalid_owner_recording",
                "error": "device must be a "
                         "browser tag, ui web or "
                         "console and recording a "
                         "boolean; nothing was "
                         "changed"}
        with self._lock:
            base = {"latest_seq":
                        self._transcript_seq,
                    "epoch": self._transcript_epoch}
            now = time.time()
            rows = [r for r in
                    _clean_owner_recording(
                        self._owner_recording,
                        now=now)
                    if r["device"] != device]
            if recording:
                rows.insert(0, {
                    "device": device, "ui": ui,
                    "until": now +
                        _OWNER_RECORDING_SECONDS})
            self._owner_recording = \
                rows[:_OWNER_RECORDING_CAP]
            return 200, {
                "ok": True,
                "owner_recording":
                    self._owner_recording_locked(),
                **base}

    def _owner_dictating_locked(
            self) -> list[dict[str, Any]]:
        """Live owner-dictating rows. Lock held."""
        self._owner_dictating = \
            _clean_owner_dictating(
                self._owner_dictating,
                now=time.time())
        return [dict(r)
                for r in self._owner_dictating]

    def set_owner_dictating(
            self, device: Any, ui: Any,
            dictating: Any) -> tuple[int, dict[str, Any]]:
        """Record one dictation beat.

        Tag + UI kind + boolean only, junk
        refuses unstored un-echoed. True sets
        a twelve-second server expiry, false
        removes at once. In memory only: a
        restart honestly shows nobody
        dictating."""
        if not isinstance(device, str) or \
                not _PLACE_DEVICE_RE.match(device) or \
                ui not in ("web", "console") or \
                not isinstance(dictating, bool):
            return 400, {
                "ok": False,
                "code": "invalid_owner_dictating",
                "error": "device must be a "
                         "browser tag, ui web or "
                         "console and dictating a "
                         "boolean; nothing was "
                         "changed"}
        with self._lock:
            base = {"latest_seq":
                        self._transcript_seq,
                    "epoch": self._transcript_epoch}
            now = time.time()
            rows = [r for r in
                    _clean_owner_dictating(
                        self._owner_dictating,
                        now=now)
                    if r["device"] != device]
            if dictating:
                rows.insert(0, {
                    "device": device, "ui": ui,
                    "until": now +
                        _OWNER_DICTATING_SECONDS})
            self._owner_dictating = \
                rows[:_OWNER_DICTATING_CAP]
            return 200, {
                "ok": True,
                "owner_dictating":
                    self._owner_dictating_locked(),
                **base}

    def _emoji_recent_list_locked(self) -> list[str]:
        """Synced recent emoji, most recently
        picked first. Lock held."""
        return [str(r.get("emoji") or "")
                for r in self._emoji_recents
                if _clean_emoji_recent(
                    r.get("emoji"))]

    def set_emoji_recent(
            self, emoji: str) -> tuple[int, dict[str, Any]]:
        """Record one recent-emoji pick.

        Catalog emoji only, re-validated
        server-side: a claimed name or junk
        refuses and is never stored or echoed.
        A pick moves the emoji to the front and
        evicts past the bound; re-picking the
        head is idempotent. The list rides
        every transcript sync, so every device
        shows the same recent row."""
        clean = _clean_emoji_recent(emoji)
        if not clean:
            return 400, {
                "ok": False,
                "code": "invalid_emoji_recent",
                "error": "emoji must be one of "
                         "the picker catalog; "
                         "nothing was changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if self._emoji_recents and \
                    self._emoji_recents[0].get(
                        "emoji") == clean:
                return 200, {
                    "ok": True,
                    "already_recent": True,
                    "emoji_recents":
                        self._emoji_recent_list_locked(),
                    **base}
            cap = _MAX_EMOJI_RECENTS or 16
            self._emoji_recents = [{
                "emoji": clean,
                "picked_ts": time.time()}] + [
                r for r in self._emoji_recents
                if r.get("emoji") != clean]
            self._emoji_recents = \
                self._emoji_recents[:cap]
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "emoji_recents":
                    self._emoji_recent_list_locked(),
                **base}

    def _preferences_locked(
            self) -> dict[str, Any] | None:
        """Synced preference choice, or None
        while unset. Lock held."""
        clean = _clean_preferences(self._preferences)
        return dict(clean) if clean else None

    def set_preferences(
            self, partial: Any) -> tuple[int, dict[str, Any]]:
        """Record a partial preference choice.

        Whitelisted choices only, re-validated
        server-side atomically: any invalid
        field refuses the whole update and is
        never stored or echoed. The first set
        fills unset fields with the defaults,
        so explicit defaults are a real choice
        distinct from unset. The choice rides
        every transcript sync, so every device
        shows the same theme, text size and
        audio speed."""
        clean = _clean_preference_partial(partial)
        if not clean:
            return 400, {
                "ok": False,
                "code": "invalid_preferences",
                "error": "theme, text_size and "
                         "audio_speed must be "
                         "whitelisted choices; "
                         "nothing was changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            current = _clean_preferences(
                self._preferences)
            merged = dict(current or
                          _PREFERENCE_DEFAULTS)
            merged.update(clean)
            if current == merged:
                return 200, {
                    "ok": True,
                    "already_set": True,
                    "preferences":
                        self._preferences_locked(),
                    **base}
            self._preferences = merged
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "preferences":
                    self._preferences_locked(),
                **base}

    def set_notify_want(
            self, raw: Any) -> tuple[int, dict[str, Any]]:
        """Record the synced notification want.

        A boolean only, re-validated
        server-side: anything else refuses and
        is never stored or echoed. The want
        rides every transcript sync, so every
        device wants (or does not want)
        notifications together; browser
        permission stays per-browser and is
        never claimed here."""
        if not isinstance(raw, bool):
            return 400, {
                "ok": False,
                "code": "invalid_notify_want",
                "error": "notify must be true "
                         "or false; nothing was "
                         "changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if self._notify_want is raw:
                return 200, {
                    "ok": True,
                    "already_set": True,
                    "notify_want": self._notify_want,
                    **base}
            self._notify_want = raw
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "notify_want": self._notify_want,
                **base}

    def set_read_seq(
            self, raw: Any) -> tuple[int, dict[str, Any]]:
        """Record how far the owner has read.

        A whole number only, re-validated
        server-side and never past the
        latest synced seq: anything else
        refuses and is never stored or
        echoed. Max-merge only — the synced
        seq never moves back, so a stale
        device cannot make a read message
        unread again. It rides every
        transcript sync, so every device
        clears its unread count together."""
        clean = _clean_read_seq(raw)
        if clean is None:
            return 400, {
                "ok": False,
                "code": "invalid_read_seq",
                "error": "read_seq must be a "
                         "whole number; nothing "
                         "was changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if clean > self._transcript_seq:
                return 400, {
                    "ok": False,
                    "code": "invalid_read_seq",
                    "error": "read_seq is past "
                             "the latest synced "
                             "message; nothing "
                             "was changed"}
            if self._read_seq is not None and \
                    clean <= self._read_seq:
                return 200, {
                    "ok": True,
                    "already_set": True,
                    "read_seq": self._read_seq,
                    **base}
            self._read_seq = clean
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "read_seq": self._read_seq,
                **base}

    def set_draft(
            self, raw_draft: Any,
            raw_base_rev: Any,
            raw_device: Any = None
            ) -> tuple[int, dict[str, Any]]:
        """Record the synced composer draft.

        Revision-guarded: an edit lands only
        on the revision it was based on, so a
        stale device gets a 409 carrying the
        current draft and can never silently
        overwrite a newer one. The draft is
        re-validated server-side (bounded
        text, shape-checked quote, attachment
        count only — never bytes); junk
        refuses and is never stored or
        echoed. Only the random per-browser
        device tag rides with it (claimed
        names never ride, junk strips), so
        another device can name where the
        draft was written or cleared from the
        label already synced with presence.
        It rides every transcript sync, so a
        half-written message follows the
        owner across devices and never sends
        itself."""
        if isinstance(raw_base_rev, bool) or \
                not isinstance(raw_base_rev, int) or \
                raw_base_rev < 0:
            return 400, {
                "ok": False,
                "code": "invalid_draft",
                "error": "base_rev must be a "
                         "whole number; nothing "
                         "was changed"}
        if raw_draft is None:
            clean = None
        elif isinstance(raw_draft, dict) and \
                not raw_draft.get("text") and \
                not raw_draft.get("quote") and \
                not raw_draft.get("attach"):
            clean = None
        else:
            clean = _clean_synced_draft(raw_draft)
            if clean is None:
                return 400, {
                    "ok": False,
                    "code": "invalid_draft",
                    "error": "draft must be "
                             "bounded composer "
                             "text with an optional "
                             "reply quote and "
                             "attachment count; "
                             "nothing was changed"}
        with self._lock:
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            if isinstance(clean, dict) and \
                    isinstance(clean.get("quote"), dict):
                # Never store claimed/stale quote words: the
                # snapshot rebuilds from the current entry,
                # so a stale device cannot resurrect words
                # edited out or deleted since it drafted.
                rebuilt = self._pending_quote_locked(
                    clean["quote"])
                if rebuilt is not None:
                    clean["quote"] = rebuilt
            current = self._composer_draft
            if raw_base_rev != current["rev"]:
                return 409, {
                    "ok": False,
                    "code": "draft_conflict",
                    "error": "the draft changed "
                             "on another device; "
                             "yours was kept there "
                             "and nothing was "
                             "overwritten",
                    "composer_draft":
                        self._draft_snapshot_locked(),
                    **base}
            held = current["draft"]
            same = (clean is None and
                    held is None) or (
                clean is not None and
                held is not None and
                clean.get("text") ==
                held.get("text") and
                clean.get("attach") ==
                held.get("attach") and
                clean.get("quote") ==
                held.get("quote") and
                bool(clean.get("truncated")) ==
                bool(held.get("truncated")))
            tag = raw_device if isinstance(
                raw_device, str) and \
                _PLACE_DEVICE_RE.match(
                    raw_device) else ""
            if same:
                # Same words: no revision churn,
                # but a valid tag from the device
                # now holding the draft re-origins
                # it; a junk tag never erases a
                # known origin.
                if tag and current.get(
                        "device") != tag:
                    self._composer_draft = {
                        "rev": current["rev"],
                        "draft": held,
                        "device": tag}
                    self._persist_transcript_locked()
                return 200, {
                    "ok": True,
                    "already_set": True,
                    "composer_draft":
                        self._draft_snapshot_locked(),
                    **base}
            held_draft: dict[str, Any] = {
                "rev": current["rev"] + 1,
                "draft": clean}
            if tag:
                held_draft["device"] = tag
            self._composer_draft = held_draft
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                "composer_draft":
                    self._draft_snapshot_locked(),
                **base}

    def _outbox_snapshot_locked(
            self) -> dict[str, Any]:
        return {
            "outbox_items": [
                dict(i) for i in self._outbox_items],
            "outbox_cancelled":
                list(self._outbox_cancelled),
            "latest_seq": self._transcript_seq,
            "epoch": self._transcript_epoch}

    def outbox_cancelled(self, client_id: str) -> bool:
        """Whether this send was cancelled
        from another device (tombstone)."""
        with self._lock:
            return client_id in self._outbox_cancelled

    def set_outbox(
            self, raw_action: Any,
            raw_client_id: Any,
            raw_item: Any = None
            ) -> tuple[int, dict[str, Any]]:
        """Sync one queued-send preview.

        ``register`` upserts the preview
        (capped words + descriptors only,
        re-validated; payload bytes are
        stripped, never stored), ``remove``
        drops it when the origin device
        delivered or finally failed it,
        ``cancel`` drops it and leaves a
        tombstone the message intake
        refuses, and ``ack`` clears a
        tombstone the origin device has
        honoured. Cancelling or registering
        an already-delivered send refuses:
        exactly-once already happened.
        Junk refuses and is never stored
        or echoed."""
        if raw_action not in (
                "register", "remove", "cancel",
                "ack") or not isinstance(
                raw_client_id, str) or \
                not _ENTRY_ID_RE.match(raw_client_id):
            return 400, {
                "ok": False, "code": "invalid_outbox",
                "error": "action must be register, "
                         "remove, cancel or ack "
                         "with a send id; nothing "
                         "was changed"}
        item = None
        if raw_action == "register":
            item = _clean_synced_outbox_item(raw_item)
            if item is None or \
                    item["client_id"] != raw_client_id:
                return 400, {
                    "ok": False,
                    "code": "invalid_outbox",
                    "error": "item must be a "
                             "queued-send preview "
                             "(capped words, "
                             "attachment descriptors "
                             "only); nothing was "
                             "changed"}
        with self._lock:
            delivered = any(
                r["client_id"] == raw_client_id
                for r in self._delivered)
            if raw_action in ("register", "cancel") \
                    and delivered:
                return 409, {
                    "ok": False,
                    "code":
                        "outbox_already_delivered",
                    "error": "that queued message "
                             "already reached Devon "
                             "— it cannot be "
                             "cancelled or queued "
                             "again",
                    **self._outbox_snapshot_locked()}
            if raw_action == "register" and \
                    raw_client_id in \
                    self._outbox_cancelled:
                return 409, {
                    "ok": False,
                    "code": "outbox_cancelled",
                    "error": "that queued message "
                             "was cancelled on "
                             "another device — it "
                             "will not be sent",
                    **self._outbox_snapshot_locked()}
            if raw_action == "register":
                assert item is not None
                existing = [
                    i for i in self._outbox_items
                    if i["client_id"] == raw_client_id]
                if not existing and len(
                        self._outbox_items) >= \
                        _OUTBOX_SYNC_MAX_ITEMS:
                    return 409, {
                        "ok": False,
                        "code": "outbox_limit",
                        "error": "at most "
                                 f"{_OUTBOX_SYNC_MAX_ITEMS} "
                                 "queued previews can "
                                 "sync at once — "
                                 "nothing was changed",
                        **self._outbox_snapshot_locked()}
                if existing and existing[0] == item:
                    return 200, {
                        "ok": True,
                        "already_set": True,
                        **self._outbox_snapshot_locked()}
                self._outbox_items = [
                    i for i in self._outbox_items
                    if i["client_id"] != raw_client_id
                ] + [item]
                self._outbox_items.sort(
                    key=lambda i: (
                        i.get("queued_ts") or 0,
                        i["client_id"]))
            elif raw_action == "remove":
                kept = [
                    i for i in self._outbox_items
                    if i["client_id"] != raw_client_id]
                if len(kept) == len(self._outbox_items):
                    return 200, {
                        "ok": True,
                        "already_set": True,
                        **self._outbox_snapshot_locked()}
                self._outbox_items = kept
            elif raw_action == "cancel":
                self._outbox_items = [
                    i for i in self._outbox_items
                    if i["client_id"] != raw_client_id]
                if raw_client_id not in \
                        self._outbox_cancelled:
                    self._outbox_cancelled.append(
                        raw_client_id)
                    cap = _OUTBOX_CANCELLED_MAX
                    if len(self._outbox_cancelled) > cap:
                        del self._outbox_cancelled[
                            :len(self._outbox_cancelled)
                            - cap]
            else:  # ack
                kept_ids = [
                    c for c in self._outbox_cancelled
                    if c != raw_client_id]
                if len(kept_ids) == len(
                        self._outbox_cancelled):
                    return 200, {
                        "ok": True,
                        "already_set": True,
                        **self._outbox_snapshot_locked()}
                self._outbox_cancelled = kept_ids
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                **self._outbox_snapshot_locked()}


    def _undelivered_snapshot_locked(
            self) -> dict[str, Any]:
        return {
            "undelivered_items": [
                dict(i)
                for i in self._undelivered_items],
            "undelivered_resolved":
                list(self._undelivered_resolved),
            "latest_seq": self._transcript_seq,
            "epoch": self._transcript_epoch}

    def set_undelivered(
            self, raw_action: Any,
            raw_client_id: Any,
            raw_item: Any = None
            ) -> tuple[int, dict[str, Any]]:
        """Sync one finally-failed send.

        ``register`` upserts capped words +
        descriptors (re-validated; payload
        bytes stripped, never stored),
        ``resolve`` drops it and leaves a
        tombstone so a stale device cannot
        resurrect a dismissed/resent send,
        and ``ack`` clears a tombstone the
        origin device has honoured.
        Registering a resolved or already-
        delivered send refuses. Junk refuses
        and is never stored or echoed."""
        if raw_action not in (
                "register", "resolve", "ack") or \
                not isinstance(raw_client_id, str) or \
                not _ENTRY_ID_RE.match(raw_client_id):
            return 400, {
                "ok": False,
                "code": "invalid_undelivered",
                "error": "action must be register, "
                         "resolve or ack with a "
                         "send id; nothing was "
                         "changed"}
        item = None
        if raw_action == "register":
            item = _clean_synced_undelivered_item(
                raw_item)
            if item is None or \
                    item["client_id"] != raw_client_id:
                return 400, {
                    "ok": False,
                    "code": "invalid_undelivered",
                    "error": "item must be a "
                             "failed-send record "
                             "(capped words, "
                             "attachment descriptors "
                             "only); nothing was "
                             "changed"}
        with self._lock:
            if raw_action == "register":
                if raw_client_id in \
                        self._undelivered_resolved:
                    return 409, {
                        "ok": False,
                        "code": "undelivered_resolved",
                        "error": "that failed message "
                                 "was already "
                                 "dismissed or resent "
                                 "on another device",
                        **self.
                        _undelivered_snapshot_locked()}
                if any(r["client_id"] ==
                       raw_client_id
                       for r in self._delivered):
                    return 409, {
                        "ok": False,
                        "code":
                            "undelivered_already_"
                            "delivered",
                        "error": "that message "
                                 "already reached "
                                 "Devon",
                        **self.
                        _undelivered_snapshot_locked()}
                assert item is not None
                existing = [
                    i for i in self._undelivered_items
                    if i["client_id"] == raw_client_id]
                if not existing and len(
                        self._undelivered_items) >= \
                        _UNDELIVERED_SYNC_MAX_ITEMS:
                    return 409, {
                        "ok": False,
                        "code": "undelivered_limit",
                        "error": "at most "
                                 f"{_UNDELIVERED_SYNC_MAX_ITEMS} "
                                 "failed sends can "
                                 "sync at once — "
                                 "nothing was changed",
                        **self.
                        _undelivered_snapshot_locked()}
                if existing and existing[0] == item:
                    return 200, {
                        "ok": True,
                        "already_set": True,
                        **self.
                        _undelivered_snapshot_locked()}
                self._undelivered_items = [
                    i for i in self._undelivered_items
                    if i["client_id"] != raw_client_id
                ] + [item]
                self._undelivered_items.sort(
                    key=lambda i: (
                        i.get("ts") or 0,
                        i["client_id"]))
            elif raw_action == "resolve":
                self._undelivered_items = [
                    i for i in self._undelivered_items
                    if i["client_id"] != raw_client_id]
                if raw_client_id not in \
                        self._undelivered_resolved:
                    self._undelivered_resolved.append(
                        raw_client_id)
                    cap = _OUTBOX_CANCELLED_MAX
                    if len(self._undelivered_resolved) \
                            > cap:
                        del self._undelivered_resolved[
                            :len(
                                self.
                                _undelivered_resolved)
                            - cap]
            else:  # ack
                kept_ids = [
                    c for c in
                    self._undelivered_resolved
                    if c != raw_client_id]
                if len(kept_ids) == len(
                        self._undelivered_resolved):
                    return 200, {
                        "ok": True,
                        "already_set": True,
                        **self.
                        _undelivered_snapshot_locked()}
                self._undelivered_resolved = kept_ids
            self._persist_transcript_locked()
            return 200, {
                "ok": True,
                **self._undelivered_snapshot_locked()}

    def _reaction_snapshots_locked(
            self) -> list[dict[str, Any]]:
        """Current reactions, oldest entry first. Lock held.

        A reaction whose entry was deleted is dropped at delete
        time; one whose entry aged out of the retained window
        still rides (id + emoji + entry seq) so a device that
        kept the entry renders it and the this-browser floor
        can hide it — it carries no words, so nothing stale
        can leak.
        """
        out = []
        for r in self._reactions:
            snap: dict[str, Any] = {
                "id": str(r.get("id") or ""),
                "seq": int(r.get("seq") or 0),
                "emoji": str(r.get("emoji") or "")}
            device = r.get("device")
            if isinstance(device, str) and \
                    _PLACE_DEVICE_RE.match(device):
                snap["device"] = device
            out.append(snap)
        return out

    def set_reaction(
            self, entry_id: str,
            emoji: str,
            device: Any = None) -> tuple[int, dict[str, Any]]:
        """Place/clear the owner seat's reaction; (status, payload).

        One reaction per entry: the same emoji again (or an
        empty emoji) clears it, another emoji replaces it.
        Any role may be reacted to. A forged id refuses as
        unknown, a deleted entry cannot be newly reacted to,
        and over the bounded cap reacting to a new entry
        refuses naming the bound. Clearing a reaction whose
        target aged out still works. A real change delivers
        the Telegram group-reaction shape to the runtime
        (``meta.service == "reaction"`` with reaction_new /
        reaction_old); an idempotent no-change delivers
        nothing, so toggling cannot spam Devon.
        """
        if emoji != "" and emoji not in _REACTION_EMOJIS:
            return 400, {
                "ok": False, "code": "invalid_emoji",
                "error": "emoji must be one of " +
                         " ".join(_REACTION_EMOJIS) +
                         " (or empty to clear); nothing "
                         "was changed"}
        delivery: ChatMessage | None = None
        with self._lock:
            target = None
            for entry in self._transcript:
                if entry.get("id") == entry_id:
                    target = entry
                    break
            existing = None
            for record in self._reactions:
                if record.get("id") == entry_id:
                    existing = record
                    break
            base = {"latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}
            current = str(existing.get("emoji") or "") \
                if existing is not None else ""
            # Toggle: same emoji again clears.
            want = "" if emoji == current else emoji
            if want == current:
                if not current and target is None:
                    return 404, {
                        "ok": False, "code": "entry_unknown",
                        "error": "that message is not in the "
                                 "synced transcript (it may "
                                 "have been cleared or aged "
                                 "out); nothing was changed"}
                return 200, {
                    "ok": True, "emoji": current,
                    "already_reacted": bool(current),
                    "already_cleared": not current,
                    "reactions":
                        self._reaction_snapshots_locked(),
                    **base}
            if want:
                if target is None:
                    return 404, {
                        "ok": False, "code": "entry_unknown",
                        "error": "that message is not in the "
                                 "synced transcript (it may "
                                 "have been cleared or aged "
                                 "out); nothing was changed"}
                if target.get("deleted") is True:
                    return 409, {
                        "ok": False, "code": "entry_deleted",
                        "error": "that message was deleted; "
                                 "it cannot be reacted to"}
                cap = _MAX_REACTIONS or 500
                if existing is None and \
                        len(self._reactions) >= cap:
                    return 409, {
                        "ok": False,
                        "code": "reaction_limit_reached",
                        "error": f"at most {cap} messages can "
                                 "carry a reaction; clear one "
                                 "first — nothing was changed"}
            elif existing is None:
                if target is None:
                    return 404, {
                        "ok": False, "code": "entry_unknown",
                        "error": "that message is not in the "
                                 "synced transcript (it may "
                                 "have been cleared or aged "
                                 "out); nothing was changed"}
                return 200, {
                    "ok": True, "emoji": "",
                    "already_cleared": True,
                    "reactions":
                        self._reaction_snapshots_locked(),
                    **base}
            if want:
                record = {
                    "id": entry_id,
                    "seq": int(target.get("seq") or 0)
                    if target is not None else
                    int(existing.get("seq") or 0),
                    "emoji": want,
                    "reacted_ts": time.time()}
                # Origin is the device that placed the
                # current emoji: a replace re-origins, a
                # junk/missing tag leaves it honestly
                # unnamed rather than claiming the old one.
                if isinstance(device, str) and \
                        _PLACE_DEVICE_RE.match(device):
                    record["device"] = device
                if existing is not None:
                    self._reactions = [
                        record if r.get("id") == entry_id
                        else r for r in self._reactions]
                else:
                    self._reactions.append(record)
                    self._reactions.sort(
                        key=lambda r: int(r.get("seq") or 0))
            else:
                self._reactions = [
                    r for r in self._reactions
                    if r.get("id") != entry_id]
            self._persist_transcript_locked()
            result = {
                "ok": True, "emoji": want,
                "reactions": self._reaction_snapshots_locked(),
                **base}
            if self._handler is not None:
                delivery = ChatMessage(
                    chat=self.chat, incoming=True, text="",
                    sender="you", message_id=entry_id,
                    meta={"surface": "web-console",
                          "service": "reaction",
                          "reaction_new": [want] if want else [],
                          "reaction_old":
                              [current] if current else [],
                          "reacted_message_id": entry_id,
                          "reacted_role":
                              str(target.get("role") or "")
                              if target is not None else ""})
        if delivery is not None and self._handler is not None:
            self._deliver(self._handler, delivery)
        return 200, result

    def import_transcript(
            self, raw_entries: list[Any]) -> dict[str, Any]:
        """Merge a browser's pre-sync local history, deduped by id.

        Every entry is rebuilt through the same validation the
        UIs apply locally; malformed and undelivered entries are
        skipped and counted, never stored. Re-importing the same
        history (another tab, a retry) imports nothing twice.
        """
        imported = duplicates = skipped = 0
        with self._lock:
            known = {e["id"] for e in self._transcript}
            by_id = {e["id"]: e for e in self._transcript}
            for raw_entry in raw_entries:
                entry = _clean_transcript_entry(raw_entry)
                if entry is None or not entry.get("id"):
                    skipped += 1
                    continue
                if entry["id"] in known:
                    duplicates += 1
                    continue
                if "quote" in entry:
                    # Imported quotes are client claims until the
                    # target resolves in the synced transcript
                    # (already here, or earlier in this batch):
                    # replace with the server snapshot, else keep
                    # only the id labelled unresolved — claimed
                    # words never enter synced history as fact.
                    target = by_id.get(entry["quote"]["id"])
                    entry["quote"] = (
                        _quote_snapshot(target) if target is not None
                        else {"id": entry["quote"]["id"],
                              "unresolved": True})
                self._transcript_seq += 1
                entry["seq"] = self._transcript_seq
                entry["ts"] = time.time()
                self._transcript.append(entry)
                known.add(entry["id"])
                by_id[entry["id"]] = entry
                imported += 1
            if imported:
                self._trim_transcript_locked()
                self._persist_transcript_locked()
            return {"imported": imported, "duplicates": duplicates,
                    "skipped": skipped,
                    "latest_seq": self._transcript_seq,
                    "epoch": self._transcript_epoch}

    def clear_transcript(self) -> dict[str, Any]:
        """Clear the synced transcript everywhere (epoch bump).

        Seq keeps climbing so no stale cursor aliases a future
        entry; synced browsers see the epoch change and drop their
        synced copy. Devon's memory and session are untouched.
        """
        with self._lock:
            cleared_media: list[str] = []
            cleared_ids: list[str] = []
            for entry in self._transcript:
                cleared_media.extend(
                    self._entry_media_ids(entry))
                cleared_ids.append(str(entry.get("id") or ""))
            self._transcript = []
            self._transcript_updates = []
            # Cleared media bytes go too: clear-everywhere
            # must not leave photos fetchable by id.
            self._drop_unreferenced_media_locked(cleared_media)
            # Cleared reply parts go too, cursors advanced:
            # a lagging tab (or legacy drain) must not
            # resurrect cleared words, and must not be told
            # they merely expired.
            self._purge_parts_locked(
                cleared_ids, advance_cursors=True)
            self._pins = []
            self._saved = []
            self._reactions = []
            self._reminders = []
            self._persist_reminders_locked()
            if self._rebuild_pending_quotes_locked():
                self._persist_scheduled_locked()
            # Dedupe identity survives the clear (a retry
            # still answers duplicate, never redelivers);
            # its quote/descriptor copies go wordless.
            self._rebuild_delivered_locked()
            self._transcript_epoch += 1
            self._persist_transcript_locked()
            return {"epoch": self._transcript_epoch,
                    "latest_seq": self._transcript_seq}

    # ── persisted media store ───────────────────────────────────────────────
    #
    # Layout inside ``media_dir``: ``<opaque-id>.bin`` byte copies and
    # one ``index.json`` (id -> mime/kind/name/size/expires/seen). The
    # original server path and the console credential never touch
    # disk. Writes are tmp-file + os.replace (atomic on the same
    # filesystem); a corrupt or hostile index degrades to an empty
    # registry with a log line, never a crash and never a guess.

    def _media_store_paths(self, media_id: str) -> tuple[str, str]:
        return (os.path.join(self.media_dir, "index.json"),
                os.path.join(self.media_dir, media_id + ".bin"))

    def _ensure_media_dir(self) -> None:
        os.makedirs(self.media_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.media_dir, 0o700)
        except OSError:
            pass

    @staticmethod
    def _atomic_write(path: str, body: bytes) -> None:
        tmp = f"{path}.tmp-{os.getpid()}-{secrets.token_hex(6)}"
        try:
            with open(tmp, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _persist_media_index_locked(self) -> None:
        """Write the stored-entries index atomically. Lock held.

        Failure degrades to memory-only for new entries (logged,
        surfaced in health); it never breaks a send already captured.
        """
        if not self.media_dir:
            return
        items = {
            media_id: {key: entry[key] for key in
                       ("mime", "kind", "name", "size", "expires",
                        "seen")}
            for media_id, entry in self._media.items()
            if entry.get("stored")
        }
        payload = json.dumps(
            {"version": 1, "items": items},
            sort_keys=True).encode()
        try:
            self._ensure_media_dir()
            index_path, _bin = self._media_store_paths("")
            self._atomic_write(index_path, payload)
            self._media_store_error = ""
        except OSError as exc:
            self._media_store_error = type(exc).__name__
            _log.warning("web media store index write failed (%s); "
                         "media stays fetchable in-process only",
                         type(exc).__name__)

    def _drop_media_locked(self, media_id: str) -> bool:
        """Remove one entry (+ its stored bytes). Lock held.

        Returns True when a stored entry was removed, so the caller
        knows the on-disk index needs rewriting.
        """
        entry = self._media.pop(media_id, None)
        if entry is None:
            return False
        if entry.get("stored"):
            _index, bin_path = self._media_store_paths(media_id)
            try:
                os.unlink(bin_path)
            except OSError:
                pass
            return True
        if entry.get("owned"):
            # An upload temp file this adapter created (no media
            # store configured): ours to remove on expiry/evict.
            # A send_media source path is never owned and never
            # unlinked here.
            try:
                os.unlink(str(entry.get("path") or ""))
            except OSError:
                pass
        return False

    def _sweep_media_locked(self, now: float,
                            keep_id: str = "") -> bool:
        """Expire/evict past TTL, item and store-byte caps. Lock held."""
        changed = False
        if _MEDIA_TTL_SECONDS:
            for media_id in [k for k, v in self._media.items()
                             if now > v["expires"] and k != keep_id]:
                changed = self._drop_media_locked(media_id) or changed
        oldest_first = sorted(self._media.items(),
                              key=lambda kv: kv[1]["seen"])
        if _MAX_MEDIA_ITEMS and len(self._media) > _MAX_MEDIA_ITEMS:
            for media_id, _entry in oldest_first[
                    :len(self._media) - _MAX_MEDIA_ITEMS]:
                if media_id != keep_id:
                    changed = (self._drop_media_locked(media_id)
                               or changed)
        if self.media_dir and _MEDIA_STORE_MAX_BYTES:
            total = sum(int(v["size"]) for v in self._media.values()
                        if v.get("stored"))
            for media_id, entry in oldest_first:
                if total <= _MEDIA_STORE_MAX_BYTES:
                    break
                if media_id == keep_id or not entry.get("stored"):
                    continue
                if media_id in self._media:
                    total -= int(entry["size"])
                    changed = (self._drop_media_locked(media_id)
                               or changed)
        return changed

    def _load_media_store_locked(self, *,
                                 sweep_orphans: bool = False) -> None:
        """Merge the on-disk index into the registry. Lock held.

        Every field is re-validated (id shape, mime allowlist, kind,
        sanitized name, size within cap and matching the stored
        bytes, numeric expiry); anything else is dropped, expired
        entries are swept with their bytes, and orphan byte files
        are removed at startup. Corrupt JSON quarantines the index
        and starts empty — honest 410s, never a crash.
        """
        if not self.media_dir:
            return
        now = time.time()
        index_path, _bin = self._media_store_paths("")
        try:
            with open(index_path, "rb") as handle:
                raw = handle.read(4_000_001)
        except FileNotFoundError:
            raw = b""
        except OSError as exc:
            self._media_store_error = type(exc).__name__
            _log.warning("web media store index unreadable (%s); "
                         "starting with an empty registry",
                         type(exc).__name__)
            return
        items: dict[str, Any] = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if (not isinstance(parsed, dict)
                        or parsed.get("version") != 1
                        or not isinstance(parsed.get("items"), dict)):
                    raise ValueError("bad index shape")
                items = parsed["items"]
            except ValueError:
                self._media_store_error = "corrupt_index"
                _log.warning("web media store index corrupt; "
                             "quarantining it and starting empty")
                try:
                    os.replace(
                        index_path,
                        f"{index_path}.corrupt-{int(now)}")
                except OSError:
                    pass
                items = {}
        changed = False
        for media_id, entry in items.items():
            if media_id in self._media:
                continue
            if (not isinstance(media_id, str)
                    or not _MEDIA_ID_RE.match(media_id)
                    or not isinstance(entry, dict)):
                changed = True
                continue
            mime = str(entry.get("mime") or "").lower()
            if mime not in _MEDIA_MIME_ALLOW:
                mime = "application/octet-stream"
            kind = str(entry.get("kind") or "")
            if kind not in ("image", "audio", "video", "document"):
                kind = "document"
            try:
                size = int(entry.get("size"))
                expires = float(entry.get("expires"))
                seen = float(entry.get("seen"))
            except (TypeError, ValueError, OverflowError):
                changed = True
                continue
            _index, bin_path = self._media_store_paths(media_id)
            if (_MAX_MEDIA_BYTES and size > _MAX_MEDIA_BYTES) \
                    or size < 0 or now > expires:
                changed = True
                try:
                    os.unlink(bin_path)
                except OSError:
                    pass
                continue
            try:
                if os.path.getsize(bin_path) != size:
                    changed = True
                    try:
                        os.unlink(bin_path)
                    except OSError:
                        pass
                    continue
            except OSError:
                changed = True
                continue
            name = "".join(
                c for c in os.path.basename(str(entry.get("name")
                                                 or ""))
                if c.isprintable() and c not in '"\\/').strip(" .")
            self._media[media_id] = {
                "path": bin_path, "mime": mime, "kind": kind,
                "name": name[:120] or "media", "size": size,
                "expires": expires, "seen": seen, "stored": True,
            }
        if self._media_drop_pending:
            # Bytes whose last retained entry was deleted,
            # cleared or trimmed before this load (a load-time
            # trim runs before the store loads) drop here
            # instead of resurrecting fetchable by id.
            pending = list(self._media_drop_pending)
            self._drop_unreferenced_media_locked(pending)
            changed = True
        if sweep_orphans:
            try:
                names = os.listdir(self.media_dir)
            except OSError:
                names = []
            for name in names:
                stem, dot, ext = name.rpartition(".")
                orphan = (
                    (ext == "bin" and _MEDIA_ID_RE.match(stem)
                     and stem not in self._media)
                    or ".tmp-" in name)
                if orphan:
                    try:
                        os.unlink(os.path.join(self.media_dir, name))
                    except OSError:
                        pass
        changed = self._sweep_media_locked(now) or changed
        if changed:
            self._persist_media_index_locked()

    def register_upload(self, body: bytes, *, name: str, mime: str,
                        kind: str, caption: str = "",
                        ) -> tuple[dict[str, Any], str]:
        """Store one owner upload; return (descriptor, local path).

        The bytes join the same bounded media registry as media
        replies, so the synced transcript descriptor re-fetches on
        other devices inside the TTL and expiry/eviction honesty
        is shared. With a media store configured the copy persists
        across a bot restart under the opaque id; without one (or
        when the store write fails) the bytes land in an owned
        temp file the registry unlinks on expiry. The path is
        server-side only — the descriptor carries no path and no
        credential. Raises OSError only when no storage at all
        could be written, so the caller can refuse honestly
        instead of delivering a message whose media vanished.
        """
        media_id = secrets.token_urlsafe(24)
        now = time.time()
        stored_path = ""
        if self.media_dir:
            _index, bin_path = self._media_store_paths(media_id)
            try:
                self._ensure_media_dir()
                self._atomic_write(bin_path, body)
                stored_path = bin_path
            except OSError as exc:
                self._media_store_error = type(exc).__name__
                _log.warning(
                    "web media store write failed (%s); upload "
                    "stays fetchable in-process only",
                    type(exc).__name__)
        path = stored_path
        if not path:
            ext = os.path.splitext(name)[1].lower()
            if not re.match(r"^\.[a-z0-9]{1,10}$", ext):
                ext = mimetypes.guess_extension(mime) or ".bin"
            fd, path = tempfile.mkstemp(
                prefix="devon-upload-", suffix=ext)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(body)
                os.chmod(path, 0o600)
            except BaseException:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                raise
        with self._lock:
            self._media[media_id] = {
                "path": path, "mime": mime, "kind": kind,
                "name": name, "size": len(body),
                "expires": now + (_MEDIA_TTL_SECONDS or 3600),
                "seen": now, "stored": bool(stored_path),
                "owned": not stored_path,
            }
            swept = self._sweep_media_locked(now, keep_id=media_id)
            if stored_path or swept:
                self._persist_media_index_locked()
        descriptor = {
            "id": media_id, "media_kind": kind, "kind": kind,
            "mime": mime, "name": name, "size": len(body),
            "caption": caption,
            "expires_in": int(_MEDIA_TTL_SECONDS or 3600),
        }
        return descriptor, path

    def send_media(self, chat: ChatRef, media: MediaRef, *, caption: str = "",
                   parse_mode: str = "", reply_to: str = "") -> SendResult:
        """Capture a media reply the browser can actually render.

        The part carries an opaque id plus kind/mime/name/size/caption
        — never the server path. Bytes are fetched separately from
        ``GET /console/media`` with the token in a header, so no
        credential rides a URL. View-once, missing, unreadable and
        oversized media deliver an honest unavailable note instead of
        a bare ``[media]`` line or a silent blank.
        """
        caption = str(caption or "")
        reason = ""
        size = 0
        if getattr(media, "view_once", False):
            reason = ("view-once media cannot be shown on the web "
                      "console")
        else:
            try:
                stat = os.stat(str(media.path or ""))
                if not os.path.isfile(str(media.path or "")):
                    reason = "the media file is no longer available"
                else:
                    size = int(stat.st_size)
                    if _MAX_MEDIA_BYTES and size > _MAX_MEDIA_BYTES:
                        reason = (
                            f"the media is too large for the web "
                            f"console ({size} bytes, limit "
                            f"{_MAX_MEDIA_BYTES})")
            except OSError:
                reason = "the media file is no longer available"
        if reason:
            text = f"[media unavailable: {reason}]"
            if caption:
                text += f" — {caption}"
            return self.send(chat, text, reply_to=reply_to)
        mime = _media_mime(media)
        kind = _media_kind(media, mime)
        name = _media_name(media, mime)
        media_id = secrets.token_urlsafe(24)
        now = time.time()
        stored_path = ""
        if self.media_dir:
            # Copy the bytes under the opaque id so the part stays
            # fetchable across a bot restart (and after the original
            # file is cleaned up). A source that vanished or grew
            # past the cap since the stat is an honest unavailable
            # note; a store that cannot be written degrades to the
            # in-process registry, logged and shown in health.
            try:
                with open(str(media.path), "rb") as handle:
                    body = handle.read(
                        (_MAX_MEDIA_BYTES or size) + 1)
            except OSError:
                body = None
            if body is None or (_MAX_MEDIA_BYTES
                                and len(body) > _MAX_MEDIA_BYTES):
                reason = ("the media file is no longer available"
                          if body is None else
                          f"the media is too large for the web "
                          f"console (limit {_MAX_MEDIA_BYTES})")
                text = f"[media unavailable: {reason}]"
                if caption:
                    text += f" — {caption}"
                return self.send(chat, text, reply_to=reply_to)
            size = len(body)
            _index, bin_path = self._media_store_paths(media_id)
            try:
                self._ensure_media_dir()
                self._atomic_write(bin_path, body)
                stored_path = bin_path
            except OSError as exc:
                self._media_store_error = type(exc).__name__
                _log.warning(
                    "web media store write failed (%s); media "
                    "stays fetchable in-process only",
                    type(exc).__name__)
        with self._lock:
            self._media[media_id] = {
                "path": stored_path or str(media.path),
                "mime": mime, "kind": kind,
                "name": name, "size": size,
                "expires": now + (_MEDIA_TTL_SECONDS or 3600),
                "seen": now, "stored": bool(stored_path),
            }
            swept = self._sweep_media_locked(now, keep_id=media_id)
            if stored_path or swept:
                self._persist_media_index_locked()
        part = {"kind": "media", "media": {
            "id": media_id, "media_kind": kind, "kind": kind,
            "mime": mime, "name": name, "size": size,
            "caption": caption,
            "expires_in": int(_MEDIA_TTL_SECONDS or 3600),
        }}
        self._append_part(chat, part)
        self.stats["sent"] += 1
        return SendResult(ok=True, platform=self.name,
                          message_id=f"web-{int(time.time() * 1000)}")

    def _media_entry(self, media_id: str) -> dict[str, Any] | None:
        """Live registry entry for one media id, or ``None``.

        ``None`` covers unknown and expired alike -- the caller
        answers one honest 410 and no path or reason detail leaks.
        """
        now = time.time()
        with self._lock:
            entry = self._media.get(media_id)
            if entry is None and self.media_dir:
                # A store written after this adapter started (the
                # previous process, a sibling instance) is picked
                # up on miss instead of answering a false 410.
                self._load_media_store_locked()
                entry = self._media.get(media_id)
            if entry is None:
                return None
            if now > entry["expires"]:
                if self._drop_media_locked(media_id):
                    self._persist_media_index_locked()
                return None
            return dict(entry)

    def _drop_media_entry(self, media_id: str) -> None:
        """Drop a vanished/grown/corrupt entry so later fetches
        answer the same honest 410 without re-reading a broken
        store."""
        with self._lock:
            if self._drop_media_locked(media_id):
                self._persist_media_index_locked()
            else:
                self._media.pop(media_id, None)

    def media_stream(self, media_id: str,
                     ) -> tuple[Any, int, str, str, str] | None:
        """Open handle + size + mime + name + kind, or ``None``.

        The streaming twin of :meth:`media_bytes`: the caller seeks
        and reads bounded chunks, so a large video is never loaded
        whole. The caller owns and must close the handle. ``None``
        covers unknown, expired, evicted, vanished and
        grown-past-the-cap alike.
        """
        entry = self._media_entry(media_id)
        if entry is None:
            return None
        try:
            if not os.path.isfile(entry["path"]):
                raise OSError("vanished")
            size = os.path.getsize(entry["path"])
            if _MAX_MEDIA_BYTES and size > _MAX_MEDIA_BYTES:
                raise OSError("grown past cap")
            if entry.get("stored") and size != int(entry["size"]):
                raise OSError("stored size mismatch")
            handle = open(entry["path"], "rb")
        except OSError:
            self._drop_media_entry(media_id)
            return None
        return handle, size, entry["mime"], entry["name"], entry["kind"]

    def media_bytes(self, media_id: str,
                    ) -> tuple[bytes, str, str, str] | None:
        """Bytes + mime + name + kind for one media id, or ``None``.

        Kept for callers that genuinely need the whole body; the
        HTTP surfaces stream via :meth:`media_stream` instead.
        """
        found = self.media_stream(media_id)
        if found is None:
            return None
        handle, _size, mime, name, kind = found
        try:
            body = handle.read((_MAX_MEDIA_BYTES or _size) + 1)
        finally:
            handle.close()
        if _MAX_MEDIA_BYTES and len(body) > _MAX_MEDIA_BYTES:
            self._drop_media_entry(media_id)
            return None
        return body, mime, name, kind

    def console_url(self) -> str:
        """The base URL the browser console talks to."""
        return f"http://{self.host}:{self.port}"

    def health(self) -> dict[str, Any]:
        info = {**super().health(),
                "note": "web console adapter: replies captured in-process"}
        info["listening"] = f"{self.host}:{self.port}" if self._server else ""
        # Store state by name only — never the directory path.
        info["media_store"] = (
            "memory-only" if not self.media_dir
            else "degraded" if self._media_store_error
            else "persisted")
        with self._lock:
            info["media_items"] = len(self._media)
            info["transcript_entries"] = len(self._transcript)
        info["transcript_store"] = (
            "memory-only" if not self.transcript_dir
            else "degraded" if self._transcript_error
            else "persisted")
        return info
