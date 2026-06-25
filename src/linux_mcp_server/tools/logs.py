"""Log and audit tools."""

import re
import typing as t

from pathlib import Path

from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from pydantic.functional_validators import BeforeValidator

from linux_mcp_server.audit import log_tool_call
from linux_mcp_server.commands import get_command
from linux_mcp_server.config import CONFIG
from linux_mcp_server.models import LogEntries
from linux_mcp_server.server import mcp
from linux_mcp_server.utils import StrEnum
from linux_mcp_server.utils.decorators import disallow_local_execution_in_containers
from linux_mcp_server.utils.platform import detect_platform
from linux_mcp_server.utils.platform import Platform
from linux_mcp_server.utils.types import Host
from linux_mcp_server.utils.validation import is_empty_output
from linux_mcp_server.utils.validation import validate_path


_PRIORITY_TO_MACOS_LEVEL = {
    "emerg": "default",
    "alert": "default",
    "crit": "default",
    "err": "default",
    "error": "default",
    "warning": "default",
    "warn": "default",
    "notice": "info",
    "info": "info",
    "debug": "debug",
    "0": "default",
    "1": "default",
    "2": "default",
    "3": "default",
    "4": "default",
    "5": "info",
    "6": "info",
    "7": "debug",
}


_ABSOLUTE_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$")


def _macos_log_show_time_args(since: str) -> tuple[str, ...]:
    """Translate a journalctl-style ``since`` value into ``log show`` time args.

    Returns either ``("--last", DURATION)`` for relative inputs or
    ``("--start", "YYYY-MM-DD HH:MM:SS")`` for absolute timestamps. Defaults to
    the last hour when ``since`` is empty or unrecognised.
    """
    s = since.strip()
    if not s:
        return ("--last", "1h")
    lower = s.lower()
    if lower == "today":
        return ("--last", "1d")
    if lower == "yesterday":
        return ("--last", "2d")
    if s.startswith("-"):
        return ("--last", s.lstrip("-"))
    if _ABSOLUTE_TS_RE.match(s):
        # log show accepts "YYYY-MM-DD HH:MM:SS"; pad missing time as midnight.
        if "T" in s:
            s = s.replace("T", " ")
        if " " not in s:
            s = f"{s} 00:00:00"
        elif s.count(":") == 1:
            s = f"{s}:00"
        return ("--start", s)
    return ("--last", "1h")


class Transport(StrEnum):
    """Valid journalctl transport types for filtering journal entries.

    Transports identify the source/mechanism that submitted log messages to the journal.

    AUDIT - Linux audit subsystem messages (security events, syscall auditing)
    DRIVER - Kernel driver messages logged via dev_printk().
    JOURNAL - Messages logged directly to the journal via sd_journal_* APIs.
    KERNEL - Kernel ring buffer messages (dmesg/printk).
    STDOUT - stdout/stderr from services with StandardOutput/StandardError=journal.
    SYSLOG - Messages received via the syslog socket (/dev/log).
    """

    AUDIT = "audit"
    DRIVER = "driver"
    JOURNAL = "journal"
    KERNEL = "kernel"
    STDOUT = "stdout"
    SYSLOG = "syslog"


async def _get_journal_logs(
    lines: int,
    host: Host | None = None,
    unit: str | None = None,
    priority: str | None = None,
    since: str | None = None,
    transport: Transport | None = None,
) -> tuple[int, str, str]:
    """Execute journalctl command with optional filters.

    Args:
        lines: Number of log lines to retrieve.
        host: Optional remote host address.
        unit: Filter by systemd unit name.
        priority: Filter by priority level.
        since: Filter entries since specified time.
        transport: Filter by journal transport.

    Returns:
        Tuple of (returncode, stdout, stderr) from the command execution.

    Raises:
        FileNotFoundError: If journalctl command is not available.
    """
    cmd = get_command("journal_logs", platform=Platform.LINUX)
    return await cmd.run(
        host=host,
        lines=lines,
        unit=unit,
        priority=priority,
        since=since,
        transport=transport,
    )


async def _get_macos_logs(
    host: Host | None = None,
    time_flag: str = "--last",
    time_value: str = "1h",
    subsystem: str | None = None,
    process: str | None = None,
    predicate: str | None = None,
    level: str | None = None,
) -> tuple[int, str, str]:
    """Execute macOS ``log show`` with optional filters.

    ``time_flag`` is either ``--last`` (relative durations like ``1h``) or
    ``--start`` (absolute ``YYYY-MM-DD HH:MM:SS``).
    """
    cmd = get_command("journal_logs", platform=Platform.MACOS)
    return await cmd.run(
        host=host,
        time_flag=time_flag,
        time_value=time_value,
        subsystem=subsystem,
        process=process,
        predicate=predicate,
        level=level,
    )


