"""Richmsg parity query: one validated composition for every surface.

Delegates to the richmsg organ (catalog / core builders / creative /
occasion templates / preview / Telegram parity / studio + ledger)
over <home>/richmsg/ledger.db -- the same store chat uses. Catalog
and design reads and every pure build/preview create nothing; scoped
reads on an absent store create nothing; writes are POST-only at the
endpoint. Tenant scoping is fail-closed: ledger actions need an
explicit tenant_id and cross-tenant intents read as not found. The
transport is the studio's fake transport and replies say so -- a
"sent" rich message is recorded on the fake seam, never delivered,
and commerce specs always go through draft -> confirmation -> send.
Proto claims stay labelled unverified (catalog.py). No path, secret,
confirm token (except the one-time confirmation reply field),
supplied id or caller value is echoed in errors; tenant/recipient
ids are stripped from output.
"""
from __future__ import annotations
import json, math, os, re, sqlite3
from pathlib import Path
from typing import Any
READS=("status","home","actions","help","catalog","occasions","palettes",
 "typography","layouts","motifs","animations","entry","occasion",
 "contrast","variants","animation","build","card","occasion_card",
 "preview","parity","intent","audit","verify")
WRITES=("draft","request_confirmation","confirm_send","send_direct","command")
RICHMSG_QUERY_ACTIONS=READS+WRITES
GET_READS=("status","home","actions","help","catalog","occasions",
 "palettes","typography","layouts","motifs","animations")
_ALIASES={"list":"catalog","kinds":"catalog","ls":"catalog","show":"entry",
 "kind":"entry","templates":"occasions","confirm":"confirm_send",
 "send":"send_direct","request":"request_confirmation",
 "verify_chain":"verify","buttons":"build","create_draft":"draft"}
_FIELDS={"text","args","query","kind","name","occasion","palette",
 "typography","layout","motif","animation","seed","count","width",
 "fields","spec","design","personal","tenant_id","chat_id","to",
 "sender_id","sender_name","chat_kind","mode","relation",
 "consent_context","owner_override","intent_id","idempotency_key",
 "confirm_token","token","category","devon_status","currency",
 "request_from","note","amount_minor","headline","limit","offset","root"}
_STR={"text","args","query","kind","name","occasion","palette",
 "typography","layout","motif","animation","seed","tenant_id","chat_id",
 "to","sender_id","sender_name","chat_kind","mode","relation",
 "consent_context","intent_id","idempotency_key","confirm_token","token",
 "category","devon_status","currency","request_from","note","headline",
 "root"}
_INT={"count","width","amount_minor","limit","offset"}
_DICT={"fields","spec","design","personal"}
_MODES={"creative_owner","test","real"}
_RELATIONS={"owner_self","known_consenting","known","stranger"}
_CHAT_KINDS={"dm","group","channel"}
_INTENT_RE=re.compile(r"^rm_[0-9a-f]{20}$")
# kind -> {field: tag}; s=str i=int n=finite number b=bool
# ls=list[str] ld=list[dict] d=dict. Required sets checked by name.
_BUILD={
 "request_payment":({"amount_minor":"i","currency":"s","request_from":"s",
   "item_count":"i","note":"s","expiry_ts":"n","background":"d"},
   {"amount_minor","currency","request_from"}),
 "order":({"order_id":"s","title":"s","item_count":"i","total_minor":"i",
   "currency":"s","seller_jid":"s","message":"s"},
   {"order_id","title","item_count","total_minor","currency","seller_jid"}),
 "product":({"product_id":"s","name":"s","price_minor":"i","currency":"s",
   "description":"s","business_owner_jid":"s"},
   {"product_id","name","price_minor","currency"}),
 "interactive":({"body":"s","buttons":"ld","header":"s","footer":"s"},
   {"body","buttons"}),
 "list":({"title":"s","button_text":"s","sections":"ld",
   "description":"s","footer":"s"},{"title","button_text","sections"}),
 "template":({"template_name":"s","language":"s","params":"ls"},
   {"template_name","language"}),
 "location":({"lat":"n","lon":"n","name":"s","address":"s"},{"lat","lon"}),
 "live_location":({"lat":"n","lon":"n","caption":"s","sequence":"i",
   "accuracy_m":"n"},{"lat","lon"}),
 "contact":({"display_name":"s","phone":"s","org":"s","email":"s"},
   {"display_name","phone"}),
 "poll":({"question":"s","options":"ls","selectable":"i"},
   {"question","options"}),
 "event":({"name":"s","start_ts":"n","end_ts":"n","description":"s",
   "location_name":"s","join_link":"s"},{"name","start_ts"}),
 "document":({"file_name":"s","mimetype":"s","caption":"s",
   "page_count":"i"},{"file_name","mimetype"}),
 "invoice":({"invoice_id":"s","items":"ld","currency":"s","issuer":"s",
   "note":"s","due_ts":"n","total_minor":"i"},
   {"invoice_id","items","currency"}),
 "sticker":({"media_ref":"s","caption":"s","animated":"b","pack":"s"},
   {"media_ref"}),
 "view_once":({"inner":"d"},{"inner"}),
 "ephemeral":({"inner":"d","expiration_s":"i"},{"inner","expiration_s"}),
}
_SECRET_KEYS={"token","token_hash","password","secret","api_key",
 "authorization","mediakey","attachmentmediakey","media_key",
 "confirm_token"}
