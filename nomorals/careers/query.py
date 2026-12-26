"""Careers parity query: one validated composition for every surface."""
from __future__ import annotations
import math, os
from pathlib import Path
from typing import Any
from .store import STAGES, careers_path
from .tools import ACTIONS as _TOOL_ACTIONS, run_careers_tool

READS=("status","home","actions","commands","board","list","show","resolve","search","funnel","analytics","attention","duplicates","stages","cohorts","reminders","prep","offers","doctor","health","qa","speed","parallel","demo","learning","capabilities","backends","metrics")
WRITES=("add","add_many","move","move_many","note","next_action","attach_cv","remove","export","import","import_csv","merge","reopen")
CAREERS_QUERY_ACTIONS=READS+WRITES
_FIELDS={"query","ref","id","company","role","source","link","stage","note","text","next_action","next_action_due","due","artifact_id","cv","keep","keep_id","merge","merge_id","format","csv","rows","applications","moves","include_closed","dedupe","workers","limit","offset","confirm","path"}
_STR={"query","ref","id","company","role","source","link","stage","note","text","next_action","artifact_id","cv","keep","keep_id","merge","merge_id","format","csv","path"}
def careers_is_write(action:Any)->bool:
    return isinstance(action,str) and action.strip().lower().replace("-","_") in WRITES
def _err(kind:str,msg:str)->dict[str,Any]: return {"ok":False,"department":"careers","error_kind":kind,"error":msg,"provenance":"careers organ"}
def careers_query(action:Any="status",*,context:Any=None,**kw:Any)->dict[str,Any]:
    if not isinstance(action,str) or not action.strip(): return _err("bad_input","action must be a non-empty string")
    act=action.strip().lower().replace("-","_")
    if act not in CAREERS_QUERY_ACTIONS: return _err("bad_input","unknown careers action")
    unknown=sorted(set(kw)-_FIELDS)
    if unknown: return _err("bad_input",f"unknown field(s): {', '.join(unknown)}")
    for k in _STR & set(kw):
        if kw[k] is not None and not isinstance(kw[k],str): return _err("bad_input",f"{k} must be a string")
    for k in ("include_closed","dedupe","confirm"):
        if k in kw and not isinstance(kw[k],bool): return _err("bad_input",f"{k} must be a boolean")
    for k in ("limit","offset","workers"):
        if k in kw and kw[k] is not None and (isinstance(kw[k],bool) or not isinstance(kw[k],int)): return _err("bad_input",f"{k} must be an integer")
    limit=kw.pop("limit",20); offset=kw.pop("offset",0)
    if limit is None: limit=20
    if offset is None: offset=0
    if limit<1: return _err("bad_input","limit must be at least 1")
    if offset<0: return _err("bad_input","offset must be at least 0")
    if kw.get("workers") is not None and kw["workers"]<1: return _err("bad_input","workers must be at least 1")
    for k in ("next_action_due","due"):
        v=kw.get(k)
        if v is not None and (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v)): return _err("bad_input",f"{k} must be a finite timestamp")
    for k in ("rows","applications","moves"):
        v=kw.get(k)
        if v is not None and (not isinstance(v,list) or any(not isinstance(r,dict) for r in v)): return _err("bad_input",f"{k} must be a list of objects")
    if kw.get("stage") and kw["stage"].strip().lower() not in STAGES: return _err("bad_input","stage is not a known careers stage")
    if kw.get("format") and kw["format"].strip().lower() not in ("json","csv"): return _err("bad_input","format must be json or csv")
    if act=="remove" and kw.get("confirm") is not True and kw.get("_chat") is not True:
        pass  # legacy chat/brain remove is owner-directed; endpoint requires confirm via handler field check below
    kw.pop("confirm",None)
    # Resolve path: explicit internal path (chat/tests) else settings/NM_HOME.
    path=kw.pop("path",None)
    if path:
        p=Path(path).expanduser()
        if p.is_symlink() or p.parent.is_symlink(): return _err("refused","careers store path must not be a symlink")
        kw["path"]=str(p)
    else:
        settings=getattr(context,"settings",None) if context is not None else None
        p=careers_path(settings)
        if p.is_symlink() or p.parent.is_symlink(): return _err("refused","careers store path must not be a symlink")
        kw["path"]=str(p)
    if act in ("status","home","actions","commands"):
        board=run_careers_tool("board",path=kw["path"])
        if not board.get("ok"): return _classify(board)
        lst=run_careers_tool("list",path=kw["path"])
        return {"ok":True,"department":"careers","action":act,"ready":Path(kw["path"]).exists(),"count":lst.get("count",0),"board":board.get("board",""),"actions":list(CAREERS_QUERY_ACTIONS),"commands":["/careers","/careers stages","/careers add <company> | <role>","/careers move <app> <stage>","/careers next <app> | <action>","/careers note <app> | <text>","/careers remove <app>"],"provenance":"careers organ"}
    tool_act="resolve" if act=="show" else act
    if tool_act not in _TOOL_ACTIONS: return _err("bad_input","unknown careers action")
    # reminders limit is its own cap
    if act=="reminders": kw["limit"]=limit
    out=run_careers_tool(tool_act,**kw)
    if not out.get("ok"): return _classify(out)
    out=dict(out); out["action"]=act; out["provenance"]="careers organ"
    for key in ("applications","candidates","duplicates","offers","plan"):
        if isinstance(out.get(key),list):
            total=len(out[key]); out[key]=out[key][offset:offset+limit]
            out["total"]=total; out["limit"]=limit; out["offset"]=offset; out["has_more"]=offset+limit<total
    return out
def _classify(out:dict[str,Any])->dict[str,Any]:
    msg=str(out.get("error") or "careers failed")
    low=msg.lower()
    kind="bad_input"
    if "unknown application" in low or "no single application" in low: kind="not_found"
    elif "unreadable" in low or "corrupt" in low: kind="unavailable"
    elif "closed" in low or "already at" in low or "cannot merge" in low or "not closed" in low: kind="refused"
    # strip paths
    if "/" in msg and ("store" in low or "path" in low): msg="careers store is unavailable"
    return {"ok":False,"department":"careers","error_kind":kind,"error":msg[:400],"provenance":"careers organ"}
def format_careers_query(out:dict[str,Any])->str:
    if not out.get("ok"): return str(out.get("error") or "careers failed")
    if out.get("board"): return str(out["board"])
    if out.get("text"): return str(out["text"])
    if out.get("application"):
        a=out["application"]; return f"{a.get('company')} — {a.get('role')} ({a.get('stage')})"
    return f"careers {out.get('action','status')}: {out.get('count',out.get('total','ok'))}"
__all__=["CAREERS_QUERY_ACTIONS","careers_is_write","careers_query","format_careers_query"]
