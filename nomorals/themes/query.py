"""Themes parity query: one validated composition for every surface.

Delegates to ThemeDepartment (the canonical facade chat uses) over
<home>/themes/themes.db. Catalog reads (presets/routes/parity/
provenance) and scoped reads on an absent store create nothing;
scoped/content reads and every write are POST-only at the endpoint.
Tenant+chat scoping is fail-closed: scoped actions need explicit
tenant_id/chat_id (and actor_id for writes), unknown chat kinds are
refused by the organ's authorize(), and a corrupt store is
unavailable/quarantined by name, never silently emptied. The default
transport is the department's fake transport and replies say so --
a sent theme is sent-unverified at best, never "applied". No path,
secret (custom-image media key), supplied id or caller value is
echoed in errors; actor/sender/chat ids are stripped from output.
"""
from __future__ import annotations
import base64, binascii, json, os, re, sqlite3
from pathlib import Path
from typing import Any
READS=("status","home","actions","help","presets","preset","routes",
 "parity","provenance","parse","preview","preflight","check","current",
 "history","attempts")
WRITES=("set_preset","set_solid","set_bubble_color","set_wallpaper_stock",
 "set_wallpaper_animated","set_wallpaper_image","set_wallpaper_dim",
 "clear","undo","command")
THEMES_QUERY_ACTIONS=READS+WRITES
GET_READS=("status","home","actions","help","presets","routes","parity",
 "provenance")
_ALIASES={"list":"presets","list_presets":"presets","ls":"presets",
 "clear_theme":"clear","undo_theme":"undo","check_theme":"check",
 "bubblecolor":"set_bubble_color","stock":"set_wallpaper_stock",
 "animated":"set_wallpaper_animated","dim":"set_wallpaper_dim",
 "wallpaper_stock":"set_wallpaper_stock",
 "wallpaper_animated":"set_wallpaper_animated",
 "wallpaper_image":"set_wallpaper_image","wallpaper_dim":"set_wallpaper_dim",
 "preset_set":"set_preset","solid":"set_solid","last_attempt":"attempts"}
_FIELDS={"text","args","query","name","preset","color","light","dark",
 "doodle","dim","stock_id","animated_id","wallpaper_id","id","tenant_id",
 "chat_id","chat_kind","actor_id","actor_role","is_system_owner",
 "participants","sender_id","sender_role","edit_info","route",
 "allow_discard_risk","image_b64","limit","offset","root"}
_STR={"text","args","query","name","preset","color","stock_id",
 "animated_id","wallpaper_id","id","tenant_id","chat_id","chat_kind",
 "actor_id","actor_role","sender_id","sender_role","route","image_b64",
 "root"}
_BOOL={"doodle","is_system_owner","allow_discard_risk"}
_ID_RE=re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._-]{0,127}$")
_KINDS={"dm","group","channel","unknown"}
_ROLES={"member","admin","owner","superadmin"}
_EDIT={"all_members","admins_only","unknown"}
_SCOPED={"preflight","check","current","history","attempts"}|set(WRITES)
def _canon(action):
 if not isinstance(action,str): return ""
 act=action.strip().lower().replace("-","_")
 return _ALIASES.get(act,act)
def themes_is_write(action:Any)->bool: return _canon(action) in WRITES
def _err(k,m): return {"ok":False,"department":"themes","error_kind":k,"error":m,"provenance":"themes organ"}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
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

