"""Missions parity query: one validated composition for every surface.

Delegates to MissionStore (the canonical store chat, CLI and brain
use) in <home>/data/nomorals.db, or context.db when a live context
carries one and no root override is given. Reads on an absent store
create nothing and answer honest empty / not_found; goal/note/stall
content is POST-only at the endpoint. A corrupt store is unavailable,
never emptied. No path or supplied id is echoed in errors.
"""
from __future__ import annotations
import os
from pathlib import Path
from typing import Any
READS=("status","home","actions","list","show","detail","progress","results",
 "checkpoints","children","tree","templates","golden","stats","resumable",
 "search","health","doctor","metrics","learning","qa","capabilities",
 "specialists","help")
WRITES=("create","create_template","spawn_child","pause","cancel","checkpoint",
 "stall","clear_stall","archive")
MISSIONS_QUERY_ACTIONS=READS+WRITES
_STATUSES={"pending","running","paused","done","failed","cancelled"}
_FIELDS={"text","args","query","mission_id","name","goal","status_filter","tag",
 "template","note","label","code","priority","tags","limit","offset","root"}
_STR={"text","args","query","mission_id","name","goal","status_filter","tag",
 "template","note","label","code","root"}
def missions_is_write(action:Any)->bool:
 return isinstance(action,str) and action.strip().lower().replace("-","_") in WRITES
def _err(k,m): return {"ok":False,"department":"missions","error_kind":k,"error":m,"provenance":"missions organ"}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
def _summary(m):
 return {"id":m.id,"name":m.name,"goal":m.goal,"status":m.status,
  "priority":m.priority,"tags":list(m.tags),"parent_id":m.parent_id,
  "iterations":m.iterations,"success":m.success,"terminal":m.terminal,
  "created_at":m.created_at,"updated_at":m.updated_at}
