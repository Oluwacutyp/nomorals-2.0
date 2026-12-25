"""Craft-Libs: the shared libraries, as a tool.

A thin surface over :mod:`nomorals.craftlibs` — the organ owns the
ZIP package codec, both noise engines, the ai-core data model, the
PDF primitives, the i18n formatting rung, the craft-i18n catalog
runtime and the shared parity +
attribution runners; the tool only routes arguments and shapes the
reply. Every action reads or builds bytes in memory (or runs the
local motion provider); nothing here writes a file, sends data
anywhere or keeps state, so its declared effects are none.
"""

from __future__ import annotations

import json
import math
from typing import Any

from ..core.policy import Capability
from ..craftlibs import ai as _ai
from ..craftlibs import codec as _codec
from ..craftlibs import i18n as _i18n
from ..craftlibs import noise as _noise
from ..craftlibs import pdf as _pdf
from ..craftlibs.attribution import verify_attribution
from ..craftlibs.parity import run_parity

__all__ = ["CRAFTLIBS_QUERY_ACTIONS", "craftlibs_action",
           "craftlibs_query", "format_craftlibs_query",
           "register", "run"]

_ACTIONS = ("noise", "codec", "pdf", "i18n", "ai", "parity",
            "attribution", "status")

_NOISE_FUNCTIONS = ("point_value", "point_perlin", "point_fbm",
                    "point_worley", "point_cellular",
                    "grid_perlin", "grid_value_noise", "grid_fbm",
                    "grid_worley")
_NOISE_BASES = ("point_value", "point_perlin", "point_worley")

#: The vendored upstream catalog set, loaded once per process.
_I18N_UPSTREAM = None


def _i18n_translator(locale: str):
    """A translator over the vendored upstream catalogs, writing
    numbers as the locale's formatter does."""
    global _I18N_UPSTREAM
    if _I18N_UPSTREAM is None:
        from ..i18n.upstream import UpstreamCatalogSet

        _I18N_UPSTREAM = UpstreamCatalogSet.vendored()
    from ..i18n.catalog import CatalogSet
    from ..i18n.runtime import Translator

    return Translator(CatalogSet(), upstream=_I18N_UPSTREAM,
                      formatter=_i18n.Format.from_tag(locale))


def _as_jsonable(value):
    """A noise result as plain JSON values (numpy arrays become
    nested lists)."""
    if hasattr(value, "tolist"):
        return value.tolist()
    if isinstance(value, tuple):
        return [_as_jsonable(v) for v in value]
    return value


def register(registry: Any) -> None:
    """Attach the craftlibs family to a registry."""
    @registry.register(
        "craftlibs",
        description=(
            "The shared libraries — ZIP package codec, both noise "
            "engines, ai-core data model, PDF primitives, i18n "
            "formatting rung, parity + attribution runners. "
            "Craft-Libs actions: noise=<sample a noise engine, "
            "function=<point_value|point_perlin|point_fbm|point_worley|"
            "point_cellular|grid_perlin|grid_value_noise|grid_fbm|"
            "grid_worley>, args=<list>>; codec=<round-trip a document, "
            "document=<dict>>; pdf=<safe_url=<url> | write=<text>, "
            "title=<str>>; i18n=<format=<number>, locale=<tag>, "
            "decimals=<n> | parse=<text>, locale=<tag> | "
            "file_size=<bytes>, style=<binary|decimal|iec> | "
            "op=<translate, key=<source>, locale=<tag> | plural, "
            "source=<one|other>, count=<n>, locale=<tag> | check | "
            "languages>>; "
            "ai=<suggest=<prompt>, kind=<motion|easing> | models | "
            "conformance | status=<role> | bind=<role, connection, "
            "model> | plan=<role, prompt> | tools=<role> | "
            "http=<base> | consent=<role, prompt, term>>; parity=<run "
            "the machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>; status=<library status>. action="
            "<noise|codec|pdf|i18n|ai|parity|attribution|status>."
        ),
        capability=Capability.FS_READ,
        effects=0,
    )
    def craftlibs_tool(**kwargs: Any) -> dict[str, Any]:
        return craftlibs_action(**kwargs)


def run(ctx: Any, action: str, args: dict | None = None
        ) -> dict[str, Any]:
    """Call the craftlibs tool as ``run(ctx, action, args)``: the
    same entry the brain's other tools expose, so a caller can
    drive it without a registry."""
    return craftlibs_action(action, **(args or {}))


