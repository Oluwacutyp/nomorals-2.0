"""View-once + Museum, finished as one system (2026-12-12 lane).

Both organs existed on main (view-once capture/vault//vv with the
withheld-arrival truth; the browsable museum hall/shelf/board), but
they did not meet, and two surfaces were still flat:

* The personal vault — view-once captures, saved statuses/stories,
  channel posts — had NO museum shelf. The owner's kept media was
  invisible to the census that claims "every system", unsearchable
  by name/date, and unbrowsable except one file at a time via /vv.
* /museum search returned a flat wall of text: no board, no
  open/send buttons, no way in except typing a long id.
* /vv list / today returned a flat list: numbers to type by hand,
  no tappable open buttons, no door into the museum shelf.

This file pins the finish: vault exhibitor (live holdings only —
a pruned/gone file is not exhibited), registered at every museum
construction site; search as a board; /vv lists with dynamic
buttons. Failing-first on base 4f0beb8.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tests.test_viewonce_diag import CHAT_C, REC_ID, _chatops_runtime, _dm_message


def _buttons(reply: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for row in (getattr(reply, "buttons", None) or []):
        for label, data in row:
            out.append((str(label), str(data)))
    return out


def _text(reply: Any) -> str:
    return str(getattr(reply, "text", reply) or "")


def _seed_vault(tmp_path: Path) -> Any:
    from nomorals.social.personal import PersonalVault

    vault = PersonalVault(tmp_path / "vault")
    src = tmp_path / "vo.jpg"
    src.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    vault.save_media(REC_ID, "view_once", str(src),
                     platform="telegram", poster_name="Ada",
                     media_kind="photo", source_id="m1",
                     ts=time.time() - 60)
    src2 = tmp_path / "status.mp4"
    src2.write_bytes(b"fake-video")
    vault.save_media(REC_ID, "status", str(src2),
                     platform="whatsapp", poster_name="Bola",
                     media_kind="video", source_id="s1",
                     ts=time.time() - 120)
    vault.save_text(REC_ID, "story", "a text story",
                    platform="telegram", poster_name="Ada",
                    source_id="t1", ts=time.time() - 180)
    return vault


def test_vault_exhibitor_shelves_live_captures(tmp_path):
    from nomorals.museum import Museum, vault_exhibitor

    vault = _seed_vault(tmp_path)
    cards = vault_exhibitor(vault)
    by_shelf = {}
    for card in cards:
        by_shelf.setdefault(card["shelf"], []).append(card)
    assert set(by_shelf) == {"view-once-captures", "saved-statuses",
                             "saved-stories"}
    capture = by_shelf["view-once-captures"][0]
    assert capture["kind"] == "view-once-capture"
    assert "Ada" in capture["title"]
    assert Path(capture["path"]).is_file()
    assert capture["provenance"]["account"] == REC_ID
    assert any(t.startswith("date:") for t in capture["tags"])
    # The text story exhibits but is never sendable (no file).
    story = by_shelf["saved-stories"][0]
    assert story["sendable"] is False
    # Through the census: sendable decided from the real path.
    museum = Museum()
    museum.register_exhibitor("vault", lambda: vault_exhibitor(vault))
    census = museum.census()
    assert census["by_shelf"]["view-once-captures"] == 1
    found = museum.find(capture["id"])
    assert found is not None and found["sendable"] is True
    # Searchable by the human name, like every other card.
    hits = museum.search("Ada view-once")
    assert [c["id"] for c in hits["artifacts"]] == [capture["id"]]


def test_vault_exhibitor_never_exhibits_ghosts(tmp_path):
    """A capture whose file was pruned/gone is not a holding — the
    census shows live shelves, never a poster of yesterday."""
    from nomorals.museum import vault_exhibitor

    vault = _seed_vault(tmp_path)
    for row in vault.saved_entries():
        if row.get("path"):
            Path(row["path"]).unlink()
    cards = vault_exhibitor(vault)
    assert [c["shelf"] for c in cards] == ["saved-stories"]


def test_every_construction_site_exhibits_the_vault(tmp_path):
    """Chat tool, console, and file-class sites build the SAME
    census — the vault shelf included. Seed the vault where the
    runtime keeps it (workspace/data/social/personal) and read all
    three censuses."""
    import os

    from nomorals.agents.context import build_context
    from nomorals.core.config import load_settings
    from nomorals.social.personal import PersonalVault

    settings = load_settings(overrides={
        "home": str(tmp_path),
        "partner.platforms": "local",
        "chat.local_enabled": "true",
    })
    workspace = Path(settings.workspace_dir)
    vault = PersonalVault(workspace / "data" / "social" / "personal")
    src = tmp_path / "vo.jpg"
    src.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    vault.save_media(REC_ID, "view_once", str(src),
                     platform="telegram", poster_name="Ada",
                     media_kind="photo", source_id="m1",
                     ts=time.time() - 60)
    old = os.environ.get("NOMORALS_DATA_DIR")
    os.environ["NOMORALS_DATA_DIR"] = str(tmp_path / "nomorals-data")
    context = build_context(settings, with_executor=False,
                            with_router=False, with_tools=True)
    try:
        from nomorals.core.policy import Capability, CapabilitySet

        outcome = context.tools.call(
            "museum_census",
            capabilities=CapabilitySet.of(Capability.FS_READ))
        assert outcome.ok, outcome
        assert outcome.value["by_shelf"].get(
            "view-once-captures") == 1
        from nomorals.cmdline.commands.museum import (
            _museum as console_museum,
        )
        from nomorals.files.exhibit import museum_with_files

        assert console_museum(context).census()["by_shelf"].get(
            "view-once-captures") == 1
        assert museum_with_files(context).census()["by_shelf"].get(
            "view-once-captures") == 1
    finally:
        context.close()
        if old is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = old


def test_vv_list_carries_open_buttons_and_museum_door(tmp_path):
    rt, svc = _chatops_runtime(tmp_path, view_once=True)
    vault = svc["personal"].vault
    for i, who in enumerate(("Ada", "Bola")):
        src = tmp_path / f"vo{i}.jpg"
        src.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        vault.save_media(REC_ID, "view_once", str(src),
                         platform="whatsapp", poster_name=who,
                         media_kind="photo", source_id=f"m{i}",
                         ts=time.time() - 60 * (i + 1))
    reply = rt._chatops_viewonce("viewonce", "list",
                                 _dm_message(CHAT_C))
    assert "view-once captures" in _text(reply)
    commands = [cmd for _label, cmd in _buttons(reply)]
    assert "viewonce 1" in commands
    assert "viewonce 2" in commands
    assert "museum shelf view-once-captures" in commands


def test_museum_search_is_a_board_with_buttons(tmp_path):
    """Search results open like a shelf: numbered board, open/send
    buttons per card, hall to go back — never a flat wall."""
    import os

    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings
    from tests.test_gapfix_museum_command import _msg
    from tests.test_gapfix_museum_send import _SendRecordingGateway

    old = os.environ.get("NOMORALS_DATA_DIR")
    os.environ["NOMORALS_DATA_DIR"] = str(tmp_path / "nomorals-data")
    settings = load_settings(overrides={
        "home": str(tmp_path),
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.owner_chats": "5478650254",
        "partner.owner_sender_ids": "5478650254",
    })
    context = build_context(settings, with_executor=False,
                            with_router=False, with_tools=True)
    context.router = SimpleNamespace(
        chat=lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("test must not call the model")))
    runtime = PartnerRuntime(context,
                             gateway=_SendRecordingGateway())
    try:
        downloads = Path(tmp_path) / "data" / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        (downloads / "zebra-note.txt").write_text(
            "a zebra note\n", encoding="utf-8")
        reply = runtime.handle_control(
            "/museum search zebra", "telegram:999",
            message=_msg("/museum search zebra",
                         chat_key="telegram:999", owner=True))
        assert "zebra-note" in _text(reply)
        commands = [cmd for _label, cmd in _buttons(reply)]
        assert "museum open 1" in commands
        assert "museum send 1" in commands
        assert "museum hall" in commands
        # The board is live: open 1 shows the card whole.
        opened = runtime.handle_control(
            "/museum open 1", "telegram:999",
            message=_msg("/museum open 1",
                         chat_key="telegram:999", owner=True))
        assert "zebra-note" in _text(opened)
    finally:
        import contextlib
        with contextlib.suppress(Exception):
            runtime.stop()
        context.close()
        if old is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = old
