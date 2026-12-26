"""The ``shows`` tool: Devon composes and schedules her own shows.

The shows organ (``nomorals.shows``) had a chat surface (``/show``)
and an autonomous 15-minute tick, but no brain tool — Devon could
not create, inspect or publish a show from plain language, and the
CLI verb ``nm show`` / brain tool ``show`` both drive a different
organ (the media mocap/rig show), so the name was taken twice over.
This tool is ``shows`` (plural, the organ's own name), action-
dispatched over the organ's store + composer + scheduler — the same
code the chat handler and the tick run, never a second copy.

Publishing stays owner-gated by design: the ``publish`` action
only publishes when the call passes ``approve=true`` (the owner's
explicit approval in that call); otherwise the episode stays a
draft and the reply says why. The publicface gate still refuses
content carrying private-data markers even with approval, and a
published episode is recorded in the publicface store so the
``/p/`` route actually serves it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["register", "run_shows", "show_store", "shows_home",
           "shows_query", "format_shows_query"]

_ACTIONS = (
    "list", "create", "show", "episode", "episodes", "rss",
    "publish", "delete", "remove", "tick", "schedule",
)

_EPISODE_FIELDS = (
    "id", "show_id", "title", "script_text", "duration_seconds",
    "word_count", "segments", "rss_item", "created_ts",
)


def shows_home(context: Any) -> Path | None:
    """The home path from a context, or None (in-memory store)."""
    settings = getattr(context, "settings", None) if context else None
    home = getattr(settings, "home_path", None) if settings else None
    return Path(home) if home else None


def show_store(context: Any) -> Any:
    """The ShowStore — durable under the home, in-memory without one."""
    from ..shows.store import ShowStore

    home = shows_home(context)
    if home is None:
        return ShowStore()
    return ShowStore(home / "data" / "shows.json")


def _publicface_store(context: Any) -> Any:
    # Wave 220: the same resolved-home seam as every other
    # publicface surface (context > NM_HOME > ~/.nomorals) — a
    # missing/blank home no longer records into a throwaway
    # in-memory store the /p/ route can never serve.
    from .publicface import publicface_store

    return publicface_store(context)


def _record_publicface_page(context: Any, page: Any) -> None:
    store = _publicface_store(context)
    existing = store.get_by_slug(page.slug)
    if existing is not None and existing.id != page.id:
        store.remove(existing.id)
    store.put(page)


def _discard_publicface_slug(context: Any, slug: str) -> None:
    store = _publicface_store(context)
    existing = store.get_by_slug(slug)
    if existing is not None:
        store.remove(existing.id)


def _resolve_show(store: Any, ref: str) -> Any:
    ref = (ref or "").strip()
    hit = store.get_show(ref)
    if hit is not None:
        return hit
    matches = [s for s in store.list_shows()
               if str(s.get("id", "")).startswith(ref)]
    return matches[0] if len(matches) == 1 else None


def _resolve_episode(store: Any, ref: str) -> Any:
    ref = (ref or "").strip()
    hit = store.get_episode(ref)
    if hit is not None:
        return hit
    matches = []
    for show in store.list_shows():
        matches.extend(
            ep for ep in store.list_episodes(str(show.get("id", "")))
            if str(ep.get("id", "")).startswith(ref))
    return matches[0] if len(matches) == 1 else None


def _parse_segments(text: str) -> tuple[list[dict[str, Any]], str]:
    """Chat's segment grammar: ``kind:text | ...`` (bare = script)."""
    segments: list[dict[str, Any]] = []
    for field in (text or "").split("|"):
        field = field.strip()
        if not field:
            continue
        kind, sep, value = field.partition(":")
        head = kind.strip()
        if sep and " " not in head and head not in (
                "script", "voice", "bed", "ad"):
            return [], f"unknown segment kind {head!r} — kinds: script, voice, bed, ad"
        if not sep:
            segments.append({"kind": "script", "text": field})
        elif head in ("script", "voice", "ad"):
            segments.append({"kind": head, "text": value.strip()})
        elif head == "bed":
            segments.append({"kind": "bed", "ref": value.strip()})
        else:
            segments.append({"kind": "script", "text": field})
    return segments, ""


