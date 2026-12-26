"""Audiosticker parity query: one validated composition for every surface.

Delegates to AudioStickerService/SessionStore (the canonical facade
chat uses) over <home>/audiosticker/sessions.db + work/. Catalog reads
(status/home/actions/help/claims/parity/limits) and scoped reads on an
absent store create nothing (read-only sqlite); scoped/content reads
and every write are POST-only at the endpoint. Tenancy is fail-closed:
scoped actions need explicit tenant_id/user_id/chat_id, and sessions
are keyed per (tenant, user, chat) so strangers never share one. A
corrupt store is unavailable/quarantined by name, never silently
emptied; a symlinked store is refused. Builds convert with the real
ffmpeg pipeline when present (honest unavailable when absent) and
send over a fake transport; every protocol field claim stays labelled
unverified -- a built audio sticker here is sent-unverified at best,
never "delivered". No path, media ref, supplied id or caller value is
echoed in errors; tenant/user/chat ids and refs are stripped.
"""
from __future__ import annotations
import base64, binascii, math, os, re, shutil, sqlite3, time
from pathlib import Path
from typing import Any
READS=("status","home","actions","help","claims","parity","limits",
 "session","sessions","pack","parse","preview","waveform","exif_read")
WRITES=("arm","cancel","set_pack","submit_photo","submit_audio",
 "submit_video","command","stamp_pack")
AUDIOSTICKER_QUERY_ACTIONS=READS+WRITES
GET_READS=("status","home","actions","help","claims","parity","limits")
_ALIASES={"saudio":"command","audiosticker":"command","start":"arm","arm_session":"arm","stop":"cancel",
 "abort":"cancel","pack_set":"set_pack","photo":"submit_photo",
 "audio":"submit_audio","video":"submit_video","arm_video":"submit_video",
 "list":"sessions","ls":"sessions","show":"session",
 "pack_config":"pack","exif":"exif_read","stamp":"stamp_pack"}
_FIELDS={"text","args","tenant_id","user_id","actor_id","chat_id",
 "pack_name","pack_author","name","author","image_b64","audio_b64",
 "video_b64","webp_b64","ogg_b64","pcm_b64","seconds","animated",
 "platform","state_filter","session_id","emojis","limit","offset","root"}
_STR={"text","args","tenant_id","user_id","actor_id","chat_id",
 "pack_name","pack_author","name","author","image_b64","audio_b64",
 "video_b64","webp_b64","ogg_b64","pcm_b64","platform","state_filter",
 "session_id","root"}
_SCOPED={"session","sessions","pack"}|set(WRITES)-{"stamp_pack"}
_STATES={"armed","awaiting_audio","ready","completed","cancelled",
 "expired","failed"}
_MAX_MEDIA=32*1024*1024
def _canon(action):
 if not isinstance(action,str): return ""
 act=action.strip().lower().replace("-","_")
 return _ALIASES.get(act,act)
def audiosticker_is_write(action:Any)->bool: return _canon(action) in WRITES
def _err(k,m,**extra): return {"ok":False,"department":"audiosticker",
 "error_kind":k,"error":m,"provenance":"audiosticker organ",**extra}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],
 "total":len(items),"limit":limit,"offset":offset,
 "has_more":offset+limit<len(items)}
def _scrub(value,secrets=()):
 text=str(value)
 for s in secrets:
  if s: text=text.replace(str(s),"…")
 text=re.sub(r"'[^']*'", "'…'", text)
 text=re.sub(r"(/[^\s:,]+)+", "<path>", text)
 return text[:400]
