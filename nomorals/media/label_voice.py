"""The label's voice department — who sings this song.

Slice 4: the label must sing in a CHARACTER's voice, not only the
default DiffSinger bank. A character's voice is their RVC timbre
model (``Character.rvc_model``) over the DiffSinger bank — the bank
sings the melody, RVC swaps in the character's timbre. The
character's ``voice_name`` is a TTS catalogue voice, NOT a singing
bank: it is recorded on the resolution, never used as the bank.

The rule, and it is absolute: a voice asset that is missing is a
REFUSAL, never a silent fallback to the default bank. A character
with no RVC model, a model that is not installed, a name that
matches nothing — each refuses honestly, naming what was tried and
where the missing piece comes from (``RVC_HOME/models`` for a model,
``nm music rvc install`` for the runtime and its models). The old shared
``DiffSingerBackend.sing`` silently sings the base bank when a named
RVC model is absent — that leniency belongs to the TTS path, where
a voice name doubles as a hopeful RVC name; the label checks BEFORE
it sings, so the silence never reaches a track.

Resolution order for a request: exact DiffSinger bank name, exact
RVC model name, exact character name (case-insensitive). Empty
request = the default bank, the way every slice before this one
sang.
"""

from __future__ import annotations

import os
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["resolve_label_voice", "require_rvc_model", "rvc_status"]


def _list_banks(svs_dir: str = "") -> list[str]:
    """Installed DiffSinger bank names (dirs under the SVS home)."""
    from ..voice.singing import SVS_DIR
    try:
        base = svs_dir or SVS_DIR()
    except Exception:  # noqa: BLE001 — no SVS home, no banks
        return []
    try:
        return sorted(n for n in os.listdir(base)
                      if os.path.isdir(os.path.join(base, n)))
    except OSError:
        return []


def _list_characters(character_store: Any = None) -> list[Any]:
    """All characters in the store (the caller's store, else the
    default one). Never raises — a store that cannot be read is an
    empty cast, not a crash."""
    try:
        from ..characters.store import CharacterStore
        store = character_store or CharacterStore()
        return list(store.all())
    except Exception as exc:  # noqa: BLE001 — no cast, no voices
        _log.info("label voice: character store unreadable: %s", exc)
        return []


def _rvc_models(models_dir: str = "") -> list[Any]:
    """Installed RVC models (never raises — none installed is a
    fact, not an error)."""
    try:
        from ..voice import rvc_bridge
        return list(rvc_bridge.list_models(models_dir))
    except Exception as exc:  # noqa: BLE001
        _log.info("label voice: RVC model list unreadable: %s", exc)
        return []


def rvc_status(models_dir: str = "") -> dict[str, Any]:
    """What the RVC rung can do on this machine, honestly: whether
    the runtime is installed, which method, which models."""
    try:
        from ..voice import rvc_bridge
        det = rvc_bridge.detect_rvc()
    except Exception as exc:  # noqa: BLE001
        det = {"ok": False, "method": "", "detail": str(exc)}
    models = _rvc_models(models_dir)
    return {"installed": bool(det.get("ok")),
            "method": str(det.get("method") or ""),
            "detail": str(det.get("detail") or ""),
            "models": [m.name for m in models]}


def require_rvc_model(name: str, *, models_dir: str = "") -> Any:
    """The named RVC model, or a ValueError naming where it lives
    and how to get it. The label calls this BEFORE singing — a
    missing model is a refusal, never a silent base-bank vocal."""
    models = _rvc_models(models_dir)
    for m in models:
        if m.name.lower() == (name or "").strip().lower():
            return m
    root = os.environ.get("RVC_HOME",
                          os.path.expanduser("~/.nomorals/rvc"))
    raise ValueError(
        f"RVC model {name!r} is not installed — looked in "
        f"{os.path.join(root, 'models')} "
        f"({len(models)} installed: "
        f"{', '.join(m.name for m in models) or 'none'}). "
        f"Train or place a .pth there; if the RVC runtime itself is "
        f"missing, install it (`nm music rvc install`).")


def resolve_label_voice(requested: str = "", *,
                        character_store: Any = None,
                        models_dir: str = "",
                        svs_dir: str = "") -> dict[str, Any]:
    """Resolve who sings: a bank name, an RVC model name, or a
    character name → {"ok", "bank", "rvc_model", "character",
    "character_voice_name", "source", "reason"}. ``bank`` is the
    DiffSinger bank that sings the melody; ``rvc_model`` is the
    timbre swap on top ("" = the bank's own voice). ``source`` says
    how the voice was decided ("default" | "bank" | "rvc-model" |
    "character"). A request that names an asset that is missing
    returns {"ok": False, "reason"} — the label refuses that voice
    instead of singing it in the default bank and saying nothing.
    """
    from ..media.tone import pick_voicebank
    req = (requested or "").strip()
    default_bank = pick_voicebank(svs_dir) if svs_dir else pick_voicebank()
    if not req:
        return {"ok": True, "bank": default_bank, "rvc_model": "",
                "character": "", "character_voice_name": "",
                "source": "default", "reason": ""}
    low = req.lower()
    # 1. an installed DiffSinger bank, by name.
    for b in _list_banks(svs_dir):
        if b.lower() == low:
            return {"ok": True, "bank": b, "rvc_model": "",
                    "character": "", "character_voice_name": "",
                    "source": "bank", "reason": ""}
    # 2. an installed RVC model, by name — the bank stays default,
    #    the model swaps the timbre.
    for m in _rvc_models(models_dir):
        if m.name.lower() == low:
            return {"ok": True, "bank": default_bank,
                    "rvc_model": m.name, "character": "",
                    "character_voice_name": "", "source": "rvc-model",
                    "reason": ""}
    # 3. a character, by name — their RVC model is their voice.
    chars = _list_characters(character_store)
    for c in chars:
        if str(getattr(c, "name", "") or "").lower() != low:
            continue
        rvc = str(getattr(c, "rvc_model", "") or "").strip()
        vname = str(getattr(c, "voice_name", "") or "").strip()
        if not rvc:
            return {"ok": False, "bank": "", "rvc_model": "",
                    "character": str(c.name), "character_voice_name": vname,
                    "source": "character",
                    "reason": (
                        f"character {c.name} has no RVC voice model — "
                        f"their voice cannot sing yet. Give them one: "
                        f"train or place a .pth in RVC_HOME/models and "
                        f"set rvc_model on the character, or sing with "
                        f"the default bank.")}
        try:
            model = require_rvc_model(rvc, models_dir=models_dir)
        except ValueError as exc:
            return {"ok": False, "bank": "", "rvc_model": rvc,
                    "character": str(c.name),
                    "character_voice_name": vname, "source": "character",
                    "reason": str(exc)}
        return {"ok": True, "bank": default_bank,
                "rvc_model": model.name, "character": str(c.name),
                "character_voice_name": vname, "source": "character",
                "reason": ""}
    # nothing matched: say what was tried, by name.
    return {"ok": False, "bank": "", "rvc_model": "", "character": "",
            "character_voice_name": "", "source": "",
            "reason": (
                f"no bank, character or RVC model named {req!r} — "
                f"banks: {', '.join(_list_banks(svs_dir)) or 'none'}; "
                f"characters: "
                f"{', '.join(str(getattr(c, 'name', '')) for c in chars) or 'none'}; "
                f"RVC models: "
                f"{', '.join(m.name for m in _rvc_models(models_dir)) or 'none'}.")}
