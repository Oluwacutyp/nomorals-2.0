"""Clone ratchet: normalized-AST duplicate function-body detection.

Dead-class guards, duplicate class names and the ruff ratchet exist;
none measures copy-pasted function bodies under different names.
Pure: sources in, verdict out. Type-2 clones: local/parameter names
normalized by first-seen order, docstrings dropped, constants kept
(so `return 1` never clones `return 2`). Ratchet: clone-group count
may only shrink vs baseline; a stale-high baseline is named, never
silently green. Garbage refuses; empty scan is named, not success.
"""
from __future__ import annotations
import ast, hashlib
from collections import defaultdict
__all__=["scan_clones","check_ratchet"]

def _norm(node, names):
    if isinstance(node, ast.Name):
        return ("Name", names.setdefault(node.id, len(names)))
    if isinstance(node, ast.arg):
        return ("arg", names.setdefault(node.arg, len(names)))
    if isinstance(node, ast.Constant):
        return ("Const", type(node.value).__name__, repr(node.value))
    parts=[type(node).__name__]
    for f in ast.iter_fields(node):
        if f[0] in ("name","attr") and isinstance(f[1],str):
            # attribute names are API surface: keep; def/class names drop
            parts.append(f[1] if f[0]=="attr" else "_")
        elif isinstance(f[1], list):
            parts.append(tuple(_norm(x,names) if isinstance(x,ast.AST) else repr(x) for x in f[1]))
        elif isinstance(f[1], ast.AST):
            parts.append(_norm(f[1],names))
        elif f[1] is not None:
            parts.append(repr(f[1]))
    return tuple(parts)

def scan_clones(sources, *, min_nodes=12):
    if not isinstance(sources, dict) or not sources:
        return {"verdict":"bad_input","reason":"sources must be a non-empty dict path->text","groups":[]}
    if not isinstance(min_nodes,int) or isinstance(min_nodes,bool) or min_nodes<4:
        return {"verdict":"bad_input","reason":"min_nodes must be int >= 4","groups":[]}
    groups=defaultdict(list); scanned=0; errors=[]
    for path,text in sorted(sources.items()):
        if not isinstance(path,str) or not isinstance(text,str):
            return {"verdict":"bad_input","reason":f"bad source entry {path!r}","groups":[]}
        try: tree=ast.parse(text)
        except SyntaxError as e:
            errors.append({"path":path,"error":str(e)}); continue
        scanned+=1
        for node in ast.walk(tree):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                body=[b for b in node.body if not (isinstance(b,ast.Expr) and isinstance(b.value,ast.Constant) and isinstance(b.value.value,str))]
                if not body: continue
                size=sum(1 for b in body for _ in ast.walk(b))
                if size<min_nodes: continue
                names={}
                sig=repr((_norm(node.args,names),tuple(_norm(b,names) for b in body)))
                h=hashlib.sha256(sig.encode()).hexdigest()[:16]
                groups[h].append({"path":path,"function":node.name,"line":node.lineno,"nodes":size})
    clones=[{"hash":h,"members":sorted(m,key=lambda x:(x["path"],x["line"])),"count":len(m)}
            for h,m in sorted(groups.items()) if len(m)>=2]
    return {"verdict":"clones_found" if clones else "no_clones",
            "scanned_files":scanned,"parse_errors":errors,
            "clone_groups":len(clones),
            "cloned_functions":sum(c["count"] for c in clones),
            "groups":clones}

def check_ratchet(scan, baseline_groups):
    if not isinstance(scan,dict) or scan.get("verdict") not in ("clones_found","no_clones"):
        return {"verdict":"bad_input","reason":"scan must be a scan_clones result","ok":False}
    if not isinstance(baseline_groups,int) or isinstance(baseline_groups,bool) or baseline_groups<0:
        return {"verdict":"bad_input","reason":"baseline_groups must be int >= 0","ok":False}
    if scan["parse_errors"]:
        return {"verdict":"unmeasurable","ok":False,"reason":"parse errors: clone count is a floor, not a verdict","parse_errors":scan["parse_errors"]}
    cur=scan["clone_groups"]
    if cur>baseline_groups:
        return {"verdict":"regressed","ok":False,"current":cur,"baseline":baseline_groups,"new_groups":cur-baseline_groups}
    if cur<baseline_groups:
        return {"verdict":"tighten_baseline","ok":False,"current":cur,"baseline":baseline_groups,"reason":"debt paid down; lower baseline to current, ceilings only shrink"}
    return {"verdict":"at_baseline","ok":True,"current":cur,"baseline":baseline_groups}
