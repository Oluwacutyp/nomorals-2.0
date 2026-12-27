"""Code-card tool: the Carbon surface for the brain.

"Screenshot this code" over the Studio — not a standalone tool.
The render action builds an :class:`ImageDocument` through
``Studio.code_card_document`` (the organ renders the code to a
PNG from Pygments' own token stream, deterministic — same card,
same render hash), saves the document beside the delivered PNG
(<same stem>.json) so Studio work can continue from the card
(more ops, undo, branch, re-render), and renders it through
``Studio.render_document``.

``action=render`` takes the code itself (``code=``) or a file
holding it (``file=``, sandbox-checked), plus ``language=`` (a
Pygments lexer name or alias — "python", "py", "js", ...),
``theme=`` (one of the ``themes`` action's names), ``chrome=``
(window chrome with traffic-light dots), ``watermark=`` (the
"Powered by peacethefirst" stamp), ``title=`` (shown in the
title bar) and ``font_size=``. ``action=themes`` lists the
themes; ``action=status`` reports what this machine can
actually render (Pygments, the stocked mono face, the themes).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "CODECARD_QUERY_ACTIONS",
           "codecard_is_write", "codecard_query",
           "format_codecard_query"]


def _out_dir(context: Any) -> Path:
    base = Path(getattr(context, "workspace", None) or ".")
    d = base / "generated" / "codecards"
    d.mkdir(parents=True, exist_ok=True)
    return d


def register(registry: Any) -> None:
    """Attach the ``code_card`` tool."""
    context = registry.context

    @registry.register(
        "code_card",
        description=(
            "Render code as a presentation image (a Carbon-style "
            "code card): real syntax highlighting, a window chrome "
            "with traffic-light dots, themes, and the 'Powered by "
            "peacethefirst' stamp — as a Studio image document the "
            "owner can keep editing. Call this when the owner says "
            "'screenshot this code', 'make an image of this code' "
            "or 'turn this code into a picture', and offer it after "
            "a code fix lands ('want this as an image?'). "
            "action=render takes code=<the code text> or file=<a "
            "path holding the code> and writes the PNG (out=<optional "
            "PNG path>; default is the workspace generated/codecards "
            "dir) plus the document beside it (<same stem>.json). "
            "language= is a Pygments lexer name or alias "
            "('python', 'py', 'js', ...); theme= is one of the "
            "themes action's names (default 'dracula' under the "
            "carbon preset); preset= is one of the presets "
            "action's names — 'carbon' honours every knob as "
            "passed, a 'ray*' preset fixes the look (its theme, "
            "gradient backdrop, chrome, watermark, line numbers "
            "and font size) and names any knob it overrode; "
            "chrome= and watermark= are true/false; title= shows "
            "in the title bar. action=themes lists the themes; "
            "action=presets lists the preset pack; action=status "
            "reports what this machine renders. Returns ok, paths, "
            "document, theme, language, lexer, font, render_hash, "
            "preset, notes, or error."
        ),
        capability=Capability.FS_WRITE,
    )
    def code_card_tool(action: str = "render", code: str = "",
                       file: str = "", language: str = "",
                       theme: str = "", preset: str = "carbon",
                       chrome: bool | None = None,
                       watermark: bool | None = None, title: str = "",
                       font_size: int | None = None,
                       line_numbers: bool | None = None,
                       out: str = "") -> dict[str, Any]:
        """A code card through the Studio document flow."""
        if action is not None and not isinstance(action, str):
            return {"ok": False,
                    "error": "code_card action must be a string"}
        act = (action or "render").strip().lower()
        if act not in ("render", "themes", "presets", "status"):
            return {"ok": False,
                    "error": f"unknown code_card action {act!r}; "
                             "use render|themes|presets|status"}
        out = codecard_query(
            act, code=code, file=file, language=language,
            theme=theme, preset=preset, chrome=chrome,
            watermark=watermark, title=title,
            font_size=font_size, line_numbers=line_numbers,
            out=out, context=context)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error") or
                    "code card failed"}
        if act == "themes":
            return {"ok": True, "themes": out["themes"],
                    "default": out["default_theme"]}
        if act == "presets":
            return {"ok": True, "presets": out["presets"],
                    "default": out["default_preset"]}
        if act == "status":
            return {"ok": True, "pygments": out["pygments"],
                    "themes": out["themes"],
                    "default_theme": out["default_theme"],
                    "presets": out["presets"],
                    "default_preset": out["default_preset"],
                    "font": out["font"],
                    "font_note": out["font_note"]}
        return {k: out[k] for k in
                ("ok", "paths", "document", "theme", "language",
                 "lexer", "font", "render_hash", "preset", "notes")
                if k in out}

# ── codecard_query: parity composition (Wave 183) ────────────────
# Composes the code-card organ (Studio document render over
# nomorals.media.imggen.codecard) into one validated query surface
# for endpoint / brain / plain-words parity. No second renderer,
# no second theme/preset table: themes/presets/languages read the
# organ's own catalogues, plan resolves exactly what render will
# do (ray-preset overrides, theme/language fallbacks named), and
# render delegates to Studio.code_card exactly — the PNG plus the
# editable document beside it. Reads are paged and touch nothing;
# render is POST-only and code text never rides a query string.

CODECARD_QUERY_ACTIONS = (
    "status", "home", "actions", "themes", "presets", "languages",
    "plan", "render")
_CODECARD_ALIASES = {"catalogue": "actions", "catalog": "actions",
                     "lexers": "languages", "lexer": "languages",
                     "screenshot": "render", "describe": "plan",
                     "preview": "plan"}
_CODECARD_WRITE_ACTIONS = frozenset(("render",))
_CODECARD_SOURCE = ("Devon code-card organ (Studio image document "
                    "over Pygments' own token stream; deterministic "
                    "render, same card same hash; PNG plus editable "
                    "document beside it)")


def codecard_is_write(action: str) -> bool:
    """True when the action renders/writes (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _CODECARD_ALIASES.get(act, act) in _CODECARD_WRITE_ACTIONS


def _cq_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _CODECARD_SOURCE}


