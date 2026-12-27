"""webnav — the non-visual DOM driver as a brain tool.

A thin surface over :mod:`nomorals.browser.dom_driver`: the unified
non-visual DOM / accessibility-tree driver (structured AX tree,
scroll-reveal, act by stable ref, structured extract, storage-state
round-trip). One tool, one ``action=`` verb family — the house shape
(``tools/system_profile.py``) — plus the shared multi-step runner
(:func:`webnav_run`) the ``nm browse webnav`` CLI verb and the
``/webnav`` chat command both drive, so one browser session serves a
whole navigate → read → click → fill → extract flow instead of one
fresh launch per step.

One call = one browser session. AX refs are stable per snapshot
only: a ref found by ``find`` in one call must not be reused in a
later call — take a fresh snapshot (or run the whole flow as one
``webnav_run`` / ``nm browse webnav`` / ``/webnav`` sequence, where
refs stay live). No login anywhere: the driver names login walls,
it never signs in, and no credentials exist in this flow.
"""
from __future__ import annotations

import contextlib
import shlex
from typing import Any

from ..browser.dom_driver import SYNC_ACTIONS, dom_driver_sync
from ..core.policy import Capability

__all__ = [
    "register",
    "webnav",
    "webnav_sync",
    "webnav_run",
    "parse_webnav_steps",
    "format_webnav_result",
    "WEBNAV_VERBS",
    "WEBNAV_ROLES",
]

#: Verbs the multi-step sequence language accepts (``nm browse webnav``
#: / ``/webnav``). Single-action tool calls use :data:`SYNC_ACTIONS`.
WEBNAV_VERBS = (
    "observe", "tree", "extract", "find", "click", "fill", "select",
    "check", "uncheck", "submit", "press", "hover", "scroll", "wait",
    "eval", "js", "back", "forward", "reload", "box", "point", "clicky",
    "ground", "snap", "clicky-a11y", "point-as", "points",
    "handoff", "release-point", "voice",
)

#: Roles ``find`` / ``click`` / ``fill`` recognise as a leading word,
#: so ``click link Learn more`` reads as role=link, name="Learn more".
WEBNAV_ROLES = (
    "link", "button", "textbox", "checkbox", "radio", "combobox",
    "listbox", "heading", "paragraph", "generic", "img", "list",
    "listitem", "navigation", "form", "searchbox", "slider",
    "spinbutton", "switch", "tab", "table", "cell", "row",
)

_EXTRACT_KINDS = ("tables", "headings", "links", "forms", "text")


def _proxy_dict(proxy: str | dict[str, Any] | None) -> dict[str, Any] | None:
    """A proxy URL string (or dict) -> the Playwright proxy dict."""
    if not proxy:
        return None
    if isinstance(proxy, dict):
        return proxy
    return {"server": str(proxy).strip()}


def webnav_sync(action: str = "observe", **kwargs: Any) -> dict[str, Any]:
    """One driver call, as a plain sync function that never raises.

    Thin over :func:`dom_driver_sync`: ``action`` is one of
    ``SYNC_ACTIONS``; ``url`` the page for navigate/goto/observe;
    ``target`` the ref / selector / text; ``value`` the fill / select
    value. ``proxy`` may be a URL string (``http://host:port``) or a
    Playwright proxy dict. Without ``tab=`` a fresh Playwright launch
    is made for the call and closed afterwards — so a ref from one
    call is dead in the next; use :func:`webnav_run` for flows.
    """
    proxy = _proxy_dict(kwargs.pop("proxy", None))
    return dom_driver_sync(
        action,
        url=str(kwargs.pop("url", "") or ""),
        target=str(kwargs.pop("target", "") or ""),
        value=str(kwargs.pop("value", "") or ""),
        ignore_https_errors=bool(kwargs.pop("ignore_https_errors", False)),
        proxy=proxy,
        **kwargs,
    )


