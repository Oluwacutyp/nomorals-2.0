"""Stickers parity query: one validated composition for every surface.

Delegates to StickerDepartment/StickerStore (the canonical facade chat
uses) over <home>/stickers/{stickers,sequences}.db + CAS blobs. This is
the sticker *library* organ; the singular tools.sticker maker behind
POST /v1/devon/sticker is a different department and untouched.
Catalog reads (status/home/actions/help/formats) and scoped reads on an
absent store create nothing (read-only sqlite); scoped/content reads
and every write are POST-only at the endpoint. Tenancy is fail-closed:
scoped actions need actor_id, group/channel collections need an
explicit principal_id, a user collection defaults to the actor, and
the organ's authorize() decides membership/admin rights. A corrupt
store is unavailable/quarantined by name, never silently emptied; a
symlinked store is refused. Reactions run over a fake transport with
a manual clock and say so -- sent-unverified at best, never "sent".
No path, blob hash, supplied id/ref or caller value is echoed in
errors; scope/saved_by/source ids are stripped from output.
"""
from __future__ import annotations
import base64, binascii, json, os, re, sqlite3
from pathlib import Path
from typing import Any
READS=("status","home","actions","help","formats","list","search",
 "packs","show","usage","audit","sequences","sequence","parse","sniff")
WRITES=("save","delete","react","emoji_react","cancel_sequence","command")
STICKERS_QUERY_ACTIONS=READS+WRITES
GET_READS=("status","home","actions","help","formats")
_ALIASES={"ls":"list","list_stickers":"list","liststickers":"list",
 "save_sticker":"save","setsticker":"save","salvarfig":"save",
 "delete_sticker":"delete","delsticker":"delete","remove":"delete",
 "sticker_react":"react","stickreact":"react","reactmsg":"emoji_react",
 "emoji_reaction":"emoji_react","cancel":"cancel_sequence",
 "pack_list":"packs","find":"search","get":"show","detail":"show"}
_FIELDS={"text","args","query","name","pack","tag","tags","ref","id",
 "sticker_id","principal_kind","principal_id","tenant_id","actor_id",
 "actor_role","is_system_owner","animated","data_b64","emoji","emojis",
 "count","target","target_key","idempotency_key","sequence_id","event",
 "limit","offset","root"}
_STR={"text","args","query","name","pack","tag","ref","id","sticker_id",
 "principal_kind","principal_id","tenant_id","actor_id","actor_role",
 "data_b64","emoji","target","idempotency_key","sequence_id","event",
 "root"}
_BOOL={"is_system_owner","animated"}
_SCOPED={"list","search","packs","show","usage","audit","sequences",
 "sequence"}|set(WRITES)
_KINDS={"user","group","channel"}
_ROLES={"member","admin","owner"}
_FORMATS=(("webp","image/webp"),("png","image/png"),("gif","image/gif"),
 ("jpeg","image/jpeg"),("lottie","application/json"),
 ("tgs","application/x-tgsticker"),("unknown","application/octet-stream"))
_KEY_FIELDS={"remoteJid","remoteJidAlt","participant","participantAlt",
 "id","fromMe","isBusiness"}
def _canon(action):
 if not isinstance(action,str): return ""
 act=action.strip().lower().replace("-","_")
 return _ALIASES.get(act,act)
def stickers_is_write(action:Any)->bool: return _canon(action) in WRITES
def _err(k,m,**extra): return {"ok":False,"department":"stickers",
 "error_kind":k,"error":m,"provenance":"stickers organ",**extra}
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
 """Recording fake: reactions here never touch a live route."""
 def __init__(self): self.sent=[]
 def _send(self,kind,payload,idempotency_key):
  self.sent.append({"kind":kind,"idempotency_key":idempotency_key})
  return {"transport":"fake","status":"sent-unverified","kind":kind}
 def send_sticker_reaction(self,target,payload,data,*,idempotency_key):
  return self._send("sticker",payload,idempotency_key)
 def send_emoji_reaction(self,target,payload,*,idempotency_key):
  return self._send("emoji",payload,idempotency_key)

