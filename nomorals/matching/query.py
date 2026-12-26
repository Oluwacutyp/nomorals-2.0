"""Matching parity query: one validated composition for every surface.

Delegates to the same /match control chat, CLI and brain tool use.
Reads on absent stores create nothing and answer honest empty;
add/remove/feedback/answer/rank content is POST-only at endpoint.
Corrupt SQLite stores are unavailable, never emptied. No path echoed.
"""
from __future__ import annotations
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
READS=("status","home","actions","surfaces","daily","why","questionnaire",
 "stats","run","roommates","assign","ttc","draft","candidates","history",
 "health","doctor","metrics","learning","qa","capabilities","specialists","help")
WRITES=("add","remove","like","pass","answer","acceptable","dealbreaker","rank","capacity")
MATCHING_QUERY_ACTIONS=READS+WRITES
_SURFACES={"gig":"gig","gigs":"gig","community":"community","learning":"learning",
 "mentoring":"learning","mentor":"learning","mentee":"learning"}
_FIELDS={"text","args","query","surface","owner","root","limit","offset","n"}
def matching_is_write(action:Any)->bool:
 return isinstance(action,str) and action.strip().lower().replace("-","_") in WRITES
def _err(k,m): return {"ok":False,"department":"matching","error_kind":k,"error":m,"provenance":"matching organ"}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
def _home(context,root):
 if root: return Path(root).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)): return _err("bad_input","home_path must be a path string")
 raw=str(hp).strip() if hp else ((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 if not raw: return _err("bad_input","home must not be blank")
 return Path(raw).expanduser()

def matching_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=action.strip().lower().replace("-","_")
 if act not in MATCHING_QUERY_ACTIONS: return _err("bad_input","unknown matching action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in ("text","args","query","surface","owner","root"):
  if kw.get(k) is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in ("limit","offset","n"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)): return _err("bad_input",f"{k} must be an integer")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0); n=kw.pop("n",None)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 if n is not None and n<1: return _err("bad_input","n must be at least 1")
 surface_raw=(kw.pop("surface",None) or "gig").strip().lower()
 if surface_raw not in _SURFACES: return _err("bad_input","surface must be gig, community, or learning")
 surface=_SURFACES[surface_raw]
 owner=(kw.pop("owner",None) or "owner").strip() or "owner"
 text=(kw.pop("text",None) or kw.pop("args",None) or kw.pop("query",None) or "").strip()
 home=_home(context,kw.pop("root",None))
 if isinstance(home,dict): return home
 mdir=home/"matching"; batches=mdir/"batches.db"; quest=mdir/"questionnaire.db"
 if any(p.is_symlink() for p in (home,mdir,batches,quest)):
  return _err("refused","matching store must not be a symlink")
 for p in (batches,quest):
  if p.exists():
   try: head=p.read_bytes()[:16]
   except OSError: return _err("unavailable","matching store is unreadable")
   if head and not head.startswith(b"SQLite format 3\x00"):
    return _err("unavailable","matching store is damaged; refusing to empty it")
 base={"ok":True,"department":"matching","action":act,"surface":surface,"provenance":"matching organ"}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in MATCHING_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),"commands":["/match daily","/match stats","/match questionnaire"]}
 if act=="surfaces":
  return {**base,**_page([{"surface":s} for s in ("gig","community","learning")],limit,offset)}
 if act in ("health","doctor","metrics","learning","qa","capabilities","specialists"):
  from . import department as d
  try:
   result=(d.matching_health() if act in ("health","doctor") else
           d.metrics() if act=="metrics" else d.learning_stats() if act=="learning" else
           d.qa_self_check() if act=="qa" else {"specialists":d.SPECIALISTS})
  except Exception as exc: return _err("upstream",f"matching organ failed ({type(exc).__name__})")
  return {**base,act:result}
 exists=batches.exists() or quest.exists()
 if act in ("status","home"):
  count=0
  if batches.exists():
   from .batches import DailyBatchStore
   count=len(DailyBatchStore(str(batches)).candidates(surface))
  return {**base,"candidates":count,"reply":f"Matching {surface}: {count} candidate(s)"}
 if act in ("candidates","history"):
  if not batches.exists(): return {**base,**_page([],limit,offset)}
  from .batches import DailyBatchStore
  store=DailyBatchStore(str(batches))
  if act=="candidates":
   items=[{"candidate_id":c.candidate_id,"title":c.title,"summary":c.summary,
           "tags":list(c.tags),"quality":c.quality,"attributes":dict(c.attributes)}
          for c in store.candidates(surface)]
  else:
   items=store.batch_history(surface=surface,owner=owner)
  return {**base,**_page(items,limit,offset)}
 if act in READS and not exists and act not in ("help",):
  replies={"daily":f"no candidates registered for {surface} yet",
   "questionnaire":"no questionnaire answers yet","stats":"no matching feedback yet",
   "run":"need rankings before a stable run","assign":"need candidates before assignment",
   "why":"candidate not found","roommates":"need candidate ids","ttc":"need endowments and preferences",
   "draft":"need agents and preferences"}
  if act=="why": return _err("not_found","candidate not found")
  return {**base,"reply":replies.get(act,"nothing yet")}
 if act in WRITES and not text:
  return _err("bad_input",f"{act} needs arguments")
 # Delegate to /match control with stores pinned under home.
 from .batches import DailyBatchStore
 from .questionnaire import Questionnaire
 from .chat import control_match
 ctx=SimpleNamespace(matching_batch_store=DailyBatchStore(str(batches)),
   matching_questionnaire=Questionnaire(owner=owner,db_path=str(quest)),
   matching_owner=owner,matching_surface=surface)
 if act=="help": tail=""
 elif act=="daily": tail=f"daily {surface}" + (f" {n}" if n else (f" {text}" if text else ""))
 elif act=="questionnaire": tail=f"questionnaire {surface}"
 else: tail=act+(f" {text}" if text else "")
 try: reply=control_match(tail,context=ctx)
 except Exception as exc: return _err("upstream",f"matching organ failed ({type(exc).__name__})")
 return {**base,"reply":reply}

def format_matching_query(out):
 if not out.get("ok"): return f"Matching: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Matching {act}: {out['total']} item(s)"]
  for i in out["items"]: lines.append(f"- {i.get('title') or i.get('surface') or i.get('action') or i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Matching {act}: ok"
__all__=["MATCHING_QUERY_ACTIONS","READS","WRITES","matching_is_write","matching_query","format_matching_query"]
