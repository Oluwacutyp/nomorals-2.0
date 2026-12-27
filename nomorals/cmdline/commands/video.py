"""``nm video`` — Devon Studio on the command line.

    nm video generate "a neon alley in rain" [--backend auto|ltx|wan|motion|code]
    nm video code map-route "Lagos to Abuja" [--seconds N] [--out clip.mp4] [--html]
    nm video code headline "Big news" [--lines "sub|sub2"] [--html]
    nm video code teardown "keyboard: keycap, switch, plate, case" [--html]
    nm video explain write-on "x^2 + 2x + 1" [--result "(x + 1)^2"]
    nm video motion lyric --audio song.mp3 --lyrics "..." [--preset neon_pop]
    nm video motion visual --audio song.mp3 [--preset phonk] [--images cover.png]
    nm video motion slideshow --images a.png,b.png [--audio song.mp3]
    nm video motion trailer --clips a.mp4,b.mp4 --title "MIDNIGHT RUN"
    nm video motion grade --file clip.mp4 --preset cinematic
    nm video motion export --file clip.mp4 --format 9:16
    nm video chain scenes.json [--backend auto] [--style cinematic]
    nm video qc <path|prompt> [--seconds N] [--json]
    nm video brief <url|path> [--window N] [--abstractive] [--json]
    nm video brief --list | nm video brief --show <id>
    nm video formats [list|show <name>|scaffold <name>]
    nm video capability
    nm video list [--json]
    nm video download <url> [video|audio|image|gif] [720p] [--swarm]
                      [--out DIR] [--max-mb N] [--size-policy P]
                      [--playlist all] [--json]
    nm download <url> …   (same handler; parser/dispatch registration
                           lives outside this file — see cmd_download)

Neural generation needs CUDA ≥ 8GB VRAM (LTX) / ≥ 16GB (Wan) plus the
``diffusers`` package; otherwise generation routes honestly to the
motion studio. Nothing here raises a traceback — failures print cleanly.
"""

from __future__ import annotations

__all__ = [
    "_cmd_generate",
    "_cmd_code",
    "_cmd_explain",
    "_cmd_qc",
    "_cmd_brief",
    "_cmd_capability",
    "_cmd_list",
    "_cmd_chain",
    "_cmd_formats",
    "_cmd_download",
    "cmd_download",
    "cmd_video",
]

import argparse
import json
import sys


def _err(msg: str) -> int:
    print(f"video: {msg}", file=sys.stderr)
    return 1


def _ok(msg: str) -> int:
    print(msg)
    return 0


def _cmd_generate(args: argparse.Namespace, context) -> int:
    from ...media.videogen import VideogenError, generate
    try:
        res = generate(
            args.prompt, backend=args.backend, mode=args.mode,
            image=args.image or None, duration_s=args.seconds,
            seed=args.seed, out=args.out or None,
            model=getattr(args, "model", "") or None,
            lora=getattr(args, "lora", None) or None)
    except VideogenError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    return _ok(res.message())


def _cmd_code(args: argparse.Namespace, context) -> int:
    """``nm video code <format> <spec>`` — a format preset to MP4."""
    from ...media.videogen import VideogenError, render_format

    fmt = getattr(args, "format", "")
    spec = (getattr(args, "spec", "") or "").strip()
    params: dict = {}
    if fmt == "movie":
        script = (getattr(args, "script", "") or "").strip()
        if script:
            title = spec
        else:
            title, sep, script = spec.partition(":")
            if not sep:
                return _err("usage: nm video code movie "
                            "\"<title>: Name: <line> | Name: <line> …\"")
            title = title.strip()
        if not title or not script.strip():
            return _err("usage: nm video code movie "
                        "\"<title>: Name: <line> | Name: <line> …\"")
        params["title"] = title
        params["script"] = script.strip()
    elif fmt == "map-route":
        stops = (getattr(args, "stops", "") or "").strip()
        if stops:
            params["stops"] = stops
        elif spec:
            params["route"] = spec
    elif fmt == "headline":
        if not spec:
            return _err("usage: nm video code headline \"<text>\" "
                        "[--lines \"a|b\"]")
        params["headline"] = spec
        lines = (getattr(args, "lines", "") or "").strip()
        if lines:
            params["lines"] = lines
    else:  # teardown
        parts = (getattr(args, "parts", "") or "").strip()
        if parts and ":" not in spec:
            spec = f"{spec}: {parts}" if spec else parts
        thing, sep, rest = spec.partition(":")
        if not sep or not rest.strip():
            return _err("usage: nm video code teardown "
                        "\"<thing>: <part>, <part>, …\"")
        params["thing"] = thing.strip()
        params["parts"] = rest
    try:
        res = render_format(fmt, duration_s=args.seconds,
                            out=args.out or None,
                            html=bool(getattr(args, "html", False)),
                            **params)
    except VideogenError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    return _ok(res.message())