def run_shows(context: Any, action: str = "list", target: str = "",
              title: str = "", text: str = "", approve: bool = False) -> str:
    """Run one shows action. The CLI and chat surfaces call this too."""
    from ..shows.composer import Episode, Show, compose_episode, publish_episode

    action = (action or "list").lower().strip()
    store = show_store(context)

    if action == "list":
        shows = store.list_shows()
        if not shows:
            return ("no shows yet — shows create <title> starts one "
                    "(schedule, voices and bed track ride the text).")
        lines = [f"shows ({len(shows)}):"]
        for show in shows:
            count = len(store.list_episodes(str(show.get("id", ""))))
            line = (f"  {show['id']}: {show['title']} "
                    f"({count} episode(s))")
            if show.get("schedule"):
                line += f" — {show['schedule']}"
            if show.get("sched_note"):
                line += f" — note: {show['sched_note']}"
            lines.append(line)
        return "\n".join(lines)

    if action == "create":
        name = (target or "").strip()
        if not name:
            return "shows create needs a title."
        fields = [f.strip() for f in (text or "").split("|")]
        schedule = fields[0] if fields else ""
        voices = ([v.strip() for v in fields[1].split(",") if v.strip()]
                  if len(fields) > 1 and fields[1] else [])
        bed_track = fields[2] if len(fields) > 2 else ""
        try:
            show = Show(title=name, schedule=schedule, voices=voices,
                        bed_track=bed_track)
        except ValueError as exc:
            return str(exc)
        stored = store.put_show(show.to_dict())
        return (f"show created: {stored['id']} — {stored['title']}"
                + (f" — {stored['schedule']}"
                   if stored.get("schedule") else ""))

    if action == "show":
        show = _resolve_show(store, target)
        if show is None:
            return (f"no show matching {target.strip()!r} — "
                    "shows list shows ids.")
        episodes = store.list_episodes(str(show.get("id", "")))
        lines = [f"{show['title']} — {show['id']}"]
        if show.get("schedule"):
            lines.append(f"  schedule: {show['schedule']}")
        if show.get("voices"):
            lines.append("  voices: " + ", ".join(show["voices"]))
        if show.get("bed_track"):
            lines.append(f"  bed track: {show['bed_track']}")
        if show.get("sched_last_slot"):
            lines.append("  last scheduled: "
                         + str(show["sched_last_slot"]))
        if show.get("sched_note"):
            lines.append("  schedule note: " + str(show["sched_note"]))
        if not episodes:
            lines.append("  no episodes yet.")
        else:
            lines.append(f"  episodes ({len(episodes)}):")
            for ep in episodes:
                line = (f"    {ep['id']}: {ep['title']} — "
                        f"{ep.get('word_count', 0)} words, "
                        f"~{ep.get('duration_seconds', 0)}s")
                if ep.get("published"):
                    line += " [published]"
                lines.append(line)
        return "\n".join(lines)

    if action == "episode":
        show = _resolve_show(store, target)
        if show is None:
            return (f"no show matching {target.strip()!r} — "
                    "shows list shows ids.")
        if not (title or "").strip():
            return "shows episode needs a title."
        segments, error = _parse_segments(text)
        if error:
            return error
        if not segments:
            return ("an episode needs at least one segment — "
                    "script text, or kind:text fields.")
        episode = compose_episode(Show(**show), segments, title=title)
        stored = store.put_episode(episode.to_dict())
        return (f"episode composed: {stored['id']} — {stored['title']} "
                f"({stored['word_count']} words, "
                f"~{stored['duration_seconds']}s, {show['title']})")

    if action == "episodes":
        show = _resolve_show(store, target)
        if show is None:
            return (f"no show matching {target.strip()!r} — "
                    "shows list shows ids.")
        episodes = store.list_episodes(str(show.get("id", "")))
        if not episodes:
            return f"no episodes for {show['title']} yet."
        lines = [f"episodes for {show['title']} ({len(episodes)}):"]
        for ep in episodes:
            line = (f"  {ep['id']}: {ep['title']} — "
                    f"{ep.get('word_count', 0)} words, "
                    f"~{ep.get('duration_seconds', 0)}s")
            if ep.get("published"):
                line += " [published]"
            lines.append(line)
        return "\n".join(lines)

    if action == "rss":
        episode = _resolve_episode(store, target)
        if episode is None:
            return (f"no episode matching {target.strip()!r} — "
                    "shows episodes <show_id> lists them.")
        return episode.get("rss_item") or "(no RSS item stored)"

    if action == "publish":
        episode = _resolve_episode(store, target)
        if episode is None:
            return (f"no episode matching {target.strip()!r} — "
                    "shows episodes <show_id> lists them.")
        if not approve:
            return (f"not published: {episode['title']} stays a draft — "
                    "publish needs the owner's explicit approval, "
                    "so pass approve=true to publish it.")
        kept = {k: episode[k] for k in _EPISODE_FIELDS if k in episode}
        result = publish_episode(Episode(**kept), owner_approved=True)
        store.set_episode_published(
            str(episode["id"]), published=result.published,
            link=(result.link.url_path
                  if result.link is not None else None))
        if not result.published:
            return f"left as draft: {episode['title']} — {result.reason}"
        _record_publicface_page(context, result.page)
        return (f"published: {episode['title']} — live at "
                f"{result.link.url_path}.")

    if action == "delete":
        show = _resolve_show(store, target)
        if show is None:
            return (f"no show matching {target.strip()!r} — "
                    "shows list shows ids.")
        for episode in store.list_episodes(str(show["id"])):
            _discard_publicface_slug(context, f"show-{episode['id']}")
        store.delete_show(str(show["id"]))
        return f"deleted show: {show['title']}"

    if action == "remove":
        episode = _resolve_episode(store, target)
        if episode is None:
            return (f"no episode matching {target.strip()!r} — "
                    "shows episodes <show_id> lists them.")
        _discard_publicface_slug(context, f"show-{episode['id']}")
        store.delete_episode(str(episode["id"]))
        return f"removed episode: {episode['title']}"

    if action == "schedule":
        from ..shows.scheduling import parse_schedule, schedule_error

        raw = (target or text or "").strip()
        if not raw:
            return ("schedule needs a schedule string — e.g. 'daily 06:00', "
                    "'weekly Mon 06:00' or 'every 6h'.")
        parsed = parse_schedule(raw)
        if parsed is None:
            return schedule_error(raw)
        if parsed.kind == "interval":
            return (f"schedule understood: every "
                    f"{parsed.interval_seconds}s.")
        if parsed.kind == "weekly":
            return (f"schedule understood: weekly, weekday "
                    f"{parsed.weekday}, {parsed.hour:02d}:{parsed.minute:02d}.")
        return (f"schedule understood: daily "
                f"{parsed.hour:02d}:{parsed.minute:02d}.")

    if action == "tick":
        from ..shows.scheduling import run_show_schedule_tick_once

        pulse = research = None
        try:
            from .autonomy import (
                _show_pulse_sections,
                _show_research_sections,
            )

            pulse = lambda: _show_pulse_sections(context)  # noqa: E731
            research = lambda: _show_research_sections(context)  # noqa: E731
        except Exception as exc:  # noqa: BLE001 - no readers, no material
            _log.debug("shows tick: no pulse/research readers: %s", exc)
        summary = run_show_schedule_tick_once(
            context=context, pulse=pulse, research=research)
        if not summary.get("ok"):
            return f"show schedule tick failed: {summary.get('error', '?')}"
        created = summary.get("created") or []
        skipped = summary.get("skipped") or []
        failed = summary.get("failed") or []
        lines = [f"show schedule tick: {summary.get('shows', 0)} show(s), "
                 f"{len(created)} episode(s) composed."]
        for episode_id in created:
            lines.append(f"  composed draft episode {episode_id}")
        for row in skipped:
            lines.append(f"  skipped {row.get('show')}: {row.get('reason')}")
        for row in failed:
            lines.append(f"  failed {row.get('show')}: {row.get('error')}")
        return "\n".join(lines)

    return (f"unknown shows action {action!r} — " + " | ".join(_ACTIONS))