def _home(context,root):
 if root is not None:
  if not isinstance(root,(str,os.PathLike)): return _err("bad_input","root must be a path string")
  if not str(root).strip(): return _err("bad_input","root must not be blank")
  return Path(str(root).strip()).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)): return _err("bad_input","home_path must be a path string")
 raw=str(hp).strip() if hp and str(hp).strip() else ((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 return Path(raw).expanduser()
class _FakeTransport:
 """Recording fake: builds here never touch a live route."""
 def __init__(self): self.sent=[]
 def send_audio_sticker(self,principal,proto_bytes,sticker_webp,audio_ogg,session_id):
  ref=f"fake-audiosticker-{len(self.sent)+1}"
  self.sent.append({"proto_bytes":len(proto_bytes),
                    "sticker_bytes":len(sticker_webp),
                    "audio_bytes":len(audio_ogg),"ref":ref})
  return ref
def _decode(label,value,cap):
 if not value or not value.strip(): return None,_err("bad_input",f"{label} is required")
 if len(value)>((cap+2)//3)*4+8: return None,_err("bad_input",f"{label} exceeds the size cap")
 try: data=base64.b64decode(value.strip(),validate=True)
 except (binascii.Error,ValueError): return None,_err("bad_input",f"{label} is not valid base64")
 if not data: return None,_err("bad_input",f"{label} is empty")
 if len(data)>cap: return None,_err("bad_input",f"{label} exceeds the size cap")
 return data,None

def audiosticker_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=_canon(action)
 if act not in AUDIOSTICKER_QUERY_ACTIONS: return _err("bad_input","unknown audiosticker action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 if kw.get("animated") is not None and not isinstance(kw["animated"],bool):
  return _err("bad_input","animated must be a boolean")
 for k in ("limit","offset"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)):
   return _err("bad_input",f"{k} must be an integer")
 seconds=kw.get("seconds")
 if seconds is not None and (isinstance(seconds,bool)
     or not isinstance(seconds,(int,float)) or not math.isfinite(seconds)
     or seconds<=0 or seconds>25.5):
  return _err("bad_input","seconds must be a number in (0, 25.5]")
 emojis=kw.get("emojis")
 if emojis is not None and (isinstance(emojis,str)
     or not isinstance(emojis,(list,tuple))
     or any(not isinstance(e,str) or not e.strip() for e in emojis)):
  return _err("bad_input","emojis must be a list of non-empty strings")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 def s(k): return (kw.pop(k,None) or "").strip()
 text=s("text") or s("args")
 tenant_id=s("tenant_id"); user_id=s("user_id") or s("actor_id")
 chat_id=s("chat_id")
 pack_name=s("pack_name") or s("name")
 pack_author=s("pack_author") or s("author")
 platform=s("platform").lower(); state_filter=s("state_filter").lower()
 session_id=s("session_id"); animated=kw.pop("animated",None)
 seconds=kw.pop("seconds",None)
 emojis=[e.strip() for e in (kw.pop("emojis",None) or [])]
 secrets=tuple(v for v in (tenant_id,user_id,chat_id,session_id) if v)
 # Validate payloads before touching any store.
 if act in _SCOPED and not (tenant_id and user_id and chat_id):
  return _err("bad_input",f"{act} needs tenant_id, user_id and chat_id")
 for label,val in (("tenant_id",tenant_id),("user_id",user_id),
                   ("chat_id",chat_id)):
  if val and (len(val)>256 or any(c in val for c in "\x00/\\ \t\r\n")):
   return _err("bad_input",f"{label} is not valid")
 if state_filter and state_filter not in _STATES:
  return _err("bad_input","state_filter is not a session state")
 if platform and (len(platform)>32 or not re.fullmatch(r"[a-z0-9_-]+",platform)):
  return _err("bad_input","platform is not valid")
 for label,val in (("pack_name",pack_name),("pack_author",pack_author)):
  if len(val)>128 or any(ord(c)<32 for c in val):
   return _err("bad_input",f"{label} is not valid")
 if act=="set_pack" and not (pack_name and pack_author):
  return _err("bad_input","set_pack needs pack_name and pack_author")
 if act=="stamp_pack" and not (pack_name and pack_author):
  return _err("bad_input","stamp_pack needs pack_name and pack_author")
 media={}
 specs={"submit_photo":("image_b64",_MAX_MEDIA),
        "submit_audio":("audio_b64",_MAX_MEDIA),
        "submit_video":("video_b64",_MAX_MEDIA),
        "preview":("webp_b64",500*1024+64*1024),
        "exif_read":("webp_b64",4*1024*1024),
        "stamp_pack":("webp_b64",4*1024*1024),
        "waveform":("pcm_b64",1024*1024)}
 raw={k:kw.pop(k,None) for k in
      ("image_b64","audio_b64","video_b64","webp_b64","ogg_b64","pcm_b64")}
 if act in specs:
  label,cap=specs[act]
  data,err=_decode(label,raw[label],cap)
  if err: return err
  media[label]=data
 if act=="preview":
  data,err=_decode("ogg_b64",raw["ogg_b64"],4*1024*1024)
  if err: return err
  media["ogg_b64"]=data
  if seconds is None: return _err("bad_input","preview needs seconds")
  if raw["pcm_b64"]:
   data,err=_decode("pcm_b64",raw["pcm_b64"],1024*1024)
   if err: return err
   media["pcm_b64"]=data
 if act=="command" and raw["video_b64"]:
  data,err=_decode("video_b64",raw["video_b64"],_MAX_MEDIA)
  if err: return err
  media["video_b64"]=data
 def magic(label,data):
  if label=="image_b64":
   ok=(data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")
       or data[:4]==b"RIFF" and data[8:12]==b"WEBP"
       or data.startswith((b"GIF87a",b"GIF89a")))
   return ok,"image_b64 is not a png/jpeg/webp/gif image"
  if label=="audio_b64":
   ok=(data.startswith(b"OggS") or data[:4]==b"RIFF" and data[8:12]==b"WAVE"
       or data.startswith(b"ID3") or data[:2] in (b"\xff\xfb",b"\xff\xf3",b"\xff\xf2")
       or data[4:8]==b"ftyp")
   return ok,"audio_b64 is not an ogg/wav/mp3/m4a audio file"
  if label=="video_b64":
   ok=(data[4:8]==b"ftyp" or data.startswith(b"\x1a\x45\xdf\xa3")
       or data[:4]==b"RIFF" and data[8:12]==b"AVI ")
   return ok,"video_b64 is not an mp4/webm/avi video file"
  if label=="webp_b64":
   return data[:4]==b"RIFF" and data[8:12]==b"WEBP","webp_b64 is not a WebP file"
  if label=="ogg_b64":
   return data.startswith(b"OggS"),"ogg_b64 is not an Ogg file"
  return True,""
 for label,data in media.items():
  ok,msg=magic(label,data)
  if not ok: return _err("bad_input",msg)
 parsed=None
 if act in ("parse","command"):
  if not text: return _err("bad_input",f"{act} needs text")
  from .commands import parse_command
  parsed=parse_command(text,has_video_attachment=bool(media.get("video_b64")))
  if parsed is None: return _err("bad_input","not an audiosticker command")
  if act=="command" and parsed.kind.value=="unknown":
   return _err("bad_input",_scrub(parsed.reply_hint or "unknown audiosticker command",secrets))
  if act=="command" and parsed.kind.value=="arm_video" \
      and not media.get("video_b64"):
   return _err("bad_input","command video build needs video_b64")
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 aroot=home/"audiosticker"; db=aroot/"sessions.db"; work=aroot/"work"
 if any(p.is_symlink() for p in (home,aroot,db,work)):
  return _err("refused","audiosticker store must not be a symlink")
 if db.exists():
  try: head=db.read_bytes()[:16]
  except OSError: return _err("unavailable","audiosticker store is unreadable")
  if not head.startswith(b"SQLite format 3\x00"):
   return _err("unavailable","audiosticker store is damaged; quarantined by name, refusing to empty it")
 base={"ok":True,"department":"audiosticker","action":act,
       "provenance":"audiosticker organ"}
 from .commands import HELP_TEXT, parity_plan
 from .media import MAX_AUDIO_SECONDS, MAX_WEBP_BYTES, STICKER_SIZE
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in AUDIOSTICKER_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/audiosticker","/saudio","/audiosticker cancel",
           "/audiosticker status",
           "/audiosticker pack \"Name\" \"Author\"",
           "python -m nomorals.audiosticker status"]}
 if act=="help":
  return {**base,"reply":HELP_TEXT+" Plain words work on Telegram "
          "(paired voice note) and WhatsApp."}
 if act=="claims":
  from .protocol import ALL_CLAIMS
  items=[{"name":c.name,"number":c.number,"wire_type":c.wire_type,
          "tag":c.tag,"provenance":c.provenance.value,"note":c.note}
         for c in ALL_CLAIMS]
  return {**base,**_page(items,limit,offset),
          "verification":"every field claim unverified against a live client"}
 if act=="parity":
  plans=[parity_plan(p) for p in
         ((platform,) if platform else ("whatsapp","telegram","other"))]
  items=[{"platform":p.platform,"sticker_route":p.sticker_route,
          "audio_route":p.audio_route,
          "pack_identity_route":p.pack_identity_route,
          "degraded":list(p.degraded)} for p in plans]
  return {**base,**_page(items,limit,offset)}
 if act=="limits":
  return {**base,"limits":{"sticker_size_px":STICKER_SIZE,
          "max_webp_bytes":MAX_WEBP_BYTES,
          "max_audio_seconds":MAX_AUDIO_SECONDS,
          "armed_window_s":120,"pending_audio_window_s":60,
          "note":"snippet-stated constraints, validated locally; "
                 "server limits unverified"}}
 if act=="parse":
  return {**base,"intent":{"kind":parsed.kind.value,
          "pack_name":parsed.pack_name,"pack_author":parsed.pack_author},
          "reply":_scrub(parsed.reply_hint,secrets)}
 if act=="waveform":
  from .media import waveform_from_pcm_s16le
  wave=waveform_from_pcm_s16le(media["pcm_b64"])
  return {**base,"waveform":list(wave),"buckets":len(wave)}
 if act=="exif_read":
  from .exif import WebPError, read_pack_metadata
  try: meta=read_pack_metadata(media["webp_b64"])
  except (WebPError,ValueError):
   return _err("bad_input","webp_b64 pack metadata is damaged")
  if meta is None: return _err("not_found","no pack metadata in this WebP")
  return {**base,"pack":{"pack_id":meta.pack_id,"pack_name":meta.pack_name,
          "publisher":meta.publisher,"emojis":list(meta.emojis)},
          "verification":"EXIF layout assumed-unverified"}
 if act=="stamp_pack":
  import hashlib
  from .exif import PackMetadata, WebPError, write_pack_metadata
  pack_id=hashlib.sha256(f"{pack_author}:{pack_name}".encode()).hexdigest()[:32]
  try:
   stamped=write_pack_metadata(media["webp_b64"],PackMetadata(
    pack_id=pack_id,pack_name=pack_name,publisher=pack_author,
    emojis=tuple(emojis)))
  except (WebPError,ValueError):
   return _err("bad_input","webp_b64 is damaged")
  return {**base,"webp_b64":base64.b64encode(stamped).decode(),
          "size":len(stamped),
          "verification":"EXIF layout assumed-unverified; nothing sent"}
 if act=="preview":
  import hashlib
  from .exif import WebPError, canvas_size, is_animated, parse_webp
  from .media import validate_audio, validate_webp, waveform_from_pcm_s16le
  from .protocol import (AudioMedia, AudioStickerMessage, StickerMedia,
                         encode_future_proof)
  webp,ogg=media["webp_b64"],media["ogg_b64"]
  try: chunks=parse_webp(webp)
  except WebPError: return _err("bad_input","webp_b64 is damaged")
  anim=is_animated(chunks)
  if animated is not None and animated is not anim:
   return _err("bad_input","animated flag does not match the WebP bytes")
  check=validate_webp(webp,canvas_size(chunks),animated_expected=anim,
                      animated_actual=anim)
  if not check.ok:
   return _err("bad_input","; ".join(check.problems))
  acheck=validate_audio(float(seconds),len(ogg))
  if not acheck.ok: return _err("bad_input","; ".join(acheck.problems))
  wave=(waveform_from_pcm_s16le(media["pcm_b64"])
        if media.get("pcm_b64") else bytes(64))
  msg=AudioStickerMessage(
   sticker=StickerMedia(file_sha256=hashlib.sha256(webp).digest(),
                        file_length=len(webp),is_animated=anim),
   audio=AudioMedia(file_sha256=hashlib.sha256(ogg).digest(),
                    file_length=len(ogg),seconds=int(math.ceil(seconds)),
                    ptt=True,waveform=wave))
  proto=encode_future_proof(msg)
  return {**base,"proto_bytes":len(proto),"sticker_bytes":len(webp),
          "audio_bytes":len(ogg),"animated":anim,
          "seconds":int(math.ceil(seconds)),"waveform":list(wave),
          "transport":"fake","verification":"sent-unverified; proto "
          "field claims unverified, preview only, nothing sent"}
 def ro():
  return sqlite3.connect(f"file:{db}?mode=ro",uri=True)
 def damaged(): return _err("unavailable","audiosticker store is damaged; quarantined by name, refusing to empty it")
 if act in ("status","home"):
  stats={"sessions":0,"active":0,"completed":0,"pack_configs":0,
         "ffmpeg_present":bool(shutil.which("ffmpeg")),
         "transport":"fake","verification":"sent-unverified at best; "
         "proto field claims unverified"}
  if db.exists():
   try:
    conn=ro()
    try:
     stats["sessions"]=conn.execute(
      "SELECT COUNT(*) FROM audiosticker_sessions").fetchone()[0]
     stats["active"]=conn.execute(
      "SELECT COUNT(*) FROM audiosticker_sessions WHERE state IN "
      "('armed','awaiting_audio','ready') AND deadline>=?",
      (time.time(),)).fetchone()[0]
     stats["completed"]=conn.execute(
      "SELECT COUNT(*) FROM audiosticker_sessions WHERE "
      "state='completed'").fetchone()[0]
     stats["pack_configs"]=conn.execute(
      "SELECT COUNT(*) FROM audiosticker_pack_config").fetchone()[0]
    finally: conn.close()
   except sqlite3.Error: return damaged()
  return {**base,"stats":stats,
          "reply":f"Audiosticker: {stats['sessions']} session(s), "
                  f"{stats['active']} active, ffmpeg "
                  f"{'present' if stats['ffmpeg_present'] else 'absent'}; "
                  "fake transport, proto claims unverified"}
 # Scoped composition.
 from .session import Principal, SessionError
 principal=Principal(tenant_id,user_id,chat_id)
 def view(row):
  state=row[4]
  if state in ("armed","awaiting_audio") and row[6]<time.time():
   state="expired"  # computed on read; the row is not rewritten
  return {"session_id":row[0],"state":state,"created_at":row[5],
          "deadline":row[6],"has_image":bool(row[7]),
          "has_audio":bool(row[8]),"has_video":bool(row[9]),
          "pack_name":row[10],"pack_author":row[11],
          "has_result":bool(row[12]),"has_error":bool(row[13])}
 _COLS=("id,tenant_id,user_id,chat_id,state,created_at,deadline,"
        "image_ref,audio_ref,video_ref,pack_name,pack_author,"
        "result_ref,error")
 if act in ("session","sessions","pack"):
  try:
   if act=="pack":
    configured=False; name,author="Audio Stickers","Devon"
    if db.exists():
     conn=ro()
     try: row=conn.execute(
      "SELECT pack_name,pack_author FROM audiosticker_pack_config "
      "WHERE tenant_id=?",(tenant_id,)).fetchone()
     finally: conn.close()
     if row: name,author,configured=row[0],row[1],True
    return {**base,"pack":{"pack_name":name,"pack_author":author,
            "configured":configured}}
   rows=[]
   if db.exists():
    conn=ro()
    try:
     sql=(f"SELECT {_COLS} FROM audiosticker_sessions WHERE "
          "tenant_id=? AND user_id=? AND chat_id=?")
     params=[tenant_id,user_id,chat_id]
     if act=="session" and session_id:
      sql+=" AND id=?"; params.append(session_id)
     if state_filter: sql+=" AND state=?"; params.append(state_filter)
     sql+=" ORDER BY created_at DESC LIMIT 10000"
     rows=conn.execute(sql,params).fetchall()
    finally: conn.close()
  except sqlite3.Error: return damaged()
  if act=="sessions":
   return {**base,**_page([view(r) for r in rows],limit,offset)}
  active=[r for r in rows if view(r)["state"] in
          ("armed","awaiting_audio","ready")]
  chosen=rows[0] if session_id and rows else (active[0] if active else None)
  if chosen is None:
   return _err("not_found","no active audio-sticker session")
  return {**base,"session":view(chosen)}
 if act=="cancel" and not db.exists():
  return {**base,"cancelled":False,
          "reply":"No active audio-sticker session to cancel."}
 if act in ("submit_photo","submit_audio") and not db.exists():
  return _err("not_found","no active audio-sticker session; arm first")
 # Writes delegate to the department facade (fake transport).
 from .media import ConstraintError, MediaError, MediaPipeline
 from .service import AudioStickerService
 from .session import SessionStore
 store=None
 try:
  store=SessionStore(db)
  _service=None
  def service():
   nonlocal _service
   if _service is None:
    _service=AudioStickerService(store,MediaPipeline(),
                                 _FakeTransport(),work)
   return _service
  def session_out(session,reply):
   return {**base,"session":{"session_id":session.id,
           "state":session.state.value,"created_at":session.created_at,
           "deadline":session.deadline,
           "has_image":bool(session.image_ref),
           "has_audio":bool(session.audio_ref),
           "has_video":bool(session.video_ref),
           "pack_name":session.pack_name,
           "pack_author":session.pack_author,
           "has_result":bool(session.result_ref),
           "has_error":bool(session.error)},"reply":reply}
  def write_media(label,data):
   ext={"image_b64":".img","audio_b64":".aud","video_b64":".vid"}[label]
   import hashlib
   digest=hashlib.sha256(
    f"{tenant_id}:{user_id}:{chat_id}:{label}".encode()).hexdigest()[:24]
   path=work/f"input-{digest}{ext}"
   path.write_bytes(data)
   return str(path)
  if act=="arm":
   session=store.arm(principal,pack_name,pack_author)
   return session_out(session,"Send a photo, then audio within 60 "
                      "seconds -- or send a video and it builds "
                      "automatically.")
  if act=="cancel":
   cancelled=store.cancel(principal)
   return {**base,"cancelled":cancelled,
           "reply":"Audio sticker cancelled." if cancelled else
           "No active audio-sticker session to cancel."}
  if act=="set_pack":
   store.set_pack_config(tenant_id,pack_name,pack_author)
   return {**base,"pack":{"pack_name":pack_name,
           "pack_author":pack_author,"configured":True},
           "reply":f"Pack set: {pack_name}"}
  if act=="submit_photo":
   active=store.active(principal)
   if active is None or active.state.value!="armed":
    return _err("not_found","no armed audio-sticker session; arm first")
   work.mkdir(parents=True,exist_ok=True)
   ref=write_media("image_b64",media["image_b64"])
   session=store.submit_photo(principal,ref)
   return session_out(session,"Photo saved; send audio within 60 seconds.")
  if act in ("submit_audio","submit_video"):
   label="audio_b64" if act=="submit_audio" else "video_b64"
   if act=="submit_audio":
    active=store.active(principal)
    if active is None:
     return _err("not_found","no active audio-sticker session; arm first")
    if active.state.value=="armed":
     return _err("bad_input","send a photo (or a video) before the audio")
    if active.state.value=="ready":
     return _err("refused","already completed exactly once; duplicate ignored")
   work.mkdir(parents=True,exist_ok=True)
   ref=write_media(label,media[label])
   result=(service().on_audio(principal,ref) if act=="submit_audio"
           else service().on_video(principal,ref))
   out=session_out(result.session,"✅ audio sticker built "
                   "(fake transport, sent-unverified; proto claims "
                   "unverified)")
   out.update({"proto_bytes":len(result.proto_bytes),
               "sticker_bytes":len(result.sticker_webp),
               "audio_bytes":len(result.audio_ogg),
               "transport":"fake","verification":"sent-unverified"})
   return out
  if act=="command":
   if media.get("video_b64"):
    work.mkdir(parents=True,exist_ok=True)
   video_ref=(write_media("video_b64",media["video_b64"])
              if media.get("video_b64") else "")
   reply=service().handle_command(
    principal,text,has_video_attachment=bool(video_ref),
    video_ref=video_ref)
   if reply is None: return _err("bad_input","not an audiosticker command")
   return {**base,"intent":parsed.kind.value,
           "reply":_scrub(reply,secrets),"transport":"fake",
           "verification":"sent-unverified at best"}
  return _err("bad_input","unknown audiosticker action")
 except SessionError as exc:
  msg=_scrub(exc,secrets)
  if "no active" in msg or "no armed" in msg:
   return _err("not_found","no active audio-sticker session; arm first")
  if "already completed" in msg:
   return _err("refused","already completed exactly once; duplicate ignored")
  return _err("bad_input",msg)
 except MediaError as exc:
  msg=_scrub(exc,secrets)
  if "ffmpeg not found" in msg or "not available" in msg:
   return _err("unavailable","ffmpeg unavailable; media conversion "
               "cannot run here (no fake success)")
  if isinstance(exc,ConstraintError):
   return _err("bad_input",msg)
  return _err("unavailable",msg)
 except (sqlite3.Error,ValueError,KeyError,TypeError):
  return damaged()
 except Exception as exc:
  return _err("upstream",f"audiosticker organ failed ({type(exc).__name__})")
 finally:
  if store is not None:
   try: store.close()
   except Exception: pass

def format_audiosticker_query(out):
 if not out.get("ok"): return f"Audiosticker: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Audiosticker {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('platform') or i.get('action') or i.get('state') or i}" if isinstance(i,dict) else f"- {i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Audiosticker {act}: ok"
__all__=["AUDIOSTICKER_QUERY_ACTIONS","READS","WRITES","GET_READS",
 "audiosticker_is_write","audiosticker_query","format_audiosticker_query"]
