"""Skills parity query: one validated composition for every surface.

Delegates to SkillService (the canonical facade CLI, brain and chat
use) over <home>/data/nomorals.db, or context.db when a live context
carries one and no root override is given; a cached context service
(the brain/chat cache) is honoured. Reads on an absent store create
nothing and answer honest empty / not_found (the shipped seed
filebook still lists — it is code, not store); manifest, input and
note content is POST-only at the endpoint. A corrupt store is
unavailable, never emptied; verify names quarantined manifests.
No path, secret or supplied id is echoed in errors.
"""
from __future__ import annotations
import os, re
from pathlib import Path
from typing import Any
READS=("status","home","actions","list","show","search","recommend",
 "versions","diff","verify","export","bench","regression","tickets",
 "ticket_patterns","compiled","filebook","packs","caps","health",
 "doctor","metrics","learning","qa","capabilities","specialists","help")
WRITES=("scaffold","validate","install","import","enable","disable","pin",
 "uninstall","run","dry_run","resolve_ticket","compile","retire_compiled",
 "filebook_delete","filebook_disable","filebook_enable")
SKILLS_QUERY_ACTIONS=READS+WRITES
_ALIASES={"get":"show","ls":"list","packages":"list","dry":"dry_run",
 "remove":"uninstall","compiled_status":"compiled","resolve":"resolve_ticket",
 "retire":"retire_compiled","import_package":"import","patterns":"ticket_patterns"}
_FIELDS={"text","args","query","name","version","to_version","v1","v2","tag",
 "owner","description","tools","tags","manifest","package","inputs",
 "ticket_id","note","status_filter","min_runs","min_success_rate",
 "limit","offset","root"}
_STR={"text","query","name","version","to_version","v1","v2","tag","owner",
 "description","ticket_id","note","status_filter","root"}
_NAME_RE=re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
def _canon(action):
 if not isinstance(action,str): return ""
 act=action.strip().lower().replace("-","_")
 return _ALIASES.get(act,act)
def skills_is_write(action:Any)->bool: return _canon(action) in WRITES
def _err(k,m): return {"ok":False,"department":"skills","error_kind":k,"error":m,"provenance":"skills organ"}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
def _scrub(value):
 text=re.sub(r"'[^']*'", "'…'", str(value))
 text=re.sub(r"(/[^\s:,]+)+", "<path>", text)
 return text[:400]
def _clean(value):
 if isinstance(value,dict):
  out={}
  for k,v in value.items():
   if k in ("path","bundle_dir","moved_to","store_path","db_path","home"):
    continue
   if k=="removed" and isinstance(v,(list,tuple)):
    out["removed_count"]=len(v); continue
   out[k]=_clean(v)
  return out
 if isinstance(value,(list,tuple)): return [_clean(v) for v in value]
 return value
