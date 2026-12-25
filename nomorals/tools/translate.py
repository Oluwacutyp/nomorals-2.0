"""translate — the translation organ as an agent tool (doc 19 §4).

Agents get the TICKET, never a bare string: every call runs a
TranslationTicket through the organ and returns its full result —
the translation, the rung that produced it, the quality gate's
verdict, whether the result may be labelled exact, the durable
receipt reference(s), and, for document-shaped input, the section
map (per-section rung/gate/receipt, structure preserved: code
fences byte-identical, tables cell by cell, link destinations
untouched).

    translate(text="Bonjour le monde", target="en")
    translate(text="# Titre\n\nVoir [le guide](https://x.y/g).",
              target="en", exactness="fidelity", glossary_id="legal")

``glossary_id`` names a stored glossary whose terms are enforced
for the pair (protected before the rung, restored verified after —
see ``llm.glossary``); manage the terms themselves through the
glossary store.  ``local_only=True`` keeps the text on this machine:
the local rung alone answers, or the ticket honestly returns the
original marked untranslated.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ToolError
from ..core.policy import Capability


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "translate",
        description=(
            "Translate text through Devon's translation organ and "
            "return the full ticket: translation + rung provenance "
            "+ quality-gate verdict + exactness label + durable "
            "receipt id(s). exactness: gist (default) | fidelity | "
            "legal | code — fidelity classes run the bidirectional "
            "quality gate and are labelled exact only when it "
            "passes. Document-shaped input (markdown/HTML) is "
            "translated section-wise with its structure preserved "
            "and a per-section map in the result. glossary_id "
            "enforces a stored glossary's terms for the pair. "
            "local_only=True never lets the text leave this "
            "machine."
        ),
        capability=Capability.MODEL_CALL,
        annotations={"destructive": False, "idempotent": True,
                     "read_only": True, "open_world": True},
        examples=[
            "translate(text=\"Bonjour le monde\", target=\"en\")",
            "translate(text=\"# Titre\\n\\nCorps.\", target=\"en\", "
            "exactness=\"fidelity\", glossary_id=\"legal\")",
        ],
    )
    def translate(text: str, target: str = "", source: str = "",
                  exactness: str = "gist", glossary_id: str = "",
                  preserve: str = "", local_only: bool = False,
                  requester: str = "agent") -> dict[str, Any]:
        if not (text or "").strip():
            raise ToolError("translate needs text=")
        from ..llm.ticket import TranslationTicket, run_ticket
        from ..llm.translate import translator_for

        rules = tuple(rule.strip() for rule in (preserve or "")
                      .split(",") if rule.strip())
        ticket = TranslationTicket(
            text=text, target_lang=target, source_lang=source,
            exactness=exactness, glossary_id=glossary_id,
            preserve=rules, local_only=bool(local_only),
            requester=requester or "agent")
        try:
            outcome = run_ticket(translator_for(context), ticket)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return outcome.to_dict()


# ── wave 99: translate_query composition ─────────────────────────────
# The endpoint used to bypass this organ with a raw chat-router call.
# One query surface now composes the ladder: translate / detect /
# languages (paged) / status / home, provenance (rung) preserved,
# identity fallback named, never dressed as a translation.

_ACTIONS = ("translate", "detect", "languages", "status", "home")


def _page(rows, limit, offset):
    if isinstance(limit, bool) or isinstance(offset, bool) or \
            not isinstance(limit, int) or not isinstance(offset, int) \
            or limit < 1 or offset < 0:
        return None
    total = len(rows)
    chunk = rows[offset:offset + limit]
    return {"count": len(chunk), "total": total,
            "has_more": offset + len(chunk) < total, "rows": chunk}


def _bad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def translate_query(action="translate", *, text="", target="en",
                    source="auto", limit=20, offset=0,
                    translator=None, translate_fn=None):
    from ..llm.languages import (LANGUAGES, detect_language,
                                 language_name, normalize_code)
    act = str(action or "translate").strip().lower()
    if act not in _ACTIONS:
        return _bad(f"unknown action {action!r}; use one of {_ACTIONS}")
    if act in ("status", "home"):
        out = {"ok": True, "action": act, "actions": list(_ACTIONS),
               "languages": len(LANGUAGES),
               "ladder": ["local", "brain", "providers", "identity"],
               "provenance": "translation ladder organ"}
        if translator is not None:
            out["rungs"] = translator.ladder_status()
        return out
    if act == "languages":
        rows = [{"code": c, "name": n, "nllb": bool(nllb)}
                for c, (n, nllb) in sorted(LANGUAGES.items())]
        page = _page(rows, limit, offset)
        if page is None:
            return _bad("limit/offset must be positive integers")
        return {"ok": True, "action": act, "languages": page.pop("rows"),
                **page}
    body = str(text or "").strip()
    if not body:
        return _bad("send text: what to translate or detect")
    if act == "detect":
        code, conf = detect_language(body)
        return {"ok": True, "action": act, "code": code,
                "name": language_name(code) if code != "und" else
                "undetermined", "confidence": round(float(conf), 3),
                "provenance": "local detection ladder"}
    dst = normalize_code(str(target or ""))
    if not dst:
        return _bad(f"unknown target language {target!r}")
    src_raw = str(source or "auto").strip().lower()
    src = "" if src_raw in ("", "auto") else normalize_code(src_raw)
    if src_raw not in ("", "auto") and not src:
        return _bad(f"unknown source language {source!r}")
    if translate_fn is not None:
        out = translate_fn(body, src, dst)
    else:
        organ = translator
        if organ is None:
            from ..llm.translate import Translator
            organ = Translator()
        out = organ.translate(body, target=dst, source=src).to_dict()
    return {"ok": True, "action": act, "text": body,
            "translation": out.get("text", ""),
            "source": out.get("source_lang") or src or "auto",
            "target": dst, "rung": out.get("rung", ""),
            "translated": bool(out.get("translated")),
            "note": out.get("note", ""),
            "provenance": f"ladder rung: {out.get('rung', 'unknown')}"}


def format_translate_query(out):
    if not out.get("ok"):
        return f"Could not translate: {out.get('error', 'bad input')}"
    act = out.get("action")
    if act == "detect":
        return (f"Looks like {out['name']} ({out['code']}), "
                f"confidence {out['confidence']}.")
    if act == "languages":
        lines = [f"{r['code']} — {r['name']}" for r in out["languages"]]
        return "\n".join(lines) + (
            f"\n({out['count']} of {out['total']})")
    if act in ("status", "home"):
        return (f"Translation ladder: {' → '.join(out['ladder'])}; "
                f"{out['languages']} languages.")
    head = out["translation"]
    if not out.get("translated"):
        head += f"\n({out.get('note') or 'not translated'})"
    return head + f"\n[{out['source']} → {out['target']} · {out['rung']}]"