def webnav(action: str = "observe", **kwargs: Any) -> dict[str, Any]:
    """The webnav family, as a plain function (sync)."""
    action = (action or "observe").strip().lower()
    if action not in SYNC_ACTIONS:
        raise ValueError(
            f"unknown webnav action {action!r}; "
            f"use one of {', '.join(sorted(SYNC_ACTIONS))}")
    return webnav_sync(action, **kwargs)


# -- multi-step sequence language -------------------------------------------

def _take_until_verb(words: list[str], start: int) -> tuple[list[str], int]:
    """Words from ``start`` up to (not incl.) the next step verb."""
    out: list[str] = []
    i = start
    while i < len(words) and words[i].lower() not in WEBNAV_VERBS:
        out.append(words[i])
        i += 1
    return out, i


def parse_webnav_steps(words: list[str]) -> list[dict[str, Any]]:
    """Parse a step word-list into ``[{action, ...}]``.

    Grammar (words after the URL)::

        observe | tree
        extract [tables|headings|links|forms|text]
        find [role] <name...>
        click <target...>            (ref, selector, text, or role + name)
        fill <target...> = <value...>    (``=`` separates target/value)
        select <target...> = <value...>
        check | uncheck <target...>
        submit [target...]
        press <key> [target...]
        hover <target...>
        scroll [up|down|top] [pixels]
        wait text <text...> | wait url <pattern> | wait <selector>
        eval | js <js...>
        back | forward | reload
        box <ref>
        point <ref> | clicky <ref>
        ground [role] <name...>     (exact a11y name, point only)
        clicky-a11y [role] <name...> (exact grounding + gated click)
        snap <x> <y>                (raw point -> a11y box, point only)
        point-as <agent> <ref>      (per-agent point + claim, no actuation)
        points                      (list live per-agent points/claims)
        handoff <from> <to> <ref>   (holder-only claim transfer)
        release-point <agent> <ref> (holder-only claim release)
        voice <utterance...>        (transcript -> point/click, last step;
                                     point actuates nothing, click gated)

    A bare word that is not a verb ends parsing with an ``unknown``
    step (the runner reports it instead of guessing).
    """
    steps: list[dict[str, Any]] = []
    i = 0
    while i < len(words):
        verb = words[i].lower()
        i += 1
        if verb in ("observe", "tree"):
            steps.append({"action": "observe"})
        elif verb == "extract":
            kind = "tables"
            if i < len(words) and words[i].lower() in _EXTRACT_KINDS:
                kind = words[i].lower()
                i += 1
            steps.append({"action": "extract", "kind": kind})
        elif verb == "find":
            rest, i = _take_until_verb(words, i)
            role, name = _split_role_name(rest)
            steps.append({"action": "find", "role": role, "name": name})
        elif verb in ("click", "hover", "check", "uncheck"):
            rest, i = _take_until_verb(words, i)
            role, name = _split_role_name(rest)
            steps.append({"action": verb, "role": role, "name": name,
                          "target": " ".join(rest)})
        elif verb in ("fill", "select"):
            rest, i = _take_until_verb(words, i)
            if "=" in rest:
                cut = rest.index("=")
                target_words, value_words = rest[:cut], rest[cut + 1:]
            else:
                target_words, value_words = rest, []
            role, name = _split_role_name(target_words)
            steps.append({"action": verb, "role": role, "name": name,
                          "target": " ".join(target_words),
                          "value": " ".join(value_words)})
        elif verb == "submit":
            rest, i = _take_until_verb(words, i)
            role, name = _split_role_name(rest)
            steps.append({"action": "submit", "role": role, "name": name,
                          "target": " ".join(rest)})
        elif verb == "press":
            key = words[i] if i < len(words) else ""
            i += 1 if i < len(words) else 0
            rest, i = _take_until_verb(words, i)
            steps.append({"action": "press", "key": key,
                          "target": " ".join(rest)})
        elif verb == "scroll":
            direction, pixels = "down", 600
            if i < len(words) and words[i].lower() in ("up", "down", "top"):
                direction = words[i].lower()
                i += 1
            if i < len(words) and words[i].isdigit():
                pixels = int(words[i])
                i += 1
            steps.append({"action": "scroll", "direction": direction,
                          "pixels": pixels})
        elif verb == "wait":
            if i < len(words) and words[i].lower() == "text":
                rest, i = _take_until_verb(words, i + 1)
                steps.append({"action": "wait_for", "text": " ".join(rest)})
            elif i < len(words) and words[i].lower() == "url":
                rest, i = _take_until_verb(words, i + 1)
                steps.append({"action": "wait_for",
                              "url_pattern": " ".join(rest)})
            else:
                rest, i = _take_until_verb(words, i)
                steps.append({"action": "wait_for",
                              "target": " ".join(rest)})
        elif verb in ("eval", "js"):
            rest, i = _take_until_verb(words, i)
            steps.append({"action": "evaluate", "js": " ".join(rest)})
        elif verb in ("back", "forward", "reload"):
            steps.append({"action": verb})
        elif verb in ("box", "point", "clicky"):
            ref = words[i] if i < len(words) else ""
            i += 1 if i < len(words) else 0
            action = "clicky_click" if verb == "clicky" else verb
            steps.append({"action": action, "target": ref})
        elif verb in ("ground", "clicky-a11y"):
            rest, i = _take_until_verb(words, i)
            role, name = _split_role_name(rest)
            action = "ground" if verb == "ground" else "clicky_a11y"
            steps.append({"action": action, "role": role, "name": name})
        elif verb == "point-as":
            agent = words[i] if i < len(words) else ""
            ref = words[i + 1] if i + 1 < len(words) else ""
            i += min(2, len(words) - i)
            steps.append({"action": "point_as", "agent": agent,
                          "target": ref})
        elif verb == "points":
            steps.append({"action": "points"})
        elif verb in ("handoff", "release-point"):
            rest = words[i:i + 3]
            i += len(rest)
            if verb == "handoff":
                steps.append({"action": "handoff",
                              "agent": rest[0] if rest else "",
                              "to_agent": rest[1] if len(rest) > 1 else "",
                              "target": rest[2] if len(rest) > 2 else ""})
            else:
                steps.append({"action": "release_point",
                              "agent": rest[0] if rest else "",
                              "target": rest[1] if len(rest) > 1 else ""})
                i -= 1 if len(rest) == 3 else 0
        elif verb == "voice":
            # Utterance itself contains point/click words, so it takes
            # the rest of the sequence (documented last step).
            steps.append({"action": "voice",
                          "utterance": " ".join(words[i:])})
            i = len(words)
        elif verb == "snap":
            coords = words[i:i + 2]
            i += len(coords)
            try:
                x, y = float(coords[0]), float(coords[1])
            except (IndexError, ValueError):
                steps.append({"action": "unknown", "verb": verb,
                              "error": "snap needs numeric <x> <y>"})
                break
            steps.append({"action": "snap", "x": x, "y": y})
        else:
            steps.append({"action": "unknown", "verb": verb,
                          "error": f"unknown webnav step {verb!r} "
                                   f"(want one of {', '.join(WEBNAV_VERBS)})"})
            break
    return steps