def _home(context,root):
 if root: return Path(root).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)): return _err("bad_input","home_path must be a path string")
 raw=str(hp).strip() if hp else ((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 if not raw: return _err("bad_input","home must not be blank")
 return Path(raw).expanduser()
def _service_error(payload):
 msg=str(payload.get("error") or payload.get("reason") or "skills request failed")
 low=msg.lower()
 if "seed skill is read-only" in low: return _err("refused","seed skill is read-only; shadow it with a user copy")
 if any(s in low for s in ("no installed skill","no open repair ticket","no user skill doc","no disabled skill doc","not found")):
  return _err("not_found","skill not found")
 if "no tool registry" in low: return _err("unavailable","no tool registry on this surface; run from chat, CLI or brain")
 return _err("bad_input",_scrub(msg))

def skills_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=_canon(action)
 if act not in SKILLS_QUERY_ACTIONS: return _err("bad_input","unknown skills action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR & set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in ("limit","offset","min_runs"):
  if kw.get(k) is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)):
   return _err("bad_input",f"{k} must be an integer")
 rate=kw.get("min_success_rate")
 if rate is not None and (isinstance(rate,bool) or not isinstance(rate,(int,float))):
  return _err("bad_input","min_success_rate must be a number")
 if rate is not None and rate<0: return _err("bad_input","min_success_rate must be at least 0")
 if kw.get("min_runs") is not None and kw["min_runs"]<0:
  return _err("bad_input","min_runs must be at least 0")
 tags=kw.get("tags")
 if tags is not None and (isinstance(tags,str) or not isinstance(tags,(list,tuple))
     or any(not isinstance(t,str) or not t.strip() for t in tags)):
  return _err("bad_input","tags must be a list of non-empty strings")
 tools_in=kw.get("tools")
 if tools_in is not None and not isinstance(tools_in,str) and (
     not isinstance(tools_in,(list,tuple))
     or any(not isinstance(t,str) or not t.strip() for t in tools_in)):
  return _err("bad_input","tools must be a list of non-empty strings or a comma-separated string")
 for k in ("manifest","package","inputs","args"):
  if kw.get(k) is not None and not isinstance(kw[k],dict):
   return _err("bad_input",f"{k} must be an object")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 status_filter=(kw.pop("status_filter",None) or "").strip().lower()
 if status_filter and status_filter not in ("open","resolved"):
  return _err("bad_input","status_filter must be open or resolved")
 text=(kw.pop("text",None) or "").strip()
 query=(kw.pop("query",None) or "").strip() or text
 name=(kw.pop("name",None) or "").strip()
 version=(kw.pop("version",None) or "").strip()
 v1=(kw.pop("v1",None) or "").strip() or version
 v2=(kw.pop("v2",None) or "").strip() or (kw.pop("to_version",None) or "").strip()
 tag=(kw.pop("tag",None) or "").strip(); owner=(kw.pop("owner",None) or "").strip()
 description=(kw.pop("description",None) or "").strip() or text
 ticket_id=(kw.pop("ticket_id",None) or "").strip() or name
 note=(kw.pop("note",None) or "").strip() or text
 tag_list=[t.strip() for t in (kw.pop("tags",None) or [])]
 tool_list=([t.strip() for t in tools_in.split(",") if t.strip()]
            if isinstance(tools_in,str) else
            [t.strip() for t in (kw.pop("tools",None) or [])])
 kw.pop("tools",None)
 manifest=kw.pop("manifest",None); package=kw.pop("package",None)
 inputs=kw.pop("inputs",None)
 if inputs is None: inputs=kw.pop("args",None) or {}
 else: kw.pop("args",None)
 min_runs=kw.pop("min_runs",None); min_rate=kw.pop("min_success_rate",None)
 # Validate payloads before touching any store.
 named=("show","versions","diff","export","enable","disable","pin",
        "uninstall","run","dry_run","compile","retire_compiled",
        "scaffold","regression","filebook_delete","filebook_disable",
        "filebook_enable")
 if act in named and not name: return _err("bad_input",f"{act} needs a name")
 if act in named and (not _NAME_RE.match(name) or ".." in name):
  return _err("bad_input","name is not a valid skill name")
 if act=="pin" and not version: return _err("bad_input","pin needs a version")
 if act=="diff" and not (v1 and v2): return _err("bad_input","diff needs two versions")
 if act in ("search","recommend") and not query:
  return _err("bad_input",f"{act} needs a query")
 if act=="resolve_ticket" and not ticket_id:
  return _err("bad_input","resolve_ticket needs ticket_id")
 if act in ("install","validate") and manifest is None and package is None:
  return _err("bad_input",f"{act} needs a manifest")
 if act=="import" and package is None and manifest is None:
  return _err("bad_input","import needs a package")
 payload_manifest=None
 if act in ("install","import","validate"):
  data=package if (act=="import" and package is not None) else \
       (manifest if manifest is not None else package)
  inner=data.get("manifest") if isinstance(data,dict) else None
  if act=="import" and not isinstance(inner,dict):
   return _err("bad_input","not a skill package: missing 'manifest'")
  payload_manifest=inner if isinstance(inner,dict) else data
  from .manifest import ManifestError, SkillManifest
  try: SkillManifest.from_dict(dict(payload_manifest))
  except ManifestError as exc:
   return {**_err("bad_input","manifest is invalid"),
           "errors":[_scrub(e) for e in exc.errors]}
  except Exception:
   return _err("bad_input","manifest is invalid")
 root=kw.pop("root",None)
 home=_home(context,root)
 if isinstance(home,dict): return home
 db_path=home/"data"/"nomorals.db"
 if any(p.is_symlink() for p in (home,home/"data",db_path,home/"skills")):
  return _err("refused","skills store must not be a symlink")
 if db_path.exists():
  try: head=db_path.read_bytes()[:16]
  except OSError: return _err("unavailable","skills store is unreadable")
  if head and not head.startswith(b"SQLite format 3\x00"):
   return _err("unavailable","skills store is damaged; refusing to empty it")
 ctx_db=getattr(context,"db",None) if (context is not None and not root) else None
 cached=None
 extras=getattr(context,"extras",None) if (context is not None and not root) else None
 if isinstance(extras,dict):
  cand=extras.get("skill_service")
  if cand is not None and extras.get("_skill_service_db_id")==id(ctx_db):
   cached=cand
 exists=cached is not None or ctx_db is not None or db_path.exists()
 base={"ok":True,"department":"skills","action":act,"provenance":"skills organ"}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in SKILLS_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),
          "commands":["/skills pkg list","/skills pkg status","nm skill list"]}
 if act=="help":
  return {**base,"reply":"Skills: /skills pkg list, show, search, run, "
          "dry, enable, disable, pin, bench, tickets, compile. Plain "
          "words work — say 'skills pkg list'."}
 if act=="caps":
  from .caps import SKILL_CAPS
  items=[{"env":e,"default":d,"what":w,"protective":p}
         for e,d,w,p in SKILL_CAPS]
  return {**base,**_page(items,limit,offset)}
 if act in ("health","doctor","metrics","learning","qa","capabilities","specialists"):
  from . import department as d
  try:
   result=(d.health() if act=="health" else d.doctor() if act=="doctor" else
           d.metrics() if act=="metrics" else d.learning_stats() if act=="learning" else
           d.qa_self_check() if act=="qa" else
           {"specialists":d.specialist_registry()} if act=="specialists" else
           d.capability_matrix())
  except Exception as exc: return _err("upstream",f"skills organ failed ({type(exc).__name__})")
  return {**base,act:_clean(result)}
 if act in ("filebook","packs") or act.startswith("filebook_"):
  from .filebook import FileSkillLibrary
  library=FileSkillLibrary(user_dir=home/"skills")
  try:
   if act=="filebook":
    docs=library.docs()
    items=[{"id":d.id,"title":d.title,"origin":d.origin,"kind":d.kind,
            "domain":d.domain,"draft":d.is_draft,
            "bundle_files":len(d.bundle_files(limit=0)) if d.bundle_dir else 0}
           for d in docs]
    return {**base,**_page(items,limit,offset)}
   if act=="packs":
    from .packs import pack_docs, pack_summary, pack_view
    items=[pack_summary(v) for v in
           (pack_view(d) for d in pack_docs(library)) if v is not None]
    return {**base,**_page(_clean(items),limit,offset)}
   fn={"filebook_delete":library.delete_doc,
       "filebook_disable":library.disable_doc,
       "filebook_enable":library.enable_doc}[act]
   out=fn(name)
  except Exception as exc:
   return _err("upstream",f"skills organ failed ({type(exc).__name__})")
  if not out.get("ok"): return _service_error(out)
  return {**base,"result":_clean(out),
          "reply":f"Skill doc {act.rsplit('_',1)[1]}d: {name}"}
 if act=="scaffold" and not exists:
  return {**base,"manifest":{"name":name,"version":version or "1.0.0",
   "tools":tool_list,"input_schema":{},"output_schema":{},
   "wiring":[{} if i==0 else {"input":"$last"} for i in range(len(tool_list))],
   "step_ids":[f"step_{i}" for i in range(len(tool_list))],
   "owner":"owner","description":description,"tags":tag_list,
   "retries":{},"timeout_s":0}}
 if act=="validate" and not exists:
  warnings=[]
  if not payload_manifest.get("description"): warnings.append("no description — search/recommend and the brain route on it")
  if not payload_manifest.get("tags"): warnings.append("no tags — tagging improves discovery")
  return {**base,"valid":True,"errors":[],"warnings":warnings}
 if not exists:
  if act in ("status","home"):
   from .filebook import FileSkillLibrary
   docs=FileSkillLibrary(user_dir=home/"skills").docs()
   by_origin={}
   for d in docs: by_origin[d.origin]=by_origin.get(d.origin,0)+1
   status={"packages":{"skills":0,"versions":0,"active_pins":0,
            "disabled_versions":0},"compiled":{"count":0,"names":[]},
           "bench":{"skills_with_runs":0},"tickets":{"open":0,"total":0},
           "filebook":{"total":len(docs),"by_origin":by_origin,
            "bundles":sum(1 for d in docs if d.bundle_dir),
            "bundle_files":0,"disabled":[]},
           "text_library":{"available":False,"total":0}}
   return {**base,"status":status,"stats":status["packages"],
           "reply":"Skills: 0 packages installed"}
  if act in ("list","search","recommend","tickets","ticket_patterns",
             "compiled","bench","verify"):
   return {**base,**_page([],limit,offset),
           **({"open":0} if act=="tickets" else {})}
  if act in ("install","import"):
   pass  # falls through: the write creates the store
  else:
   return _err("not_found","skill not found")
 # Open the service (existing file, live context db/cache, creating write).
 own_db=None
 try:
  if cached is not None:
   svc=cached
  else:
   db=ctx_db
   if db is None:
    from ..storage.db import Database
    db_path.parent.mkdir(parents=True,exist_ok=True)
    own_db=db=Database(str(db_path))
   tools=getattr(context,"tools",None) if context is not None else None
   if act in ("run","dry_run","validate","compile") and tools is not None \
       and hasattr(tools,"register_builtins"):
    tools=tools.register_builtins()
   from .service import SkillService
   svc=SkillService(db,tools=tools,
       actor=str(getattr(context,"actor","") or "owner") if context else "owner",
       capabilities=getattr(context,"capabilities",None) if context else None,
       home=home)
  def done(payload,**extra):
   if isinstance(payload,dict) and payload.get("ok") is False:
    return _service_error(payload)
   return {**base,**_clean(extra)}
  if act in ("status","home"):
   st=svc.status()
   if isinstance(st,dict) and st.get("ok") is False: return _service_error(st)
   st=_clean({k:v for k,v in st.items() if k!="ok"})
   pkgs=st.get("packages") if isinstance(st.get("packages"),dict) else {}
   return {**base,"status":st,"stats":pkgs,
           "reply":f"Skills: {pkgs.get('skills',0)} packages, "
                   f"{pkgs.get('active_pins',0)} pinned"}
  if act=="list":
   try: out=svc.list_packages(tag=tag,owner=owner)
   except TypeError: out=svc.list_packages()  # legacy service shape
   items=out.get("skills") or out.get("packages") or out.get("items") or []
   return {**base,**_page(_clean(items),limit,offset)}
  if act in ("search","recommend"):
   out=(svc.search(query,limit=10000) if act=="search"
        else svc.recommend(query,limit=10000))
   items=out.get("results") or []
   return {**base,**_page(_clean(items),limit,offset)}
  if act=="show":
   out=svc.get(name,version)
   return done(out,skill=out.get("skill") or {"name":name})
  if act=="versions":
   out=svc.versions(name)
   if out.get("ok") is False: return _service_error(out)
   items=[{"version":v,"active":v==out.get("active_version")}
          for v in out.get("versions") or []]
   return {**base,**_page(items,limit,offset),
           "active_version":out.get("active_version")}
  if act=="diff":
   out=svc.diff(name,v1,v2)
   return done(out,changes=out.get("changes") or [],**{"from":v1,"to":v2})
  if act=="verify":
   out=svc.verify(name)
   problems=[{"name":p.get("name"),"version":p.get("version"),
              "reason":_scrub(p.get("reason","")),"active":p.get("active")}
             for p in out.get("problems") or []]
   return {**base,**_page(problems,limit,offset),
           "quarantined":[p["name"] for p in problems],
           "verified":not problems}
  if act=="export":
   out=svc.export(name,version)
   return done(out,package=out.get("package"))
  if act=="scaffold":
   m=svc.scaffold(name,description,tools=tool_list,
                  **({"tags":tag_list} if tag_list else {}),
                  **({"version":version} if version else {}))
   return {**base,"manifest":_clean(m)}
  if act=="validate":
   out=svc.validate(payload_manifest)
   return {**base,"valid":bool(out.get("ok")),
           "errors":[_scrub(e) for e in out.get("errors") or []],
           "warnings":[_scrub(w) for w in out.get("warnings") or []],
           "manifest":_clean(out.get("manifest"))}
  if act=="install":
   data=package if package is not None else manifest
   out=svc.install(data)
   return done(out,skill=out.get("skill"),
               reply=f"Installed skill {(out.get('skill') or {}).get('name','')}")
  if act=="import":
   out=svc.import_package(package if package is not None else manifest)
   return done(out,skill=out.get("skill"),
               reply=f"Imported skill {(out.get('skill') or {}).get('name','')}")
  if act in ("enable","disable"):
   out=svc.enable(name) if act=="enable" else svc.disable(name)
   return done(out,name=name,enabled=act=="enable",
               reply=f"Skill {act}d: {name}")
  if act=="pin":
   out=svc.pin(name,version)
   return done(out,skill=out.get("skill"),reply=f"Skill pinned: {name} v{version}")
  if act=="uninstall":
   out=svc.uninstall(name,version)
   return done(out,name=name,removed=out.get("removed",0),
               reply=f"Uninstalled skill: {name}")
  if act in ("run","dry_run"):
   out=(svc.dry_run(name,inputs,version) if act=="dry_run"
        else svc.run(name,inputs,version))
   if isinstance(out,dict) and "steps" not in out and out.get("ok") is False:
    return _service_error(out)
   return {**base,"result":_clean(out),
           "reply":f"Skill {name}: {'ok' if out.get('ok') else 'failed'}"}
  if act=="bench":
   out=svc.bench(name)
   if name: return done(out,bench={k:v for k,v in out.items() if k!="ok"})
   return {**base,**_page(_clean(out.get("skills") or []),limit,offset)}
  if act=="regression":
   out=svc.regression(name,version,v2)
   return done(out,regression={k:v for k,v in out.items() if k!="ok"})
  if act=="tickets":
   out=svc.tickets(name,limit=10000,status=status_filter)
   return {**base,**_page(_clean(out.get("tickets") or []),limit,offset),
           "open":out.get("open",0)}
  if act=="ticket_patterns":
   out=svc.ticket_patterns(name)
   return {**base,**_page(_clean(out.get("patterns") or []),limit,offset)}
  if act=="resolve_ticket":
   out=svc.resolve_ticket(ticket_id,note)
   return done(out,ticket=_clean(out.get("ticket")),
               reply="Repair ticket resolved")
  if act=="compile":
   out=svc.compile(name,version,
       min_runs=20 if min_runs is None else min_runs,
       min_success_rate=0.95 if min_rate is None else float(min_rate))
   return {**base,"compiled_ok":bool(out.get("ok")),
           "compile_status":out.get("status"),"reason":_scrub(out.get("reason","")),
           "compiled":_clean(out.get("compiled")),"report":_clean(out.get("report"))}
  if act=="compiled":
   out=svc.compiled_status(name)
   return {**base,**_page(_clean(out.get("compiled") or []),limit,offset)}
  if act=="retire_compiled":
   out=svc.retire_compiled(name)
   return done(out,name=name,removed_versions=out.get("removed_versions"),
               reply=f"Retired compiled skill: {name}")
  return _err("bad_input","unknown skills action")
 except Exception as exc:
  return _err("upstream",f"skills organ failed ({type(exc).__name__})")
 finally:
  if own_db is not None:
   try: own_db.close()
   except Exception: pass

def format_skills_query(out):
 if not out.get("ok"): return f"Skills: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Skills {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('id') or i.get('action') or i.get('env') or i.get('version') or i}" if isinstance(i,dict) else f"- {i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Skills {act}: ok"
__all__=["SKILLS_QUERY_ACTIONS","READS","WRITES","skills_is_write","skills_query","format_skills_query"]