def _home(context,root):
 if root: return Path(root).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)): return _err("bad_input","home_path must be a path string")
 raw=str(hp).strip() if hp else ((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 if not raw: return _err("bad_input","home must not be blank")
 return Path(raw).expanduser()

def missions_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=action.strip().lower().replace("-","_")
 if act not in MISSIONS_QUERY_ACTIONS: return _err("bad_input","unknown missions action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in ("limit","offset","priority"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)): return _err("bad_input",f"{k} must be an integer")
 tags=kw.get("tags")
 if tags is not None and (isinstance(tags,str) or not isinstance(tags,(list,tuple))
     or any(not isinstance(t,str) or not t.strip() for t in tags)):
  return _err("bad_input","tags must be a list of non-empty strings")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 status_filter=(kw.pop("status_filter",None) or "").strip().lower()
 if status_filter and status_filter not in _STATUSES:
  return _err("bad_input","status_filter must be a mission status")
 text=(kw.pop("text",None) or kw.pop("args",None) or kw.pop("query",None) or "").strip()
 goal=(kw.pop("goal",None) or "").strip() or text
 mission_id=(kw.pop("mission_id",None) or "").strip()
 name=(kw.pop("name",None) or "").strip()
 tag=(kw.pop("tag",None) or "").strip()
 template=(kw.pop("template",None) or "").strip()
 note=(kw.pop("note",None) or "").strip()
 label=(kw.pop("label",None) or "").strip()
 code=(kw.pop("code",None) or "").strip()
 priority=kw.pop("priority",None) or 0
 tag_list=[t.strip() for t in (kw.pop("tags",None) or [])]
 # Validate write payloads before touching any store.
 if act in ("create","create_template","spawn_child") and not goal:
  return _err("bad_input",f"{act} needs a goal")
 if act=="create_template":
  from .mission import MISSION_TEMPLATES
  if template not in MISSION_TEMPLATES:
   return _err("bad_input","unknown mission template")
 if act in ("show","detail","progress","results","checkpoints","children",
            "tree","spawn_child","pause","cancel","checkpoint","stall",
            "clear_stall") and not mission_id:
  return _err("bad_input",f"{act} needs mission_id")
 if act=="stall":
  if not (code and (note or text)):
   return _err("bad_input","stall needs code and a message")
  if code not in ("waiting_on_provider","blocked_on_approval",
                  "retry_budget_exhausted","budget_exhausted","dependency_missing"):
   return _err("bad_input","unknown stall code")
 if act=="search" and not text:
  return _err("bad_input","search needs a query")
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 db_path=home/"data"/"nomorals.db"
 if any(p.is_symlink() for p in (home,home/"data",db_path)):
  return _err("refused","missions store must not be a symlink")
 if db_path.exists():
  try: head=db_path.read_bytes()[:16]
  except OSError: return _err("unavailable","missions store is unreadable")
  if head and not head.startswith(b"SQLite format 3\x00"):
   return _err("unavailable","missions store is damaged; refusing to empty it")
 ctx_db=getattr(context,"db",None) if (context is not None and not root) else None
 exists=ctx_db is not None or db_path.exists()
 base={"ok":True,"department":"missions","action":act,"provenance":"missions organ"}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in MISSIONS_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/mission list","/mission status <id>","missions list"]}
 if act=="help":
  return {**base,"reply":"Missions: list, show, progress, results, "
          "templates, create a goal, pause or cancel by id. Plain words "
          "work — say 'missions' or 'mission status'."}
 if act=="templates":
  from .mission import list_mission_templates
  return {**base,**_page(list_mission_templates(),limit,offset)}
 if act=="golden":
  from .golden import list_golden_missions
  items=[{k:v for k,v in g.items() if k!="goal"} for g in list_golden_missions()]
  return {**base,**_page(items,limit,offset)}
 if act in ("health","doctor","metrics","learning","qa","capabilities","specialists"):
  from . import department as d
  try:
   result=(d.health() if act in ("health","doctor") else
           d.metrics() if act=="metrics" else d.learning_stats() if act=="learning" else
           d.qa_self_check() if act=="qa" else
           {"specialists":d.specialist_registry()} if act=="specialists" else
           d.capability_matrix())
  except Exception as exc: return _err("upstream",f"missions organ failed ({type(exc).__name__})")
  return {**base,act:result}
 if not exists:
  if act in ("status","home","stats"):
   return {**base,"stats":{"total":0,"by_status":{},"active":0,
           "avg_success":None,"checkpoints":0},
           "reply":"Missions: 0 total, 0 active"}
  if act in ("list","resumable","search"):
   return {**base,**_page([],limit,offset)}
  if act=="archive":
   return {**base,"archived":{"missions":0,"checkpoints":0,"reflections":0}}
  if act in ("create","create_template"):
   pass  # falls through: the write creates the store
  else:
   return _err("not_found","mission not found")
 # Open the store (existing file, live context db, or a creating write).
 from ..core.errors import NotFound, ValidationError
 from .mission import MissionStore
 db=ctx_db; own_db=None
 try:
  if db is None:
   from ..storage.db import Database
   db_path.parent.mkdir(parents=True,exist_ok=True)
   own_db=db=Database(str(db_path))
  store=MissionStore(db)
  if act in ("status","home","stats"):
   stats=store.stats()
   return {**base,"stats":stats,
           "reply":f"Missions: {stats['total']} total, {stats['active']} active"}
  if act=="list":
   rows=store.list(status=status_filter,tag=tag,limit=10000)
   return {**base,**_page([_summary(m) for m in rows],limit,offset)}
  if act=="resumable":
   return {**base,**_page([_summary(m) for m in store.resumable()],limit,offset)}
  if act=="search":
   rows=store.search(text,status=status_filter,limit=10000)
   return {**base,**_page([_summary(m) for m in rows],limit,offset)}
  if act=="create":
   m=store.create_new(goal,name=name,priority=priority,tags=tag_list)
   return {**base,"mission":_summary(m),"reply":f"Mission created: {m.name} [{m.status}]"}
  if act=="create_template":
   m=store.create_from_template(template,goal,name=name,priority=priority,
                                tags=tag_list or None)
   return {**base,"mission":_summary(m),"reply":f"Mission created: {m.name} [{m.status}]"}
  if act=="archive":
   return {**base,"archived":store.archive()}
  # Everything below addresses one mission by id.
  try: mission=store.get(mission_id)
  except NotFound: return _err("not_found","mission not found")
  if act=="show":
   return {**base,"mission":_summary(mission),"progress":store.progress(mission_id)}
  if act=="detail":
   detail=store.detail(mission_id)
   detail["mission"]=_summary(mission)
   for c in detail.get("recent_checkpoints",[]): c.pop("state",None)
   return {**base,"detail":detail}
  if act=="progress":
   return {**base,"progress":store.progress(mission_id)}
  if act=="results":
   from .progress import output_step_order,payload_text,render_results_text
   outputs=mission.state.get("outputs") or {}
   return {**base,"results":{s:payload_text(outputs.get(s))
           for s in output_step_order(mission)},
           "reply":render_results_text(mission)}
  if act=="checkpoints":
   items=[{"id":c.id,"label":c.label,"created_at":c.created_at}
          for c in store.checkpoint_history(mission_id,limit=10000)]
   return {**base,**_page(items,limit,offset)}
  if act=="children":
   return {**base,**_page([_summary(m) for m in store.children(mission_id)],limit,offset)}
  if act=="tree":
   def node(m): return {"mission":_summary(m),
                        "children":[node(c) for c in store.children(m.id)]}
   return {**base,"tree":node(mission)}
  if act=="spawn_child":
   child=store.spawn_child(mission_id,goal,name=name,priority=priority,
                           tags=tag_list or None)
   return {**base,"mission":_summary(child),"reply":f"Sub-mission created: {child.name}"}
  if act in ("pause","cancel"):
   target="paused" if act=="pause" else "cancelled"
   m=store.set_status(mission_id,target,note)
   return {**base,"mission":_summary(m),"reply":f"Mission {target}: {m.name}"}
  if act=="checkpoint":
   point=store.checkpoint(mission,label=label)
   return {**base,"checkpoint":{"id":point.id,"label":point.label,
           "created_at":point.created_at}}
  if act=="stall":
   return {**base,**store.mark_stalled(mission_id,code,note or text)}
  if act=="clear_stall":
   return {**base,"cleared":store.clear_stall(mission_id)}
  return _err("bad_input","unknown missions action")
 except ValidationError:
  return _err("bad_input","missions request was refused as invalid")
 except NotFound:
  return _err("not_found","mission not found")
 except Exception as exc:
  return _err("upstream",f"missions organ failed ({type(exc).__name__})")
 finally:
  if own_db is not None:
   try: own_db.close()
   except Exception: pass

def format_missions_query(out):
 if not out.get("ok"): return f"Missions: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Missions {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('key') or i.get('action') or i.get('label') or i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Missions {act}: ok"
__all__=["MISSIONS_QUERY_ACTIONS","READS","WRITES","missions_is_write","missions_query","format_missions_query"]