def _split_role_name(rest: list[str]) -> tuple[str, str]:
    """``[role] name...`` -> (role, name); role only when recognised."""
    if rest and rest[0].lower() in WEBNAV_ROLES:
        return rest[0].lower(), " ".join(rest[1:])
    return "", " ".join(rest)


def split_webnav_tail(tail: str) -> list[str]:
    """Split a chat tail the way a shell would (quotes keep spaces)."""
    try:
        return shlex.split(tail or "")
    except ValueError:
        return (tail or "").split()


# -- the shared runner -------------------------------------------------------

def _resolve_target(driver: Any, step: dict[str, Any]) -> str:
    """A step's target -> the string the driver acts on.

    ``role`` + ``name`` resolves through ``find`` to a live ref in
    this session; anything else (ref, selector, text, field name)
    passes straight to the driver, which resolves it itself.
    """
    role = str(step.get("role") or "")
    name = str(step.get("name") or "")
    if role or name:
        found = driver.find(role, name)
        if found is None:
            label = f"{role} '{name}'" if role and name else name or role
            raise ValueError(f"no {label} on this page")
        return str(found.get("ref") or "")
    return str(step.get("target") or "")


def webnav_run(url: str, steps: list[dict[str, Any]] | None = None, *,
               proxy: str | dict[str, Any] | None = None,
               ignore_https_errors: bool = False,
               timeout_ms: int = 30000) -> dict[str, Any]:
    """Run a whole flow in one browser session; never raises.

    Navigates to ``url`` once, then executes ``steps`` in order
    (``parse_webnav_steps`` shape). Returns ``{"ok", "url", "title",
    "steps": [{step, ok, ...}], "text"}`` — ``text`` is the plain-text
    rendering for chat / CLI. A failed step stops the run; the steps
    before it keep their results. No login anywhere.
    """
    from ..browser.dom_driver import DomDriver, DomDriverError

    steps = list(steps or [{"action": "observe"}])
    done: list[dict[str, Any]] = []
    point_claims: Any = None
    pointed_by_ref: dict[str, dict[str, Any]] = {}
    last_pointed: dict[str, Any] | None = None
    driver: Any = None
    try:
        driver = DomDriver(
            launch=True,
            proxy=_proxy_dict(proxy),
            ignore_https_errors=bool(ignore_https_errors),
        )
        driver.goto(url, timeout_ms=timeout_ms)
        for step in steps:
            action = str(step.get("action") or "").lower()
            try:
                if action == "observe":
                    out = driver.observe()
                    out = {"ok": True, "source": out.get("source"),
                           "url": driver.url, "title": driver.title,
                           "node_count": out.get("node_count"),
                           "actionable_count": out.get("actionable_count"),
                           "wall": out.get("wall") or "",
                           "text": out.get("text") or ""}
                elif action == "extract":
                    out = driver.extract(str(step.get("kind") or "tables"))
                elif action == "find":
                    found = driver.find(str(step.get("role") or ""),
                                        str(step.get("name") or ""))
                    out = {"ok": True, "found": found}
                elif action in ("click", "hover", "check", "uncheck"):
                    target = _resolve_target(driver, step)
                    method = getattr(driver, action)
                    out = method(target)
                elif action in ("fill", "select"):
                    target = _resolve_target(driver, step)
                    out = getattr(driver, action)(
                        target, str(step.get("value") or ""))
                elif action == "submit":
                    target = ""
                    if step.get("role") or step.get("name") or step.get("target"):
                        target = _resolve_target(driver, step)
                    out = driver.submit(target)
                elif action == "press":
                    out = driver.press(str(step.get("key") or ""),
                                       str(step.get("target") or ""))
                elif action == "scroll":
                    out = driver.scroll(str(step.get("direction") or "down"),
                                        int(step.get("pixels") or 600))
                elif action == "wait_for":
                    # A URL that already matches needs no wait: Playwright's
                    # wait_for_url only fires on a *new* navigation, so
                    # waiting after the click already landed would time
                    # out even though the run is exactly where it should be.
                    pattern = str(step.get("url_pattern") or "")
                    if pattern and pattern.strip("*") in (driver.url or ""):
                        out = {"ok": True, "url_pattern": pattern,
                               "url": driver.url, "already": True}
                    else:
                        out = driver.wait_for(
                            str(step.get("target") or ""),
                            text=str(step.get("text") or ""),
                            state=str(step.get("state") or "visible"),
                            url_pattern=pattern,
                            timeout_ms=timeout_ms)
                elif action == "evaluate":
                    out = {"ok": True,
                           "value": driver.evaluate(str(step.get("js") or ""))}
                elif action in ("back", "forward", "reload"):
                    out = getattr(driver, action)()
                elif action == "box":
                    out = {"ok": True,
                           **driver.box_for_ref(str(step.get("target") or ""))}
                elif action in ("points", "handoff", "release_point"):
                    from ..browser.dom_clicky import PointClaims
                    if point_claims is None:
                        point_claims = PointClaims()
                    if action == "points":
                        out = point_claims.list()
                    elif action == "handoff":
                        out = point_claims.handoff(
                            step.get("agent"), step.get("to_agent"),
                            step.get("target"))
                    else:
                        out = point_claims.release(
                            step.get("agent"), step.get("target"))
                elif action in ("point", "point_as", "clicky_click",
                                "ground", "snap", "clicky_a11y", "voice"):
                    from ..browser.dom_clicky import (
                        PointClaims, click_a11y_gated, click_ref_gated,
                        execute_voice_command, point_at_a11y,
                        point_at_ref, point_at_ref_as,
                        snap_point_to_a11y)
                    page = driver._raw_page()
                    vp = getattr(page, "viewport_size", None)
                    if action == "point":
                        out = point_at_ref(
                            driver, str(step.get("target") or ""),
                            viewport=vp)
                    elif action == "point_as":
                        if point_claims is None:
                            point_claims = PointClaims()
                        out = point_at_ref_as(
                            driver, str(step.get("target") or ""),
                            step.get("agent"), point_claims,
                            viewport=vp)
                    elif action == "ground":
                        out = point_at_a11y(
                            driver, str(step.get("name") or ""),
                            role=str(step.get("role") or ""), viewport=vp)
                    elif action == "snap":
                        out = snap_point_to_a11y(
                            driver, step.get("x"), step.get("y"),
                            viewport=vp)
                    elif action == "voice":
                        out = execute_voice_command(
                            driver, str(step.get("utterance") or ""),
                            viewport=vp, pointed=last_pointed)
                    elif action == "clicky_a11y":
                        out = click_a11y_gated(
                            driver, str(step.get("name") or ""),
                            role=str(step.get("role") or ""), viewport=vp,
                            pointed_layout=(last_pointed or {}).get(
                                "layout"))
                    else:
                        prior = pointed_by_ref.get(
                            str(step.get("target") or ""), {})
                        out = click_ref_gated(
                            driver, str(step.get("target") or ""),
                            viewport=vp,
                            pointed_box=prior.get("box"),
                            pointed_identity=prior.get("identity"),
                            pointed_layout=prior.get("layout"))
                    # A point/ground/snap/voice-point in this session
                    # carries its box/identity/layout into the next
                    # click verb for the same ref — that is what
                    # makes identity/layout enforcement real in a
                    # multi-step flow instead of capture-only.
                    if out.get("ok") and out.get("ref") and out.get("box"):
                        pointed_by_ref[str(out["ref"])] = out
                        last_pointed = out
                else:
                    out = {"ok": False, "code": "unsupported",
                           "error": str(step.get("error") or
                                        f"unknown step {action!r}")}
                # A click / submit that navigates leaves the next page
                # still settling: the AX tree reads as a single root
                # until the load finishes (found live on iana.org:
                # 1 node immediately, 199 after network idle). Settle
                # best-effort, then re-observe: the re-observe is what
                # refreshes driver.url/title from the live page — a
                # submit whose POST is still committing otherwise
                # leaves the header on the old URL (seen live on
                # httpbin: submit ok, header still /forms/post).
                if action in ("click", "submit", "clicky_click", "clicky_a11y", "voice") and out.get("ok") and out.get("actuated"):
                    with contextlib.suppress(Exception):
                        driver.wait_for_network_idle(timeout_ms=10000)
                    with contextlib.suppress(Exception):
                        driver.observe()
                done.append({"step": step, "ok": bool(out.get("ok")),
                             **{k: v for k, v in out.items() if k != "ok"}})
                if not out.get("ok"):
                    result = {"ok": False, "url": driver.url,
                              "title": driver.title, "steps": done,
                              "error": str(out.get("error") or action)}
                    result["text"] = format_webnav_result(result)
                    return result
            except (DomDriverError, ValueError) as exc:
                code = getattr(exc, "code", "action_failed")
                done.append({"step": step, "ok": False, "code": code,
                             "error": str(exc)})
                result = {"ok": False, "url": driver.url,
                          "title": driver.title, "steps": done,
                          "code": code, "error": str(exc)}
                result["text"] = format_webnav_result(result)
                return result
        result = {"ok": True, "url": driver.url, "title": driver.title,
                  "steps": done}
        result["text"] = format_webnav_result(result)
        return result
    except Exception as exc:  # noqa: BLE001 - runner never raises
        result = {"ok": False, "url": url, "title": "",
                  "steps": done,
                  "code": getattr(exc, "code", "action_failed"),
                  "error": f"{type(exc).__name__}: {exc}"}
        result["text"] = format_webnav_result(result)
        return result
    finally:
        if driver is not None:
            with contextlib.suppress(Exception):
                driver.close()