def _role_for_tool(client, role_id: str, connection_id: str = "",
                   model_id: str = ""):
    """The role the tool acts on: a custom tool carries its own
    contract; otherwise the named (or bound) model supplies its
    first capability and required inputs."""
    store = client.shared.load()
    for tool in store.custom_tools:
        if tool.id.as_str() == role_id:
            return _ai.Role(tool.id, tool.label, tool.capability,
                            list(tool.inputs))
    conn = None
    model = None
    if connection_id:
        conn = next((c for c in store.connections
                     if c.id.as_str() == connection_id), None)
        if conn is None:
            raise ValueError(f"no connection {connection_id!r}")
        if model_id:
            model = next((m for m in conn.models
                          if m.id.as_str() == model_id), None)
            if model is None:
                raise ValueError(
                    f"no model {model_id!r} on {connection_id!r}")
    if model is None:
        binding = next(
            (b for b in store.defaults if b.role.as_str() == role_id),
            None)
        if binding is not None:
            conn = next((c for c in store.connections
                         if c.id == binding.connection), None)
            if conn is not None:
                model = next((m for m in conn.models
                              if m.id == binding.model), None)
    if model is None or not model.capabilities:
        raise ValueError(
            f"role {role_id!r} has no model to describe it; bind one "
            "first")
    spec = model.capabilities[0]
    return _ai.Role(role_id, role_id, spec.capability,
                    list(spec.requires))


def _ai_client_action(kind: str, role: str = "", base: str = "",
                     connection: str = "", model: str = "",
                     prompt: str = "", term: str = "") -> dict[str, Any]:
    """The ai-client kinds: bind a role, check its status, plan a
    request, view the desk, show the HTTP policy, agree to send.
    The client is the standard one, so the store file is the
    suite's shared connections file."""
    from ..craftlibs.ai.client import AiClient
    from ..craftlibs.ai.consent_term import ConsentTerm
    from ..craftlibs.ai.http import proxy_for, tls_cafile
    from ..craftlibs.ai.tools import ToolDesk

    if kind == "http":
        base_url = base or "https://api.openai.com/v1"
        proxy = proxy_for(base_url)
        return {"base": base_url, "proxy": proxy,
                "tls_cafile": tls_cafile(),
                "reply": (f"AI calls to {base_url} use the shared TLS "
                          f"policy and proxy {proxy or 'none'}.")}
    if not role:
        raise ValueError(f"craftlibs ai {kind} needs role=<id>")
    client = AiClient.standard("craftlibs")
    if kind == "status":
        status = client.status_for(role)
        if status.is_ready:
            ready = status.ready
            return {"status": "ready", "role": role,
                    "connection": ready.connection,
                    "connection_label": ready.connection_label,
                    "model": ready.model,
                    "locality": ready.locality.value,
                    "reply": (f"{role} runs on {ready.model} "
                              f"({ready.connection_label}).")}
        return {"status": "unavailable", "role": role,
                "reason": status.reason,
                "reply": f"{role} cannot run: {status.reason}"}
    if kind == "bind":
        if not connection or not model:
            raise ValueError(
                "craftlibs ai bind needs connection=<id> model=<id>")
        tool_role = _role_for_tool(client, role, connection, model)
        client.bind(tool_role, connection, model)
        return {"bound": True, "role": role, "connection": connection,
                "model": model,
                "reply": f"{role} is now bound to {model}."}
    if kind == "tools":
        tool_role = _role_for_tool(client, role)
        desk = ToolDesk(client, client.shared)
        view = desk.view(tool_role)
        return {"role": role,
                "choices": [{"connection": c.connection.as_str(),
                             "model": c.model.as_str(),
                             "label": c.model_label,
                             "locality": c.locality.value}
                            for c in view.choices],
                "bound": view.bound,
                "status": ("ready" if view.status.is_ready
                           else "unavailable"),
                "reply": (f"{role}: {len(view.choices)} models could "
                          f"fill it, "
                          f"{'bound to ' + view.bound[1] if view.bound else 'unbound'}.")}
    tool_role = _role_for_tool(client, role)
    request = _ai.Request(tool_role.capability)
    if (_ai.InputRole.PROMPT in tool_role.inputs
            or not tool_role.inputs):
        request = request.with_input(
            _ai.InputRole.PROMPT,
            _ai.Payload.text(prompt or "hello"))
    plan = client.plan(tool_role, request)
    if kind == "plan":
        return {"role": role,
                "connection": plan.connection_label(),
                "model": plan.model().as_str(),
                "needs_consent": plan.needs_consent(client.ledger()),
                "disclosure": plan.disclosure().to_dict(),
                "reply": (f"plan for {role}: {plan.model().as_str()} on "
                          f"{plan.connection_label()}"
                          f"{' — needs consent' if plan.needs_consent(client.ledger()) else ''}.")}
    if kind == "consent":
        terms = {"this_time": ConsentTerm.this_time(),
                 "one_hour": ConsentTerm.one_hour(),
                 "one_day": ConsentTerm.one_day(),
                 "until_revoked": ConsentTerm.until_revoked()}
        chosen = terms.get((term or "until_revoked").lower())
        if chosen is None:
            raise ValueError(
                f"unknown consent term {term!r}; use one of "
                f"{', '.join(terms)}")
        client.agree(plan.disclosure(), chosen)
        return {"agreed": chosen.id(), "role": role,
                "reply": f"consent recorded for {role} ({chosen.id()})."}
    raise ValueError(f"unknown craftlibs ai kind {kind!r}")