def _canon(action):
 if not isinstance(action,str): return ""
 act=action.strip().lower().replace("-","_")
 return _ALIASES.get(act,act)
def richmsg_is_write(action:Any)->bool: return _canon(action) in WRITES
def _err(k,m): return {"ok":False,"department":"richmsg","error_kind":k,
 "error":m,"provenance":"richmsg organ; proto claims unverified"}
def _page(items,limit,offset):
 return {"items":items[offset:offset+limit],"total":len(items),
  "limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
def _scrub(value,secrets=()):
 text=str(value)
 for s in secrets:
  if s: text=text.replace(str(s),"…")
 text=re.sub(r"'[^']*'", "'…'", text)
 text=re.sub(r"(/[^\s:,]+)+", "<path>", text)
 return text[:400]
def _clean(value):
 """Strip secret-named keys recursively from caller/organ content."""
 if isinstance(value,dict):
  return {k:_clean(v) for k,v in value.items()
          if str(k).lower() not in _SECRET_KEYS}
 if isinstance(value,list): return [_clean(v) for v in value]
 return value
def _home(context,root):
 if root is not None:
  if not isinstance(root,(str,os.PathLike)):
   return _err("bad_input","root must be a path string")
  if not str(root).strip(): return _err("bad_input","root must not be blank")
  return Path(str(root).strip()).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)):
  return _err("bad_input","home_path must be a path string")
 raw=str(hp).strip() if hp and str(hp).strip() else (
  (os.environ.get("NM_HOME") or "").strip()
  or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 return Path(raw).expanduser()

def _tag_ok(tag,v):
 if tag=="s": return isinstance(v,str)
 if tag=="i": return isinstance(v,int) and not isinstance(v,bool)
 if tag=="n": return (isinstance(v,(int,float))
                       and not isinstance(v,bool) and math.isfinite(v))
 if tag=="b": return isinstance(v,bool)
 if tag=="ls": return (isinstance(v,list)
                        and all(isinstance(x,str) for x in v))
 if tag=="ld": return (isinstance(v,list)
                        and all(isinstance(x,dict) for x in v))
 if tag=="d": return isinstance(v,dict)
 return False
_TAG_NAME={"s":"a string","i":"an integer","n":"a finite number",
 "b":"a boolean","ls":"a list of strings","ld":"a list of objects",
 "d":"an object"}

def richmsg_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip():
  return _err("bad_input","action must be a non-empty string")
 act=_canon(action)
 if act not in RICHMSG_QUERY_ACTIONS:
  return _err("bad_input","unknown richmsg action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown:
  return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str):
   return _err("bad_input",f"{k} must be a string")
 for k in _INT & set(kw):
  if kw[k] is not None and (isinstance(kw[k],bool)
                            or not isinstance(kw[k],int)):
   return _err("bad_input",f"{k} must be an integer")
 for k in _DICT & set(kw):
  if kw[k] is not None and not isinstance(kw[k],dict):
   return _err("bad_input",f"{k} must be an object")
 if kw.get("owner_override") is not None and not isinstance(
        kw["owner_override"],bool):
  return _err("bad_input","owner_override must be a boolean")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 def s(k): return (kw.pop(k,None) or "").strip()
 text=s("text") or s("args") or s("query")
 kind=s("kind").lower().replace("-","_")
 if kind=="buttons": kind="interactive"
 name=s("name"); occasion=s("occasion").lower().replace("-","_") or name.lower()
 palette=s("palette"); typography=s("typography"); layout=s("layout")
 motif=s("motif"); animation=s("animation"); seed=s("seed")
 category=s("category"); devon_status=s("devon_status")
 tenant_id=s("tenant_id"); chat_id=s("chat_id"); to=s("to") or chat_id
 sender_id=s("sender_id"); sender_name=s("sender_name")
 chat_kind=s("chat_kind").lower() or "dm"
 mode=s("mode").lower(); relation=s("relation").lower() or "owner_self"
 consent=s("consent_context"); intent_id=s("intent_id")
 idem=s("idempotency_key")
 confirm_token=(kw.pop("confirm_token",None) or kw.pop("token",None) or "")
 if not isinstance(confirm_token,str):
  return _err("bad_input","confirm_token must be a string")
 confirm_token=confirm_token.strip()
 currency=s("currency").upper(); request_from=s("request_from")
 note=s("note"); headline=s("headline")
 count=kw.pop("count",None); width=kw.pop("width",None)
 amount_minor=kw.pop("amount_minor",None)
 fields=kw.pop("fields",None); spec_in=kw.pop("spec",None)
 design=kw.pop("design",None) or {}; personal=kw.pop("personal",None)
 owner_override=bool(kw.pop("owner_override",None))
 secrets=tuple(v for v in (tenant_id,chat_id,to,sender_id,intent_id,
                           idem,confirm_token) if v)
 # ---- validate everything before touching any store ----
 from .catalog import BY_KEY, CATALOG, catalog_summary
 from .core import Mode, Relation, RichMsgError
 from .creative import (ANIMATIONS, LAYOUTS, MOTIFS, PALETTES, TYPOGRAPHY)
 from .templates import OCCASIONS
 if mode and mode not in _MODES:
  return _err("bad_input","mode must be creative_owner, test or real")
 if relation not in _RELATIONS:
  return _err("bad_input","relation is not a richmsg relation")
 if chat_kind not in _CHAT_KINDS:
  return _err("bad_input","chat_kind must be dm, group or channel")
 if count is not None and not 1<=count<=64:
  return _err("bad_input","count must be in 1..64")
 if width is not None and not 20<=width<=200:
  return _err("bad_input","width must be in 20..200")
 for label,val in (("palette",palette),("typography",typography),
                   ("layout",layout),("motif",motif),
                   ("animation",animation)):
  table={"palette":PALETTES,"typography":TYPOGRAPHY,"layout":LAYOUTS,
         "motif":MOTIFS,"animation":ANIMATIONS}[label]
  if val and val not in table:
   return _err("bad_input",f"{label} is not a known design token")
 for label,val in (("tenant_id",tenant_id),("chat_id",chat_id),
                   ("to",to),("sender_id",sender_id),
                   ("idempotency_key",idem)):
  if val and (len(val)>256 or "\x00" in val):
   return _err("bad_input",f"{label} is not valid")
 scoped={"intent","audit","verify"}|set(WRITES)
 if act in scoped and not tenant_id:
  return _err("bad_input",f"{act} needs tenant_id")
 if act in ("intent","audit","request_confirmation","confirm_send"):
  if not intent_id:
   return _err("bad_input",f"{act} needs intent_id")
  if not _INTENT_RE.match(intent_id):
   return _err("bad_input","intent_id is not valid")
 if act=="draft" and not idem:
  return _err("bad_input","draft needs idempotency_key")
 if act=="confirm_send" and not confirm_token:
  return _err("bad_input","confirm_send needs confirm_token")
 if act in ("confirm_send","send_direct") and not to:
  return _err("bad_input",f"{act} needs to (or chat_id)")
 if act=="command":
  if not text: return _err("bad_input","command needs text")
  if not (chat_id and sender_id):
   return _err("bad_input","command needs chat_id and sender_id")
 # design / personal validation
 design_kw={}
 if design:
  allowed={"palette","typography","layout","motif","animation",
           "headline","seed"}
  bad=sorted(set(design)-allowed)
  if bad: return _err("bad_input",f"unknown design field(s): {', '.join(bad)}")
  tables={"palette":PALETTES,"typography":TYPOGRAPHY,"layout":LAYOUTS,
          "motif":MOTIFS,"animation":ANIMATIONS}
  for k,v in design.items():
   if v is None: continue
   if not isinstance(v,str) or not v.strip():
    return _err("bad_input",f"design.{k} must be a non-empty string")
   if k in tables and v not in tables[k]:
    return _err("bad_input",f"design.{k} is not a known design token")
   design_kw[k]=v.strip()
 for label,val in (("palette",palette),("typography",typography),
                   ("layout",layout),("motif",motif),
                   ("animation",animation),("headline",headline),
                   ("seed",seed)):
  if val: design_kw.setdefault(label,val)
 if personal is not None:
  if any(not isinstance(k,str) or not isinstance(v,str)
         for k,v in personal.items()):
   return _err("bad_input","personal must map strings to strings")
 def valid_spec(spec):
  if not isinstance(spec,dict): return "spec must be an object"
  k=spec.get("kind")
  if not isinstance(k,str) or k not in BY_KEY:
   return "spec.kind is not a catalogued richmsg kind"
  if not isinstance(spec.get("fields"),dict):
   return "spec.fields must be an object"
  if spec.get("meta") is not None and not isinstance(spec["meta"],dict):
   return "spec.meta must be an object"
  return None
 build_fields=None
 if act=="entry":
  if not kind: return _err("bad_input","entry needs kind")
  if kind not in BY_KEY: return _err("not_found","kind not in the catalog")
 if act=="occasion":
  if not occasion: return _err("bad_input","occasion needs occasion")
  if occasion not in OCCASIONS:
   return _err("not_found","occasion not in the catalog")
 if act=="animation" and not animation:
  return _err("bad_input","animation needs animation")
 if act=="variants" and not (seed or design_kw.get("seed")):
  return _err("bad_input","variants needs seed")
 if act=="build":
  if not kind: return _err("bad_input","build needs kind")
  if kind not in _BUILD:
   if kind in BY_KEY:
    return _err("refused","that kind has no studio builder; it is "
                "catalogued only (named gap, not silent)")
   return _err("not_found","kind not in the catalog")
  if fields is None:
   return _err("bad_input","build needs fields")
  schema,required=_BUILD[kind]
  bad=sorted(set(fields)-set(schema)-{"mode","relation",
             "consent_context","owner_override"})
  if bad:
   return _err("bad_input",f"unknown fields field(s): {', '.join(bad)}")
  missing=sorted(required-set(fields))
  if missing:
   return _err("bad_input",
               f"build {kind} needs field(s): {', '.join(missing)}")
  for k,v in fields.items():
   if k in schema and not _tag_ok(schema[k],v):
    return _err("bad_input",
                f"fields.{k} must be {_TAG_NAME[schema[k]]}")
  if "mode" in fields and fields["mode"] not in _MODES:
   return _err("bad_input","fields.mode must be creative_owner, test or real")
  if "relation" in fields and fields["relation"] not in _RELATIONS:
   return _err("bad_input","fields.relation is not a richmsg relation")
  if "consent_context" in fields and not isinstance(
          fields["consent_context"],str):
   return _err("bad_input","fields.consent_context must be a string")
  if "owner_override" in fields and not isinstance(
          fields["owner_override"],bool):
   return _err("bad_input","fields.owner_override must be a boolean")
  for k in ("media_ref","file_name"):
   v=fields.get(k)
   if isinstance(v,str) and ("/" in v or "\\" in v or ".." in v
                             or "\x00" in v):
    return _err("bad_input",f"fields.{k} must be a plain name, no path")
  if kind in ("view_once","ephemeral"):
   problem=valid_spec(fields["inner"])
   if problem: return _err("bad_input",f"fields.inner: {problem}")
  build_fields=dict(fields)
 if act in ("preview","parity","draft","send_direct"):
  if spec_in is None: return _err("bad_input",f"{act} needs spec")
  problem=valid_spec(spec_in)
  if problem: return _err("bad_input",problem)
 if act=="card":
  if amount_minor is None:
   return _err("bad_input","card needs amount_minor")
  if not currency: return _err("bad_input","card needs currency")
  if not request_from:
   return _err("bad_input","card needs request_from")
 if act=="occasion_card":
  if not occasion:
   return _err("bad_input","occasion_card needs occasion")
  if occasion not in OCCASIONS:
   return _err("not_found","occasion not in the catalog")
  if fields is not None and any(
          isinstance(v,(dict,list)) and k not in ("items","options")
          for k,v in fields.items()):
   return _err("bad_input","fields values must be scalars, items or options")
  if fields:
   for k,v in fields.items():
    if k=="items" and not _tag_ok("ld",v):
     return _err("bad_input","fields.items must be a list of objects")
    if k=="options" and not _tag_ok("ls",v):
     return _err("bad_input","fields.options must be a list of strings")
    if k not in ("items","options") and isinstance(v,bool) and k!="animated":
     return _err("bad_input",f"fields.{k} must not be a boolean")
    if k=="animated" and not isinstance(v,bool):
     return _err("bad_input","fields.animated must be a boolean")
 # ---- store gate: symlink / corrupt, never emptied ----
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 db_path=home/"richmsg"/"ledger.db"
 if any(p.is_symlink() for p in (home,home/"richmsg",db_path)):
  return _err("refused","richmsg store must not be a symlink")
 exists=db_path.exists()
 if exists:
  try: head=db_path.read_bytes()[:16]
  except OSError: return _err("unavailable","richmsg store is unreadable")
  if not head.startswith(b"SQLite format 3\x00"):
   return _err("unavailable","richmsg store is damaged; quarantined "
               "by name, refusing to empty it")
 base={"ok":True,"department":"richmsg","action":act,
       "provenance":"richmsg organ; proto claims unverified"}
 def bundle(spec):
  from .parity import to_telegram
  from .preview import render_html_preview, render_text_preview
  try: telegram=to_telegram(spec)
  except RichMsgError as exc:
   telegram={"method":None,"gaps":[_scrub(exc,secrets)]}
  return {"spec":_clean(spec),
          "preview_text":render_text_preview(spec,width=width or 44),
          "preview_html":render_html_preview(spec),
          "telegram":_clean(telegram),"transport":"fake",
          "note":"spec + preview only; nothing sent, no payment "
                 "requested, proto claims unverified"}
 def ro_counts():
  conn=sqlite3.connect(f"file:{db_path}?mode=ro",uri=True)
  try:
   states=dict(conn.execute(
    "SELECT state,COUNT(*) FROM intents GROUP BY state").fetchall())
   audit=conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
   return states,audit
  finally: conn.close()
 # ---- catalog / design reads (create nothing) ----
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in RICHMSG_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/richmsg catalog","/richmsg poll Lunch? | Sushi | Pizza",
                      "/card 250.00 USD thanks",
                      "python -m nomorals.richmsg catalog"]}
 if act=="help":
  return {**base,"reply":"Rich messages: /richmsg catalog, "
   "/richmsg buttons <body> | <btn> | <btn>, /richmsg poll <q> | <opt> | "
   "<opt>, /richmsg location <lat> <lon> [name], /richmsg template "
   "<name> [lang] [params], /card <amount> <currency> [note] (labelled "
   "creative card, preview only). Plain words work on Telegram and "
   "WhatsApp; commerce always confirms before any send."}
 if act=="catalog":
  items=[e.to_dict() for e in CATALOG
         if (not category or e.category==category)
         and (not devon_status or e.devon_status==devon_status)]
  return {**base,**_page(items,limit,offset),
          "summary":catalog_summary()}
 if act=="entry":
  return {**base,"entry":BY_KEY[kind].to_dict()}
 if act=="occasions":
  from .templates import occasion_catalog
  return {**base,**_page(occasion_catalog(),limit,offset)}
 if act=="occasion":
  occ=OCCASIONS[occasion]
  return {**base,"occasion":{"id":occasion,"label":occ["label"],
   "kind":occ["kind"],"commerce":occ["commerce"],
   "required":list(occ["required"]),"headline":occ["headline"],
   "body":occ["body"],"cta":[{"id":i,"text":t} for i,t in occ["cta"]],
   "palette":occ["palette"],"typography":occ["typography"],
   "layout":occ["layout"],"motif":occ["motif"],
   "animation":occ["animation"]}}
 if act=="palettes":
  from .creative import palette_contrast_report
  items=[{"name":n,**PALETTES[n],
          "contrast":palette_contrast_report(n)}
         for n in sorted(PALETTES)]
  return {**base,**_page(items,limit,offset)}
 if act=="typography":
  items=[{"name":n,**TYPOGRAPHY[n]} for n in sorted(TYPOGRAPHY)]
  return {**base,**_page(items,limit,offset)}
 if act=="layouts":
  items=[{"name":n,**LAYOUTS[n]} for n in sorted(LAYOUTS)]
  return {**base,**_page(items,limit,offset)}
 if act=="motifs":
  return {**base,**_page([{"name":m} for m in MOTIFS],limit,offset)}
 if act=="animations":
  from .creative import animated_variant
  items=[animated_variant(a) for a in ANIMATIONS]
  return {**base,**_page(items,limit,offset)}
 if act=="animation":
  from .creative import animated_variant
  return {**base,"animation":animated_variant(animation)}
 if act=="contrast":
  from .creative import palette_contrast_report
  if palette:
   return {**base,"palette":palette,
           "contrast":palette_contrast_report(palette)}
  items=[{"name":n,"contrast":palette_contrast_report(n)}
         for n in sorted(PALETTES)]
  return {**base,**_page(items,limit,offset)}
 if act=="variants":
  from .creative import generative_variants
  items=generative_variants(seed or design_kw.get("seed"),count or 8)
  return {**base,**_page(items,limit,offset)}
 if act in ("status","home"):
  states,audit={},0
  if exists:
   try: states,audit=ro_counts()
   except sqlite3.Error:
    return _err("unavailable","richmsg store is damaged; quarantined "
                "by name, refusing to empty it")
  stats={"catalog_kinds":len(CATALOG),"builders":len(_BUILD),
         "occasions":len(OCCASIONS),"palettes":len(PALETTES),
         "typography":len(TYPOGRAPHY),"layouts":len(LAYOUTS),
         "motifs":len(MOTIFS),"animations":len(ANIMATIONS),
         "intents":sum(states.values()),"intents_by_state":states,
         "audit_events":audit,"transport":"fake",
         "verification":"fake-seam recorded only; never delivered"}
  return {**base,"stats":stats,"summary":catalog_summary(),
   "reply":f"Rich messages: {len(CATALOG)} catalogued kinds "
           f"({len(_BUILD)} studio builders, proto claims unverified), "
           f"{len(OCCASIONS)} occasions, {sum(states.values())} "
           "ledger intent(s); fake transport, commerce confirms first"}
 # ---- pure builds / previews (create nothing) ----
 try:
  if act=="build":
   from . import core
   f=dict(build_fields)
   bmode=Mode(f.pop("mode",mode or "test")); brel=Relation(f.pop("relation",relation))
   consent_f=f.pop("consent_context",consent)
   override_f=f.pop("owner_override",owner_override)
   guard_kw={"mode":bmode,"relation":brel,
             "consent_context":consent_f,"owner_override":override_f}
   if kind=="request_payment":
    spec=core.build_request_payment(**f,**guard_kw)
   elif kind=="order": spec=core.build_order(**f,**guard_kw)
   elif kind=="product":
    spec=core.build_product_card(**f,mode=bmode,relation=brel,
                                 consent_context=consent_f)
   elif kind=="interactive": spec=core.build_interactive_buttons(**f)
   elif kind=="list": spec=core.build_list_message(**f)
   elif kind=="template": spec=core.build_template_message(**f)
   elif kind=="location": spec=core.build_location(**f)
   elif kind=="live_location": spec=core.build_live_location(**f)
   elif kind=="contact": spec=core.build_contact(**f)
   elif kind=="poll": spec=core.build_poll(**f)
   elif kind=="event": spec=core.build_event(**f)
   elif kind=="document": spec=core.build_document(**f)
   elif kind=="invoice": spec=core.build_invoice(**f,**guard_kw)
   elif kind=="sticker": spec=core.build_sticker_card(**f)
   elif kind=="view_once": spec=core.wrap_view_once(f["inner"])
   elif kind=="ephemeral":
    spec=core.wrap_ephemeral(f["inner"],f["expiration_s"])
   if design_kw or personal:
    from .creative import design_card
    spec=design_card(spec,personal=personal,**design_kw)
   return {**base,"kind":kind,**bundle(spec),
           "reply":f"Rich message {kind} spec built (preview only, "
                   "nothing sent; proto claims unverified)"}
  if act=="card":
   from .ledger import Ledger
   from .studio import RichMessageStudio
   studio=RichMessageStudio(Ledger(":memory:"))
   out=studio.creative_payment_card(
    tenant_id=tenant_id or "preview",amount_minor=amount_minor,
    currency=currency,request_from=request_from,note=note,
    personal=personal,relation=Relation(relation),**design_kw)
   return {**base,"kind":"request_payment",
           "spec":_clean(out["spec"]),
           "preview_text":out["preview_text"],
           "preview_html":out["preview_html"],
           "telegram":_clean(out["telegram"]),"transport":"fake",
           "reply":"Labelled creative card preview only; nothing was "
                   "sent and no payment was requested"}
  if act=="occasion_card":
   from .ledger import Ledger
   from .studio import RichMessageStudio
   studio=RichMessageStudio(Ledger(":memory:"))
   out=studio.occasion_card(
    occasion,fields or {},personal=personal,mode=Mode(mode) if mode else Mode.CREATIVE_OWNER,
    relation=Relation(relation),consent_context=consent,
    owner_override=owner_override,**design_kw)
   return {**base,"occasion":occasion,
           "spec":_clean(out["spec"]),
           "preview_text":out["preview_text"],
           "preview_html":out["preview_html"],
           "telegram":_clean(out["telegram"]),"transport":"fake",
           "reply":f"Occasion card {occasion} preview only; nothing "
                   "sent, commerce still confirms before any send"}
  if act=="preview":
   from .preview import render_html_preview, render_text_preview
   return {**base,"kind":spec_in["kind"],
           "preview_text":render_text_preview(spec_in,width=width or 44),
           "preview_html":render_html_preview(spec_in),
           "note":"preview only; nothing sent or recorded"}
  if act=="parity":
   from .parity import to_telegram
   try: telegram=to_telegram(spec_in)
   except RichMsgError as exc:
    telegram={"method":None,"gaps":[_scrub(exc,secrets)]}
   return {**base,"kind":spec_in["kind"],"telegram":_clean(telegram),
           "note":"Telegram parity spec only; gaps named, labels carried"}
 except RichMsgError as exc:
  msg=_scrub(exc,secrets)
  if "no studio builder" in msg or "confirmation flow" in msg:
   return _err("refused",msg)
  return _err("bad_input",msg)
 except (TypeError,ValueError,KeyError) as exc:
  return _err("bad_input",f"richmsg input refused ({type(exc).__name__})")
 # ---- scoped ledger reads (absent store creates nothing) ----
 if act in ("intent","audit","verify"):
  if not exists:
   if act=="verify":
    return {**base,"verified":True,"audit_events":0,
            "note":"no ledger yet; empty chain, nothing created"}
   return _err("not_found","intent not found for tenant")
  try:
   conn=sqlite3.connect(f"file:{db_path}?mode=ro",uri=True)
   conn.row_factory=sqlite3.Row
   try:
    if act=="verify":
     from .ledger import Ledger
     rows=conn.execute("SELECT tenant_id,intent_id,event,detail,"
                       "prev_hash,hash,ts FROM audit ORDER BY seq").fetchall()
     verified=Ledger.verify_rows([dict(r) for r in rows])
     audit=len(rows)
     return {**base,"verified":bool(verified),"audit_events":audit,
             "note":"hash chain over the whole ledger; boolean only, "
                    "no other tenant's rows leave"}
    row=conn.execute("SELECT * FROM intents WHERE id=? AND tenant_id=?",
                     (intent_id,tenant_id)).fetchone()
    if row is None:
     return _err("not_found","intent not found for tenant")
    if act=="intent":
     return {**base,"intent_id":row["id"],"kind":row["kind"],
             "state":row["state"],"created":row["created"],
             "updated":row["updated"],
             "has_receipt":bool(row["receipt_json"]),
             "spec":_clean(json.loads(row["spec_json"]))}
    rows=conn.execute(
     "SELECT seq,event,detail,ts FROM audit WHERE tenant_id=? "
     "AND intent_id=? ORDER BY seq",(tenant_id,intent_id)).fetchall()
    items=[{"seq":r["seq"],"event":r["event"],"ts":r["ts"],
            "detail":(r["detail"] if r["detail"] in BY_KEY
                      or r["detail"]=="" else "receipt recorded")}
           for r in rows]
    return {**base,**_page(items,limit,offset)}
   finally: conn.close()
  except (sqlite3.Error,ValueError,KeyError,TypeError):
   return _err("unavailable","richmsg record is damaged; quarantined "
               "by name, refusing to empty it")
 # ---- writes: studio + ledger, fake transport ----
 from .ledger import Ledger
 from .studio import RichMessageStudio
 ledger=Ledger(db_path); studio=RichMessageStudio(ledger)
 try:
  if act=="draft":
   out=studio.draft(tenant_id,_clean(spec_in),idem)
   return {**base,**out,"transport":"fake",
           "reply":f"Rich message draft {out['state']}"
                   f"{' (idempotent replay)' if out.get('replayed') else ''}; "
                   "request confirmation before any send"}
  if act=="request_confirmation":
   out=studio.request_confirmation(tenant_id,intent_id)
   return {**base,"intent_id":out["intent_id"],"state":out["state"],
           "confirm_token":out["confirm_token"],
           "expires_at":out["expires_at"],
           "summary":_scrub(out["summary"],secrets),
           "reply":"Confirmation requested; the confirm token is "
                   "shown once in confirm_token and only its hash "
                   "is stored"}
  if act=="confirm_send":
   out=studio.confirm_and_send(tenant_id,intent_id,confirm_token,to)
   receipt=out.get("receipt") or {}
   return {**base,"intent_id":out["intent_id"],"state":out["state"],
           "replayed":bool(out.get("replayed")),"transport":"fake",
           "receipt":{"transport":receipt.get("transport","fake"),
                      "kind":receipt.get("kind")},
           "reply":"Recorded on the fake transport seam; nothing "
                   "was delivered on WhatsApp/Telegram"
                   +(" (exactly-once replay, no resend)"
                     if out.get("replayed") else "")}
  if act=="send_direct":
   receipt=studio.send_direct(tenant_id,_clean(spec_in),to)
   return {**base,"kind":spec_in["kind"],"transport":"fake",
           "receipt":{"transport":receipt.get("transport","fake"),
                      "kind":receipt.get("kind")},
           "reply":"Recorded on the fake transport seam; nothing "
                   "was delivered on WhatsApp/Telegram"}
  if act=="command":
   from ..social.chat.wave26_commands import (CommandContext,
    Wave26Services, handle_wave26_command)
   raw=text.strip()
   word,_,tail=raw.lstrip("/.!").partition(" ")
   word=word.lower().partition("@")[0]
   if word in ("richmsg","card"):
    cmd_kind,cmd_tail=word,tail.strip()
   elif word in ("catalog","buttons","poll","location","template",
                 "kinds","list","help"):
    cmd_kind,cmd_tail="richmsg",raw.lstrip("/.!").strip()
   else:
    return _err("bad_input","command must start with /richmsg or /card")
   ctx=CommandContext(platform="whatsapp",chat_id=chat_id,
    chat_kind=chat_kind,sender_id=sender_id,sender_name=sender_name,
    tenant_id=tenant_id,home=home)
   services=Wave26Services(home=home)
   result=handle_wave26_command(cmd_kind,cmd_tail,ctx,services)
   if result is None:
    return _err("bad_input","command must start with /richmsg or /card")
   if not result.ok:
    return _err("bad_input",_scrub(result.reply,secrets))
   data=result.data or {}
   out={**base,"command_action":result.action,
        "reply":_scrub(result.reply,secrets),"transport":"fake"}
   if isinstance(data.get("spec"),dict):
    out["spec"]=_clean(data["spec"]); out["kind"]=data["spec"].get("kind")
   if isinstance(data.get("summary"),dict):
    out["summary"]=data["summary"]
   return out
  return _err("bad_input","unknown richmsg action")
 except RichMsgError as exc:
  msg=str(exc)
  if "not found" in msg:
   return _err("not_found","intent not found for tenant")
  if ("bad confirm token" in msg or "expired" in msg
      or "cannot confirm" in msg or "cannot request" in msg
      or "cannot send" in msg or "confirmation flow" in msg
      or "label" in msg or "watermark" in msg):
   return _err("refused",_scrub(msg,secrets))
  return _err("bad_input",_scrub(msg,secrets))
 except sqlite3.Error:
  return _err("unavailable","richmsg store is damaged; quarantined "
              "by name, refusing to empty it")
 except Exception as exc:
  return _err("upstream",f"richmsg organ failed ({type(exc).__name__})")
 finally:
  ledger.close()

def format_richmsg_query(out):
 if not out.get("ok"): return f"Rich messages: {out.get('error','failed')}"
 if out.get("preview_text") and out.get("action") in (
        "build","card","occasion_card","preview"):
  return str(out["preview_text"])
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Rich messages {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('key') or i.get('name') or i.get('id') or i.get('action') or i.get('event') or i}" if isinstance(i,dict) else f"- {i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Rich messages {act}: ok"
__all__=["RICHMSG_QUERY_ACTIONS","READS","WRITES","GET_READS",
 "richmsg_is_write","richmsg_query","format_richmsg_query"]