@mcp.tool(
    title="Get system logs",
    description="Get system logs (systemd journal on Linux, unified logging on macOS).",
    tags={"fixed", "journal", "logs", "systemd", "unified-logging", "troubleshooting"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_journal_logs(
    unit: t.Annotated[
        str,
        Field(
            description="Filter by systemd unit name/pattern on Linux or process name on macOS",
            examples=["sshd.service", "nginx", "httpd", "systemd-*", "Finder", "mDNSResponder"],
        ),
    ] = "",
    priority: t.Annotated[
        str,
        Field(
            description="Filter by syslog priority level (0-7), name, or range",
            examples=["err", "warning", "info", "debug", "3", "err..warning"],
        ),
    ] = "",
    since: t.Annotated[
        str,
        Field(
            description="Filter entries since specified time (absolute or relative)",
            examples=["today", "yesterday", "-1h", "-30m", "-7d", "2025-01-15 10:00:00"],
        ),
    ] = "",
    transport: t.Annotated[
        Transport | None,
        "Filter by journal transport on Linux (e.g., 'audit', 'kernel', 'syslog'); ignored on macOS",
    ] = None,
    process: t.Annotated[
        str,
        Field(
            description="macOS unified logging process filter (overrides unit for macOS when set)",
            examples=["Finder", "mDNSResponder", "kernel", "loginwindow"],
        ),
    ] = "",
    subsystem: t.Annotated[
        str,
        Field(
            description="macOS unified logging subsystem filter",
            examples=["com.apple.TimeMachine", "com.apple.network", "com.apple.securityd"],
        ),
    ] = "",
    predicate: t.Annotated[
        str,
        Field(
            description="macOS unified logging predicate",
            examples=["eventMessage CONTAINS 'error'", "category == 'default'"],
        ),
    ] = "",
    level: t.Annotated[
        str,
        Field(description="macOS unified logging level", examples=["default", "info", "debug"]),
    ] = "",
    lines: t.Annotated[int, Field(description="Number of log lines to retrieve. Default: 100", ge=1, le=10_000)] = 100,
    host: Host = None,
) -> LogEntries:
    """Get system logs.

    On Linux, retrieves entries from the systemd journal with optional filtering
    by unit, priority level, time range, and transport. To get audit logs, use
    transport='audit'.

    On macOS, retrieves unified log entries with optional process, subsystem,
    predicate, level, and time filters. ``unit`` is treated as a process filter
    when ``process`` is not set.
    """
    platform = await detect_platform(host)

    if platform == Platform.MACOS:
        time_flag, time_value = _macos_log_show_time_args(since)
        returncode, stdout, stderr = await _get_macos_logs(
            host=host,
            time_flag=time_flag,
            time_value=time_value,
            process=process or unit or None,
            subsystem=subsystem or None,
            predicate=predicate or None,
            level=level or (_PRIORITY_TO_MACOS_LEVEL.get(priority.strip().lower()) if priority else None),
        )
    else:
        returncode, stdout, stderr = await _get_journal_logs(
            lines=lines, host=host, unit=unit, priority=priority, since=since, transport=transport
        )

    if returncode != 0:
        raise ToolError(f"Error reading journal logs: {stderr}")

    if is_empty_output(stdout):
        raise ToolError("No journal entries found matching the criteria.")

    entries = [line for line in stdout.strip().splitlines() if line]

    # macOS `log show` has no native line-limit flag — slice in Python.
    if platform == Platform.MACOS:
        entries = entries[-lines:]

    return LogEntries(
        entries=entries,
        unit=unit,
    )


@mcp.tool(
    title="Read log file",
    description="Read a specific log file.",
    tags={"fixed", "files", "logs", "troubleshooting"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def read_log_file(
    log_path: t.Annotated[
        Path,
        BeforeValidator(validate_path),
        Field(
            description="Absolute path to the log file (must be in allowed list)",
            examples=["/var/log/messages", "/var/log/secure", "/var/log/audit/audit.log", "/var/log/dnf.log"],
        ),
    ],
    lines: t.Annotated[int, Field(description="Number of lines to retrieve from the end.", ge=1, le=10_000)] = 100,
    host: Host = None,
) -> LogEntries:
    """Read a specific log file.

    Retrieves the last N lines from a log file. The file path must be in the
    allowed list configured via LINUX_MCP_ALLOWED_LOG_PATHS environment variable.
    """
    # Get allowed log paths from environment variable
    allowed_paths_env = CONFIG.allowed_log_paths

    if not allowed_paths_env:
        raise ToolError(
            "No log files are allowed. Set LINUX_MCP_ALLOWED_LOG_PATHS environment variable "
            "with comma-separated list of allowed log file paths."
        )

    allowed_paths = [Path(p.strip()) for p in allowed_paths_env.split(",") if p.strip()]

    if not host:
        # For local execution, resolve and check against allowlist
        requested_path = log_path.resolve()

        is_allowed = False
        for allowed_path in allowed_paths:
            allowed_resolved = Path(allowed_path).resolve()
            if requested_path == allowed_resolved:
                is_allowed = True
                break

        if not is_allowed:
            raise ToolError(f"Access to log file '{log_path}' is not allowed.")

        if not requested_path.exists():
            raise ToolError(f"Log file not found: {log_path}")

        if not requested_path.is_file():
            raise ToolError(f"Path is not a file: {log_path}")

        log_path_str = str(requested_path)
    else:
        # For remote execution, check against allowlist without resolving
        if log_path not in allowed_paths:
            raise ToolError(f"Access to log file '{log_path}' is not allowed.")

        log_path_str = str(log_path)

    cmd = get_command("read_log_file")
    returncode, stdout, stderr = await cmd.run(host=host, lines=lines, log_path=log_path_str)

    if returncode != 0:
        if "Permission denied" in stderr:
            raise ToolError(f"Permission denied reading log file: {log_path}")

        raise ToolError(f"Error reading log file: {stderr}")

    if is_empty_output(stdout):
        raise ToolError(f"Log file is empty: {log_path}")

    entries = [line for line in stdout.strip().splitlines() if line]

    return LogEntries(entries=entries, path=log_path)
