"""Registry incidents ledger: append-only, deduped, gapless."""
from __future__ import annotations
import threading, time
from typing import Any

INCIDENT_KINDS = ("duplicate", "override", "community-skip",
                  "partial-module", "custom-collision", "adoption-skip")

class IncidentsLedger:
    def __init__(self):
        self._items=[]; self._keys=set(); self._lock=threading.RLock()
    def record(self, kind, name, reason, existing="", incoming=""):
        if kind not in INCIDENT_KINDS: raise ValueError(f"unknown incident kind {kind!r}")
        if not str(reason or "").strip(): raise ValueError("incident reason required")
        key=(kind,str(name),existing,incoming,reason if kind=="override" else "")
        with self._lock:
            if key in self._keys:
                for i in self._items:
                    if (i["kind"],i["name"],i["existing"],i["incoming"], i["reason"] if kind=="override" else "")==key:
                        i["count"]+=1; i["last_seen"]=time.time(); break
                return
            self._keys.add(key)
            self._items.append({"seq":len(self._items)+1,"kind":kind,"name":str(name),
                "reason":str(reason),"existing":existing,"incoming":incoming,
                "count":1,"ts":time.time(),"mono":time.monotonic(),"last_seen":time.time()})
    def snapshot(self, kind=None):
        with self._lock:
            return tuple(dict(i) for i in self._items if kind is None or i["kind"]==kind)
    def counts(self):
        with self._lock:
            out={}
            for i in self._items: out[i["kind"]]=out.get(i["kind"],0)+i["count"]
            return out