def craftlibs_action(action: str = "status",
                   function: str = "",
                   args: list | None = None,
                   document: dict | None = None,
                   safe_url: str = "",
                   write: str = "",
                   title: str = "",
                   locale: str = "en",
                   format: float | None = None,
                   parse: str = "",
                   decimals: int = 2,
                   file_size: int | None = None,
                   style: str = "binary",
                   suggest: str = "",
                   kind: str = "motion",
                   op: str = "",
                   key: str = "",
                   source: str = "",
                   context: str = "",
                   app: str | None = None,
                   count: float | None = None,
                   role: str = "",
                   base: str = "",
                   connection: str = "",
                   model: str = "",
                   prompt: str = "",
                   term: str = "",
                   ) -> dict[str, Any]:
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown craftlibs action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    if action == "noise":
        if not function:
            raise ValueError("craftlibs noise needs function=<name>")
        if function not in _NOISE_FUNCTIONS:
            raise ValueError(
                f"no noise function {function!r}; use one of "
                f"{', '.join(_NOISE_FUNCTIONS)}")
        fn = getattr(_noise, function)
        try:
            if function == "point_fbm":
                call_args = list(args or [])
                if len(call_args) == 4 \
                        and isinstance(call_args[3], str):
                    if call_args[3] not in _NOISE_BASES:
                        raise ValueError(
                            f"no noise base {call_args[3]!r}; "
                            f"use one of {', '.join(_NOISE_BASES)}")
                    call_args[3] = getattr(_noise, call_args[3])
                value = fn(*call_args)
            else:
                value = fn(*(args or []))
        except TypeError as exc:
            raise ValueError(
                f"craftlibs noise {function} args shape: {exc}"
            ) from None
        return {"function": function, "value": _as_jsonable(value),
                "reply": f"{function} = {_as_jsonable(value)}."}
    if action == "codec":
        if document is not None and not isinstance(document, dict):
            raise ValueError("craftlibs codec document must be a dict")
        doc = document or {"title": "craftlibs"}
        raw = json.dumps(doc, sort_keys=True).encode()
        package = _codec.write_package(
            {"document.json": raw,
             "meta.json": b'{"format_version": 1}'})
        back = _codec.read_package(package)
        same = back["document.json"] == raw
        return {"bytes": len(package), "round_trip": same,
                "reply": (f"codec round trip "
                          f"{'byte-identical' if same else 'CHANGED'} "
                          f"({len(package)} bytes).")}
    if action == "pdf":
        if safe_url:
            ok = _pdf.safe_url(safe_url)
            return {"url": safe_url, "safe": ok,
                    "reply": (f"{safe_url} is "
                              f"{'a safe link target' if ok else 'refused'}.")}
        if write:
            meta = _pdf.Metadata(creator="craftlibs",
                                 title=title or "Craftlibs")
            data = _pdf.write_pdf(write, meta)
            info = _pdf.read_pdf(data)
            return {"bytes": len(data), "pages": info["pages"],
                    "title": info["title"],
                    "text": info["text"][:200],
                    "reply": (f"PDF written ({len(data)} bytes, "
                              f"{info['pages']} page) and read back.")}
        raise ValueError("craftlibs pdf needs safe_url=<url> or "
                         "write=<text>")
    if action == "i18n":
        if op:
            translator = _i18n_translator(locale)
            if op == "translate":
                if not key:
                    raise ValueError(
                        "craftlibs i18n translate needs key=<text>")
                if context:
                    text = translator.tc(key, context, locale,
                                         app=app)
                else:
                    text = translator.t(key, locale, app=app)
                return {"key": key, "locale": locale,
                        "text": text,
                        "reply": f"{key!r} in {locale} is {text!r}."}
            if op == "plural":
                if isinstance(count, bool) or (
                        count is not None and (
                            not isinstance(count, (int, float))
                            or not math.isfinite(count)
                            or count < 0)):
                    raise ValueError(
                        "craftlibs i18n plural count must be a "
                        "finite number >= 0")
                if not source or count is None:
                    raise ValueError(
                        "craftlibs i18n plural needs source=<one|other> "
                        "and count=<n>")
                text = translator.trn(source, locale, int(count))
                return {"source": source, "locale": locale,
                        "count": count, "text": text,
                        "reply": f"{count} of {source!r} in {locale} "
                                 f"is {text!r}."}
            if op == "check":
                from ..i18n.check import check_upstream_tree

                root = _I18N_UPSTREAM.root
                issues = check_upstream_tree(root)
                files = len(list(root.rglob("*.tsv")))
                kinds = sorted({issue["kind"] for issue in issues})
                return {"files": files,
                        "issues": len(issues), "kinds": kinds,
                        "reply": (f"checker: {len(issues)} findings "
                                  f"across {files} files "
                                  f"(kinds: {', '.join(kinds)}).")}
            if op == "languages":
                languages = translator.languages()
                names = {code: translator.name(code)
                         for code in languages}
                return {"languages": languages, "names": names,
                        "reply": (f"{len(languages)} languages: "
                                  f"{', '.join(languages)}.")}
            raise ValueError(f"unknown craftlibs i18n op {op!r}")
        if parse:
            value = _i18n.parse_number(parse, locale)
            return {"text": parse, "locale": locale, "value": value,
                    "reply": f"{parse!r} in {locale} is {value}."}
        if file_size is not None:
            if isinstance(file_size, bool) \
                    or not isinstance(file_size, int) \
                    or file_size < 0:
                raise ValueError(
                    "craftlibs i18n file_size must be an "
                    "integer >= 0")
            styles = {"binary": _i18n.FileSize.BINARY,
                      "decimal": _i18n.FileSize.DECIMAL,
                      "iec": _i18n.FileSize.IEC}
            chosen = styles.get(style.lower())
            if chosen is None:
                raise ValueError(
                    f"unknown file size style {style!r}")
            fmt = _i18n.Format.from_tag(locale)
            text = _i18n.file_size(fmt, int(file_size), chosen)
            return {"bytes": int(file_size), "size": text,
                    "reply": f"{file_size} bytes is {text}."}
        if format is not None:
            if isinstance(format, bool) \
                    or not isinstance(format, (int, float)) \
                    or not math.isfinite(format):
                raise ValueError(
                    "craftlibs i18n format must be a finite number")
            if isinstance(decimals, bool) \
                    or not isinstance(decimals, int) \
                    or decimals < 0:
                raise ValueError(
                    "craftlibs i18n decimals must be an "
                    "integer >= 0")
            fmt = _i18n.Format.from_tag(locale)
            text = fmt.number(float(format), int(decimals))
            return {"value": format, "locale": locale,
                    "formatted": text,
                    "reply": f"{format} in {locale} is {text}."}
        raise ValueError("craftlibs i18n needs format=<number>, "
                         "parse=<text> or file_size=<bytes>")
    if action == "ai":
        if kind in ("status", "bind", "plan", "tools", "http",
                    "consent"):
            return _ai_client_action(kind, role=role, base=base,
                                     connection=connection,
                                     model=model, prompt=prompt,
                                     term=term)
        if suggest:
            if kind not in ("motion", "easing"):
                raise ValueError(
                    f"unknown craftlibs ai kind {kind!r}; use "
                    "motion or easing with suggest=<prompt>")
            provider = _ai.LocalMotionProvider()
            capability = ("motion.suggest" if kind != "easing"
                          else "motion.ease")
            model_id = ("local-motion" if kind != "easing"
                        else "local-motion-ease")
            request = _ai.Request(
                _ai.CapabilityId.parse(capability),
                [(_ai.InputRole.PROMPT,
                  _ai.Payload.text(suggest))])
            job_id = provider.submit(_ai.ModelId.new(model_id),
                                     request)
            snapshot = _ai.JobSnapshot.from_dict(
                provider.poll(job_id))
            outputs = snapshot.outputs()
            text = (outputs[0]["payload"]["text"]
                    if outputs else "")
            suggestion = json.loads(text) if text else {}
            return {"prompt": suggest, "kind": kind,
                    "suggestion": suggestion,
                    "reply": (f"suggestion for {suggest!r}: "
                              f"{suggestion.get('preset', '')} "
                              f"({suggestion.get('easing', '')}).")}
        if kind == "models":
            provider = _ai.LocalMotionProvider()
            models = [{"id": m.id.as_str(), "label": m.label,
                       "capability": (
                           m.capabilities[0].capability.as_str()
                           if m.capabilities else "")}
                      for m in provider.models()]
            return {"models": models,
                    "reply": f"{len(models)} local models."}
        if kind == "conformance":
            from ..craftlibs.ai.conformance import (
                run_cancel,
                run_lifecycle,
                run_rejects,
                run_unknown_job,
            )
            from ..craftlibs.ai.mock import MockProvider
            model = _ai.ModelInfo.new(
                "mock-motion", "Mock motion").with_spec(
                _ai.CapabilitySpec.new(
                    _ai.CapabilityId.parse("motion.suggest"))
                .accepting(_ai.InputRole.PROMPT, 1)
                .requiring(_ai.InputRole.PROMPT)
                .with_max_outputs(1))
            provider = MockProvider(
                [model],
                {"running_polls": 2,
                 "text_chunks": ["Hello ", "world"],
                 "outcome": ("succeed",
                             [_ai.Payload.text("Hello world")])})
            request = _ai.Request(
                _ai.CapabilityId.parse("motion.suggest"),
                [(_ai.InputRole.PROMPT,
                  _ai.Payload.text("a ball bouncing"))])
            lifecycle = run_lifecycle(
                provider,
                _ai.ModelId.new("mock-motion"), request)
            run_cancel(provider, _ai.ModelId.new("mock-motion"),
                       request)
            run_rejects(provider, _ai.ModelId.new("mock-motion"),
                        _ai.Request(
                            _ai.CapabilityId.parse("text.complete"),
                            [(_ai.InputRole.PROMPT,
                              _ai.Payload.text("rewrite this"))]),
                        _ai.ErrorKind.UNSUPPORTED)
            run_unknown_job(provider)
            return {"lifecycle": lifecycle.state.kind,
                    "events": len(lifecycle.events),
                    "reply": "mock provider passes lifecycle, "
                             "cancel, rejects and unknown-job."}
        raise ValueError("craftlibs ai needs suggest=<prompt>, "
                         "kind=models or kind=conformance")
    if action == "parity":
        result = run_parity()
        return {"passed": result["passed"],
                "failed": result["failed"],
                "total": result["total"],
                "reply": (f"parity: {result['passed']}/"
                          f"{result['total']} passed.")}
    if action == "attribution":
        result = verify_attribution()
        return {"verified": result["verified"],
                "failed": result["failed"],
                "skipped": result["skipped"],
                "reply": (f"attribution: {result['verified']} "
                          "verified, "
                          f"{len(result['failed'])} failed.")}
    result = run_parity()
    attribution = verify_attribution()
    return {"tools": 1, "modules": ["codec", "noise", "ai", "pdf",
                                    "i18n", "parity", "attribution"],
            "parity_passed": result["passed"],
            "parity_total": result["total"],
            "attribution_verified": attribution["verified"],
            "reply": ("craftlibs: shared codec, both noise engines, "
                      "ai-core, PDF primitives, i18n formatting, "
                      "parity + attribution runners.")}


