"""Assets parity query: one validated composition for every surface.

Reads create nothing (absent ledger reads honest zero, no file made);
add/update/service/import content is POST-only at the endpoint.
Corrupt ledger with no valid backup is unavailable, never emptied.
No path or caller reference echoed in errors.
"""
from __future__ import annotations
import json, math, os
from pathlib import Path
from typing import Any

READS=("status","home","actions","kinds","list","show","history","due",
 "forecast","costs","summary","integrity","valuation","replacement",
 "warranties","export","export_csv","health","doctor","metrics",
 "learning","qa","capabilities","specialists")
WRITES=("add","update","retire","remove","service","repair","import",
 "import_csv","register_kind")
ASSETS_QUERY_ACTIONS=READS+WRITES
_STR={"text","args","query","asset_id","name","kind","status","search",
 "description","vendor","receipt_ref","service_date","as_of","since",
 "until","method","currency","pack","notes","purchase_date",
 "last_service_date","assets_csv","service_csv","root","path"}
_INT={"limit","offset","cost_minor","interval_days","upcoming_days",
 "horizon_days","workers","annual_service_cost_minor"}
_NUM={"odometer_km","interval_km","last_service_km","current_km","km_per_day"}
_BOOL={"retired","include_retired","include_expired","adjustment",
 "replace_existing"}
_FIELDS=_STR|_INT|_NUM|_BOOL|{"fields","snapshot","metadata"}

def assets_is_write(action:Any)->bool:
 return isinstance(action,str) and action.strip().lower().replace("-","_") in WRITES
def _err(kind,msg): return {"ok":False,"department":"assets","error_kind":kind,"error":msg,"provenance":"assets organ"}
def _page(items,limit,offset): return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"has_more":offset+limit<len(items)}
def _strip(v):
 if isinstance(v,dict): return {k:_strip(x) for k,x in v.items() if k not in ("path","store_path","db_path","home")}
 if isinstance(v,list): return [_strip(x) for x in v]
 return v

def _ledger_path(context,kw):
 raw=kw.pop("path",None) or kw.pop("root",None)
 if raw:
  p=Path(raw).expanduser()
  if p.suffix!=".json": p=p/"data"/"assets.json"
  return p
 override=(os.environ.get("NM_ASSETS_PATH") or "").strip()
 if override: return Path(override).expanduser()
 settings=getattr(context,"settings",None) if context is not None else None
 hp=getattr(settings,"home_path",None) if settings is not None else None
 if hp is not None and not isinstance(hp,(str,os.PathLike)): return _err("bad_input","home_path must be a path string")
 home=str(hp).strip() if hp else ((os.environ.get("NM_HOME") or "").strip() or (os.environ.get("NOMORALS_HOME") or "").strip() or "~/.nomorals")
 if not home: return _err("bad_input","home must not be blank")
 return Path(home).expanduser()/"data"/"assets.json"

def _valid_json(p):
 try: return isinstance(json.loads(p.read_text(encoding="utf-8")),dict)
 except Exception: return False

def assets_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
 if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
 act=action.strip().lower().replace("-","_")
 if act not in ASSETS_QUERY_ACTIONS: return _err("bad_input","unknown assets action")
 unknown=sorted(set(kw)-_FIELDS)
 if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
 for k in _STR&set(kw):
  if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
 for k in _INT&set(kw):
  if kw[k] is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)): return _err("bad_input",f"{k} must be an integer")
 for k in _NUM&set(kw):
  if kw[k] is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],(int,float)) or not math.isfinite(kw[k])): return _err("bad_input",f"{k} must be a finite number")
 for k in _BOOL&set(kw):
  if kw[k] is not None and not isinstance(kw[k],bool): return _err("bad_input",f"{k} must be a boolean")
 for k in ("fields","snapshot","metadata"):
  if kw.get(k) is not None and not isinstance(kw[k],dict): return _err("bad_input",f"{k} must be an object")
 limit=kw.pop("limit",20); offset=kw.pop("offset",0)
 if limit is None: limit=20
 if offset is None: offset=0
 if limit<1: return _err("bad_input","limit must be at least 1")
 if offset<0: return _err("bad_input","offset must be at least 0")
 for k in ("upcoming_days","horizon_days"):
  if kw.get(k) is not None and kw[k]<0: return _err("bad_input",f"{k} must be at least 0")
 if kw.get("status") and kw["status"].strip().lower() not in ("active","retired"):
  return _err("bad_input","status must be active or retired")
 text=(kw.pop("text",None) or kw.pop("args",None) or kw.pop("query",None) or "").strip()
 path=_ledger_path(context,kw)
 if isinstance(path,dict): return path
 if any(q.is_symlink() for q in (path,path.parent,path.parent.parent)): return _err("refused","assets ledger must not be a symlink")
 if path.exists() and not _valid_json(path):
  bak=Path(str(path)+".bak")
  if not (bak.exists() and _valid_json(bak)):
   return _err("unavailable","assets ledger is damaged; refusing to empty it")
 try: return _dispatch(act,text=text,limit=limit,offset=offset,path=path,kw=kw)
 except Exception as exc: return _err("upstream",f"assets organ failed ({type(exc).__name__})")