def _step_text(entry: dict[str, Any]) -> str:
    """One executed step -> one plain-text line (or block)."""
    step = entry.get("step") or {}
    action = str(step.get("action") or "")
    if not entry.get("ok"):
        return (f"  ✗ {action}: "
                f"{entry.get('error') or entry.get('code') or 'failed'}")
    if action == "observe":
        text = str(entry.get("text") or "")
        head = (f"  ✓ observe: {entry.get('node_count')} nodes, "
                f"{entry.get('actionable_count')} actionable "
                f"(source {entry.get('source')})")
        if entry.get("wall"):
            head += f" — wall: {entry['wall']}"
        return head + ("\n" + text if text else "")
    if action == "extract":
        items = entry.get("items")
        if isinstance(items, list):
            lines = [f"  ✓ extract {entry.get('kind')}: "
                     f"{entry.get('count', len(items))} item(s)"]
            for item in items[:10]:
                lines.append(f"    - {item}")
            if len(items) > 10:
                lines.append(f"    … +{len(items) - 10} more")
            return "\n".join(lines)
        text = str(entry.get("text") or "")
        return f"  ✓ extract {entry.get('kind')}:\n{text[:4000]}"
    if action == "find":
        found = entry.get("found")
        if not found:
            return (f"  ✗ find: no "
                    f"{step.get('role') + ' ' if step.get('role') else ''}"
                    f"'{step.get('name')}' on this page")
        return (f"  ✓ find: {found.get('role')} "
                f"'{found.get('name')}' [{found.get('ref')}]")
    if action in ("point", "point_as", "ground", "snap"):
        who = f" {entry['agent']}" if entry.get("agent") else ""
        return (f"  ✓ {action}{who} {entry.get('point_tag', '')} "
                f"{entry.get('rect_tag', '')}").rstrip()
    if action == "points":
        pts = entry.get("points") or []
        listing = ", ".join(f"{pt.get('agent')}->{pt.get('ref')}"
                            for pt in pts) or "none"
        return f"  ✓ points: {listing}"
    if action in ("handoff", "release_point"):
        return (f"  ✓ {action} {entry.get('agent', '')} "
                f"{entry.get('ref') or entry.get('released', '')}").rstrip()
    if action == "voice":
        voice = entry.get("voice") or {}
        if entry.get("actuated"):
            return (f"  ✓ voice {voice.get('intent')} clicky "
                    f"{entry.get('x')},{entry.get('y')} "
                    f"verified={entry.get('verified')}").rstrip()
        return (f"  ✓ voice {voice.get('intent')} "
                f"{entry.get('point_tag', '')}").rstrip()
    if action in ("clicky_click", "clicky_a11y"):
        return (f"  ✓ clicky {entry.get('x')},{entry.get('y')} "
                f"verified={entry.get('verified')} "
                f"{entry.get('verification', '')}").rstrip()
    if action in ("click", "hover", "check", "uncheck", "fill", "select",
                  "submit", "press", "scroll", "wait_for", "back",
                  "forward", "reload", "evaluate", "box"):
        detail = ""
        if action == "fill":
            detail = f" verified={entry.get('verified')}"
        if action == "evaluate":
            detail = f" = {entry.get('value')!r}"
        if action == "box":
            detail = (f" x={entry.get('x')} y={entry.get('y')} "
                      f"w={entry.get('width')} h={entry.get('height')}")
        target = step.get("target") or step.get("name") or ""
        return f"  ✓ {action} {target}{detail}".rstrip()
    return f"  ✓ {action}"