# ── Wave 173: composed parity query ───────────────────────────────
# One query surface over the same craftlibs organ the brain tool
# routes to (craftlibs_action exactly; catalogue rows shaped from
# organ data) — no second codec/engine/store. Catalogue/status
# touch nothing; reads page rows; bind/consent are the only writes
# (shared ai connections store, POST-only at the endpoint).
# Nothing here imposes a moral or artificial limit.

CRAFTLIBS_QUERY_ACTIONS = (
    "status", "home", "actions", "modules", "noise_functions",
    "noise", "codec", "pdf_url", "pdf_write", "i18n_format",
    "i18n_parse", "file_size", "translate", "plural", "languages",
    "i18n_check", "ai_models", "ai_suggest", "ai_conformance",
    "ai_status", "ai_tools", "ai_http", "ai_plan", "ai_bind",
    "ai_consent", "parity", "attribution",
)
_CLQ_READS = ("status", "home", "actions", "modules",
              "noise_functions", "pdf_url", "i18n_format",
              "i18n_parse", "file_size", "translate", "plural",
              "languages", "i18n_check", "ai_models", "parity",
              "attribution")
_CLQ_POST_ONLY = tuple(a for a in CRAFTLIBS_QUERY_ACTIONS
                       if a not in _CLQ_READS)
