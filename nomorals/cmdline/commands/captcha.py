"""``nm captcha`` — captcha detect/solve/status."""

from __future__ import annotations

__all__ = [
    "_cmd_captcha",
]

import argparse
import sys
from typing import Any



def _cmd_captcha(args: argparse.Namespace, context: Any) -> int:
    """Route `nm captcha` subcommands."""
    import json as _json
    from ...tools.captcha import (CaptchaKind, CaptchaChallenge, CaptchaError,
                                ServiceBackend, TakeoverBackend, detect,
                                solve, _audit_path)

    settings = getattr(context, "settings", None)
    action = args.captcha_action

    def _out(obj: Any) -> int:
        if args.json:
            print(_json.dumps(obj, indent=2))
        else:
            print(_json.dumps(obj, indent=2))
        return 0

    if action == "status":
        svc = ServiceBackend()
        from ...tools.captcha import rate_limiter as _rl
        import os as _os2
        # The local slider backend registers via captcha.py's public
        # register_backend seam when its module is imported — import
        # it here so this status never under-reports local solving,
        # and surface its availability honestly (vision stack? kinds?)
        # alongside the service backend's key state.
        backends = ["service", "takeover", "detect", "pipeline"]
        local: dict[str, Any] = {}
        try:
            from ...browser.slider_solver import local_slider_status
            local = local_slider_status(settings)
            backends.append("local_slider")
        except Exception as exc:  # noqa: BLE001 - status stays honest
            local = {"backend": "local_slider", "available": False,
                     "detail": f"local status unavailable: {exc}"}
        # The full estate map (Pass #79): every kind → its real
        # mechanism + availability probed now. Importing the estate
        # also registers every local backend, so the backends list
        # tells the whole truth.
        kind_map: dict[str, Any] = {}
        try:
            from ...browser.captcha_estate import estate_status
            kind_map = estate_status(settings).get("kinds", {})
            for extra in ("local_ocr", "local_audio", "local_click",
                          "local_brain", "local_cloudflare"):
                if extra not in backends:
                    backends.append(extra)
        except Exception as exc:  # noqa: BLE001 - status stays honest
            kind_map = {"error": f"estate status unavailable: {exc}"}
        return _out({
            "backends": backends,
            "service_available": svc.available(),
            "api_key_configured": svc.available(),
            "local_slider": local,
            "kind_map": kind_map,
            "solver_enabled": _os2.environ.get("NM_CAPTCHA_SOLVER", "1") != "0",
            "rate_limit": _rl(settings).status(),
            "audit_log": _audit_path(settings),
            "kinds": list(CaptchaKind.ALL) + ["slider"],
        })

    if action == "detect":
        html, url = "", args.url or ""
        if args.html:
            with open(args.html, encoding="utf-8", errors="replace") as fh:
                html = fh.read()
        elif args.url:
            import urllib.request
            req = urllib.request.Request(
                args.url, headers={"User-Agent": "nomorals-captcha/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                html = resp.read().decode("utf-8", "replace")
                url = resp.geturl()
        else:
            print("nm captcha detect needs --html FILE or --url URL",
                  file=sys.stderr)
            return 2
        found = detect(html, url)
        return _out({"count": len(found),
                     "challenges": [c.summary() for c in found]})

    if action == "solve":
        if args.kind not in CaptchaKind.ALL:
            print(f"unknown kind {args.kind!r} "
                  f"(want one of: {list(CaptchaKind.ALL)})", file=sys.stderr)
            return 2
        image_bytes, image_url = b"", ""
        if args.image:
            if args.image.startswith(("http://", "https://")):
                from ...tools.captcha import fetch_image_bytes
                image_url = args.image
                image_bytes = fetch_image_bytes(args.image)
            else:
                with open(args.image, "rb") as fh:
                    image_bytes = fh.read()
        challenge = CaptchaChallenge(
            kind=args.kind, sitekey=args.sitekey, page_url=args.url,
            image_url=image_url, image_bytes=image_bytes,
            action=args.v3_action, min_score=args.min_score)
        try:
            # Solver on by default; --no-solver or NM_CAPTCHA_SOLVER=0 disables.
            import os as _os
            solver_on = args.solver_enabled
            if solver_on is None:
                solver_on = _os.environ.get("NM_CAPTCHA_SOLVER", "1") != "0"
            result = solve(challenge, backend=args.backend, settings=settings,
                           solver_enabled=solver_on,
                           notify_owner=getattr(args, "notify_owner", True),
                           context=context)
        except CaptchaError as exc:
            print(f"captcha solve failed: {exc}", file=sys.stderr)
            return 1
        out = result.to_dict()
        if result.takeover and not args.json:
            print("Takeover: " + result.detail)
            print(_json.dumps(out, indent=2))
            return 3
        return _out(out)

    print(f"unknown captcha action: {action}", file=sys.stderr)
    return 2
