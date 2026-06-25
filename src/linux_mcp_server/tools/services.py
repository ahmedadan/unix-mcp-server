"""Service management tools."""

import typing as t

from pathlib import PurePosixPath

from mcp.types import ToolAnnotations
from pydantic import Field

from linux_mcp_server.audit import log_tool_call
from linux_mcp_server.commands import get_command
from linux_mcp_server.formatters import format_launchd_service_status
from linux_mcp_server.formatters import format_launchd_services_list
from linux_mcp_server.formatters import format_service_logs
from linux_mcp_server.formatters import format_service_status
from linux_mcp_server.formatters import format_services_list
from linux_mcp_server.models import LaunchdService
from linux_mcp_server.parsers import parse_launchctl_list
from linux_mcp_server.parsers import parse_launchctl_print
from linux_mcp_server.parsers import parse_launchctl_print_domain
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

    On macOS: Retrieves launchd services from system, GUI, and user bootstrap domains with their label, PID,
    status, and exit code.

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
    """List launchd services across common macOS bootstrap domains."""
    cmd = get_command("list_services_macos_domain")
    services: list[LaunchdService] = []
    errors = []

    for domain in await _candidate_launchd_domains(host):
        returncode, stdout, stderr = await cmd.run(host=host, domain=domain)
        if returncode != 0:
            errors.append(f"{domain}: {stderr.strip()}")
            continue
        services.extend(parse_launchctl_print_domain(stdout, domain))

    # Fallback to launchctl list if domain printing is unavailable for some reason.
    if not services:
        list_cmd = get_command("list_services", platform=Platform.MACOS)
        returncode, stdout, stderr = await list_cmd.run(host=host)
        if returncode != 0:
            error_text = "; ".join(errors) or stderr
            return f"Error listing services: {error_text}"
        services = parse_launchctl_list(stdout)

    services.sort(key=lambda svc: (svc.domain, svc.label))
    running_count, total_count = parse_launchd_service_count(services)

    return format_launchd_services_list(services, running_count, total_count)


