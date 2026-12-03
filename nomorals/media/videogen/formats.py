"""Video formats as reusable Devon commands.

A format is a parameterized scene composition: the owner invokes
``/map-route``, ``/headline`` or ``/teardown`` (or ``nm video code …``)
and the format builds the scene spec, which the code backend renders —
the Anthropic code-video pattern from the owner's 2026-10-31 link
(prayag_sonar): a format is a reusable slash command over code-defined
video, no video model. Formats live as presets over the style-agnostic
explainer scene engine (the 2026-10-09 architecture principle); the
engine stays style-agnostic, the format carries the composition.

First three (the demo's pattern):

- ``map-route`` — a route draws itself: stops become nodes, legs become
  edges, each revealed in turn.
- ``headline`` — a newspaper push-in: the headline line is boxed and
  highlighted, sub-lines follow.
- ``teardown`` — an exploded parts diagram: numbered parts appear in
  assembly order.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .capabilities import VideogenError

__all__ = ["FORMATS", "list_formats", "build_format", "build_html_format",
           "render_format"]


# ---------------------------------------------------------------------------
# builders — params in, explainer design dict out
# ---------------------------------------------------------------------------

def _parse_stops(route: str, stops: Any) -> list[str]:
    """Stops from an explicit list, or by parsing a route string."""
    if stops is not None:
        if isinstance(stops, str):
            stops = [s.strip() for s in stops.split(",")]
        if not isinstance(stops, (list, tuple)) or not stops:
            raise VideogenError(
                "map-route needs 'stops' as a non-empty list of place "
                "names, or a 'route' like 'Lagos to Abuja'")
        names = [str(s).strip() for s in stops if str(s).strip()]
        if len(names) < 2:
            raise VideogenError(
                "map-route needs at least two stops — got "
                f"{names!r}")
        return names
    text = (route or "").strip()
    if not text:
        raise VideogenError(
            "map-route needs a 'route' ('Lagos to Abuja') or 'stops' "
            "(['Lagos', 'Ibadan', 'Abuja'])")
    import re

    via = re.split(r"\s+via\s+", text, flags=re.IGNORECASE)
    if len(via) == 2:
        head = [p.strip() for p in
                re.split(r"\s+to\s+|\s*->\s*", via[0],
                         flags=re.IGNORECASE) if p.strip()]
        mids = [p.strip() for p in via[1].split(",") if p.strip()]
        if len(head) == 2 and mids:
            return [head[0], *mids, head[1]]
    parts = [p.strip() for p in
             re.split(r"\s+to\s+|\s*->\s*|,", text, flags=re.IGNORECASE)
             if p.strip()]
    if len(parts) < 2:
        raise VideogenError(
            f"map-route could not read two stops from {text!r} — try "
            "'Lagos to Abuja' or 'Lagos, Ibadan, Abuja'")
    return parts


def _build_map_route(*, route: str = "", stops: Any = None
                     ) -> dict[str, Any]:
    names = _parse_stops(route, stops)
    n = len(names)
    nodes = [{"id": f"stop{i}", "label": name,
              "x": 0.1 + 0.8 * (i / (n - 1)) if n > 1 else 0.5,
              "y": 0.5, "shape": "circle", "step": i}
             for i, name in enumerate(names)]
    edges = [{"from": f"stop{i}", "to": f"stop{i + 1}",
              "label": f"{names[i]} → {names[i + 1]}", "step": i + 1}
             for i in range(n - 1)]
    return {"engine": "diagram", "kind": "diagram",
            "title": " → ".join(names),
            "nodes": nodes, "edges": edges}


def _movie_inputs(*, title: str = "", script: str = ""
                  ) -> tuple[str, list[dict[str, Any]],
                             list[dict[str, Any]]]:
    """A movie's inputs: (title, cast, scenes) — one park scene from
    chat, the camera wide for the full scene. Multi-scene movies with
    camera keys are the library surface — the scenes list goes to the
    director directly."""
    from .movie_scenes import movie_characters_for, parse_movie_script

    name = (title or "").strip()
    text = (script or "").strip()
    if not name:
        raise VideogenError(
            "movie needs a title: /movie <title>: Name: <line> | "
            "Name: <line> …")
    if not text:
        raise VideogenError(
            "movie needs dialogue: /movie <title>: Name: <line> | "
            "Name: <line> …")
    try:
        lines = parse_movie_script(text)
    except ValueError as exc:
        raise VideogenError(f"movie script: {exc}") from exc
    if not lines:
        raise VideogenError(
            "movie needs at least one dialogue line: /movie <title>: "
            "Name: <line> | Name: <line> …")
    speakers = list(dict.fromkeys(str(line["speaker"]) for line in lines))
    cast = movie_characters_for(speakers)
    return name, cast, [{"set": "park", "lines": lines, "camera": []}]


def _build_movie(*, title: str = "", script: str = ""
                 ) -> dict[str, Any]:
    """Movie from a script: title + ``Name: <line> | Name: <line> …``.

    A movie is HTML-inherent — it has no design form, so this builder
    returns the HTML scene itself (``movie_html``) whichever funnel
    calls it. The scene builder validates the script and computes the
    duration from the dialogue, so a movie's duration is never the
    caller's guess.
    """
    from .movie_scenes import movie_html

    name, cast, scenes = _movie_inputs(title=title, script=script)
    return movie_html(name, cast, scenes)


def _build_headline(*, headline: str = "", lines: Any = None,
                    highlight: int = 0) -> dict[str, Any]:
    head = (headline or "").strip()
    if not head:
        raise VideogenError(
            "headline needs a non-empty 'headline' text")
    if lines is None:
        extra: list[str] = []
    elif isinstance(lines, str):
        extra = [s.strip() for s in lines.split("|") if s.strip()]
    else:
        extra = [str(s).strip() for s in lines if str(s).strip()]
    texts = [head, *extra]
    try:
        hl = int(highlight)
    except (TypeError, ValueError):
        hl = 0
    if not 0 <= hl < len(texts):
        hl = 0
    return {"engine": "equation", "kind": "equation", "title": head,
            "lines": [{"text": t, "box": i == hl}
                      for i, t in enumerate(texts)]}


def _build_teardown(*, thing: str = "", parts: Any = None
                    ) -> dict[str, Any]:
    name = (thing or "").strip()
    if not name:
        raise VideogenError("teardown needs a non-empty 'thing' to take "
                            "apart, e.g. 'keyboard'")
    if isinstance(parts, str):
        items = [s.strip() for s in parts.split(",") if s.strip()]
    elif isinstance(parts, (list, tuple)):
        items = [str(p).strip() for p in parts if str(p).strip()]
    else:
        items = []
    if not items:
        raise VideogenError(
            f"teardown needs 'parts' — a non-empty list of part names "
            f"for {name!r}, e.g. ['keycap', 'switch', 'plate', 'case']")
    import math

    cols = max(1, math.ceil(math.sqrt(len(items))))
    rows = math.ceil(len(items) / cols)
    nodes = []
    for i, part in enumerate(items):
        col, row = i % cols, i // cols
        nodes.append({"id": f"part{i}", "label": f"{i + 1}. {part}",
                      "x": (col + 0.5) / cols, "y": (row + 0.5) / rows,
                      "shape": "box", "step": i})
    edges = [{"from": f"part{i}", "to": f"part{i + 1}", "label": "",
              "step": i + 1} for i in range(len(items) - 1)]
    return {"engine": "diagram", "kind": "diagram",
            "title": f"{name} — teardown",
            "nodes": nodes, "edges": edges}


FORMATS: dict[str, dict[str, Any]] = {
    "map-route": {
        "description": ("A route draws itself: stops become nodes, legs "
                        "become edges, each revealed in turn."),
        "params": ["route ('A to B') or stops (['A', 'B', …])"],
        "build": _build_map_route,
    },
    "headline": {
        "description": ("A newspaper push-in: the headline line is boxed "
                        "and highlighted, sub-lines follow."),
        "params": ["headline (required)", "lines (sub-lines)",
                   "highlight (line index, default 0)"],
        "build": _build_headline,
    },
    "teardown": {
        "description": ("An exploded parts diagram: numbered parts appear "
                        "in assembly order."),
        "params": ["thing (required)", "parts (non-empty list)"],
        "build": _build_teardown,
    },
    "movie": {
        "description": ("Two characters act out a script: SVG people on "
                        "drawn sets, camera moves, dialogue spoken aloud. "
                        "No video model — the movie is HTML/SVG/CSS."),
        "params": ["title (required)",
                   "script (required: 'Name: <line> | Name: <line> …')"],
        "build": _build_movie,
    },
}


# ---------------------------------------------------------------------------
# public surface
# ---------------------------------------------------------------------------

def list_formats() -> list[dict[str, Any]]:
    """Every registered format: ``{name, description, params}``."""
    return [{"name": name,
             "description": entry["description"],
             "params": list(entry["params"])}
            for name, entry in FORMATS.items()]


def build_format(name: str, **params: Any) -> dict[str, Any]:
    """Build a format's scene spec from its parameters.

    Raises :class:`VideogenError` naming the known formats for an
    unknown name, or naming the missing parameter for a bad call.
    """
    entry = FORMATS.get((name or "").strip().lower())
    if entry is None:
        known = ", ".join(FORMATS)
        raise VideogenError(
            f"unknown video format {name!r} — known formats: {known}")
    build: Callable[..., dict[str, Any]] = entry["build"]
    try:
        return build(**params)
    except VideogenError:
        raise
    except TypeError as exc:
        raise VideogenError(
            f"format {name!r}: bad parameters: {exc}") from exc


def build_html_format(name: str, **params: Any) -> dict[str, Any]:
    """Build a format's scene as a real HTML page (not a design dict).

    The same composition the design builders produce, painted as HTML
    (:mod:`nomorals.media.videogen.html_scenes`) — a real page whose
    every pixel is a pure function of ``t`` via ``window.__devon_seek``.
    Raises the same :class:`VideogenError` for an unknown format or
    missing parameters as :func:`build_format`.
    """
    from .html_scenes import headline_html, map_route_html, teardown_html

    fmt = (name or "").strip().lower()
    if fmt not in FORMATS:
        known = ", ".join(FORMATS)
        raise VideogenError(
            f"unknown video format {name!r} — known formats: {known}")
    try:
        if fmt == "movie":
            # A movie is HTML-inherent: the builder returns the HTML
            # scene itself, so there is no design form to fall back to.
            return _build_movie(title=params.get("title", ""),
                                script=params.get("script", ""))
        if fmt == "map-route":
            names = _parse_stops(params.get("route", ""),
                                 params.get("stops"))
            return map_route_html(names)
        if fmt == "headline":
            head = (params.get("headline") or "").strip()
            if not head:
                raise VideogenError(
                    "headline needs a non-empty 'headline' text")
            try:
                hl = int(params.get("highlight", 0))
            except (TypeError, ValueError):
                hl = 0
            return headline_html(head, lines=params.get("lines"),
                                highlight=hl)
        thing = (params.get("thing") or "").strip()
        if not thing:
            raise VideogenError(
                "teardown needs a non-empty 'thing' to take apart, "
                "e.g. 'keyboard'")
        parts = params.get("parts")
        if isinstance(parts, str):
            items = [s.strip() for s in parts.split(",") if s.strip()]
        elif isinstance(parts, (list, tuple)):
            items = [str(p).strip() for p in parts if str(p).strip()]
        else:
            items = []
        if not items:
            raise VideogenError(
                f"teardown needs 'parts' — a non-empty list of part "
                f"names for {thing!r}, e.g. ['keycap', 'switch', "
                f"'plate', 'case']")
        return teardown_html(thing, items)
    except VideogenError:
        raise
    except TypeError as exc:
        raise VideogenError(
            f"format {name!r}: bad parameters: {exc}") from exc


def render_format(name: str, *, duration_s: float = 5.0,
                  fps: float | None = None,
                  size: tuple[int, int] | None = None,
                  out: str | None = None, narrate: bool = True,
                  captions: bool = True, html: bool = False,
                  **params: Any):
    """Build a format's scene and render it on the code backend.

    Returns the :class:`VideoResult` — a real MP4, engine ``"code"``,
    narrated by default (the format's script spoken through the TTS
    ladder) with word captions burned in by default;
    ``narrate=False`` renders it silent on purpose and
    ``captions=False`` renders it without captions.

    ``html=True`` renders the format as a real HTML page through a
    live headless-Chromium tab instead of the explainer design scene
    — the same composition, painted as a page. The design scene stays
    the default: it is CPU-only and always available, while the HTML
    path needs the browser organ (Playwright + Chromium, which the
    organ self-provisions on first use).

    A movie renders on the crafts instead (see
    :mod:`nomorals.media.videogen.movie_film`): the same command
    shape — title + script in, a real MP4 out — but the movie is a
    FilmProject timeline (scenes as composition clips, dialogue on
    the caption track, camera as keyframed layer tracks) rendered
    through ``film/render.py``. The dialogue decides the duration,
    never the caller's --seconds guess.
    """
    from .movie_film import render_movie_film
    from .pipeline import generate

    fmt = (name or "").strip().lower()
    if fmt == "movie":
        title, cast, scenes = _movie_inputs(
            title=params.get("title", ""), script=params.get("script", ""))
        if size is None or fps is None:
            from ..motion_studio._core import profile_defaults

            defaults = profile_defaults()
            size = size or tuple(defaults["size"])
            fps = fps or float(defaults["fps"])
        return render_movie_film(
            title, cast, scenes, out=out, size=size, fps=fps,
            narrate=narrate, captions=captions,
            browser_session_factory=params.get("browser_session_factory"))
    design = (build_html_format(name, **params) if html
              else build_format(name, **params))
    return generate("", backend="code", scene=design,
                    duration_s=duration_s, fps=fps, size=size, out=out,
                    narrate=narrate, captions=captions)