_CLQ_PROVENANCE = ("local craftlibs organ (nomorals.craftlibs: "
                   "ZIP package codec + point/grid noise engines "
                   "+ ai-core data model/local motion provider + "
                   "PDF primitives + i18n formatting/catalog "
                   "runtime + parity/attribution runners, "
                   "offline; ai bind/consent write the shared "
                   "connections store)")
_CLQ_MODULES = (
    ("codec", "ZIP package codec: document dict round-trip"),
    ("noise", "point + grid noise engines, 9 functions"),
    ("ai", "ai-core model, local motion provider, client desk"),
    ("pdf", "PDF write/read-back + safe link target check"),
    ("i18n", "number/file-size formatting, catalog runtime"),
    ("parity", "machine-checked parity cases"),
    ("attribution", "SHA-256 attribution verification"),
)
_CLQ_NOISE_DETAIL = {
    "point_value": "args=[[x,y,z], seed]",
    "point_perlin": "args=[[x,y,z], seed]",
    "point_fbm": "args=[[x,y,z], octaves, seed, base]",
    "point_worley": "args=[[x,y,z], seed]",
    "point_cellular": "args=[[x,y,z], seed] -> [f1, f2, id]",
    "grid_perlin": "args=[w, h, cells, seed] -> rows",
    "grid_value_noise": "args=[w, h, cells, seed] -> rows",
    "grid_fbm": "args=[w, h, cells, octaves, seed] -> rows",
    "grid_worley": "args=[w, h, cells, seed] -> rows",
}
_CLQ_TERMS = ("this_time", "one_hour", "one_day", "until_revoked")
_CLQ_STYLES = ("binary", "decimal", "iec")


def _clq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _CLQ_PROVENANCE}


