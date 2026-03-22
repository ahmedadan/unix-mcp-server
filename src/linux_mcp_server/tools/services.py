"""Service management tools."""

import typing as t

from mcp.types import ToolAnnotations
from pydantic import Field

from linux_mcp_server.audit import log_tool_call
from linux_mcp_server.commands import get_command
from linux_mcp_server.formatters import format_launchd_service_status
from linux_mcp_server.formatters import format_launchd_services_list
from linux_mcp_server.formatters import format_service_logs
from linux_mcp_server.formatters import format_service_status
from linux_mcp_server.formatters import format_services_list
from linux_mcp_server.parsers import parse_launchctl_list
from linux_mcp_server.parsers import parse_launchctl_print
from linux_mcp_server.parsers import parse_launchd_service_count
from linux_mcp_server.parsers import parse_service_count
from linux_mcp_server.server import mcp
from linux_mcp_server.utils.decorators import disallow_local_execution_in_containers
from linux_mcp_server.utils.platform import detect_platform
from linux_mcp_server.utils.platform import Platform
from linux_mcp_server.utils.types import Host
from linux_mcp_server.utils.validation import is_empty_output


@mcp.tool(
    title="List services",
    description="List all services (systemd on Linux, launchd on macOS).",
    tags={"fixed", "services", "systemd", "launchd"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def list_services(
    host: Host = None,
) -> str:
    """List all services.

    On Linux: Retrieves all systemd service units with their load state, active state,
    sub-state, and description.

    On macOS: Retrieves all launchd services with their label, PID, status, and exit code.

    Also includes a count of currently running services.
    """
    try:
        platform = await detect_platform(host)

        if platform == Platform.MACOS:
            return await _list_services_macos(host)
        else:
            return await _list_services_linux(host)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error listing services: {str(e)}"


async def _list_services_linux(host: Host) -> str:
    """List systemd services on Linux."""
    cmd = get_command("list_services", platform=Platform.LINUX)
    returncode, stdout, stderr = await cmd.run(host=host)

    if returncode != 0:
        return f"Error listing services: {stderr}"

    # Get running services count
    running_cmd = get_command("running_services", platform=Platform.LINUX)
    returncode_summary, stdout_summary, _ = await running_cmd.run(host=host)

    running_count = None
    if returncode_summary == 0:
        running_count = parse_service_count(stdout_summary)

    return format_services_list(stdout, running_count)


async def _list_services_macos(host: Host) -> str:
    """List launchd services on macOS."""
    cmd = get_command("list_services", platform=Platform.MACOS)
    returncode, stdout, stderr = await cmd.run(host=host)

    if returncode != 0:
        return f"Error listing services: {stderr}"

    services = parse_launchctl_list(stdout)
    running_count, total_count = parse_launchd_service_count(services)

    return format_launchd_services_list(services, running_count, total_count)


@mcp.tool(
    title="Get service status",
    description="Get detailed status of a specific systemd service.",
    tags={"fixed", "services", "systemd"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_service_status(
    service_name: t.Annotated[
        str,
        Field(
            description="Name of the systemd service",
            examples=["sshd", "NetworkManager", "auditd", "rsyslog", "crond", "firewalld"],
        ),
    ],
    host: Host = None,
) -> str:
    """Get status of a specific systemd service.

    Retrieves detailed service information including active/enabled state,
    main PID, memory usage, CPU time, and recent log entries from the journal.
    """
    platform = await detect_platform(host)

    if platform == Platform.MACOS:
        return await _get_service_status_macos(service_name, host)

    # Ensure service name has .service suffix if not present
    if not service_name.endswith(".service") and "." not in service_name:
        service_name = f"{service_name}.service"

    cmd = get_command("service_status", platform=platform)
    _, stdout, stderr = await cmd.run(host=host, service_name=service_name)

    # Note: systemctl status returns non-zero for inactive services, but that's expected
    if not stdout and stderr:
        # Service not found
        if "not found" in stderr.lower() or "could not be found" in stderr.lower():
            return f"Service '{service_name}' not found on this system."
        return f"Error getting service status: {stderr}"

    return format_service_status(stdout, service_name)


async def _get_service_status_macos(service_name: str, host: Host) -> str:
    """Look up a launchd service by label across the common domains.

    macOS services live in different domains (system, gui/<uid>, user/<uid>).
    Try each in turn until one returns a service.
    """
    cmd = get_command("service_status", platform=Platform.MACOS)
    uid_cmd = ("id", "-u")
    from linux_mcp_server.connection.ssh import execute_with_fallback

    _, uid_out, _ = await execute_with_fallback(uid_cmd, host=host)
    uid = uid_out.strip() if isinstance(uid_out, str) else uid_out.decode("utf-8", errors="replace").strip()

    domains = [d for d in ("system", f"gui/{uid}" if uid else "", f"user/{uid}" if uid else "") if d]
    last_stderr = ""
    for domain in domains:
        _, stdout, stderr = await cmd.run(host=host, service_name=service_name, domain=domain)
        if stdout.strip():
            service = parse_launchctl_print(stdout, service_name)
            service.domain = domain
            return format_launchd_service_status(service)
        last_stderr = stderr
    return f"Service '{service_name}' not found in launchd domains {domains}. {last_stderr}".strip()


@mcp.tool(
    title="Get service logs",
    description="Get recent logs for a specific systemd service.",
    tags={"fixed", "logs", "services", "systemd", "troubleshooting"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_service_logs(
    service_name: t.Annotated[
        str,
        Field(
            description="Name of the systemd service",
            examples=["sshd", "NetworkManager", "auditd", "rsyslog", "crond", "firewalld"],
        ),
    ],
    lines: t.Annotated[int, Field(description="Number of log lines to retrieve.", ge=1, le=10_000)] = 50,
    host: Host = None,
) -> str:
    """Get recent logs for a specific systemd service.

    Retrieves journal entries for the specified service unit, including
    timestamps, priority levels, and log messages.
    """
    platform = await detect_platform(host)

    if platform == Platform.MACOS:
        # macOS `log show` filters by process name (the binary basename), not a
        # systemd unit. Use the supplied service label as-is — it will match for
        # processes whose path/argv matches.
        cmd = get_command("service_logs", platform=Platform.MACOS)
        returncode, stdout, stderr = await cmd.run(host=host, time_spec="1h", process=service_name)
        if returncode != 0:
            return f"Error getting service logs: {stderr}"
        if is_empty_output(stdout):
            return f"No log entries found for service '{service_name}' in the last hour."
        # log show has no -n; slice in Python.
        entries = [line for line in stdout.splitlines() if line]
        sliced = "\n".join(entries[-lines:])
        return format_service_logs(sliced, service_name, lines)

    # Ensure service name has .service suffix if not present
    if not service_name.endswith(".service") and "." not in service_name:
        service_name = f"{service_name}.service"

    cmd = get_command("service_logs", platform=platform)
    returncode, stdout, stderr = await cmd.run(host=host, service_name=service_name, lines=lines)

    if returncode != 0:
        if "not found" in stderr.lower() or "no entries" in stderr.lower():
            return f"No logs found for service '{service_name}'. The service may not exist or has no log entries."
        return f"Error getting service logs: {stderr}"

    if is_empty_output(stdout):
        return f"No log entries found for service '{service_name}'."

    return format_service_logs(stdout, service_name, lines)
