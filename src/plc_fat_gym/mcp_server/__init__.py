"""PLC-FAT-Gym MCP stdio server package (official ``mcp`` 2.x ``MCPServer``)."""

from __future__ import annotations

from .server import (
    SAFETY_NOTE,
    SERVER_INSTRUCTIONS,
    SERVER_NAME,
    SERVER_VERSION,
    create_mcp_server,
    run_stdio_server,
)
from .tools import (
    DEFAULT_TRACE_ROWS,
    MAX_SUITE_ITEMS,
    MAX_TRACE_ROWS,
    PlcFatGymTools,
)

__all__ = [
    "DEFAULT_TRACE_ROWS",
    "MAX_SUITE_ITEMS",
    "MAX_TRACE_ROWS",
    "PlcFatGymTools",
    "SAFETY_NOTE",
    "SERVER_INSTRUCTIONS",
    "SERVER_NAME",
    "SERVER_VERSION",
    "create_mcp_server",
    "run_stdio_server",
]
