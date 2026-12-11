"""Driving a CDP-attached browser page as a run-loop tab.

When Devon is handed a session on an external anti-detect engine
(Octo, GoLogin, Multilogin, ...), there is no Playwright
``RenderedTab`` to drive — the vendor app owns the browser, and
the run job attaches to it over CDP (``engines.connect_attached``)
on the job's own thread. :class:`AttachedPageTab` wraps the raw
Playwright ``Page`` that attach returns and speaks the tab
interface the run loop needs (``navigate`` / ``html`` / ``text`` /
``snapshot`` / ``click`` / ``fill`` / ...), so the loop drives a
vendor profile exactly like a Chromium tab — same tab the owner
sees in the live view, same page state, no second tab.

The snapshot is a small accessibility-style walk (interactive
elements with stable ``ref:eN`` ids, like ``RenderedTab``): the
loop resolves a ref to a selector through it, so clicks and fills
ground the same way. It is deliberately simpler than the rendered
snapshot — no ARIA tree, no vision marks — and it says so in the
``snapshot`` payload (``"attached": True``).

Closing the tab only disconnects (``browser.close()`` after
``connect_over_cdp`` never kills the remote browser — that is the
vendor app's ``stop_profile`` job, run by the caller in a
``finally``).
"""
from __future__ import annotations

import time
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["AttachedPageTab"]

#: JS that walks the page and returns interactive elements with
#: stable refs. Runs in the page; returns plain JSON.
_SNAPSHOT_JS = """() => {
  const els = [];
  let n = 0;
  const seen = new Set();
  const pick = (el) => {
    if (!el || seen.has(el)) return;
    seen.add(el);
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') return;
    const text = (el.innerText || el.value || el.placeholder || '')
      .trim().replace(/\\s+/g, ' ').slice(0, 80);
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || tag;
    const name = el.getAttribute('aria-label') || el.name || text;
    n += 1;
    const ref = 'e' + n;
    el.setAttribute('data-nm-ref', ref);
    els.push({ref, role, name: name.slice(0, 80),
              text, tag,
              selector: `[data-nm-ref="${ref}"]`});
  };
  document.querySelectorAll(
    'a, button, input, select, textarea, [role="button"], [onclick]'
  ).forEach(pick);
  return {elements: els.slice(0, 200),
          text: (document.body ? document.body.innerText : '').slice(0, 4000)};
}"""