def _clq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _clq_catalogue():
    detail = {
        "status": "organ + modules named, nothing touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "modules": "paged shared-library modules",
        "noise_functions": "paged noise functions + arg shapes",
        "noise": "sample a noise function (args list)",
        "codec": "round-trip a document dict through the codec",
        "pdf_url": "is a URL a safe PDF link target",
        "pdf_write": "write a PDF in memory, read it back",
        "i18n_format": "format a number for a locale",
        "i18n_parse": "parse a locale number",
        "file_size": "format a byte count (binary/decimal/iec)",
        "translate": "translate a source string for a locale",
        "plural": "plural form for a count in a locale",
        "languages": "paged catalog languages with names",
        "i18n_check": "check the vendored catalog tree",
        "ai_models": "paged local motion models",
        "ai_suggest": "local motion/easing suggestion",
        "ai_conformance": "mock provider lifecycle conformance",
        "ai_status": "is a role ready, on which model",
        "ai_tools": "models that could fill a role",
        "ai_http": "TLS/proxy policy for an ai base URL",
        "ai_plan": "plan a role request, disclosure named",
        "ai_bind": "bind a role to connection+model (write)",
        "ai_consent": "record consent for a role plan (write)",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in ("ai_bind", "ai_consent")}
            for n in CRAFTLIBS_QUERY_ACTIONS]


def _clq_num(value):
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def _clq_noise_args(function, args, action):
    """Validate noise arg shapes before the engine is touched."""
    if not isinstance(args, list) or not args:
        return _clq_err("noise needs args=<list> (see "
                        "noise_functions for shapes)",
                        action=action)
    if function.startswith("point_"):
        point = args[0]
        if (not isinstance(point, (list, tuple))
                or len(point) != 3
                or not all(_clq_num(v) for v in point)):
            return _clq_err("noise point args[0] must be "
                            "[x, y, z] finite numbers",
                            action=action)
        if function == "point_fbm":
            if len(args) != 4:
                return _clq_err("point_fbm args=[[x,y,z], "
                                "octaves, seed, base]",
                                action=action)
            if (isinstance(args[1], bool)
                    or not isinstance(args[1], int)
                    or args[1] < 1):
                return _clq_err("point_fbm octaves must be an "
                                "integer >= 1", action=action)
            if args[3] not in _NOISE_BASES:
                return _clq_err(
                    f"unknown noise base {args[3]!r} — one of "
                    f"{', '.join(_NOISE_BASES)}", action=action)
            seed = args[2]
        else:
            if len(args) != 2:
                return _clq_err(f"{function} args=[[x,y,z], seed]",
                                action=action)
            seed = args[1]
        if isinstance(seed, bool) or not isinstance(seed, int):
            return _clq_err("noise seed must be an integer",
                            action=action)
        return None
    want = 5 if function == "grid_fbm" else 4
    if len(args) != want:
        return _clq_err(
            f"{function} args shape: "
            f"{_CLQ_NOISE_DETAIL[function]}", action=action)
    w, h, cells = args[0], args[1], args[2]
    for nm, val in (("w", w), ("h", h)):
        if isinstance(val, bool) or not isinstance(val, int) \
                or val < 1:
            return _clq_err(f"noise {nm} must be an integer >= 1",
                            action=action)
    if not _clq_num(cells) or cells <= 0:
        return _clq_err("noise cells must be a finite number > 0",
                        action=action)
    rest = args[3:]
    if function == "grid_fbm":
        if isinstance(rest[0], bool) \
                or not isinstance(rest[0], int) or rest[0] < 1:
            return _clq_err("grid_fbm octaves must be an "
                            "integer >= 1", action=action)
        rest = rest[1:]
    if isinstance(rest[0], bool) or not isinstance(rest[0], int):
        return _clq_err("noise seed must be an integer",
                        action=action)
    return None


