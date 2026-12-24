"""Standalone proof: ``python -m nomorals.designux [tenant] [season]``
prints identity + card + audit + benchmark as JSON (fake only).
``python -m nomorals.designux themes [tenant]`` prints the Wave 33
Neon Empire/Royal Ledger/Lagos Pop preview cards + rotation
(Stephanie picked all three rotating)."""
from __future__ import annotations

import json
import sys

from .cards import RichCard
from .department import DesignUXDepartment
from .formatting import Button


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] == "themes":
        from .themes import preview_all
        packet = preview_all(argv[1] if len(argv) > 1 else "demo-group")
        for preview in packet["previews"]:
            print(preview["text"] + "\n")
            print(f"alt: {preview['alt_text']}")
            print(f"svg: {len(preview['svg'])} chars\n")
        print(json.dumps({"status": packet["status"],
                          "pick": packet["pick"],
                          "choices": packet["choices"],
                          "rotation": packet["rotation"]},
                         indent=2, ensure_ascii=False))
        return 0
    tenant = argv[0] if argv else "demo-group"
    season = argv[1] if len(argv) > 1 else None
    dept = DesignUXDepartment()
    card = RichCard("celebration", "Arena Champion", "Season final",
                    rows=(("Winner", "Ada"), ("Score", "540"),
                          ("Streak", "7 days")),
                    body="A final worth remembering.",
                    buttons=(Button("Rematch", "game rematch"),
                             Button("Leaderboard", "game leaderboard")),
                    badge="win", animation="celebrate")
    out = dept.compose(tenant, card, season=season)
    out.pop("card_svg", None)  # keep terminal output readable
    out.pop("card_html", None)
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    print("\n--- card ---\n" + out["card_text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