_QUERY_ACTIONS = _ACTIONS + ("status", "home")


def _page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    total = len(rows)
    chunk = rows[offset:offset + limit]
    return {"rows": chunk, "count": len(chunk), "total": total,
            "has_more": offset + len(chunk) < total,
            "limit": limit, "offset": offset}


def shows_query(action: str = "list", *, target: str = "",
                title: str = "", text: str = "",
                approve: bool = False, limit: int = 10,
                offset: int = 0, context: Any = None,
                store: Any = None) -> dict[str, Any]:
    """Composed shows surface: structured paged reads over the same
    store, mutations delegated to ``run_shows`` so publish approval
    and publicface gates are exactly the chat/brain ones. Validation
    runs before any store touch; status/home touch nothing."""
    action = (action or "list").lower().strip()
    target, title, text = (target or "").strip(), (title or "").strip(), text or ""

    def bad(msg: str) -> dict[str, Any]:
        return {"ok": False, "action": action, "error_kind": "bad_input",
                "error": msg, "source": "Devon shows store"}

    if action not in _QUERY_ACTIONS:
        return bad(f"unknown shows action {action!r} — "
                   + " | ".join(_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        return bad("limit must be an integer 1-100")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return bad("offset must be a non-negative integer")
    if not isinstance(approve, bool):
        return bad("approve must be a boolean")
    if action in ("show", "episodes", "rss", "publish", "delete",
                  "remove", "create") and not target:
        return bad(f"shows {action} needs a target")
    if action == "episode":
        if not target or not title:
            return bad("shows episode needs a show target and a title")
        segments, error = _parse_segments(text)
        if error:
            return bad(error)
        if not segments:
            return bad("an episode needs at least one segment")
    if action == "schedule" and not (target or text.strip()):
        return bad("schedule needs a schedule string")

    base = {"ok": True, "action": action, "source": "Devon shows store"}
    if action in ("status", "home"):
        return {**base, "actions": list(_QUERY_ACTIONS),
                "segment_kinds": ["script", "voice", "bed", "ad"],
                "publish_gate": "owner approve=true in the call; "
                                "publicface private-data gate still applies",
                "tick": "15-minute autonomous tick composes drafts, "
                        "never publishes"}

    store = store if store is not None else show_store(context)

    def not_found(msg: str) -> dict[str, Any]:
        return {"ok": False, "action": action,
                "error_kind": "not_found", "error": msg,
                "source": "Devon shows store"}

    if action == "list":
        rows = [{**s, "episode_count": len(store.list_episodes(
            str(s.get("id", ""))))} for s in store.list_shows()]
        return {**base, "shows": _page(rows, limit, offset)}
    if action in ("show", "episodes"):
        show = _resolve_show(store, target)
        if show is None:
            return not_found(f"no show matching {target!r}")
        eps = store.list_episodes(str(show.get("id", "")))
        return {**base, "show": show,
                "episodes": _page(eps, limit, offset)}
    if action == "rss":
        ep = _resolve_episode(store, target)
        if ep is None:
            return not_found(f"no episode matching {target!r}")
        return {**base, "episode_id": ep.get("id"),
                "rss_item": ep.get("rss_item") or ""}

    # Mutations + schedule/tick: one organ path, text preserved,
    # outcome classified honestly (refused publish is not success).
    if store is not None and context is None:
        # Injected store (tests): run_shows would open its own, so
        # only schedule validation is store-free here.
        if action != "schedule":
            return bad("mutation needs a context (store injection is "
                       "read-only)")
    out_text = run_shows(context, action=action, target=target,
                         title=title, text=text, approve=approve)
    if out_text.startswith(("no show matching", "no episode matching")):
        return {**not_found(out_text), "text": out_text}
    if out_text.startswith(("not published:", "left as draft:")):
        return {"ok": False, "action": action, "error_kind": "refused",
                "error": out_text, "text": out_text,
                "source": "Devon shows store"}
    if out_text.startswith(("unknown shows action", "shows ",
                            "an episode needs", "unknown segment",
                            "schedule needs", "schedule not understood")):
        return {**bad(out_text), "text": out_text}
    if "tick failed" in out_text:
        return {"ok": False, "action": action, "error_kind": "upstream",
                "error": out_text, "text": out_text,
                "source": "Devon shows store"}
    return {**base, "text": out_text}


def format_shows_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return str(out.get("error") or "shows failed")
    action = out.get("action")
    if action in ("status", "home"):
        return ("Shows: " + " | ".join(out["actions"])
                + f"\nPublish: {out['publish_gate']}")
    if action == "list":
        page = out["shows"]
        if not page["total"]:
            return "no shows yet — create one with a title."
        lines = [f"shows ({page['count']} of {page['total']}):"]
        lines += [f"  {s['id']}: {s['title']} "
                  f"({s['episode_count']} episode(s))"
                  for s in page["rows"]]
        return "\n".join(lines)
    if action in ("show", "episodes"):
        page, show = out["episodes"], out["show"]
        lines = [f"{show['title']} — {show['id']} "
                 f"({page['count']} of {page['total']} episodes)"]
        lines += [f"  {e['id']}: {e['title']}"
                  + (" [published]" if e.get("published") else "")
                  for e in page["rows"]]
        return "\n".join(lines)
    if action == "rss":
        return out.get("rss_item") or "(no RSS item stored)"
    return str(out.get("text") or "")

def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "shows",
        description=(
            "Shows — podcast/radio programmes (the shows organ, not "
            "the media mocap show). Actions: list, create <title> "
            "(text carries 'schedule | voices,comma | bed_track'), "
            "show <id>, episode <show_id> (title + text segments "
            "'kind:text | ...', kinds script/voice/bed/ad), episodes "
            "<show_id>, rss <episode_id>, publish <episode_id> "
            "(needs approve=true — the owner's explicit approval; "
            "the publicface gate still refuses private-data markers), "
            "delete <show_id>, remove <episode_id>, schedule "
            "<'daily 06:00'|'weekly Mon 06:00'|'every 6h'> (check a "
            "schedule parses), tick (run the 15-minute schedule tick "
            "now — composes due episodes as drafts, never publishes)."
        ),
        capability="shows.manage",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "target": "str — show id, episode id, title, or schedule",
            "title": "str — episode title (episode action)",
            "text": "str — schedule/voices/bed (create) or segments (episode)",
            "approve": "bool — publish only when true (default false)",
        },
    )
    def shows(action: str = "list", target: str = "", title: str = "",
              text: str = "", approve: bool = False) -> str:
        return run_shows(context, action=action, target=target,
                         title=title, text=text, approve=approve)
    return None
