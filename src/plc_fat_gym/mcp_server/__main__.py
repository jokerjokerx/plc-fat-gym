"""Entry point for ``python -m plc_fat_gym.mcp_server`` (stdio transport)."""

from __future__ import annotations

import argparse
from pathlib import Path

from .server import run_stdio_server


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m plc_fat_gym.mcp_server",
        description="PLC-FAT-Gym MCP stdio server (simulation-only, no physical hardware).",
    )
    parser.add_argument(
        "--scenarios-dir",
        type=Path,
        default=None,
        help="Directory containing scenario sub-directories (default: bundled scenarios/).",
    )
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=None,
        help="Managed output root for runs, traces and reports (default: ./artifacts).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    run_stdio_server(scenarios_dir=args.scenarios_dir, artifacts_dir=args.artifacts_dir)


if __name__ == "__main__":
    main()
