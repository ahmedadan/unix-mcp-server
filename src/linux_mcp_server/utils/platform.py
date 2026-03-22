"""Platform detection utilities for cross-platform support.

This module provides utilities to detect the operating system platform
for both local and remote execution, enabling the MCP server to work
with both Linux (systemd/journalctl) and macOS (launchd/log).
"""

from __future__ import annotations

import sys

from enum import Enum
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    pass


class Platform(str, Enum):
    """Operating system platform identifiers."""

    LINUX = "linux"
    MACOS = "macos"
    UNKNOWN = "unknown"


def detect_local_platform() -> Platform:
    """Detect the local operating system platform.

    Returns:
        Platform enum indicating the detected local platform.
    """
    if sys.platform == "darwin":
        return Platform.MACOS
    if sys.platform.startswith("linux"):
        return Platform.LINUX
    return Platform.UNKNOWN


async def detect_platform(host: str | None = None) -> Platform:
    """Detect the platform for local or remote execution.

    For local execution (host=None), uses sys.platform.
    For remote execution, runs 'uname -s' via SSH and caches the result.

    Args:
        host: Remote host address. If None, detects local platform.

    Returns:
        Platform enum indicating the detected platform.
    """
    if host is None:
        return detect_local_platform()

    # Remote detection - import here to avoid circular imports
    from linux_mcp_server.connection.ssh import get_connection_manager

    manager = get_connection_manager()
    return await manager.detect_remote_platform(host)


def parse_uname_output(uname_output: str) -> Platform:
    """Parse uname -s output to determine platform.

    Args:
        uname_output: Output from 'uname -s' command.

    Returns:
        Platform enum based on the uname output.
    """
    os_name = uname_output.strip().lower()
    if os_name == "darwin":
        return Platform.MACOS
    if os_name == "linux":
        return Platform.LINUX
    return Platform.UNKNOWN