@mcp.tool(
    title="Get service status",
    description="Get detailed status of a specific service (systemd on Linux, launchd on macOS).",
    tags={"fixed", "services", "systemd", "launchd"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_service_status(
    service_name: t.Annotated[
        str,
        Field(
            description="Name of the systemd service or launchd label",
            examples=[
                "sshd",
                "NetworkManager",
                "auditd",
                "com.apple.Finder",
                "com.apple.mDNSResponder.reloaded",
            ],
        ),
    ],
    host: Host = None,
) -> str:
    """Get status of a specific service.

    On Linux, retrieves systemd active/enabled state, main PID, memory usage,
    CPU time, and recent journal entries. On macOS, retrieves launchd state,
    PID, plist path, program, and domain.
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


async def _candidate_launchd_domains(host: Host) -> list[str]:
    """Return common launchd domains for the current user/session."""
    from linux_mcp_server.connection.ssh import execute_with_fallback

    _, uid_out, _ = await execute_with_fallback(("id", "-u"), host=host)
    uid = uid_out.strip() if isinstance(uid_out, str) else uid_out.decode("utf-8", errors="replace").strip()
    return [d for d in ("system", f"gui/{uid}" if uid else "", f"user/{uid}" if uid else "") if d]


def _split_launchd_domain_label(service_name: str) -> tuple[str | None, str]:
    first_segment = service_name.split("/", 1)[0]
    if first_segment in {"system", "gui", "user"} and "/" in service_name:
        domain, label = service_name.rsplit("/", 1)
        return domain, label
    return None, service_name


async def _get_launchd_service_macos(service_name: str, host: Host) -> tuple[LaunchdService | None, str]:
    """Look up a launchd service by label across common domains.

    macOS services live in different domains (system, gui/<uid>, user/<uid>).
    Users may also pass a fully qualified domain/label such as
    ``gui/501/com.apple.Finder``.
    """
    cmd = get_command("service_status", platform=Platform.MACOS)
    explicit_domain, label = _split_launchd_domain_label(service_name)
    domains = [explicit_domain] if explicit_domain is not None else await _candidate_launchd_domains(host)

    last_stderr = ""
    for domain in domains:
        _, stdout, stderr = await cmd.run(host=host, service_name=label, domain=domain)
        if stdout.strip():
            service = parse_launchctl_print(stdout, label)
            service.domain = domain
            return service, ""
        last_stderr = stderr

    if explicit_domain is None:
        resolved = await _find_launchd_label_variant(label, domains, host)
        if resolved is not None:
            domain, resolved_label = resolved
            _, stdout, stderr = await cmd.run(host=host, service_name=resolved_label, domain=domain)
            if stdout.strip():
                service = parse_launchctl_print(stdout, resolved_label)
                service.domain = domain
                return service, ""
            last_stderr = stderr

    return None, f"Service '{service_name}' not found in launchd domains {domains}. {last_stderr}".strip()


async def _find_launchd_label_variant(label: str, domains: list[str], host: Host) -> tuple[str, str] | None:
    """Find common launchd label variants such as ``.reloaded`` jobs."""
    cmd = get_command("list_services_macos_domain")
    for domain in domains:
        returncode, stdout, _ = await cmd.run(host=host, domain=domain)
        if returncode != 0:
            continue
        services = parse_launchctl_print_domain(stdout, domain)
        for service in services:
            if service.label == label or service.label.startswith(f"{label}."):
                return domain, service.label
    return None


def _launchd_log_process_name(service: LaunchdService | None, fallback_label: str) -> str:
    """Return the process name expected by ``log show --process``."""
    if service and service.program:
        return PurePosixPath(service.program).name
    if service and service.program_arguments:
        return PurePosixPath(service.program_arguments[0]).name
    return fallback_label.rsplit("/", 1)[-1].rsplit(".", 1)[-1]


async def _get_service_status_macos(service_name: str, host: Host) -> str:
    service, error = await _get_launchd_service_macos(service_name, host)
    if service is None:
        return error
    return format_launchd_service_status(service)


@mcp.tool(
    title="Get service logs",
    description="Get recent logs for a specific service (journalctl on Linux, unified logging on macOS).",
    tags={"fixed", "logs", "services", "systemd", "launchd", "troubleshooting"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_service_logs(
    service_name: t.Annotated[
        str,
        Field(
            description="Name of the systemd service or launchd label",
            examples=[
                "sshd",
                "NetworkManager",
                "auditd",
                "com.apple.Finder",
                "com.apple.mDNSResponder.reloaded",
            ],
        ),
    ],
    lines: t.Annotated[int, Field(description="Number of log lines to retrieve.", ge=1, le=10_000)] = 50,
    host: Host = None,
) -> str:
    """Get recent logs for a specific service.

    On Linux, retrieves journal entries for the specified systemd unit. On
    macOS, resolves the launchd label to its executable name and searches the
    unified log for that process.
    """
    platform = await detect_platform(host)

    if platform == Platform.MACOS:
        # macOS `log show --process` expects the executable basename, not the
        # launchd label. Resolve the label via launchctl print first.
        service, _ = await _get_launchd_service_macos(service_name, host)
        process = _launchd_log_process_name(service, service_name)
        cmd = get_command("service_logs", platform=Platform.MACOS)
        returncode, stdout, stderr = await cmd.run(host=host, time_spec="1h", process=process)
        if returncode != 0:
            return f"Error getting service logs: {stderr}"
        if is_empty_output(stdout):
            return f"No log entries found for service '{service_name}' (process '{process}') in the last hour."
        # log show has no -n; slice in Python.
        entries = [line for line in stdout.splitlines() if line]
        sliced = "\n".join(entries[-lines:])
        return format_service_logs(sliced, f"{service_name} ({process})", lines)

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