def _cmd_explain(args: argparse.Namespace, context) -> int:
    """``nm video explain <preset> <content>`` — a preset to MP4."""
    from ...media.videogen import VideogenError, render_preset

    name = (getattr(args, "preset", "") or "").strip().lower()
    content = (getattr(args, "content", "") or "").strip()
    if not content:
        return _err("usage: nm video explain <preset> <content> "
                    "[--values \"a|b\"] [--title \"T\"] [--seconds N] "
                    "[--silent] [--result \"R\"] [--chart line|bar] "
                    "[--xlabel \"X\"] [--ylabel \"Y\"]")
    params: dict = {}
    if name == "equation-walkthrough":
        params["lines"] = content
    elif name == "diagram-build":
        params["nodes"] = content
    elif name == "code-trace":
        params["code"] = content
        values = (getattr(args, "values", "") or "").strip()
        if values:
            params["values"] = values
    elif name == "chart-build":
        params["series"] = content
    elif name == "write-on":
        params["equation"] = content
        result = (getattr(args, "result", "") or "").strip()
        if result:
            params["result"] = result
    elif name == "axes-and-plot":
        params["series"] = content
        chart = (getattr(args, "chart", "") or "").strip()
        if chart:
            params["chart"] = chart
        xlabel = (getattr(args, "xlabel", "") or "").strip()
        if xlabel:
            params["xlabel"] = xlabel
        ylabel = (getattr(args, "ylabel", "") or "").strip()
        if ylabel:
            params["ylabel"] = ylabel
    elif name == "transform":
        params["stages"] = content
    elif name == "vector-arrows":
        params["vectors"] = content
    else:
        return _err(f"unknown explainer preset {name!r}")
    title = (getattr(args, "title", "") or "").strip()
    if title:
        params["title"] = title
    try:
        res = render_preset(name, duration_s=args.seconds,
                            out=getattr(args, "out", "") or None,
                            narrate=not bool(getattr(args, "silent",
                                                    False)),
                            **params)
    except VideogenError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    return _ok(res.message())


def _cmd_qc(args: argparse.Namespace, context) -> int:
    """``nm video qc <path|prompt>`` — single-render QC or matrix."""
    from pathlib import Path

    from ...media.videogen import VideogenError, matrix_message, qc_existing, render_matrix
    target = (getattr(args, "target", "") or "").strip()
    if not target:
        return _err("usage: nm video qc <path|prompt> [--seconds N]")
    try:
        if Path(target).expanduser().is_file():
            out = qc_existing(target)
            if getattr(args, "json", False):
                print(json.dumps(out, indent=2))
                return 0
            lines = [f"🎬 QC — {target}",
                     f"  verdict: {out['verdict'].upper()}",
                     f"  gate ship: {out['ship']}"]
            for reason in out["reasons"]:
                lines.append(f"  — {reason}")
            lines.append(f"  contact sheet: {out['contact_sheet']}")
            lines.append(f"  report: {out['report_path']}")
            return _ok("\n".join(lines))
        report = render_matrix(prompt=target, duration_s=args.seconds,
                               out_dir=getattr(args, "out", "") or None)
        if getattr(args, "json", False):
            print(json.dumps(report, indent=2))
            return 0
        return _ok(matrix_message(report))
    except VideogenError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))