def _cq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _cq_workspace(home: Any, context: Any) -> Path | None:
    if home:
        return Path(str(home)).expanduser() / "workspace"
    workspace = getattr(context, "workspace", None) \
        if context is not None else None
    if workspace:
        return Path(str(workspace)).expanduser()
    settings = getattr(context, "settings", None) \
        if context is not None else None
    workspace_dir = getattr(settings, "workspace_dir", None) \
        if settings is not None else None
    if workspace_dir:
        return Path(str(workspace_dir)).expanduser()
    return None


def _cq_confine(path: str, workspace: Path | None,
                label: str, action: str):
    """(resolved Path, error) — confined to the workspace when one
    is known (endpoint/brain surface), taken as given otherwise.
    Nothing is created here."""
    candidate = Path(path).expanduser()
    if workspace is None:
        return candidate, None
    root = workspace.resolve()
    resolved = (candidate if candidate.is_absolute()
                else root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        return None, _cq_err(
            f"{label} escapes the workspace — give a workspace "
            f"path", kind="refused", action=action)
    return resolved, None


def codecard_query(action: str = "status", *, code: str = "",
                   file: str = "", language: str = "",
                   theme: str = "", preset: str = "carbon",
                   chrome: Any = None, watermark: Any = None,
                   title: str = "", font_size: Any = None,
                   line_numbers: Any = None, out: str = "",
                   query: str = "", limit: Any = 20,
                   offset: Any = 0, home: Any = None,
                   context: Any = None) -> dict[str, Any]:
    """Compose the code-card organ exactly. All validation
    (unknown action/preset, bool paging/font, non-bool knobs,
    code+file together, missing code, workspace escape, non-PNG
    out) runs before any file/render touch; a missing file is
    not_found, missing Pygments is unavailable — never a faked
    card. Unknown theme/language keep the organ's named fallback
    (plan shows it before render commits)."""
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _CODECARD_ALIASES.get(raw, raw)
    if action not in CODECARD_QUERY_ACTIONS:
        return _cq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(CODECARD_QUERY_ACTIONS)}",
                       action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _cq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _cq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("code", code), ("file", file),
                         ("language", language), ("theme", theme),
                         ("preset", preset), ("title", title),
                         ("out", out), ("query", query)):
        if value is not None and not isinstance(value, str):
            return _cq_err(f"{label} must be a string",
                           action=action)
    for label, value in (("chrome", chrome),
                         ("watermark", watermark),
                         ("line_numbers", line_numbers)):
        if value is not None and not isinstance(value, bool):
            return _cq_err(f"{label} must be true or false",
                           action=action)
    if font_size is not None:
        if isinstance(font_size, bool) \
                or not isinstance(font_size, int):
            return _cq_err("font_size must be an integer",
                           action=action)
        if not 10 <= font_size <= 28:
            return _cq_err(
                f"font_size must be between 10 and 28, "
                f"got {font_size}", action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _cq_err("home must be a string", action=action)
    code = code or ""
    file = (file or "").strip()
    language = (language or "").strip()
    theme = (theme or "").strip().lower()
    preset = (preset or "").strip().lower() or "carbon"
    title = title or ""
    out = (out or "").strip()
    query = (query or "").strip().lower()

    from ..media.imggen.codecard import (
        DEFAULT_PRESET,
        DEFAULT_THEME,
        PRESETS,
        THEMES,
        CodeCardError,
        list_presets,
        list_themes,
        resolve_language,
    )
    if preset not in PRESETS:
        return _cq_err(f"unknown code preset {preset!r}; use one "
                       f"of {sorted(PRESETS)}", action=action)
    if code.strip() and file:
        return _cq_err("give code= text or file= a path, not both "
                       "— which one renders must be unambiguous",
                       action=action)
    if out and not out.endswith(("/", "\\")) \
            and not out.lower().endswith(".png"):
        # An existing directory is fine (checked at render); a
        # named file must be the PNG it will actually be, never
        # silently re-extensioned by the Studio.
        if not Path(out).expanduser().is_dir():
            return _cq_err("out must be a .png path or a "
                           "directory", action=action)

    workspace = _cq_workspace(home, context)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(CODECARD_QUERY_ACTIONS),
        "post_only": [a for a in CODECARD_QUERY_ACTIONS
                      if codecard_is_write(a)],
        "default_theme": DEFAULT_THEME,
        "default_preset": DEFAULT_PRESET,
        "source": _CODECARD_SOURCE}
    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": codecard_is_write(a)}
                    for a in CODECARD_QUERY_ACTIONS]
            page, meta = _cq_page(rows, limit, offset)
            font_name, font_note = "", ""
            try:
                from ..media.typography import get_service, pil_font_for
                font = pil_font_for(get_service(), "mono", 15)
                font_name = str(font.getname()[0])
            except Exception as exc:  # noqa: BLE001 - named
                font_note = str(exc)
            from ..media.caps import max_code_lines
            cap = max_code_lines()
            try:
                import pygments  # noqa: F401
                pygments_ok = True
            except ImportError:
                pygments_ok = False
            return {**base, "catalogue": page, **meta,
                    "pygments": pygments_ok,
                    "themes": sorted(THEMES),
                    "presets": sorted(PRESETS),
                    "font": font_name, "font_note": font_note,
                    "max_code_lines": cap,
                    "note": ("render takes code text (POST-only) "
                             "or a workspace file; plan shows the "
                             "effective look first"
                             + (f"; at most {cap} lines a card"
                                if cap else
                                "; line cap is unlimited"))}
        if action == "themes":
            rows = list_themes()
            if query:
                rows = [r for r in rows
                        if query in r["name"].lower()
                        or query in r["label"].lower()]
            page, meta = _cq_page(rows, limit, offset)
            return {**base, "themes": page, **meta}
        if action == "presets":
            rows = [{**r, "gradient": (list(r["gradient"])
                                       if r["gradient"] else None)}
                    for r in list_presets()]
            if query:
                rows = [r for r in rows
                        if query in r["name"].lower()
                        or query in str(r["label"]).lower()]
            page, meta = _cq_page(rows, limit, offset)
            return {**base, "presets": page, **meta}
        if action == "languages":
            try:
                from pygments.lexers import get_all_lexers
            except ImportError as exc:
                return _cq_err(f"code cards need Pygments "
                               f"(not installed: {exc})",
                               kind="unavailable", action=action)
            rows = [{"name": name, "aliases": list(aliases),
                     "filenames": list(filenames)}
                    for name, aliases, filenames, _mimes
                    in get_all_lexers()]
            rows.sort(key=lambda r: r["name"].lower())
            if query:
                rows = [r for r in rows
                        if query in r["name"].lower()
                        or any(query in a.lower()
                               for a in r["aliases"])]
            page, meta = _cq_page(rows, limit, offset)
            return {**base, "languages": page, **meta}
    except CodeCardError as exc:
        return _cq_err(str(exc), kind="unavailable", action=action)

    # plan / render: resolve the code exactly once.
    text = code.strip("\n")
    if file:
        src, err = _cq_confine(file, workspace, "file", action)
        if err is not None:
            return err
        assert src is not None
        if not src.is_file():
            return _cq_err(f"no such code file: {file}",
                           kind="not_found", action=action)
        try:
            text = src.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return _cq_err(f"cannot read code file {file}: {exc}",
                           action=action)
    if not text.strip():
        return _cq_err("codecard needs code= text or file= a "
                       "path holding the code", action=action)
    notes: list[str] = []
    effective_theme = theme or DEFAULT_THEME
    if effective_theme not in THEMES:
        notes.append(f"unknown theme {effective_theme!r} — "
                     f"rendered as {DEFAULT_THEME!r}")
        effective_theme = DEFAULT_THEME
    try:
        _lexer, lexer_name, _plain, lang_note = \
            resolve_language(language)
    except CodeCardError as exc:
        return _cq_err(str(exc), kind="unavailable", action=action)
    if lang_note:
        notes.append(lang_note)
    pspec = PRESETS[preset]
    knobs = {"theme": theme or None, "chrome": chrome,
             "watermark": watermark,
             "line_numbers": line_numbers, "font_size": font_size}
    effective = {"theme": effective_theme,
                 "chrome": True if chrome is None else chrome,
                 "watermark": (True if watermark is None
                               else watermark),
                 "line_numbers": (True if line_numbers is None
                                  else line_numbers),
                 "font_size": 15 if font_size is None else font_size}
    if preset != DEFAULT_PRESET:
        for knob, given in knobs.items():
            fixed = pspec[knob]
            if given is not None and given != fixed:
                notes.append(
                    f"preset {preset!r} fixes {knob} to "
                    f"{fixed!r}; your {knob}={given!r} was "
                    f"not used")
            effective[knob] = fixed
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    n_lines = len(normalised.rstrip("\n").split("\n"))
    from ..media.caps import max_code_lines
    cap = max_code_lines()
    if cap and n_lines > cap:
        return _cq_err(
            f"code card holds at most {cap} lines, got "
            f"{n_lines} — split the snippet or render it in "
            f"parts (NM_MEDIA_CODECARD_MAX_CODE_LINES; "
            f"0 = unlimited)", action=action)
    plan = {**base, "preset": preset, "language": lexer_name,
            "lexer": lexer_name, "lines": n_lines,
            "max_code_lines": cap, "effective": effective,
            "title": title, "notes": notes,
            "from_file": file or None}
    if action == "plan":
        return {**plan, "note": "nothing written — render "
                                "commits this exact look"}
    # render: out confined, default generated/codecards in the
    # workspace; the Studio organ writes PNG + document.
    if out:
        target, err = _cq_confine(out, workspace, "out", action)
        if err is not None:
            return err
        assert target is not None
        save_to = str(target)
        if out.endswith(("/", "\\")) or target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
    elif workspace is not None:
        out_dir = workspace / "generated" / "codecards"
        out_dir.mkdir(parents=True, exist_ok=True)
        save_to = str(out_dir)
    else:
        save_to = str(_out_dir(context))
    from ..media.imggen.studio import Studio
    try:
        result = Studio().code_card(
            text, language=language, theme=(theme or None),
            preset=preset, chrome=chrome, watermark=watermark,
            title=title, font_size=font_size,
            line_numbers=line_numbers, save_to=save_to)
    except CodeCardError as exc:
        kind = ("unavailable" if "Pygments" in str(exc)
                else "bad_input")
        return _cq_err(str(exc), kind=kind, action=action)
    except OSError as exc:
        return _cq_err(f"could not write code card: {exc}",
                       kind="upstream", action=action)
    return {**plan, **result, "ok": True,
            "notes": list(result.get("notes") or notes)}