class AttachedPageTab:
    """A Playwright ``Page`` on an attached browser, as a tab."""

    def __init__(self, page: Any, *, tab_id: str = "",
                 session_name: str = "") -> None:
        self._page = page
        self.tab_id = (tab_id or "").strip() or "attached-tab"
        self.session_name = (session_name or "").strip()
        self.url: str = ""
        self.title: str = ""
        self.history: list[dict[str, Any]] = []
        self._snap_refs: dict[str, str] = {}
        try:
            self.url = str(page.url or "")
        except Exception:  # noqa: BLE001 - url is best-effort
            pass

    # -- reads ---------------------------------------------------------------
    @property
    def cdp_http_url(self) -> str:
        return ""

    def _refresh_url_title(self) -> None:
        try:
            self.url = str(self._page.url or self.url)
        except Exception:  # noqa: BLE001 - url is best-effort
            pass
        try:
            self.title = str(self._page.title() or self.title)
        except Exception:  # noqa: BLE001 - title is best-effort
            pass

    def html(self) -> dict[str, Any]:
        self._refresh_url_title()
        try:
            content = str(self._page.content())
        except Exception:  # noqa: BLE001 - html is data
            content = ""
        return {"url": self.url, "title": self.title,
                "chars": len(content), "html": content,
                "truncated": False}

    def text(self, max_chars: int = 40000) -> dict[str, Any]:
        self._refresh_url_title()
        try:
            body = str(self._page.evaluate(
                "document.body ? document.body.innerText : ''"))
        except Exception:  # noqa: BLE001 - text is data
            body = ""
        return {"url": self.url, "title": self.title,
                "text": body[:max(0, int(max_chars))],
                "truncated": len(body) > max(0, int(max_chars))}

    def links(self, max_links: int = 100) -> dict[str, Any]:
        self._refresh_url_title()
        try:
            rows = self._page.evaluate(
                "() => [...document.querySelectorAll('a[href]')].map(a => "
                "({text: (a.innerText || '').trim().slice(0, 80), "
                "url: a.href}))")
        except Exception:  # noqa: BLE001 - links are data
            rows = []
        rows = list(rows or [])[:max(1, int(max_links))]
        return {"url": self.url, "links": rows}

    def snapshot(self, max_chars: int = 200000) -> dict[str, Any]:
        """Interactive elements with stable refs + page text.

        ``snapshot`` is the a11y-style text the loop grounds on;
        ``refs`` maps ``eN`` -> selector for click/fill. The
        payload says ``attached: True`` so the loop knows this is
        the light snapshot, not the rendered one.
        """
        self._refresh_url_title()
        try:
            data = self._page.evaluate(_SNAPSHOT_JS)
        except Exception as exc:  # noqa: BLE001 - snapshot is data
            _log.debug("attached snapshot failed: %s", exc)
            data = {"elements": [], "text": ""}
        elements = list((data or {}).get("elements") or [])
        self._snap_refs = {str(e.get("ref") or ""): str(e.get("selector") or "")
                           for e in elements if e.get("ref")}
        lines = []
        for e in elements:
            lines.append(f"[{e.get('ref')}] {e.get('role')}: "
                         f"{e.get('name') or e.get('text') or ''}")
        snap = "\n".join(lines)
        text = str((data or {}).get("text") or "")
        if text:
            snap += "\n---\n" + text
        snap = snap[:max(1, int(max_chars))]
        return {"attached": True, "url": self.url, "title": self.title,
                "snapshot": snap, "elements": elements,
                "refs": dict(self._snap_refs)}

    def resolve_ref(self, ref: str) -> str:
        """``ref:e7`` / ``e7`` -> the selector from the last snapshot."""
        want = (ref or "").strip()
        if want.startswith("ref:"):
            want = want[4:]
        return self._snap_refs.get(want, "")

    def _target_selector(self, target: str) -> str:
        target = (target or "").strip()
        if target.startswith("ref:") or (
                target.startswith("e")
                and target[1:].isdigit()):
            resolved = self.resolve_ref(target)
            if resolved:
                return resolved
        return target

    # -- actions ---------------------------------------------------------------
    def navigate(self, url: str, *,
                 wait_until: str = "domcontentloaded",
                 timeout: int = 30000) -> dict[str, Any]:
        url = (url or "").strip()
        if not url:
            raise ValueError("navigate needs a url")
        self._page.goto(url, wait_until=wait_until, timeout=timeout)
        self._refresh_url_title()
        entry = {"url": self.url, "title": self.title,
                 "ts": time.time()}
        self.history.append(entry)
        return dict(entry)

    def back(self) -> dict[str, Any]:
        self._page.go_back()
        self._refresh_url_title()
        return {"url": self.url, "title": self.title}

    def reload(self, *, wait_until: str = "domcontentloaded") -> None:
        self._page.reload(wait_until=wait_until)
        self._refresh_url_title()

    def click(self, target: str) -> dict[str, Any]:
        selector = self._target_selector(target)
        self._page.click(selector, timeout=10000)
        self._refresh_url_title()
        return {"ok": True, "target": target, "url": self.url}

    def fill(self, name: str, value: str, *,
             verify: bool = True) -> dict[str, Any]:
        selector = self._target_selector(name)
        self._page.fill(selector, str(value or ""), timeout=10000)
        self._refresh_url_title()
        return {"ok": True, "target": name, "url": self.url}

    def select(self, name: str, value: str) -> dict[str, Any]:
        selector = self._target_selector(name)
        self._page.select_option(selector, str(value or ""),
                                 timeout=10000)
        self._refresh_url_title()
        return {"ok": True, "target": name, "url": self.url}

    def check(self, name: str, checked: bool = True) -> dict[str, Any]:
        selector = self._target_selector(name)
        if checked:
            self._page.check(selector, timeout=10000)
        else:
            self._page.uncheck(selector, timeout=10000)
        return {"ok": True, "target": name, "url": self.url}

    def submit(self, target: str = "", **kwargs: Any) -> dict[str, Any]:
        if (target or "").strip():
            return self.click(target)
        self._page.keyboard.press("Enter")
        self._refresh_url_title()
        return {"ok": True, "url": self.url}

    def type_text(self, target: str, text: str) -> dict[str, Any]:
        selector = self._target_selector(target)
        self._page.fill(selector, str(text or ""), timeout=10000)
        return {"ok": True, "target": target, "url": self.url}

    def type_into_focused(self, text: str) -> None:
        self._page.keyboard.type(str(text or ""))

    def press_key(self, key: str) -> None:
        self._page.keyboard.press(str(key or ""))

    def press(self, key: str, target: str = "") -> dict[str, Any]:
        if (target or "").strip():
            self._page.click(self._target_selector(target),
                             timeout=10000)
        self._page.keyboard.press(str(key or ""))
        self._refresh_url_title()
        return {"ok": True, "url": self.url}

    def scroll(self, direction: str = "down",
               amount: int = 600) -> dict[str, Any]:
        delta = abs(int(amount or 600))
        if (direction or "down").lower() in ("up", "left"):
            delta = -delta
        self._page.mouse.wheel(0, delta)
        return {"ok": True, "url": self.url}

    def click_norm(self, x: float, y: float) -> None:
        box = self._page.viewport_size or {"width": 1280,
                                           "height": 800}
        self._page.mouse.click(
            int(float(x) * box["width"]), int(float(y) * box["height"]))

    def click_at(self, x: float, y: float) -> None:
        self.click_norm(float(x), float(y))

    def scroll_norm(self, dx: float, dy: float) -> None:
        self._page.mouse.wheel(float(dx or 0), float(dy or 0))

    def evaluate(self, js: str, arg: Any = None) -> Any:
        if arg is None:
            return self._page.evaluate(js)
        return self._page.evaluate(js, arg)

    def screenshot_bytes(self) -> bytes:
        return bytes(self._page.screenshot())

    def wait_for_url(self, pattern: str = "",
                     timeout: int = 10000) -> dict[str, Any]:
        self._page.wait_for_url(pattern or "**", timeout=timeout)
        self._refresh_url_title()
        return {"url": self.url}

    def wait_for_text(self, text: str = "",
                      timeout: int = 10000) -> dict[str, Any]:
        if (text or "").strip():
            self._page.wait_for_selector(f"text={text}",
                                         timeout=timeout)
        self._refresh_url_title()
        return {"url": self.url, "text": text}

    def close(self) -> None:
        """Disconnect only: never kills the vendor browser.

        The Playwright browser object was built by
        ``connect_over_cdp`` — closing it drops the CDP session
        and the page handle; the profile keeps running in its app
        until ``stop_profile``. Best-effort, never raises.
        """
        try:
            ctx = getattr(self._page, "context", None)
            browser = getattr(ctx, "browser", None) if ctx else None
            if browser is not None:
                browser.close()
        except Exception:  # noqa: BLE001 - disconnect never raises
            _log.debug("attached tab disconnect failed", exc_info=True)

    def to_dict(self) -> dict[str, Any]:
        return {"tab_id": self.tab_id,
                "session": self.session_name,
                "url": self.url, "title": self.title,
                "attached": True}

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (f"AttachedPageTab({self.tab_id!r} "
                f"url={self.url!r})")