def _cmd_brief(args: argparse.Namespace, context) -> int:
    """``nm video brief <url|path>`` — long video as a sectioned brief."""
    from ...media.video_brief import (
        VideoBrief,
        VideoBriefStore,
        brief_video,
        format_brief_reply,
    )

    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or getattr(
            settings, "home", None)
    store = VideoBriefStore(home=home)
    as_json = bool(getattr(args, "json", False))
    if getattr(args, "list", False):
        rows = store.list()
        if as_json:
            print(json.dumps(rows, indent=2))
            return 0
        if not rows:
            return _ok("no video briefs yet")
        lines = ["video briefs:"]
        for row in rows:
            lines.append(f"  {row['id']} — {row['title']} "
                         f"({row['sections']} sections, "
                         f"{row['transcript_source'] or '?'})")
        return _ok("\n".join(lines))
    if getattr(args, "show", ""):
        record = store.get(str(args.show))
        if record is None:
            print(f"video: no stored brief '{args.show}'", file=sys.stderr)
            return 1
        brief = VideoBrief.from_dict(record)
        if as_json:
            print(json.dumps(brief.to_dict(), indent=2))
            return 0
        return _ok(format_brief_reply(brief))
    ref = (getattr(args, "ref", "") or "").strip()
    if not ref:
        return _err("usage: nm video brief <url|path> [--window N] "
                    "[--abstractive] [--json] | nm video brief --list | "
                    "nm video brief --show <id>")
    try:
        brief = brief_video(
            ref, home=home, context=context,
            window_s=float(getattr(args, "window", 300.0) or 300.0),
            abstractive=bool(getattr(args, "abstractive", False)),
            store=store)
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    if as_json:
        print(json.dumps(brief.to_dict(), indent=2))
        return 0 if brief.ok else 1
    if not brief.ok:
        return _err(brief.reason)
    return _ok(format_brief_reply(brief))


def _cmd_capability(args: argparse.Namespace, context) -> int:
    from ...media.videogen import capability_report
    return _ok(capability_report(prefer=getattr(args, "backend", "auto")))


def _cmd_list(args: argparse.Namespace, context) -> int:
    from ...media.motion_studio._core import ledger_status, read_ledger
    if args.json:
        print(json.dumps(read_ledger(), indent=2))
        return 0
    ledger = read_ledger(limit=20)
    if not ledger:
        return _ok("no studio renders yet — try `nm video motion slideshow --help`")
    st = ledger_status()
    header = f"🎬 studio renders: {st['total_entries']} total"
    if st["archived_entries"]:
        header += (f" ({st['archived_entries']} in the archive beyond the "
                   f"live window)")
    header += f" — showing the latest {len(ledger)}"
    print(header)
    for e in ledger:
        print(f"{e.get('kind', '?'):22} {e.get('path', '?')}")
    return 0


def _cmd_chain(args: argparse.Namespace, context) -> int:
    from ...media.videogen import VideogenError, chain_scenes
    try:
        scenes = json.loads(open(args.scenes_file).read())
    except Exception as exc:  # noqa: BLE001
        return _err(f"could not read scenes file: {exc}")
    try:
        report = chain_scenes(
            scenes, out=args.out or None, backend=args.backend,
            style=args.style, transition=args.transition,
            grade_preset=args.grade, format=args.format, seed=args.seed)
    except VideogenError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(report.summary())


def _motion_lyric(args) -> int:
    from ...media.motion_studio import MotionStudioError, studio
    lyrics = args.lyrics
    if lyrics.startswith("@"):
        try:
            lyrics = open(lyrics[1:]).read()
        except OSError as exc:
            return _err(f"could not read lyrics file: {exc}")
    try:
        path = studio.make_lyric_video(
            args.audio, lyrics, out=args.out or None, preset=args.preset,
            image=args.image or None, grade_preset=args.grade,
            format=args.format)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"🎤 lyric video → {path}")


def _motion_visual(args) -> int:
    from ...media.motion_studio import MotionStudioError, studio
    try:
        path = studio.make_music_visualizer(
            args.audio, out=args.out or None,
            images=[i for i in (args.images or "").split(",") if i],
            preset=args.preset,
            duration=args.seconds or None,
            grade_preset=args.grade, format=args.format or "")
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"🎛️ visualizer → {path}")


def _motion_slideshow(args) -> int:
    from ...media.motion_studio import MotionStudioError, studio
    images = [i for i in (args.images or "").split(",") if i]
    try:
        path = studio.make_slideshow(
            images, out=args.out or None, audio=args.audio or None,
            per_image=args.per_image, move=args.move,
            transition=args.transition, grade_preset=args.grade,
            format=args.format)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"🖼️ slideshow → {path}")