def themes_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=_canon(action)
 if act not in THEMES_QUERY_ACTIONS: return _err("bad_input","unknown themes action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in _BOOL & set(kw):
  if kw[k] is not None and not isinstance(kw[k],bool): return _err("bad_input",f"{k} must be a boolean")
 for k in ("limit","offset"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)):
   return _err("bad_input",f"{k} must be an integer")
 dim=kw.get("dim")
 if dim is not None and (isinstance(dim,bool) or not isinstance(dim,(int,float))):
  return _err("bad_input","dim must be a number in [0, 1]")
 parts=kw.get("participants")
 if parts is not None and (isinstance(parts,str) or not isinstance(parts,(list,tuple))
     or any(not isinstance(p,str) or not p.strip() for p in parts)):
  return _err("bad_input","participants must be a list of non-empty strings")
 edit=kw.get("edit_info")
 if edit is not None and not isinstance(edit,bool) and edit not in _EDIT:
  return _err("bad_input","edit_info must be all_members, admins_only or unknown")
 for k in ("light","dark","color"):
  v=kw.get(k)
  if v is not None and (isinstance(v,bool) or not isinstance(v,(str,int))):
   return _err("bad_input",f"{k} must be a colour string or ARGB integer")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 def s(k): return (kw.pop(k,None) or "").strip()
 text=s("text") or s("args") or s("query")
 name=s("name") or s("preset")
 color=kw.pop("color",None); light=kw.pop("light",None); dark=kw.pop("dark",None)
 if isinstance(color,str): color=color.strip() or None
 if isinstance(light,str): light=light.strip() or None
 if isinstance(dark,str): dark=dark.strip() or None
 doodle=kw.pop("doodle",None); dim=kw.pop("dim",None)
 stock_id=s("stock_id") or s("wallpaper_id") or s("id")
 animated_id=s("animated_id")
 tenant_id=s("tenant_id"); chat_id=s("chat_id"); chat_kind=s("chat_kind").lower()
 actor_id=s("actor_id"); actor_role=s("actor_role").lower() or "member"
 sender_id=s("sender_id"); sender_role=s("sender_role").lower()
 route=s("route") or "baileys_vendored_fork"
 image_b64=kw.pop("image_b64",None)
 is_owner=bool(kw.pop("is_system_owner",None))
 allow_risk=bool(kw.pop("allow_discard_risk",None))
 participants=tuple(p.strip() for p in (kw.pop("participants",None) or []))
 edit_info=kw.pop("edit_info",None)
 secrets=tuple(v for v in (tenant_id,chat_id,actor_id,sender_id,*participants) if v)
 # Validate payloads before touching any store.
 from .models import (Actor, Argb, ChatKind, ChatRef, LightDarkPair, Role,
                     ThemeError, ThemeSetting, find_preset, preset_names,
                     validate_dim)
 if chat_kind and chat_kind not in _KINDS: return _err("bad_input","chat_kind must be dm, group, channel or unknown")
 if actor_role not in _ROLES: return _err("bad_input","actor_role must be a theme role")
 if sender_role and sender_role not in _ROLES: return _err("bad_input","sender_role must be a theme role")
 if len(route)>64 or ".." in route or "/" in route: return _err("bad_input","route is not a valid route name")
 if dim is not None:
  try: dim=validate_dim(dim)
  except ThemeError: return _err("bad_input","dim must be in [0, 1]")
 if act in _SCOPED and not (tenant_id and chat_id):
  return _err("bad_input",f"{act} needs tenant_id and chat_id")
 if act in WRITES and not actor_id:
  return _err("bad_input",f"{act} needs actor_id")
 for label,val in (("tenant_id",tenant_id),("chat_id",chat_id),("actor_id",actor_id)):
  if val and (len(val)>256 or "\x00" in val): return _err("bad_input",f"{label} is not valid")
 setting=None
 try:
  if act in ("set_preset","preset") or (act=="preview" and name):
   if not name: return _err("bad_input",f"{act} needs a preset name")
   if not _ID_RE.match(name.replace(" ","-")) or ".." in name:
    return _err("bad_input","name is not a valid preset name")
   if act=="preset" and find_preset(name) is None:
    return _err("not_found","preset not found")
   if act!="preset":
    if doodle is not None:
     from .models import WallpaperKind
     setting=ThemeSetting.preset(name,wallpaper_kind=WallpaperKind.DEFAULT,doodle_enabled=doodle)
    else:
     setting=ThemeSetting.preset(name)
  if act=="set_solid" or (act=="preview" and light is not None):
   if light is None: return _err("bad_input","set_solid needs a light colour")
   setting=ThemeSetting.solid(light,dark,doodle=doodle)
  if act=="set_bubble_color":
   if not name and color is None and light is None:
    return _err("bad_input","set_bubble_color needs a preset name or colour")
   if name and (not _ID_RE.match(name.replace(" ","-")) or ".." in name):
    return _err("bad_input","name is not a valid preset name")
   if color is not None or light is not None:
    Argb.parse(color if color is not None else light)
  if act in ("set_wallpaper_stock","set_wallpaper_animated") or (act=="preview" and (stock_id or animated_id)):
   wid=animated_id if act=="set_wallpaper_animated" else (stock_id or animated_id)
   if not wid: return _err("bad_input",f"{act} needs a wallpaper id")
   if not _ID_RE.match(wid) or ".." in wid:
    return _err("bad_input","wallpaper id is not valid")
   if act!="preview" or True:
    setting=(ThemeSetting.animated(wid,dim=dim) if act=="set_wallpaper_animated" or (act=="preview" and animated_id and not stock_id)
             else ThemeSetting.stock(wid,dim=dim))
  if act=="set_wallpaper_dim" and dim is None:
   return _err("bad_input","set_wallpaper_dim needs dim")
  if act=="preview" and setting is None:
   return _err("bad_input","preview needs a preset name, light colour, or wallpaper id")
 except ThemeError as exc:
  return _err("bad_input",_scrub(exc,secrets))
 image_bytes=None
 if act=="set_wallpaper_image" or image_b64:
  if not image_b64 or not image_b64.strip():
   return _err("bad_input","set_wallpaper_image needs image_b64")
  try: image_bytes=base64.b64decode(image_b64.strip(),validate=True)
  except (binascii.Error,ValueError): return _err("bad_input","image_b64 is not valid base64")
  from .media import MAX_WALLPAPER_BYTES
  if not image_bytes: return _err("bad_input","wallpaper image is empty")
  if len(image_bytes)>MAX_WALLPAPER_BYTES: return _err("bad_input","wallpaper image exceeds the sanity cap")
 parsed=None
 if act in ("parse","command"):
  if not text: return _err("bad_input",f"{act} needs text")
  from .commands import parse_command
  parsed=parse_command(text)
  if not parsed.ok or parsed.intent is None:
   return _err("bad_input",_scrub(parsed.reply or "unknown theme command",secrets))
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 db_path=home/"themes"/"themes.db"
 if any(p.is_symlink() for p in (home,home/"themes",db_path)):
  return _err("refused","themes store must not be a symlink")
 exists=db_path.exists()
 if exists:
  try: head=db_path.read_bytes()[:16]
  except OSError: return _err("unavailable","themes store is unreadable")
  if not head.startswith(b"SQLite format 3\x00"):
   return _err("unavailable","themes store is damaged; quarantined by name, refusing to empty it")
 base={"ok":True,"department":"themes","action":act,"provenance":"themes organ"}
 from .routes import ROUTE_CAPABILITIES, TG_PARITY, route_capability
 cap=route_capability(route)
 route_view={"name":route if cap else "unknown",
  "support":cap.support if cap else "unknown",
  "evidence":cap.evidence if cap else "no declared capability for this route",
  "plan":cap.plan if cap else None}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in THEMES_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/theme list","/theme emerald","/themecheck","python -m nomorals.themes presets"]}
 if act=="help":
  return {**base,"reply":"Themes: /theme list, /theme <preset>, /theme #RRGGBB, "
          "/bubblecolor <preset>, /wallpaper stock <id>, /theme clear, "
          "/theme undo, /themecheck. Plain words work on Telegram and WhatsApp."}
 if act=="presets":
  from .models import PRESETS
  items=[{"name":p.name,"color_scheme_id":p.color_scheme_id,
          "aliases":list(p.aliases),
          "approx_light":p.approx.light.rgb_hex,
          "approx_dark":p.approx.dark.rgb_hex,
          "approx_note":"display approximation only, not sent"}
         for p in PRESETS]
  return {**base,**_page(items,limit,offset)}
 if act=="preset":
  p=find_preset(name)
  return {**base,"preset":{"name":p.name,"color_scheme_id":p.color_scheme_id,
          "aliases":list(p.aliases),"approx_light":p.approx.light.rgb_hex,
          "approx_dark":p.approx.dark.rgb_hex}}
 if act=="routes":
  items=[{"route":c.route,"support":c.support,"evidence":c.evidence,"plan":c.plan}
         for c in ROUTE_CAPABILITIES]
  return {**base,**_page(items,limit,offset)}
 if act=="parity":
  items=[{"intent":r.intent,"whatsapp":r.whatsapp,"telegram":r.telegram,
          "telegram_support":r.telegram_support,"note":r.note} for r in TG_PARITY]
  return {**base,**_page(items,limit,offset)}
 if act=="provenance":
  from .wire import FIELD_PROVENANCE
  items=[{"name":n,"field":num,"provenance":note}
         for n,(num,note) in FIELD_PROVENANCE.items()]
  return {**base,**_page(items,limit,offset)}
 if act=="parse":
  return {**base,"intent":{"action":parsed.intent.action,
          "params":parsed.intent.params},"reply":_scrub(parsed.reply,secrets)}
 if act=="preview":
  from .wire import encode_message, setting_to_spec
  spec={k:v for k,v in setting_to_spec(setting).items()
        if "key" not in k.lower() and "sha" not in k.lower()}
  return {**base,"describe":setting.describe(),"spec":spec,
          "wire_bytes":len(encode_message(setting)),
          "note":"preview only; nothing sent or recorded, a real send is sent-unverified at best"}
 def ro_counts():
  conn=sqlite3.connect(f"file:{db_path}?mode=ro",uri=True)
  try:
   out={}
   for table,key in (("theme_state","chats"),("theme_history","history"),
                     ("theme_attempts","attempts")):
    out[key]=conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
   return out
  finally: conn.close()
 if act in ("status","home"):
  counts={"chats":0,"history":0,"attempts":0}
  if exists:
   try: counts=ro_counts()
   except sqlite3.Error:
    return _err("unavailable","themes store is damaged; quarantined by name, refusing to empty it")
  stats={**counts,"presets":len(preset_names()),"routes":len(ROUTE_CAPABILITIES),
         "transport":"fake","verification":"sent-unverified at best"}
  return {**base,"stats":stats,"route":route_view,
          "reply":f"Themes: {counts['chats']} chat(s) recorded, {len(preset_names())} presets, route {route_view['name']} {route_view['support']} (fake transport, sent-unverified)"}
 # Scoped composition (preflight is pure; reads use a read-only store).
 kind=ChatKind(chat_kind) if chat_kind else ChatRef.from_jid(tenant_id,chat_id,participants).kind
 chat=ChatRef(tenant_id,chat_id,kind,participants)
 actor=Actor(actor_id or "reader",Role(actor_role),is_owner) if actor_id else None
 from .preflight import EditInfoSetting, SenderContext, preflight as run_preflight
 sender=SenderContext(sender_id=sender_id or None,
   role=Role(sender_role) if sender_role else None,
   edit_info=edit_info if edit_info is not None else EditInfoSetting.UNKNOWN,
   provenance={"role":"caller-supplied" if sender_role else "not supplied"})
 def clean_report(report):
  d=report.to_dict(); d.pop("chat_id",None)
  for item in d["items"]: item["detail"]=_scrub(item["detail"],secrets)
  return d
 if act=="preflight":
  report=run_preflight(chat,route,sender=sender,actor=actor)
  return {**base,"preflight":clean_report(report),"route":route_view,
          "reply":f"Themes preflight: {report.verdict} via {route_view['name']} ({route_view['support']})"}
 if act in ("check","current","history","attempts"):
  current=None; hist=[]; last=None
  if exists:
   try:
    conn=sqlite3.connect(f"file:{db_path}?mode=ro",uri=True)
    try:
     row=conn.execute("SELECT setting FROM theme_state WHERE tenant_id=? AND chat_id=?",
                      (tenant_id,chat_id)).fetchone()
     if row: current=ThemeSetting.from_dict(json.loads(row[0]))
     rows=conn.execute("SELECT id,action,setting,receipt,created_ms FROM theme_history "
                       "WHERE tenant_id=? AND chat_id=? ORDER BY id DESC LIMIT 10000",
                       (tenant_id,chat_id)).fetchall()
     hist=[{"entry_id":r[0],"action":r[1],
            "describe":ThemeSetting.from_dict(json.loads(r[2])).describe(),
            "has_receipt":bool(r[3]),"created_ms":r[4]} for r in rows]
     arow=conn.execute("SELECT id,action,outcome,verification_state,route,created_ms,checklist "
                       "FROM theme_attempts WHERE tenant_id=? AND chat_id=? "
                       "ORDER BY id DESC LIMIT 10000",(tenant_id,chat_id)).fetchall()
     attempts=[{"entry_id":r[0],"action":r[1],"outcome":r[2],
                "verification_state":r[3],
                "route":r[4] if route_capability(r[4] or "") else "unknown",
                "created_ms":r[5],
                "verdict":(json.loads(r[6] or "{}") or {}).get("verdict")}
               for r in arow]
     last=attempts[0] if attempts else None
    finally: conn.close()
   except (sqlite3.Error,ValueError,KeyError,TypeError,ThemeError):
    return _err("unavailable","themes record for this chat is damaged; quarantined by name, refusing to empty it")
  else:
   attempts=[]
  if act=="history": return {**base,**_page(hist,limit,offset)}
  if act=="attempts": return {**base,**_page(attempts,limit,offset)}
  if act=="current":
   if current is None: return _err("not_found","no theme recorded for this chat")
   return {**base,"current":current.describe(),"route":route_view}
  report=run_preflight(chat,route,sender=sender,actor=actor)
  return {**base,"recorded_theme":current.describe() if current else None,
   "recorded_note":"department-recorded state; WhatsApp has no theme query verb, so the live theme is not read back",
   "preflight":clean_report(report),"last_attempt":last,"route":route_view,
   "reply":(f"Themes check: {current.describe() if current else 'no shared theme recorded (WhatsApp default)'}; "
            f"route {route_view['name']} {route_view['support']}; preflight {report.verdict}; "
            "recorded state only, sent-unverified at best")}
 if not exists and act in ("undo","set_wallpaper_dim"):
  return _err("not_found","no theme recorded for this chat")
 # Writes delegate to the department facade (fake transport default).
 from .models import (NotFoundError, PermissionDeniedError,
                     TransportError, UnsupportedRouteError)
 from .preflight import DiscardPredictedError
 from .service import ThemeDepartment
 dept=None
 try:
  dept=ThemeDepartment(home,route=route)
  kw2={"sender":sender,"allow_discard_risk":allow_risk}
  if act=="command":
   reply=dept.handle_command(chat,actor,text,image_bytes=image_bytes,**kw2)
   ok=not reply.startswith("⛔")
   if not ok:
    low=reply.lower()
    kind_err=("refused" if "not an admin" in low or "not a party" in low
              or "discard" in low or "cannot carry" in low
              else "not_found" if "nothing to undo" in low
              or "no dimmable" in low else "bad_input")
    return _err(kind_err,_scrub(reply,secrets))
   return {**base,"reply":_scrub(reply,secrets),"transport":"fake",
           "intent":parsed.intent.action}
  if act=="set_preset": result=dept.set_preset(chat,actor,name,doodle=doodle,**kw2)
  elif act=="set_solid": result=dept.set_solid(chat,actor,light,dark,doodle=doodle,**kw2)
  elif act=="set_bubble_color":
   result=dept.set_bubble_color(chat,actor,color_scheme_id=name or None,
                                argb=color if color is not None else light,**kw2)
  elif act=="set_wallpaper_stock": result=dept.set_stock(chat,actor,stock_id,dim=dim,**kw2)
  elif act=="set_wallpaper_animated": result=dept.set_animated(chat,actor,animated_id,dim=dim,**kw2)
  elif act=="set_wallpaper_image": result=dept.set_wallpaper_image(chat,actor,image_bytes,dim=dim,**kw2)
  elif act=="set_wallpaper_dim": result=dept.set_dim(chat,actor,dim,**kw2)
  elif act=="clear": result=dept.clear(chat,actor,**kw2)
  elif act=="undo": result=dept.undo(chat,actor,**kw2)
  else: return _err("bad_input","unknown themes action")
  return {**base,"describe":result.setting.describe(),
   "verification_state":result.verification_state,"transport":"fake",
   "route":route_view,"warnings":[_scrub(w,secrets) for w in result.warnings],
   "preflight":clean_report(result.preflight) if result.preflight else None,
   "reply":_scrub(result.reply,secrets)}
 except PermissionDeniedError:
  return _err("refused","actor may not change this chat's shared theme")
 except DiscardPredictedError as exc:
  return {**_err("refused","sender cannot edit group info; WhatsApp would silently discard this group theme"),
          "remedies":list(exc.report.remedies),
          "preflight":clean_report(exc.report)}
 except UnsupportedRouteError:
  return _err("refused","this route cannot carry chat themes")
 except NotFoundError:
  return _err("not_found","no theme history for this chat; nothing to undo")
 except TransportError:
  return _err("unavailable","theme transport failed; state unchanged")
 except ThemeError as exc:
  msg=_scrub(exc,secrets)
  if "no dimmable" in msg: return _err("not_found","no dimmable wallpaper is set in this chat")
  return _err("bad_input",msg)
 except (sqlite3.Error,ValueError,KeyError,TypeError):
  return _err("unavailable","themes store is damaged; quarantined by name, refusing to empty it")
 except Exception as exc:
  return _err("upstream",f"themes organ failed ({type(exc).__name__})")
 finally:
  if dept is not None:
   try: dept.close()
   except Exception: pass

def format_themes_query(out):
 if not out.get("ok"): return f"Themes: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Themes {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('route') or i.get('intent') or i.get('action') or i.get('describe') or i.get('outcome') or i}" if isinstance(i,dict) else f"- {i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Themes {act}: ok"
__all__=["THEMES_QUERY_ACTIONS","READS","WRITES","GET_READS","themes_is_write","themes_query","format_themes_query"]