def craftlibs_query(action="status", *, function="", args=None,
                    document=None, safe_url="", write="",
                    title="", locale="en", value=None, text="",
                    decimals=2, file_size=None, style="binary",
                    prompt="", kind="motion", key="", source="",
                    context="", app=None, count=None, role="",
                    base="", connection="", model="", term="",
                    limit=20, offset=0):
    """Composed craftlibs surface; validation before touch."""
    if not isinstance(action, str):
        return _clq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in CRAFTLIBS_QUERY_ACTIONS:
        return _clq_err(
            f"unknown craftlibs action {action!r} — one of "
            f"{', '.join(CRAFTLIBS_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("decimals", decimals)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _clq_err(f"{nm} must be an integer",
                            action=action)
    if limit < 1:
        return _clq_err("limit must be >= 1", action=action)
    if offset < 0:
        return _clq_err("offset must be >= 0", action=action)
    if decimals < 0:
        return _clq_err("decimals must be >= 0", action=action)
    for nm, val in (("function", function), ("safe_url", safe_url),
                    ("write", write), ("title", title),
                    ("locale", locale), ("text", text),
                    ("style", style), ("prompt", prompt),
                    ("kind", kind), ("key", key),
                    ("source", source), ("context", context),
                    ("role", role), ("base", base),
                    ("connection", connection), ("model", model),
                    ("term", term)):
        if val is not None and not isinstance(val, str):
            return _clq_err(f"{nm} must be a string",
                            action=action)
    function = (function or "").strip()
    locale = (locale or "en").strip() or "en"
    style = (style or "binary").strip().lower()
    kind = (kind or "motion").strip().lower()
    term = (term or "").strip().lower()

    if action == "noise":
        if function not in _NOISE_FUNCTIONS:
            return _clq_err(
                f"unknown noise function {function!r} — one of "
                f"{', '.join(_NOISE_FUNCTIONS)}", action=action)
        bad = _clq_noise_args(function, args, action)
        if bad:
            return bad
    if action == "codec" and document is not None \
            and not isinstance(document, dict):
        return _clq_err("codec document must be a dict",
                        action=action)
    if action == "pdf_url" and not (safe_url or "").strip():
        return _clq_err("pdf_url needs safe_url=<url>",
                        action=action)
    if action == "pdf_write" and not write:
        return _clq_err("pdf_write needs write=<text>",
                        action=action)
    if action == "i18n_format" and not _clq_num(value):
        return _clq_err("i18n_format needs value=<finite number>",
                        action=action)
    if action == "i18n_parse" and not text:
        return _clq_err("i18n_parse needs text=<locale number>",
                        action=action)
    if action == "file_size":
        if isinstance(file_size, bool) \
                or not isinstance(file_size, int) \
                or file_size < 0:
            return _clq_err("file_size needs file_size=<bytes "
                            "integer >= 0>", action=action)
        if style not in _CLQ_STYLES:
            return _clq_err(
                f"unknown file size style {style!r} — one of "
                f"{', '.join(_CLQ_STYLES)}", action=action)
    if action == "translate" and not key:
        return _clq_err("translate needs key=<source text>",
                        action=action)
    if action == "plural":
        if not source:
            return _clq_err("plural needs source=<one|other>",
                            action=action)
        if not _clq_num(count) or count < 0:
            return _clq_err("plural needs count=<finite number "
                            ">= 0>", action=action)
    if action == "ai_suggest":
        if kind not in ("motion", "easing"):
            return _clq_err(
                f"unknown ai kind {kind!r} — motion or easing",
                action=action)
        if not prompt:
            return _clq_err("ai_suggest needs prompt=<text>",
                            action=action)
    if action in ("ai_status", "ai_tools", "ai_plan", "ai_bind",
                  "ai_consent") and not (role or "").strip():
        return _clq_err(f"{action} needs role=<id>",
                        action=action)
    if action == "ai_bind" and not (connection and model):
        return _clq_err("ai_bind needs connection=<id> "
                        "model=<id>", action=action)
    if action == "ai_consent" and term \
            and term not in _CLQ_TERMS:
        return _clq_err(
            f"unknown consent term {term!r} — one of "
            f"{', '.join(_CLQ_TERMS)}", action=action)
    if action == "ai_http" and base and not base.startswith(
            ("http://", "https://")):
        return _clq_err("ai_http base must start http:// or "
                        "https://", action=action)

    base_out = {"ok": True, "action": action,
                "actions": list(CRAFTLIBS_QUERY_ACTIONS),
                "post_only": list(_CLQ_POST_ONLY),
                "provenance": _CLQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "modules": [m for m, _ in _CLQ_MODULES],
                "noise_functions": list(_NOISE_FUNCTIONS),
                "note": ("shared libraries in memory: noise "
                         "samples, codec round-trip, PDF "
                         "write/read, i18n format/translate, "
                         "local ai motion suggestions; "
                         "parity/attribution verify the port; "
                         "ai_bind/ai_consent are the only writes")}
    if action == "actions":
        cat = _clq_catalogue()
        return {**base_out,
                "catalogue": cat[offset:offset + limit],
                **_clq_page(cat, limit, offset)}
    if action == "modules":
        rows = [{"module": m, "detail": d}
                for m, d in _CLQ_MODULES]
        return {**base_out, "modules": rows[offset:offset + limit],
                **_clq_page(rows, limit, offset)}
    if action == "noise_functions":
        rows = [{"function": f, "detail": _CLQ_NOISE_DETAIL[f]}
                for f in _NOISE_FUNCTIONS]
        return {**base_out,
                "noise_functions": rows[offset:offset + limit],
                **_clq_page(rows, limit, offset)}
    try:
        if action == "noise":
            out = craftlibs_action("noise", function=function,
                                   args=args)
        elif action == "codec":
            out = craftlibs_action("codec", document=document)
        elif action == "pdf_url":
            out = craftlibs_action("pdf", safe_url=safe_url)
        elif action == "pdf_write":
            out = craftlibs_action("pdf", write=write,
                                   title=title)
        elif action == "i18n_format":
            out = craftlibs_action("i18n", format=float(value),
                                   locale=locale,
                                   decimals=decimals)
        elif action == "i18n_parse":
            out = craftlibs_action("i18n", parse=text,
                                   locale=locale)
        elif action == "file_size":
            out = craftlibs_action("i18n", file_size=file_size,
                                   style=style, locale=locale)
        elif action == "translate":
            out = craftlibs_action("i18n", op="translate",
                                   key=key, locale=locale,
                                   context=context, app=app)
        elif action == "plural":
            out = craftlibs_action("i18n", op="plural",
                                   source=source, count=count,
                                   locale=locale)
        elif action == "languages":
            out = craftlibs_action("i18n", op="languages",
                                   locale=locale)
            rows = [{"code": c, "name": out["names"].get(c, c)}
                    for c in out["languages"]]
            return {**base_out,
                    "languages": rows[offset:offset + limit],
                    **_clq_page(rows, limit, offset),
                    "reply": out.get("reply", "")}
        elif action == "i18n_check":
            out = craftlibs_action("i18n", op="check",
                                   locale=locale)
            kinds = [{"kind": k} for k in out.get("kinds", [])]
            return {**base_out, "files": out.get("files"),
                    "issues": out.get("issues"),
                    "kinds": kinds[offset:offset + limit],
                    **_clq_page(kinds, limit, offset),
                    "reply": out.get("reply", "")}
        elif action == "ai_models":
            out = craftlibs_action("ai", kind="models")
            rows = out.get("models", [])
            return {**base_out,
                    "models": rows[offset:offset + limit],
                    **_clq_page(rows, limit, offset),
                    "reply": out.get("reply", "")}
        elif action == "ai_suggest":
            out = craftlibs_action("ai", suggest=prompt,
                                   kind=kind)
        elif action == "ai_conformance":
            out = craftlibs_action("ai", kind="conformance")
        elif action in ("ai_status", "ai_tools", "ai_http",
                        "ai_plan", "ai_bind", "ai_consent"):
            out = craftlibs_action(
                "ai", kind=action[3:], role=role, base=base,
                connection=connection, model=model,
                prompt=prompt, term=term)
            if action == "ai_tools":
                rows = out.pop("choices", [])
                return {**base_out, **out,
                        "choices": rows[offset:offset + limit],
                        **_clq_page(rows, limit, offset)}
        elif action == "parity":
            result = run_parity()
            out = {"passed": result["passed"],
                   "failed": result["failed"],
                   "total": result["total"],
                   "reply": (f"parity: {result['passed']}/"
                             f"{result['total']} passed.")}
            rows = [{"id": i, "result": "passed"}
                    for i in result.get("passed_ids", [])]
            rows += [{"id": str(f), "result": "failed"}
                     for f in result.get("failed") or []]
            return {**base_out, **out,
                    "cases": rows[offset:offset + limit],
                    **_clq_page(rows, limit, offset)}
        elif action == "attribution":
            out = craftlibs_action("attribution")
            rows = ([{"id": f.get("id"), "result": "failed",
                      "reason": f.get("reason", "")}
                     for f in out.pop("failed", [])]
                    + [{"id": s.get("id"), "result": "skipped",
                        "reason": s.get("reason", "")}
                       for s in out.pop("skipped", [])])
            return {**base_out, **out,
                    "entries": rows[offset:offset + limit],
                    **_clq_page(rows, limit, offset)}
        else:  # pragma: no cover - catalogue is exhaustive
            return _clq_err(f"unhandled action {action!r}",
                            action=action)
    except ValueError as exc:
        return _clq_err(str(exc), action=action)
    except Exception as exc:  # organ failure, named never faked
        return _clq_err(f"{action} failed: {exc}",
                        kind="upstream", action=action)
    return {**base_out, **out}