def _motion_trailer(args) -> int:
    from ...media.motion_studio import MotionStudioError, studio
    clips = [c for c in (args.clips or "").split(",") if c]
    try:
        path = studio.make_trailer(
            clips, out=args.out or None, title=args.title,
            tagline=args.tagline, audio=args.audio or None,
            clip_len=args.clip_len, transition=args.transition,
            grade_preset=args.grade, format=args.format)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"🎬 trailer → {path}")


def _motion_grade(args) -> int:
    from ...media.motion_studio import MotionStudioError, grading
    try:
        path = grading.grade(args.file, out=args.out or None,
                             preset=args.preset)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"🎨 graded → {path}")


def _motion_export(args) -> int:
    from ...media.motion_studio import MotionStudioError, grading
    try:
        path = grading.export(args.file, out=args.out or None,
                              format=args.format)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    return _ok(f"📐 exported ({args.format}) → {path}")


def _motion_project(args) -> int:
    """Render a saved MotionProject document (Echelon Wave 4)."""
    from ...media.motion_studio import MotionStudioError
    from ...media.motion_studio.project import MotionProject
    fmt_note = ""
    try:
        proj = MotionProject.load(args.file)
        fmt_name = getattr(args, "format", "") or ""
        if fmt_name:
            from ...media.edit_engine.formats import resolve_format
            resolved = resolve_format(fmt_name)
            proj.output.update({"width": resolved.width,
                                "height": resolved.height,
                                "fps": resolved.fps})
            fmt_note = (f" [format {resolved.name}: "
                        f"{resolved.width}×{resolved.height}"
                        f"@{resolved.fps}]")
        res = proj.render(out=args.out or None)
    except MotionStudioError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    rec = res.get("motion_project", {})
    return _ok(f"🎬 motion project {rec.get('project_hash', '')[:12]} "
               f"({len(rec.get('segments', []))} segments) → "
               f"{res['output']}{fmt_note}")


def _cmd_formats(args: argparse.Namespace, context) -> int:
    """``nm video formats`` — the §1.5b format registry on the CLI."""
    from ...media.edit_engine.formats import (
        FormatError,
        formats_data,
        resolve_format,
        scaffold_format,
    )
    action = getattr(args, "formats_action", None) or "list"
    try:
        if action == "list":
            data = formats_data()
            if getattr(args, "json", False):
                print(json.dumps(data, indent=2))
                return 0
            print(f"📐 formats: {data['count']} registered")
            for f in data["formats"]:
                groups = ",".join(f["groups"]) or "—"
                print(f"  {f['name']:18} {f['label']}  [{groups}]")
            for issue in data["bootstrap_issues"]:
                print(f"  ⚠ {issue}")
            return 0
        if action == "show":
            resolved = resolve_format(args.name)
            if getattr(args, "json", False):
                print(json.dumps(resolved.to_dict(), indent=2))
                return 0
            d = resolved.to_dict()
            print(f"📐 {d['name']} — {d['label']}")
            print(f"  canvas:   {d['canvas']['width']}×"
                  f"{d['canvas']['height']}@{d['canvas']['fps']}")
            print(f"  safe:     {d['safe']}")
            print(f"  captions: {d['captions']}")
            print(f"  grade:    {d['grade_pack']}")
            print(f"  loudness: {d['loudness']}")
            print(f"  design:   {d['design_pack']}")
            print(f"  renderer: {d['renderer']}")
            print(f"  provenance: {d['provenance']}")
            return 0
        if action == "scaffold":
            path = scaffold_format(args.name,
                                   dest=args.out or None)
            return _ok(
                f"📐 scaffold → {path}\n"
                f"fill in the TODOs, then load it in code with "
                f"load_format_file() or point NM_FORMAT_DIRS at its "
                f"directory")
    except FormatError as exc:
        return _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - CLI surfaces as text
        return _err(str(exc))
    return _err("usage: nm video formats list|show <name>|scaffold <name>")


def _motion_moves(args) -> int:
    from ...media.motion_studio.kenburns import list_moves
    for m in list_moves():
        print(f"{m['name']:12} {m['label']}")
    return 0