def format_codecard_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Codecard: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        lines.append("Codecard actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(f"Themes: {', '.join(out.get('themes') or [])}"
                     f" (default {out.get('default_theme')})")
        lines.append(
            f"Presets: {', '.join(out.get('presets') or [])}"
            f" (default {out.get('default_preset')})")
        if out.get("font"):
            lines.append(f"Mono font: {out['font']}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "themes":
        lines.append("Codecard themes:")
        lines += [f"• {r['name']} — {r['label']} "
                  f"({r['background']} on {r['outer']})"
                  for r in out.get("themes") or []]
    elif action == "presets":
        lines.append("Codecard presets:")
        for r in out.get("presets") or []:
            lines.append(f"• {r['name']} — {r['label']}"
                         + (f" · theme {r['theme']}"
                            if r.get("theme") else
                            " · every knob honoured"))
    elif action == "languages":
        lines.append(f"Languages ({out.get('total')}):")
        lines += [f"• {r['name']}"
                  + (f" ({', '.join(r['aliases'][:3])})"
                     if r.get("aliases") else "")
                  for r in out.get("languages") or []]
    elif action == "plan":
        eff = out.get("effective") or {}
        lines.append(
            f"Plan: {out.get('lines')} line(s) of "
            f"{out.get('language')}, preset {out.get('preset')}, "
            f"theme {eff.get('theme')}, font "
            f"{eff.get('font_size')} — nothing written yet.")
        lines += [f"Note: {n}" for n in out.get("notes") or []]
    elif action == "render":
        paths = out.get("paths") or []
        lines.append(
            f"Code card rendered — {out.get('language')}, "
            f"theme {out.get('theme')}, preset "
            f"{out.get('preset')}, {out.get('lines')} line(s).")
        if paths:
            lines.append(str(paths[0]))
        if out.get("document"):
            lines.append(f"Editable document: {out['document']}")
        if out.get("render_hash"):
            lines.append(f"Render hash: {out['render_hash'][:16]}…")
        lines += [f"Note: {n}" for n in out.get("notes") or []]
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)