def format_webnav_result(result: dict[str, Any]) -> str:
    """A webnav_run / webnav_sync result -> plain text for chat / CLI."""
    lines = [f"webnav: {result.get('url') or ''}"]
    title = str(result.get("title") or "")
    if title:
        lines[0] += f" — {title}"
    if not result.get("ok"):
        lines.append(f"failed: {result.get('error') or result.get('code')}")
        for entry in result.get("steps") or []:
            if entry.get("ok"):
                continue
            lines.append(_step_text(entry))
        return "\n".join(lines)
    for entry in result.get("steps") or []:
        lines.append(_step_text(entry))
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the webnav family to a registry."""
    @registry.register(
        "webnav",
        description=(
            "Non-visual web navigation — the DomDriver over a real "
            "headless Chromium: read a page as a structured "
            "accessibility tree (observe), find a control by role / "
            "name, click / fill / select / check / submit / press / "
            "hover / scroll by stable ref, selector or text, wait for "
            "a selector / text / URL, run JS, extract structured "
            "tables / headings / links / forms / text, and read a "
            "control's viewport box, point at it ([POINT]/[RECT] overlay, no actuation), ground it by exact accessible name (ground, ambiguous refused) or snap a raw point to its a11y box (snap), or gated pixel-click it (clicky_click / clicky_a11y: fresh box, bounds/wall refusals, re-observe verification). One "
            "call = one fresh browser session, so refs from one call "
            "are dead in the next — use `nm browse webnav` or "
            "`/webnav` for multi-step flows in one session. No login "
            "anywhere; login / challenge walls are named, never "
            "crossed. (/webnav chat and `nm browse webnav` drive the "
            "same driver.)"
        ),
        capability=Capability.NET_BROWSER,
        parameters={
            "action": "str — observe|navigate|goto|click|fill|select|check|uncheck|submit|press|hover|scroll|wait_for|evaluate|back|forward|reload|box|point|clicky_click|ground|snap|clicky_a11y|extract|find|save_state|load_state|seed_estate (default observe)",
            "url": "str — the page for navigate/goto/observe",
            "target": "str — ref (ref:…), CSS selector, link text or field name",
            "value": "str — fill / select value",
            "key": "str — press: the key (Enter, Tab, Escape, …)",
            "kind": "str — extract: tables|headings|links|forms|text (default tables)",
            "role": "str — find: the ARIA role (link, button, textbox, …)",
            "name": "str — find: (substring of) the accessible name; ground/clicky_a11y: exact accessible name",
            "x": "float — snap: raw point x (viewport pixels)",
            "y": "float — snap: raw point y (viewport pixels)",
            "js": "str — evaluate: JavaScript to run in the page",
            "text": "str — wait_for: text to wait for",
            "state": "str — wait_for: visible|hidden|attached|detached (default visible)",
            "timeout_ms": "int — wait / navigation timeout in ms (default 10000)",
            "scroll_reveal": "bool — observe: scroll to reveal off-screen controls first",
            "proxy": "str — proxy URL, e.g. http://127.0.0.1:18080 (or a Playwright proxy dict)",
            "ignore_https_errors": "bool — ignore TLS errors (sandbox MITM only)",
        },
    )
    def webnav_tool(action: str = "observe",
                    url: str = "",
                    target: str = "",
                    value: str = "",
                    key: str = "",
                    kind: str = "tables",
                    role: str = "",
                    name: str = "",
                    js: str = "",
                    text: str = "",
                    state: str = "visible",
                    timeout_ms: int = 10000,
                    scroll_reveal: bool = False,
                    x: float = 0.0,
                    y: float = 0.0,
                    proxy: str = "",
                    ignore_https_errors: bool = False) -> dict[str, Any]:
        return webnav_sync(
            action, url=url, target=target, value=value, key=key,
            kind=kind, role=role, name=name, js=js, text=text,
            state=state, timeout_ms=timeout_ms,
            scroll_reveal=scroll_reveal, x=x, y=y, proxy=proxy or None,
            ignore_https_errors=ignore_https_errors)