def _motion_presets(args) -> int:
    from ...media.motion_studio.grading import list_grades
    from ...media.motion_studio.typography import list_presets as lyric_p
    from ...media.motion_studio.visualizer import list_presets as viz_p
    print("lyric presets:")
    for p in lyric_p():
        print(f"  {p['name']:16} {p['label']}")
    print("visualizer presets:")
    for p in viz_p():
        print(f"  {p['name']:16} style={p['style']} palette={p['palette']}")
    print("grades:")
    for g in list_grades():
        print(f"  {g['name']:16} {g['label']}")
    return 0


_MOTION_DISPATCH = {
    "lyric": _motion_lyric,
    "visual": _motion_visual,
    "slideshow": _motion_slideshow,
    "trailer": _motion_trailer,
    "grade": _motion_grade,
    "export": _motion_export,
    "project": _motion_project,
    "moves": _motion_moves,
    "presets": _motion_presets,
}


def _cmd_download(args: argparse.Namespace, context) -> int:
    """``nm download <url> …`` / ``nm video download <url> …``.

    The canonical download service on the command line: same want /
    quality / size-policy / playlist vocabulary as /download in chat.
    Positional tail words (``audio``, ``720p``, ``--swarm`` …) ride
    ``args.tail`` when the parser collects them; named flags win.
    """
    from ...media.download_service import (
        DownloadRequest,
        download_media,
        parse_download_tail,
    )

    url = (getattr(args, "url", "") or "").strip()
    tail_words = list(getattr(args, "tail", None) or [])
    parsed = parse_download_tail(" ".join([url] + tail_words))
    url = url or str(parsed.get("url") or "")
    if not url:
        return _err("usage: nm download <url> [video|audio|image|gif] "
                    "[best|1080p|720p|480p|360p|<height>p] [--swarm] "
                    "[--out DIR] [--max-mb N] [--size-policy P] "
                    "[--playlist single|all] [--json]")
    max_mb = float(getattr(args, "max_mb", 0) or 0)
    result = download_media(DownloadRequest(
        url=url,
        want=(getattr(args, "want", "") or parsed.get("want") or "video"),
        quality=(getattr(args, "quality", "") or parsed.get("quality")
                 or "best"),
        format_spec=(getattr(args, "format", "")
                     or parsed.get("format_spec") or ""),
        dest_dir=(getattr(args, "out", "") or None),
        size_policy=(getattr(args, "size_policy", "")
                     or parsed.get("size_policy") or None),
        max_bytes=(int(max_mb * 1024 * 1024) if max_mb
                   else parsed.get("max_bytes")),
        playlist=(getattr(args, "playlist", "")
                  or parsed.get("playlist") or "single"),
        swarm=bool(getattr(args, "swarm", False) or parsed.get("swarm")),
        delivery="save", context=context, source_door="cli"))
    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), indent=2, default=str))
        return 0 if result.ok else 1
    if not result.ok:
        return _err(result.likely_cause or result.failure
                    or "download failed")
    size_mb = result.size_bytes / 1048576
    return _ok(f"⬇️ {result.title or url} — {size_mb:.1f} MB "
               f"({result.kind}, {result.quality}) → {result.path}")


def cmd_download(args: argparse.Namespace, context) -> int:
    """Top-level ``nm download`` entry (registration: parser.py adds
    the subparser, dispatch.py maps ``"download"`` here — both files
    are outside this change's edit list, so the handler ships ready
    and ``nm video download`` works once its subparser lands)."""
    return _cmd_download(args, context)


def cmd_video(args: argparse.Namespace, context) -> int:
    action = getattr(args, "video_action", "")
    if action == "generate":
        return _cmd_generate(args, context)
    if action == "code":
        return _cmd_code(args, context)
    if action == "explain":
        return _cmd_explain(args, context)
    if action == "motion":
        fn = _MOTION_DISPATCH.get(getattr(args, "motion_action", ""))
        if fn is None:
            return _err("usage: nm video motion "
                        "lyric|visual|slideshow|trailer|grade|export|project|moves|presets")
        return fn(args)
    if action == "chain":
        return _cmd_chain(args, context)
    if action == "qc":
        return _cmd_qc(args, context)
    if action == "brief":
        return _cmd_brief(args, context)
    if action == "formats":
        return _cmd_formats(args, context)
    if action == "capability":
        return _cmd_capability(args, context)
    if action == "list":
        return _cmd_list(args, context)
    if action == "download":
        return _cmd_download(args, context)
    return _err("usage: nm video generate|code|explain|motion|chain|qc|capability|list|download ...")
