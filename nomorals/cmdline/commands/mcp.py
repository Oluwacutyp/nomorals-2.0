"""``nm mcp`` — MCP both ways on the command line.

Client: status/list/tools/call/resources/read/prompts/prompt/
enable/disable/connect/ping/close over the shared manager.
Server: ``nm mcp serve`` runs Devon's MCP server over stdio (what
Claude Desktop/Cursor spawn); ``nm mcp server`` prints how external
clients connect, with the config snippet.
"""

from __future__ import annotations

__all__ = [
    "_cmd_mcp",
]

import argparse
import json
import sys
from typing import Any

from ..emit import _emit


def _cmd_mcp(args: argparse.Namespace, context: Any) -> int:
    action = getattr(args, "action", "status") or "status"
    settings = getattr(context, "settings", None)
    if action == "serve":
        from ...api.mcp_server import main as mcp_main
        argv = ["--stdio"]
        mode = getattr(args, "mode", "") or ""
        if mode:
            argv += ["--mode", mode]
        principal = getattr(args, "principal", "") or ""
        if principal:
            argv += ["--principal", principal]
        return mcp_main(argv)
    if action == "server":
        from ...api.mcp_server import server_info
        info = server_info(context, settings=settings)
        lines = [
            "Devon's MCP server",
            f"· stdio: {info['stdio_command']}",
            f"· HTTP: {info['http_endpoint']}",
            f"· tools mode: {info['tools_mode']} · expose: {info['expose']}",
            "Client config:",
            json.dumps(info["client_config"], indent=2),
        ]
        _emit(args, {"ok": True, "server": info}, "\n".join(lines))
        return 0
    # Everything else rides the chat command implementation so CLI
    # and chat can never drift apart.
    from ...tools.mcp_client import control_mcp
    tail_parts = [action]
    for value in (getattr(args, "server", ""), getattr(args, "tool", ""),
                  getattr(args, "args", "")):
        if value:
            tail_parts.append(str(value))
    text = control_mcp(" ".join(tail_parts), settings, context=context)
    _emit(args, {"ok": True, "text": text}, text)
    return 0
