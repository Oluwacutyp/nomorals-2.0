"""Shared streaming-adapter wiring for music playback.

The player (``nomorals.media.playback``, L4) never imports the connector
layer (L5) — adapters are *injected* via the ``spotify_adapter`` /
``soundcloud_adapter`` context attributes.  This module is the one L5
place that performs that injection, so the ``nm music`` CLI (L7) and the
chat runtime (L5) share identical wiring instead of drifting apart.

Idempotent per process; failures are reported, never fatal (local files
still play).
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["wire_streaming_adapters", "spotify_linked", "spotify_connector",
           "wire_linkedin_social_adapter", "clear_linkedin_social_adapter"]


def wire_streaming_adapters(context: Any) -> dict[str, str]:
    """Attach SoundCloud/Spotify adapters to ``context`` (best-effort).

    Returns ``{name: "ok" | "skipped: <reason>"}``.
    """
    from .registry import create_connector

    if getattr(context, "spotify_adapter", None) is not None and \
            getattr(context, "soundcloud_adapter", None) is not None:
        return {"spotify": "ok", "soundcloud": "ok"}
    result: dict[str, str] = {}
    vault = None
    try:
        from ..accounts.vault import open_vault
        vault = open_vault(getattr(context, "db", None), context=context,
                           actor="streaming-wiring")
    except Exception as exc:  # noqa: BLE001 - locked vault, skip
        _log.debug("streaming wiring: vault unavailable: %s", exc)
    # SoundCloud is keyless — the connector never reads the vault, so a
    # missing/locked vault is fine for it.
    if getattr(context, "soundcloud_adapter", None) is None:
        try:
            context.soundcloud_adapter = create_connector(
                "soundcloud", vault)
            result["soundcloud"] = "ok"
        except Exception as exc:  # noqa: BLE001 - streaming is optional
            result["soundcloud"] = f"skipped: {exc}"
    else:
        result["soundcloud"] = "ok"
    if getattr(context, "spotify_adapter", None) is None:
        if vault is None:
            # Spotify's OAuth tokens live in the vault — locked, skip.
            result["spotify"] = ("skipped: vault locked (no owner "
                                 "credential could open it)")
        else:
            try:
                context.spotify_adapter = create_connector("spotify", vault)
                result["spotify"] = "ok"
            except Exception as exc:  # noqa: BLE001 - streaming is optional
                result["spotify"] = f"skipped: {exc}"
    else:
        result["spotify"] = "ok"
    return result


def spotify_connector(context: Any) -> Any | None:
    """A Spotify connector instance, or None when it can't be built."""
    adapter = getattr(context, "spotify_adapter", None)
    if adapter is not None:
        return adapter
    try:
        from ..accounts.vault import open_vault
        from .registry import create_connector
        vault = open_vault(getattr(context, "db", None), context=context,
                           actor="spotify-connector")
        return create_connector("spotify", vault)
    except Exception:  # noqa: BLE001 - best-effort
        return None


def wire_linkedin_social_adapter(context: Any) -> bool:
    """Install the SocialManager LinkedIn adapter's connector builder
    (WS3 P3).

    The adapter lives at L4 (``social``) and may not import this L5
    layer, so the composition root hands it a builder here: each call
    opens the vault from the context's db and returns a fresh native
    LinkedIn connector — the connector owns the OAuth credential and
    the API surface; the adapter never sees a secret. Installing the
    builder never opens the vault itself, so a locked vault degrades
    at post time (the adapter refuses in words), not at startup.
    Returns True when the builder was installed.
    """
    try:
        from ..social.adapters.linkedin import set_connector_builder
        from .registry import create_connector

        def _builder() -> Any:
            from ..accounts.vault import open_vault
            vault = open_vault(getattr(context, "db", None),
                               context=context, actor="social-linkedin")
            return create_connector("linkedin", vault)

        # The builder closes over this context's db, so it goes stale
        # the moment the context closes its db (slice 215: a closed
        # context's builder raised "database is closed" instead of
        # the adapter's unwired refusal). Tag it with its context so
        # AgentContext.close() can clear exactly this builder.
        _builder._linkedin_context = context  # type: ignore[attr-defined]
        set_connector_builder(_builder)
        return True
    except Exception as exc:  # noqa: BLE001 - social wiring is optional
        _log.debug("linkedin social adapter wiring failed: %s", exc)
        return False


def clear_linkedin_social_adapter(context: Any) -> bool:
    """Clear the installed LinkedIn builder when it is ``context``'s own.

    Called by ``AgentContext.close()`` once the context's db is closed:
    a builder closes over its context's db, so after the close it can
    only raise "database is closed" — the adapter would then report a
    connector that "could not be opened" instead of the honest unwired
    refusal. Only clears when the installed builder is tagged with
    this very context; a newer context's builder is left alone.
    Returns True when a builder was cleared.
    """
    try:
        from ..social.adapters.linkedin import (
            set_connector_builder,
            wired_connector_builder,
        )
        builder = wired_connector_builder()
        if builder is not None and \
                getattr(builder, "_linkedin_context", None) is context:
            set_connector_builder(None)
            return True
    except Exception as exc:  # noqa: BLE001 - social wiring is optional
        _log.debug("linkedin social adapter clear failed: %s", exc)
    return False


def spotify_linked(context: Any) -> bool:
    """True when Spotify OAuth is usable right now (honest, live check)."""
    adapter = spotify_connector(context)
    if adapter is None:
        return False
    try:
        return bool(adapter.test_connection())
    except Exception:  # noqa: BLE001 - offline / bad token → not linked
        return False


def spotify_link_help() -> str:
    """What to tell the owner when Spotify isn't linked."""
    return (
        "Spotify isn't linked. Link it with "
        "`nm connectors connect --name spotify`, or say “link Spotify” "
        "and I'll drive the OAuth flow (tokens stay in your vault — "
        "never paste them in chat)."
    )