def format_craftlibs_query(out):
    """Plain-words craftlibs reply (TG/WA parity)."""
    if not isinstance(out, dict):
        return "craftlibs: no result."
    if not out.get("ok"):
        return f"craftlibs: {out.get('error', 'failed')}"
    action = out.get("action", "status")
    if action in ("status", "home"):
        return ("craftlibs: " + ", ".join(out.get("modules", []))
                + ". " + out.get("note", ""))
    if action == "actions":
        lines = [f"{r['name']} — {r['detail']}"
                 for r in out.get("catalogue", [])]
        return (f"craftlibs actions {out.get('count', 0)}/"
                f"{out.get('total', 0)}:\n" + "\n".join(lines))
    if action == "modules":
        lines = [f"{r['module']} — {r['detail']}"
                 for r in out.get("modules", [])]
        return "craftlibs modules:\n" + "\n".join(lines)
    if action == "noise_functions":
        lines = [f"{r['function']} — {r['detail']}"
                 for r in out.get("noise_functions", [])]
        return "noise functions:\n" + "\n".join(lines)
    if action == "languages":
        lines = [f"{r['code']} — {r['name']}"
                 for r in out.get("languages", [])]
        return (f"languages {out.get('count', 0)}/"
                f"{out.get('total', 0)}:\n" + "\n".join(lines))
    if action == "ai_models":
        lines = [f"{r['id']} — {r['label']} ({r['capability']})"
                 for r in out.get("models", [])]
        return "local models:\n" + "\n".join(lines)
    if action in ("parity", "attribution", "i18n_check"):
        return out.get("reply") or f"craftlibs {action} done."
    return out.get("reply") or f"craftlibs {action} done."
