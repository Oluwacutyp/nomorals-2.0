"""Marketing parity query: one validated composition for every surface.

Delegates to the marketing department (specialists, pipeline
sizing, metrics, learning, QA), the standalone honest status,
and the five stores (send queue, briefs, guardrails, competitor,
AEO reports). Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and carry counts/names
only. Recipients, template/content bodies, brands, accounts,
rules and every write are POST-only at the endpoint and fail
closed without tenant_id + owner_id: campaign state is the
owner's, so it never rides a query string and never leaves
unscoped. The existing chat verbs (/aeo /send /brief /content
/guardrails /competitor, operator-gated), the ``marketing``
brain tool and ``nm marketing`` keep their shapes and delegate
here for the parity actions; no registered command/tool census
moves.

Stores are pre-read read-only: a corrupt database is named
unavailable and never emptied (the stores' own never-raises
degrade-to-empty would otherwise launder damage into "nothing
configured"), a symlinked home/marketing dir/database is
refused, and reads over a missing store run in memory so they
create nothing on disk. Blank NM_HOME never means the working
directory. Validation runs before any store or network touch;
no path, secret, recipient or supplied tenant/owner id is
echoed. No send backend configured is named unavailable with
its remedy, never a fake send; no AEO engine key is named
unavailable, never a fabricated share-of-answer.

Controls audit (no moral/artificial limits): every cap is an
owner ``NM_MARKETING_*`` env knob (limits.py), pure caps default
unlimited and protective defaults are disable-able with ``0``
(rate_per_minute=0 and workers=0 are unlimited, kept). What
remains is owner sovereignty / reliability only: guardrail
rules are owner-configured spend numbers (explicit owner
command bypasses them), the adspend mandate gates autonomous
pause/scale of the owner's money, suppression/blocklist are
owner-maintained deliverability records, and the no-fake-send
gate protects the owner from believing a send happened.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "providers", "templates", "queue",
         "briefs", "calendar", "rules", "tracked", "reports",
         "failures", "limits", "metrics", "learning", "health",
         "qa", "audit", "content_score", "geo_score",
         "spam_score")
WRITES = ("template_add", "provider_add", "enqueue", "drain",
          "brief_build", "rule_add", "rule_preset", "rule_enable",
          "rule_disable", "rule_remove", "metrics_record",
          "guardrails_evaluate", "competitor_track",
          "competitor_untrack", "aeo_track", "command")
MARKETING_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "qa", "send_queue": "drain",
            "send-queue": "drain", "brief": "brief_build",
            "track": "competitor_track",
            "untrack": "competitor_untrack",
            "evaluate": "guardrails_evaluate",
            "presets": "rules"}
_FIELDS = {"text", "args", "name", "kind", "brand", "account",
           "platform", "topic", "template", "provider",
           "recipient", "subject", "body", "rule", "preset",
           "rule_id", "adset_id", "draft_id", "prompts",
           "competitors", "vars", "metrics", "rate_per_minute",
           "workers", "enabled", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "name", "kind", "brand", "account",
        "platform", "topic", "template", "provider",
        "recipient", "subject", "body", "rule", "preset",
        "rule_id", "adset_id", "draft_id", "tenant_id",
        "owner_id", "actor_id", "root"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORES = {"send": "send_queue.db", "briefs": "briefs.db",
           "guardrails": "guardrails.db",
           "competitor": "competitor.db", "aeo": "aeo.db"}
_PROVIDER_KINDS = ("smtp", "ses", "twilio", "mock")
_PLATFORMS = ("instagram", "tiktok", "x", "facebook",
              "youtube", "linkedin")
_HELP = ("Marketing: AEO share-of-answer, self-hosted send "
         "queue, brief-first content, owner spend guardrails, "
         "competitor intel. 'marketing status' counts, "
         "'/send status' the queue, '/brief <topic>' a brief, "
         "'/guardrails list' the rules, '/competitor list' "
         "tracked accounts.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def marketing_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "marketing",
            "error_kind": kind, "error": message,
            "provenance": "marketing organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _probe(db_path: Path) -> str:
    """missing|ready|corrupt — read-only, creates nothing."""
    if not db_path.is_file():
        return "missing"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            conn.execute(
                "SELECT name FROM sqlite_master LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt"
    return "ready"


class _Stores:
    """Lazy store access over one home; reads create nothing."""

    def __init__(self, home: Path, *, write: bool):
        self.dir = home / "marketing"
        self.write = write
        self._cache: dict[str, Any] = {}
        self.problem: dict[str, Any] | None = None
        for candidate in (home, self.dir):
            if candidate.is_symlink():
                self.problem = _err(
                    "refused",
                    "marketing store must not be a symlink")
                return
        for label, filename in _STORES.items():
            path = self.dir / filename
            if path.is_symlink():
                self.problem = _err(
                    "refused",
                    f"marketing {label} store must not be a "
                    "symlink")
                return
            if _probe(path) == "corrupt":
                self.problem = _err(
                    "unavailable",
                    f"marketing {label} store is damaged; "
                    "refusing to empty it")
                return

    def get(self, label: str) -> Any:
        if label in self._cache:
            return self._cache[label]
        path = self.dir / _STORES[label]
        if self.write:
            self.dir.mkdir(parents=True, exist_ok=True)
            if self.dir.is_symlink() or path.is_symlink():
                raise OSError("marketing store symlink")
            db_path = str(path)
        else:
            db_path = str(path) if path.is_file() else ":memory:"
        if label == "send":
            from .send import SendEngine
            store: Any = SendEngine(db_path)
        elif label == "briefs":
            from .briefs import BriefStore
            store = BriefStore(db_path)
        elif label == "guardrails":
            from .guardrails import GuardrailStore
            store = GuardrailStore(db_path)
        elif label == "competitor":
            from .competitor import CompetitorStore
            store = CompetitorStore(db_path)
        else:
            from .aeo import AEOTracker
            store = AEOTracker(db_path)
        if getattr(store, "_db", None) is None and \
                getattr(store, "_port", None) is None:
            # Never-raises constructors degrade to empty on a dead
            # DB; at this surface that is named unavailable, not
            # laundered into "nothing configured".
            raise OSError(f"marketing {label} store unavailable")
        self._cache[label] = store
        return store


def _rule_view(rule: Any) -> dict[str, Any]:
    return {"rule_id": rule.rule_id, "adset_id": rule.adset_id,
            "platform": rule.platform, "metric": rule.metric,
            "op": rule.op, "threshold": rule.threshold,
            "days": rule.days, "action": rule.action,
            "active": bool(rule.active), "streak": rule.streak}


def marketing_query(action: Any = "status", *,
                    context: Any = None,
                    **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in MARKETING_QUERY_ACTIONS:
        return _err("bad_input", "unknown marketing action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("enabled") is not None and \
            not isinstance(kw["enabled"], bool):
        return _err("bad_input", "enabled must be a boolean")
    for key in ("limit", "offset", "workers", "rate_per_minute"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("prompts", "competitors"):
        value = kw.get(key)
        if value is not None and (
                not isinstance(value, list)
                or any(not isinstance(v, str) or not v.strip()
                       for v in value)):
            return _err("bad_input",
                        f"{key} must be a list of strings")
    variables = kw.get("vars")
    if variables is not None and (
            not isinstance(variables, dict)
            or any(not isinstance(k, str) for k in variables)):
        return _err("bad_input", "vars must be an object")
    metric_values = kw.get("metrics")
    if metric_values is not None and (
            not isinstance(metric_values, dict)
            or any(not isinstance(k, str) or isinstance(v, bool)
                   or not isinstance(v, (int, float))
                   for k, v in metric_values.items())):
        return _err("bad_input",
                    "metrics must be an object of numbers")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input", "workers must be at least 0")
    # workers=0 / rate_per_minute=0 are unlimited, kept (owner).
    rate = kw.pop("rate_per_minute", None)
    if rate is not None and rate < 0:
        return _err("bad_input",
                    "rate_per_minute must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    name, kind = s("name"), s("kind").lower()
    brand, account = s("brand"), s("account")
    platform = s("platform").lower()
    topic = s("topic")
    template, provider = s("template"), s("provider")
    recipient, subject, body = s("recipient"), s("subject"), s("body")
    rule_text, preset = s("rule"), s("preset").lower()
    rule_id, adset_id = s("rule_id"), s("adset_id")
    draft_id = s("draft_id")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    prompts = kw.pop("prompts", None)
    competitors = kw.pop("competitors", None)
    variables = kw.pop("vars", None)
    metric_values = kw.pop("metrics", None)
    enabled = kw.pop("enabled", None)
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/marketing ", "marketing "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        mapping = {"status": "status", "home": "home",
                   "help": "help", "actions": "actions",
                   "specialists": "specialists",
                   "capabilities": "capabilities",
                   "providers": "providers",
                   "templates": "templates", "queue": "queue",
                   "briefs": "briefs", "calendar": "calendar",
                   "rules": "rules", "tracked": "tracked",
                   "reports": "reports", "failures": "failures",
                   "limits": "limits", "metrics": "metrics",
                   "learning": "learning", "health": "health",
                   "qa": "qa", "doctor": "qa", "audit": "audit",
                   "drain": "drain", "send_queue": "drain"}
        if verb in mapping and not rest:
            act = mapping[verb]
        elif verb == "brief" and rest:
            act, topic = "brief_build", rest
        elif verb == "track" and rest:
            act, account = "competitor_track", rest.split()[0]
        elif verb == "untrack" and rest:
            act, account = "competitor_untrack", rest.split()[0]
        elif verb == "aeo" and rest:
            act, brand = "aeo_track", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a marketing command")

    # Validate everything before touching any store or network.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if kind and kind not in _PROVIDER_KINDS:
        return _err("bad_input", "kind is not valid")
    if platform and platform not in _PLATFORMS:
        return _err("bad_input", "platform is not valid")
    needs = {
        "template_add": (name and body, "name and body"),
        "provider_add": (name, "name"),
        "enqueue": (recipient and template and provider,
                    "recipient, template and provider"),
        "brief_build": (topic or text, "topic"),
        "rule_add": (rule_text or text, "rule"),
        "rule_preset": (preset and adset_id, "preset and adset_id"),
        "rule_enable": (rule_id, "rule_id"),
        "rule_disable": (rule_id, "rule_id"),
        "rule_remove": (rule_id, "rule_id"),
        "metrics_record": (adset_id and metric_values is not None,
                           "adset_id and metrics"),
        "competitor_track": (account or text, "account"),
        "competitor_untrack": (account or text, "account"),
        "aeo_track": (brand or text, "brand"),
        "content_score": (body or text, "body"),
        "geo_score": (body or text, "body"),
        "spam_score": (subject or body or text, "subject or body"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")
    topic = topic or text
    account = account or text
    brand = brand or text
    body = body or text

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "marketing", "action": act,
            "provenance": "marketing organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in MARKETING_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/send status", "nm marketing status",
                             "python -m nomorals.marketing status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [spec.to_dict() for spec in SPECIALISTS]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import CAPABILITIES, SPECIALISTS
        items = [{"capability": c} for c in CAPABILITIES]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS)}
    if act == "limits":
        from .limits import knob_status
        items = [{"knob": k, "set": bool(v["value"]),
                  "default": v["default"]}
                 for k, v in knob_status().items()]
        return {**base, **_page(items, limit, offset),
                "note": "owner env knobs; 0 disables protective "
                        "defaults / means unlimited"}
    if act == "metrics":
        from .department import metrics
        report = metrics()
        actions = report.get("actions") or {}
        return {**base, "metrics": {
            "actions": sorted(actions)
            if isinstance(actions, dict) else [],
            "calls": sum(int(v.get("total") or 0)
                         for v in actions.values()
                         if isinstance(v, dict))}}
    if act == "learning":
        from .department import learning_stats
        stats = learning_stats()
        ledger = stats.get("failure_ledger") or {}
        return {**base, "learning": {
            "shared_available": bool(stats.get("shared_available")),
            "evolution_targets": len(
                stats.get("evolution_targets") or []),
            "failures_recorded": int(
                ledger.get("total_recorded") or 0)}}
    if act == "qa":
        from .department import qa_self_check
        verdict = qa_self_check()
        checks = verdict.get("checks") or []
        return {**base, "qa": {
            "ok": bool(verdict.get("ok")), "checks": len(checks),
            "failed": [c.get("check") for c in checks
                       if not c.get("ok")]}}
    if act == "health":
        from .department import health
        verdict = health()
        checks = verdict.get("checks") or []
        return {**base, "health": {
            "ok": bool(verdict.get("ok")), "checks": len(checks),
            "failed": [c.get("check") for c in checks
                       if not c.get("ok")]}}
    if act == "failures":
        from .failures import failure_count, recent_failures
        items = [{"site": f.site, "exc_type": f.exc_type,
                  "ts": f.ts}
                 for f in recent_failures(limit + offset)]
        return {**base, **_page(items, limit, offset),
                "total_recorded": failure_count()}
    if act == "content_score":
        from .briefs import geo_score
        return {**base, "score": geo_score(body, topic)}
    if act == "geo_score":
        from .briefs import geo_score
        return {**base, "score": geo_score(body, topic)}
    if act == "spam_score":
        from .send import spam_score
        return {**base, "score": spam_score(subject, body)}

    stores = _Stores(home, write=act in WRITES)
    if stores.problem:
        return stores.problem
    try:
        if act in ("status", "home"):
            from .department import SPECIALISTS
            from .standalone import marketing_status
            status = marketing_status(
                engine=stores.get("send"),
                aeo_tracker=stores.get("aeo"),
                guardrail_store=stores.get("guardrails"),
                competitor_store=stores.get("competitor"),
                brief_store=stores.get("briefs"))
            modules = status.get("modules") or {}
            send = modules.get("send") or {}
            aeo = modules.get("aeo") or {}
            guard = modules.get("guardrails") or {}
            comp = modules.get("competitor") or {}
            briefs = modules.get("briefs") or {}
            return {**base, "stats": {
                "can_send": bool(send.get("can_send")),
                "queued": int(send.get("queued") or 0),
                "sent_24h": int(send.get("sent_24h") or 0),
                "failed": int(send.get("failed") or 0),
                "dead": int(send.get("dead") or 0),
                "aeo_engines_configured": int(
                    aeo.get("engines_configured") or 0),
                "aeo_engines": len(aeo.get("engines") or []),
                "weekly_tick_ready": bool(
                    aeo.get("weekly_tick_ready")),
                "rules": int(guard.get("rules") or 0),
                "active_rules": int(guard.get("active_rules") or 0),
                "tracked": len(comp.get("tracked") or []),
                "scheduled_drafts": int(
                    briefs.get("scheduled_drafts") or 0),
                "specialists": len(SPECIALISTS),
                "failures_recorded": int(
                    status.get("failures_recorded") or 0),
                "profile": "capability identical across profiles; "
                           "only lane width adapts; "
                           "workers=0 unlimited",
                "verification": "catalog counts only; live send/"
                                "AEO is not claimed here"}}
        if act == "providers":
            engine = stores.get("send")
            items = [{k: row.get(k) for k in
                      ("name", "kind", "enabled", "rate_per_minute",
                       "configured", "missing_env")}
                     for row in engine.provider_backend_status()]
            return {**base, **_page(items, limit, offset)}
        if act == "templates":
            items = stores.get("send").list_templates()
            return {**base, **_page(items, limit, offset)}
        if act == "queue":
            status = stores.get("send").status()
            return {**base, "queue": {
                k: status.get(k) for k in
                ("queued", "sent_24h", "failed", "dead",
                 "blocklisted", "suppressed")}}
        if act == "briefs":
            latest = stores.get("briefs").latest_brief(topic)
            if latest is None:
                return {**base, **_page([], limit, offset)}
            return {**base, **_page([{
                "brief_id": latest.brief_id, "topic": latest.topic,
                "keywords": len(latest.keywords),
                "questions": len(latest.questions),
                "created_at": latest.created_at}],
                limit, offset)}
        if act == "calendar":
            items = stores.get("briefs").calendar(limit=0)
            return {**base, **_page(items, limit, offset)}
        if act == "rules":
            from .guardrails import RULE_PRESETS
            items = [_rule_view(r)
                     for r in stores.get("guardrails").list_rules()]
            return {**base, **_page(items, limit, offset),
                    "presets": sorted(RULE_PRESETS)}
        if act == "tracked":
            items = stores.get("competitor").list_tracked()
            return {**base, **_page(items, limit, offset)}
        if act == "reports":
            items = stores.get("aeo").history(
                brand, limit=0)
            return {**base, **_page(items, limit, offset)}
        if act == "audit":
            items = stores.get("guardrails").audit_log(
                limit + offset)
            items = [{k: row.get(k) for k in
                      ("rule_id", "adset_id", "action", "ok",
                       "ts", "at") if k in row} for row in items]
            return {**base, **_page(items, limit, offset)}
        if act == "template_add":
            if not stores.get("send").save_template(
                    name, body, subject):
                return _err("upstream", "template was not saved")
            return {**base, "template": name,
                    "reply": f"Template {name} saved."}
        if act == "provider_add":
            if not stores.get("send").register_provider(
                    name, kind=kind or "smtp",
                    rate_per_minute=rate,
                    enabled=True if enabled is None else enabled):
                return _err("upstream", "provider was not saved")
            return {**base, "provider": name,
                    "kind": kind or "smtp",
                    "rate_per_minute": rate,
                    "reply": f"Provider {name} registered."}
        if act == "enqueue":
            send_id = stores.get("send").enqueue(
                recipient, template, variables or {},
                provider, subject=subject)
            if not send_id:
                return _err(
                    "refused",
                    "enqueue refused — recipient suppressed/"
                    "blocklisted or template/provider unknown")
            return {**base, "send_id": send_id, "queued": True,
                    "reply": "Send queued."}
        if act == "drain":
            engine = stores.get("send")
            ready = [p for p in engine.provider_backend_status()
                     if p["configured"] and p["enabled"]]
            if not ready:
                return _err(
                    "unavailable",
                    "no send backend configured — refusing to "
                    "fake-send; queued sends keep waiting. Set "
                    "DEVON_SMTP_HOST / AWS_*+DEVON_SES_FROM / "
                    "TWILIO_* and register a provider of that kind")
            result = engine.process(limit=0, workers=workers)
            return {**base, "result": result,
                    "reply": "Send queue drained."}
        if act == "brief_build":
            brief = stores.get("briefs").build_brief(topic)
            if brief is None:
                return _err("upstream", "brief was not built")
            return {**base, "brief": {
                "brief_id": brief.brief_id, "topic": brief.topic,
                "keywords": brief.keywords,
                "questions": brief.questions,
                "angles": brief.angles,
                "outline": brief.outline},
                "reply": f"Brief built for {brief.topic}."}
        if act == "rule_add":
            from .guardrails import parse_rule
            rule = parse_rule(rule_text or text)
            if rule is None:
                return _err("bad_input",
                            "rule could not be parsed")
            saved = stores.get("guardrails").add_rule(rule)
            if saved is None:
                return _err("upstream", "rule was not saved")
            return {**base, "rule": _rule_view(saved),
                    "reply": "Guardrail rule armed."}
        if act == "rule_preset":
            from .guardrails import RULE_PRESETS, add_preset
            if preset not in RULE_PRESETS:
                return _err("bad_input", "preset is not valid")
            saved = add_preset(stores.get("guardrails"), preset,
                               adset_id, text)
            if saved is None:
                return _err("upstream", "preset was not armed")
            return {**base, "rule": _rule_view(saved),
                    "reply": f"Preset {preset} armed."}
        if act in ("rule_enable", "rule_disable", "rule_remove"):
            store = stores.get("guardrails")
            if store.get_rule(rule_id) is None:
                return _err("not_found", "no such rule")
            done = (store.remove_rule(rule_id)
                    if act == "rule_remove" else
                    store.set_active(rule_id,
                                     act == "rule_enable"))
            if not done:
                return _err("upstream", "rule was not updated")
            return {**base, "rule_id": rule_id,
                    "reply": f"Rule {act.removeprefix('rule_')}d."}
        if act == "metrics_record":
            from .guardrails import record_metrics
            if not record_metrics(stores.get("guardrails"),
                                  adset_id, metric_values):
                return _err("upstream",
                            "metrics were not recorded")
            return {**base, "adset_id": adset_id,
                    "recorded": len(metric_values or {}),
                    "reply": "Metrics recorded."}
        if act == "guardrails_evaluate":
            from .guardrails import evaluate, recorded_metrics_fn
            store = stores.get("guardrails")
            fired = evaluate(
                store, metrics_fn=recorded_metrics_fn(store),
                workers=workers)
            items = [{"rule_id": f.rule_id,
                      "adset_id": f.adset_id,
                      "action": f.action, "ok": bool(f.ok),
                      "reason": f.reason} for f in fired]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Guardrails evaluated: "
                             f"{len(fired)} fired."}
        if act in ("competitor_track", "competitor_untrack"):
            store = stores.get("competitor")
            done = (store.track(account, platform or "instagram")
                    if act == "competitor_track" else
                    store.untrack(account, platform))
            if not done:
                return _err("bad_input",
                            "account/platform is not valid")
            return {**base, "account": account,
                    "platform": platform or "instagram",
                    "reply": f"{account} "
                             f"{act.removeprefix('competitor_')}ed."}
        if act == "aeo_track":
            from .aeo import ENGINES
            configured = [e for e in ENGINES
                          if (os.environ.get(e["api_env"]) or "")
                          .strip()]
            if not configured:
                return _err(
                    "unavailable",
                    "no AEO engine key configured — set "
                    "OPENAI_API_KEY / ANTHROPIC_API_KEY / "
                    "GEMINI_API_KEY / PERPLEXITY_API_KEY; "
                    "refusing to fabricate share-of-answer")
            report = stores.get("aeo").track_visibility(
                brand, prompts=prompts,
                competitors=competitors, workers=workers)
            return {**base, "report": {
                "brand": report.brand, "share": report.share,
                "pairs": report.total_pairs,
                "confirmed": len(report.confirmed),
                "gaps": len(report.gaps)},
                "reply": f"AEO tracked for {report.brand}."}
    except OSError:
        return _err("unavailable", "marketing store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"marketing organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown marketing action")


def format_marketing_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Marketing: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Marketing {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("account")
                         or item.get("topic")
                         or item.get("rule_id")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("knob")
                         or item.get("action") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Marketing: queued {stats['queued']}, "
                f"{stats['active_rules']} active rule(s), "
                f"{stats['tracked']} tracked account(s), "
                f"send {'ready' if stats['can_send'] else 'not configured'}")
    return f"Marketing {act}: ok"


__all__ = ["GET_READS", "MARKETING_QUERY_ACTIONS", "READS",
           "WRITES", "format_marketing_query",
           "marketing_is_write", "marketing_query"]