def stickers_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=_canon(action)
 if act not in STICKERS_QUERY_ACTIONS: return _err("bad_input","unknown stickers action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in _BOOL & set(kw):
  if kw[k] is not None and not isinstance(kw[k],bool): return _err("bad_input",f"{k} must be a boolean")
 for k in ("limit","offset","count"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)):
   return _err("bad_input",f"{k} must be an integer")
 for k in ("tags","emojis"):
  v=kw.get(k)
  if v is not None and (isinstance(v,str) or not isinstance(v,(list,tuple))
      or any(not isinstance(x,str) or not x.strip() for x in v)):
   return _err("bad_input",f"{k} must be a list of non-empty strings")
 tkey=kw.get("target_key")
 if tkey is not None:
  if not isinstance(tkey,dict): return _err("bad_input","target_key must be an object")
  bad=sorted(set(tkey)-_KEY_FIELDS)
  if bad: return _err("bad_input",f"unknown target_key field(s): {', '.join(bad)}")
  for k,v in tkey.items():
   if k in ("fromMe","isBusiness"):
    if not isinstance(v,bool): return _err("bad_input",f"target_key {k} must be a boolean")
   elif v is not None and not isinstance(v,str):
    return _err("bad_input",f"target_key {k} must be a string")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 count=kw.pop("count",None)
 if count is not None and count<1: return _err("bad_input","count must be at least 1")
 def s(k): return (kw.pop(k,None) or "").strip()
 text=s("text") or s("args")
 query=s("query") or text
 name=s("name"); pack=s("pack"); tag=s("tag")
 tags=[t.strip() for t in (kw.pop("tags",None) or [])]
 if tag: tags.append(tag)
 ref=s("ref") or s("sticker_id") or s("id")
 kind=s("principal_kind").lower() or "user"
 principal_id=s("principal_id") or s("tenant_id")
 actor_id=s("actor_id"); actor_role=s("actor_role").lower() or "member"
 is_owner=bool(kw.pop("is_system_owner",None))
 animated=kw.pop("animated",None)
 data_b64=kw.pop("data_b64",None)
 emoji=s("emoji"); emojis=[e.strip() for e in (kw.pop("emojis",None) or [])]
 if emoji: emojis.insert(0,emoji)
 target=s("target"); target_key=kw.pop("target_key",None)
 idem=s("idempotency_key") or None
 sequence_id=s("sequence_id"); event=s("event")
 secrets=tuple(v for v in (principal_id,actor_id,ref,target,sequence_id) if v)
 # Validate payloads before touching any store.
 from .models import (Actor, CapExceededError, NotFoundError,
                     PermissionDeniedError, Principal, PrincipalKind,
                     QuotaExceededError, Role, StickerConfig,
                     StickerError, TargetBusyError, TransportError)
 from .store import normalize_pack, normalize_tags
 config=StickerConfig()
 if kind not in _KINDS: return _err("bad_input","principal_kind must be user, group or channel")
 if actor_role not in _ROLES: return _err("bad_input","actor_role must be member, admin or owner")
 for label,val in (("principal_id",principal_id),("actor_id",actor_id)):
  if val and (len(val)>256 or any(c in val for c in "\x00/\\ \t\r\n")):
   return _err("bad_input",f"{label} is not valid")
 if act in _SCOPED and not actor_id: return _err("bad_input",f"{act} needs actor_id")
 if act in _SCOPED and kind in ("group","channel") and not principal_id:
  return _err("bad_input",f"{act} needs principal_id for a {kind} collection")
 if idem and (len(idem)>128 or any(ord(c)<32 for c in idem)):
  return _err("bad_input","idempotency_key is not valid")
 if event and not re.fullmatch(r"[a-z][a-z0-9_]{0,63}",event):
  return _err("bad_input","event is not valid")
 if len(name)>80: return _err("bad_input","name is too long")
 if len(ref)>128: return _err("bad_input","ref is too long")
 pack_norm=None
 if pack:
  try: pack_norm=normalize_pack(pack)
  except StickerError: return _err("bad_input","pack is not a valid pack name")
 try: tags_norm=normalize_tags(tags)
 except StickerError: return _err("bad_input","tags are not valid")
 if act=="search" and not query: return _err("bad_input","search needs a query")
 if act=="show" and not (ref or name): return _err("bad_input","show needs a ref")
 if act=="delete" and not (ref or name): return _err("bad_input","delete needs a ref")
 if act in ("sequence","cancel_sequence") and not sequence_id:
  return _err("bad_input",f"{act} needs sequence_id")
 if act in ("react","emoji_react") and not (target or target_key):
  return _err("bad_input",f"{act} needs a target")
 if act=="emoji_react" and not emojis:
  return _err("bad_input","emoji_react needs emojis")
 if act in ("react","emoji_react") and (count or 1)>config.max_sequence:
  return _err("refused",f"sequence count exceeds the cap of {config.max_sequence}")
 data=None
 if act in ("save","sniff") or data_b64:
  if not data_b64 or not data_b64.strip():
   return _err("bad_input",f"{act} needs data_b64")
  if len(data_b64)>((config.max_blob_bytes+2)//3)*4+8:
   return _err("bad_input","sticker data exceeds the size cap")
  try: data=base64.b64decode(data_b64.strip(),validate=True)
  except (binascii.Error,ValueError): return _err("bad_input","data_b64 is not valid base64")
  if not data: return _err("bad_input","sticker data is empty")
  if len(data)>config.max_blob_bytes:
   return _err("bad_input","sticker data exceeds the size cap")
 parsed=None
 if act in ("parse","command"):
  if not text: return _err("bad_input",f"{act} needs text")
  from .commands import parse_command
  parsed=parse_command(text,config)
  if not parsed.ok or parsed.intent is None:
   return _err("bad_input",_scrub(parsed.reply or "unknown sticker command",secrets))
  if act=="command" and parsed.intent.action in (
      "sticker_react_sequence","emoji_react_sequence") \
      and not (target or target_key):
   return _err("bad_input","command reaction needs a target")
  if act=="command" and parsed.intent.action=="save_sticker" and data is None:
   return _err("bad_input","command save needs data_b64 (the quoted sticker)")
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 sroot=home/"stickers"; db=sroot/"stickers.db"; seqdb=sroot/"sequences.db"
 if any(p.is_symlink() for p in (home,sroot,db,seqdb,sroot/"blobs")):
  return _err("refused","stickers store must not be a symlink")
 for path in (db,seqdb):
  if path.exists():
   try: head=path.read_bytes()[:16]
   except OSError: return _err("unavailable","stickers store is unreadable")
   if not head.startswith(b"SQLite format 3\x00"):
    return _err("unavailable","stickers store is damaged; quarantined by name, refusing to empty it")
 base={"ok":True,"department":"stickers","action":act,"provenance":"stickers organ"}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in STICKERS_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/setsticker [name] [#tag] [pack:<pack>] (quote a sticker)",
           "/liststickers [pack:<pack>|query]","/delsticker <id|name>",
           "/stickreact [count] [pack:<pack>|name] (quote target)",
           "/reactmsg [count] <emoji...> (quote target)",
           "python -m nomorals.stickers status"]}
 if act=="help":
  return {**base,"reply":"Stickers: quote a sticker with /setsticker [name] "
          "[#tag] [pack:<pack>] to save it to this chat's collection, "
          "/liststickers to browse, /delsticker <name> to remove, quote a "
          "message with /stickreact or /reactmsg <emoji> to react. "
          "Plain words work on Telegram and WhatsApp."}
 if act=="formats":
  return {**base,**_page([{"format":f,"mime":m} for f,m in _FORMATS],limit,offset)}
 if act=="parse":
  return {**base,"intent":{"action":parsed.intent.action,
          "params":parsed.intent.params},"reply":_scrub(parsed.reply,secrets)}
 if act=="sniff":
  from .media import sniff
  meta=sniff(data)
  return {**base,"meta":{"format":meta.format,"animated":meta.animated,
          "width":meta.width,"height":meta.height,"mime":meta.mime,
          "frame_count":meta.frame_count,"duration_s":meta.duration_s},
          "size":len(data),"note":"sniff only; nothing saved"}
 def ro(path):
  return sqlite3.connect(f"file:{path}?mode=ro",uri=True)
 def damaged(): return _err("unavailable","stickers store is damaged; quarantined by name, refusing to empty it")
 if act in ("status","home"):
  stats={"stickers":0,"packs":0,"collections":0,"sequences":0,
         "sequences_pending":0,"transport":"fake",
         "verification":"sent-unverified at best",
         "max_sequence":config.max_sequence,
         "max_items_per_collection":config.max_items_per_collection}
  try:
   if db.exists():
    conn=ro(db)
    try:
     stats["stickers"],stats["packs"],stats["collections"]=conn.execute(
      "SELECT COUNT(*),COUNT(DISTINCT pack),COUNT(DISTINCT scope) FROM stickers").fetchone()
    finally: conn.close()
   if seqdb.exists():
    conn=ro(seqdb)
    try:
     stats["sequences"]=conn.execute("SELECT COUNT(*) FROM sequences").fetchone()[0]
     stats["sequences_pending"]=conn.execute(
      "SELECT COUNT(*) FROM sequences WHERE status IN ('pending','running','failed')").fetchone()[0]
    finally: conn.close()
  except sqlite3.Error: return damaged()
  return {**base,"stats":stats,
          "reply":f"Stickers: {stats['stickers']} saved in {stats['packs']} pack(s) "
                  f"across {stats['collections']} collection(s); reactions use a "
                  "fake transport here (sent-unverified)"}
 # Scoped composition.
 principal=Principal(PrincipalKind(kind),principal_id or actor_id)
 actor=Actor(actor_id,Role(actor_role),is_owner)
 from .store import StickerStore
 def authorize(action_name):
  try: StickerStore._authorize(principal,actor,action_name)
  except PermissionDeniedError:
   return _err("refused","actor may not do that in this collection")
  return None
 def view(row):
  meta=json.loads(row[6]); tags_v=json.loads(row[7])
  if not isinstance(meta,dict) or not isinstance(tags_v,list): raise ValueError
  return {"id":row[0],"pack":row[2],"name":row[3],"size":row[5],
          "format":meta.get("format"),"animated":bool(meta.get("animated")),
          "width":meta.get("width"),"height":meta.get("height"),
          "tags":tags_v,"created_at":row[10]}
 _COLS=("id,scope,pack,name,sha256,size,meta_json,tags_json,"
        "saved_by,source_json,created_at")
 def rows_ro():
  if not db.exists(): return []
  conn=ro(db)
  try: return conn.execute(
   f"SELECT {_COLS} FROM stickers WHERE scope=? ORDER BY created_at",
   (principal.scope,)).fetchall()
  finally: conn.close()
 if act in ("list","search","packs","show","usage","audit","sequences","sequence"):
  denied=authorize("list")
  if denied: return denied
  try:
   if act in ("list","search","show"):
    rows=rows_ro()
    if act=="show":
     wanted=ref or name
     exact=[r for r in rows if r[0]==wanted]
     hits=exact or [r for r in rows if r[3]==wanted
                    or r[4].startswith(wanted.lower())]
     if not hits: return _err("not_found","sticker not found in this collection")
     if len(hits)>1: return _err("bad_input","ref is ambiguous; use the sticker id")
     return {**base,"sticker":view(hits[0])}
    items=[view(r) for r in rows]
    if pack_norm: items=[i for i in items if i["pack"]==pack_norm]
    if tags_norm: items=[i for i in items if tags_norm[0] in i["tags"]]
    if animated is not None: items=[i for i in items if i["animated"] is animated]
    if query:
     q=query.lower()
     items=[i for i in items if q in i["name"].lower() or q in i["pack"]
            or any(q in t for t in i["tags"])]
    page=_page(items,limit,offset)
    lines=[f"• {i['name']} [{i['pack']}] {i['format']}" for i in page["items"]]
    return {**base,**page,"reply":"\n".join(lines) if lines else "no stickers saved yet"}
   if act=="packs":
    items=[]
    if db.exists():
     conn=ro(db)
     try: items=[{"pack":r[0],"items":r[1],"bytes":r[2]} for r in conn.execute(
      "SELECT pack,COUNT(*),COALESCE(SUM(size),0) FROM stickers "
      "WHERE scope=? GROUP BY pack ORDER BY pack",(principal.scope,))]
     finally: conn.close()
    return {**base,**_page(items,limit,offset)}
   if act=="usage":
    items_n,total=0,0
    if db.exists():
     conn=ro(db)
     try: items_n,total=conn.execute(
      "SELECT COUNT(*),COALESCE(SUM(size),0) FROM stickers WHERE scope=?",
      (principal.scope,)).fetchone()
     finally: conn.close()
    return {**base,"usage":{"items":items_n,"bytes":total,
            "max_items":config.max_items_per_collection,
            "max_bytes":config.max_bytes_per_collection}}
   if act=="audit":
    items=[]
    if db.exists():
     conn=ro(db)
     try:
      sql=("SELECT ts,event,detail_json FROM audit WHERE scope=?")
      params=[principal.scope]
      if event: sql+=" AND event=?"; params.append(event)
      sql+=" ORDER BY seq DESC LIMIT 10000"
      for ts,ev,detail in conn.execute(sql,params):
       d=json.loads(detail)
       keep={k:d[k] for k in ("pack","size","format","animated","sent",
              "total","status","blob_removed","capped") if isinstance(d,dict) and k in d}
       items.append({"ts":ts,"event":ev,"detail":keep})
     finally: conn.close()
    return {**base,**_page(items,limit,offset)}
   # sequences / sequence
   items=[]
   if seqdb.exists():
    conn=ro(seqdb)
    try:
     sql=("SELECT id,status,total,capped,created_at,updated_at,actor "
          "FROM sequences WHERE scope=?")
     params=[principal.scope]
     if act=="sequence": sql+=" AND id=?"; params.append(sequence_id)
     sql+=" ORDER BY created_at DESC LIMIT 10000"
     items=[{"sequence_id":r[0],"status":r[1],"total":r[2],
             "capped":bool(r[3]),"created_at":r[4],"updated_at":r[5],
             "_actor":r[6]} for r in conn.execute(sql,params)]
    finally: conn.close()
   if act=="sequence":
    if not items: return _err("not_found","sequence not found in this collection")
    one={k:v for k,v in items[0].items() if k!="_actor"}
    return {**base,"sequence":one}
   for i in items: i.pop("_actor",None)
   return {**base,**_page(items,limit,offset)}
  except (sqlite3.Error,ValueError,KeyError,TypeError): return damaged()
 # Writes.
 if act=="save":
  denied=authorize("save")
  if denied: return denied
 elif act in ("react","emoji_react"):
  denied=authorize("react")
  if denied: return denied
 if act in ("delete",) and not db.exists():
  return _err("not_found","sticker not found in this collection")
 if act=="cancel_sequence":
  if not seqdb.exists(): return _err("not_found","sequence not found in this collection")
  try:
   conn=ro(seqdb)
   try: row=conn.execute("SELECT scope,actor FROM sequences WHERE id=?",
                         (sequence_id,)).fetchone()
   finally: conn.close()
  except sqlite3.Error: return damaged()
  if row is None or row[0]!=principal.scope:
   return _err("not_found","sequence not found in this collection")
  if not (is_owner or actor_role in ("admin","owner") or row[1]==actor_id):
   return _err("refused","actor may not cancel this sequence")
 dept=None; store=None
 try:
  if act in ("save","delete"):
   store=StickerStore(home,config)
   if act=="save":
    sticker=store.save(principal,actor,data,name=name,pack=pack_norm,
                       tags=tags_norm)
    out={**base,"sticker":{"id":sticker.id,"pack":sticker.pack,
         "name":sticker.name,"size":sticker.size,
         "format":sticker.meta.format,"animated":sticker.meta.animated,
         "width":sticker.meta.width,"height":sticker.meta.height,
         "tags":list(sticker.tags),"created_at":sticker.created_at},
         "deduped":sticker.deduped,
         "reply":f"✅ {'already saved' if sticker.deduped else 'saved'}: "
                 f"{sticker.name} ({sticker.pack}, {sticker.meta.format})"}
    return out
   sticker=store.delete(principal,actor,ref or name)
   return {**base,"sticker":{"id":sticker.id,"pack":sticker.pack,
           "name":sticker.name},"reply":f"🗑 deleted {sticker.name}"}
  from .sequence import ManualClock, SequenceEngine
  if act=="cancel_sequence":
   engine=SequenceEngine(home,config,clock=ManualClock())
   try: result=engine.cancel(sequence_id,actor=actor_id)
   finally: engine.close()
   return {**base,"sequence_id":result.sequence_id,"status":result.status,
           "sent":result.sent,"total":result.total,
           "reply":f"sequence {result.status}: {result.sent}/{result.total}"}
  from .service import StickerDepartment
  dept=StickerDepartment(home,config,transport=_FakeTransport(),
                         clock=ManualClock())
  if act=="command":
   msg_id=""
   if target_key: msg_id=str(target_key.get("id") or "")
   elif target and "#" in target: msg_id=target.partition("#")[2]
   remote=principal_id if kind in ("group","channel") else actor_id
   key={"remoteJid":remote,"participant":actor_id,"fromMe":False,"id":msg_id}
   out=dept.handle_command(text,actor,quoted_key=key,quoted_media=data)
   reply=_scrub(out.get("reply") or "",secrets)
   if not out.get("ok"):
    low=reply.lower()
    kind_err=("refused" if "may not" in low or "quota" in low or "cap" in low
              else "not_found" if "not found" in low or "no sticker" in low
              else "bad_input")
    return _err(kind_err,reply or "sticker command failed")
   result={**base,"intent":out.get("intent"),"reply":reply,
           "transport":"fake","verification":"sent-unverified at best"}
   if out.get("sequence_id"):
    result.update({"sequence_id":out["sequence_id"],"sent":out.get("sent"),
                   "total":out.get("total"),"capped":out.get("capped")})
   return result
  result=dept.react(actor,target_key or target,principal=principal,
                    pack=pack_norm,name=(name or ref) or None,
                    emojis=emojis if act=="emoji_react" else None,
                    count=count or 1,idempotency_key=idem)
  if result.status=="failed":
   return _err("unavailable","reaction transport failed",
               sent=result.sent,total=result.total,
               sequence_id=result.sequence_id)
  return {**base,"sequence_id":result.sequence_id,"status":result.status,
          "sent":result.sent,"total":result.total,"capped":result.capped,
          "transport":"fake","verification":"sent-unverified",
          "reply":f"✅ reacted {result.sent}/{result.total} "
                  "(fake transport, sent-unverified)"}
 except PermissionDeniedError:
  return _err("refused","actor may not do that in this collection")
 except QuotaExceededError:
  return _err("refused","collection quota exceeded; nothing was evicted or saved")
 except CapExceededError:
  return _err("refused",f"sequence count exceeds the cap of {config.max_sequence}")
 except NotFoundError:
  return _err("not_found","not found in this collection")
 except TargetBusyError:
  return _err("unavailable","a sequence is already running for that target")
 except TransportError:
  return _err("unavailable","reaction transport failed")
 except StickerError as exc:
  msg=_scrub(exc,secrets)
  if "ambiguous" in msg: return _err("bad_input","ref is ambiguous; use the sticker id")
  if "no stickers" in msg: return _err("not_found","no stickers in this collection; save one first")
  return _err("bad_input",msg)
 except (sqlite3.Error,ValueError,KeyError,TypeError):
  return damaged()
 except Exception as exc:
  return _err("upstream",f"stickers organ failed ({type(exc).__name__})")
 finally:
  for obj in (dept,store):
   if obj is not None:
    try: obj.close()
    except Exception: pass

def format_stickers_query(out):
 if not out.get("ok"): return f"Stickers: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Stickers {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('pack') or i.get('format') or i.get('action') or i.get('event') or i.get('status') or i}" if isinstance(i,dict) else f"- {i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Stickers {act}: ok"
__all__=["STICKERS_QUERY_ACTIONS","READS","WRITES","GET_READS",
 "stickers_is_write","stickers_query","format_stickers_query"]