def _dispatch(act,*,text,limit,offset,path,kw):
 base={"ok":True,"department":"assets","action":act,"provenance":"assets organ"}
 if act=="actions":
  items=[{"action":a,"write":a in WRITES} for a in ASSETS_QUERY_ACTIONS]
  return {**base,**_page(items,limit,offset),"commands":["/assets list","/assets due","/assets costs"]}
 if act=="kinds":
  from .maintenance import known_kinds
  return {**base,**_page([{"kind":k} for k in known_kinds()],limit,offset)}
 if act in ("health","doctor","metrics","learning","qa","capabilities","specialists"):
  from . import department as d
  if act in ("health","doctor"): result=d.health()
  elif act=="metrics": result=d.metrics()
  elif act=="learning": result=d.learning_stats()
  elif act=="qa": result=d.qa_self_check()
  else: result={"specialists":d.health().get("specialists",{})}
  return {**base,act:_strip(result)}
 # Resolve ambiguity honestly before dispatch.
 ref=(kw.get("asset_id") or text or "").strip()
 needs_ref=act in ("show","update","retire","remove","service","history","forecast","replacement")
 if needs_ref and not ref: return _err("bad_input",f"{act} needs asset_id")
 if ref and (needs_ref or act in ("costs","valuation")):
  from .maintenance import AssetLedger
  ledger=AssetLedger(str(path)) if path.exists() else AssetLedger()
  if ref not in ledger.assets:
   matches=[a for aid,a in ledger.assets.items() if aid.startswith(ref)]
   by_name=[a for a in ledger.assets.values() if a.name.lower()==ref.lower()]
   if len(matches)>1 or len(by_name)>1: return _err("bad_input","asset reference is ambiguous")
   if not matches and not by_name: return _err("not_found","asset not found")
  kw["asset_id"]=ref
 if act in ("status","home"):
  from .surface import dispatch
  out=dispatch("summary",path=str(path))
  if not out.get("ok"): return _err("upstream","assets summary failed")
  s=out.get("summary",{})
  return {**base,"summary":_strip(s),"reply":f"Assets — {s.get('assets',0)} asset(s), {s.get('records',0)} service record(s)"}
 if act=="add" and not ((kw.get("name") or text or "").strip() or (kw.get("fields") or {}).get("name")):
  return _err("bad_input","add needs a name")
 if act=="add" and text and not kw.get("name"): kw["name"]=text
 if act=="service" and not ((kw.get("description") or "").strip()):
  return _err("bad_input","service needs a description")
 if act=="register_kind" and not ((kw.get("kind") or text or "").strip()):
  return _err("bad_input","register_kind needs kind")
 if act=="register_kind" and text and not kw.get("kind"): kw["kind"]=text
 if act=="import" and not kw.get("snapshot"): return _err("bad_input","import needs snapshot")
 if act=="import_csv" and not (kw.get("assets_csv") or kw.get("service_csv")):
  return _err("bad_input","import_csv needs assets_csv and/or service_csv")
 from .surface import dispatch
 out=dispatch(act,path=str(path),**{k:v for k,v in kw.items() if v is not None})
 if not out.get("ok"):
  msg=str(out.get("error") or "assets action failed")
  kind="not_found" if "no asset matching" in msg or "unknown asset" in msg else "bad_input"
  # Never echo caller refs/values embedded in domain errors.
  return _err(kind,"asset not found" if kind=="not_found" else "assets action refused; check field values")
 out=_strip(out); out.pop("ok",None); out.pop("action",None)
 # Page list-shaped reads.
 for key in ("assets","history","reminders","warranties"):
  if isinstance(out.get(key),list):
   items=out.pop(key); out.pop("count",None)
   return {**base,**out,**_page(items,limit,offset)}
 return {**base,**out}

def format_assets_query(out):
 if not out.get("ok"): return f"Assets: {out.get('error','failed')}"
 if out.get("reply"): return str(out["reply"])
 act=out.get("action","status")
 if "items" in out:
  lines=[f"Assets {act}: {out['total']} item(s)"]
  for i in out["items"]:
   lines.append(f"- {i.get('name') or i.get('kind') or i.get('action') or i.get('asset_name') or i}")
  if out.get("has_more"): lines.append("More available — page with limit/offset.")
  return "\n".join(lines)
 return f"Assets {act}: ok"
__all__=["ASSETS_QUERY_ACTIONS","READS","WRITES","assets_is_write","assets_query","format_assets_query"]
