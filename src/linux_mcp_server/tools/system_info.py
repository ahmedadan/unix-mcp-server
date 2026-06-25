"""System information tools."""

import json
import typing as t

from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from linux_mcp_server.audit import log_tool_call
from linux_mcp_server.commands import get_command
from linux_mcp_server.commands import get_command_group
from linux_mcp_server.models import CpuInfo
from linux_mcp_server.models import DiskUsage
from linux_mcp_server.models import SystemInfo
from linux_mcp_server.models import SystemMemory
from linux_mcp_server.parsers import parse_cpu_info
from linux_mcp_server.parsers import parse_df_posix
from linux_mcp_server.parsers import parse_free_output
from linux_mcp_server.parsers import parse_macos_cpu_info
from linux_mcp_server.parsers import parse_macos_memory_info
from linux_mcp_server.parsers import parse_macos_system_info
from linux_mcp_server.parsers import parse_mount_fstypes
from linux_mcp_server.parsers import parse_system_info
from linux_mcp_server.server import mcp
from linux_mcp_server.utils.decorators import disallow_local_execution_in_containers
from linux_mcp_server.utils.platform import detect_platform
from linux_mcp_server.utils.platform import Platform
from linux_mcp_server.utils.types import Host
from linux_mcp_server.utils.validation import is_successful_output


@mcp.tool(
    title="Get system information",
    description="Get basic system information such as operating system, distribution, kernel version, uptime, and last boot time.",
    tags={"fixed", "hardware", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_system_information(
    host: Host = None,
) -> SystemInfo:
    """Get basic system information.

    Retrieves hostname, OS name/version, kernel version, architecture,
    system uptime, and last boot time.
    """
    platform = await detect_platform(host)
    group_name = "system_info_macos" if platform == Platform.MACOS else "system_info"
    group = get_command_group(group_name)
    results = {}

    for name, cmd in group.commands.items():
        returncode, stdout, _ = await cmd.run(host=host)
        if is_successful_output(returncode, stdout):
            results[name] = stdout

    if platform == Platform.MACOS:
        return parse_macos_system_info(results)
    return parse_system_info(results)


@mcp.tool(
    title="Get CPU information",
    description="Get CPU information.",
    tags={"fixed", "cpu", "hardware", "performance", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_cpu_information(
    host: Host = None,
) -> CpuInfo:
    """Get CPU information.

    Retrieves CPU model, core counts (logical and physical), frequency,
    and current load averages (1, 5, and 15 minute).
    """
    platform = await detect_platform(host)
    group_name = "cpu_info_macos" if platform == Platform.MACOS else "cpu_info"
    group = get_command_group(group_name)
    results = {}

    for name, cmd in group.commands.items():
        returncode, stdout, _ = await cmd.run(host=host)
        if is_successful_output(returncode, stdout):
            results[name] = stdout

    if platform == Platform.MACOS:
        return parse_macos_cpu_info(results)
    return parse_cpu_info(results)


@mcp.tool(
    title="Get memory information",
    description="Get detailed memory including physical and swap.",
    tags={"fixed", "hardware", "memory", "performance", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_memory_information(
    host: Host = None,
) -> SystemMemory:
    """Get memory information.

    Retrieves physical RAM and swap usage including total, used, free,
    shared, buffers, cached, and available memory.
    """
    platform = await detect_platform(host)

    if platform == Platform.MACOS:
        return await _get_memory_macos(host)

    free_cmd = get_command("memory_info", "free")
    try:
        returncode, stdout, stderr = await free_cmd.run(host=host)
    except Exception as e:
        raise ToolError(f"Error gathering memory information: {str(e)}") from e

    if not is_successful_output(returncode, stdout):
        raise ToolError(f"Unable to retrieve memory information: {stderr}")
    return parse_free_output(stdout)


async def _get_memory_macos(host: Host) -> SystemMemory:
    group = get_command_group("memory_info_macos")
    results: dict[str, str] = {}
    for name, cmd in group.commands.items():
        try:
            returncode, stdout, _ = await cmd.run(host=host)
        except Exception as e:
            raise ToolError(f"Error gathering memory information: {str(e)}") from e
        if is_successful_output(returncode, stdout):
            results[name] = stdout

    if "memsize" not in results or "vm_stat" not in results:
        raise ToolError("Unable to retrieve memory information from sysctl/vm_stat")
    return parse_macos_memory_info(results)


@mcp.tool(
    title="Get disk usage",
    description="Get detailed disk space information including size, mount points, and utilization.",
    tags={"fixed", "disk", "filesystem", "storage", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_disk_usage(
    host: Host = None,
) -> DiskUsage:
    """Get disk usage information.

    Retrieves filesystem usage for all mounted volumes including size,
    used/available space, utilization percentage, and mount points.
    """
    platform = await detect_platform(host)
    cmd = get_command("disk_usage", platform=platform)

    try:
        returncode, stdout, stderr = await cmd.run(host=host)
    except Exception as e:
        raise ToolError(f"Error gathering disk usage information: {str(e)}") from e

    if not is_successful_output(returncode, stdout):
        raise ToolError(f"Unable to retrieve disk usage information: {stderr}")

    if platform == Platform.MACOS:
        # Enrich df rows with fstype from `mount`, which df -k -P doesn't include.
        mount_fstypes: dict[str, str] = {}
        try:
            mount_cmd = get_command("disk_fstype_macos")
            m_rc, m_out, _ = await mount_cmd.run(host=host)
            if is_successful_output(m_rc, m_out):
                mount_fstypes = parse_mount_fstypes(m_out)
        except Exception:
            pass
        return parse_df_posix(stdout, mount_fstypes=mount_fstypes)

    try:
        data = json.loads(stdout)
        return DiskUsage.model_validate(data)
    except (json.JSONDecodeError, ValueError) as e:
        raise ToolError(f"Error parsing disk usage information: {str(e)}") from e


@mcp.tool(
    title="Get macOS diagnostics",
    description="Get macOS-specific diagnostics for power, security, Time Machine, and network configuration.",
    tags={"fixed", "macos", "power", "security", "network", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_macos_diagnostics(
    include_software_updates: t.Annotated[
        bool,
        Field(
            description="Also run softwareupdate -l. This can be slow and may require network access.",
        ),
    ] = False,
    host: Host = None,
) -> dict[str, str]:
    """Get useful macOS-only diagnostic state.

    This read-only tool surfaces common macOS support checks: battery/power and
    thermal state, SIP/Gatekeeper/FileVault status, Time Machine local
    snapshots, DNS/network configuration, and optionally available software
    updates.
    """
    platform = await detect_platform(host)
    if platform != Platform.MACOS:
        raise ToolError("get_macos_diagnostics is only available for macOS targets.")

    group = get_command_group("macos_diagnostics")
    results: dict[str, str] = {}
    for name, cmd in group.commands.items():
        if name == "software_updates" and not include_software_updates:
            continue
        try:
            returncode, stdout, stderr = await cmd.run(host=host)
        except FileNotFoundError:
            results[name] = f"{name} command not available"
            continue
        except Exception as e:
            results[name] = f"Error retrieving {name}: {str(e)}"
            continue

        output = stdout.strip() or stderr.strip()
        if returncode == 0 or output:
            results[name] = output
        else:
            results[name] = f"Command failed with return code {returncode}"

    return results


@mcp.tool(
    title="Get hardware information",
    description="Get hardware information such as CPU details, PCI devices, USB devices, and hardware information from DMI.",
    tags={"fixed", "hardware", "system"},
    annotations=ToolAnnotations(readOnlyHint=True),
)
@log_tool_call
@disallow_local_execution_in_containers
async def get_hardware_information(
    host: Host = None,
) -> dict[str, str | list[str]]:
    """Get hardware information.

    Retrieves detailed hardware inventory including CPU specifications,
    PCI devices, USB devices, and DMI/SMBIOS data (system manufacturer,
    model, BIOS version, etc.). Some information may require root privileges.
    """
    platform = await detect_platform(host)
    group_name = "hardware_info_macos" if platform == Platform.MACOS else "hardware_info"
    group = get_command_group(group_name)
    results: dict[str, str | list[str]] = {}

    for name, cmd in group.commands.items():
        try:
            returncode, stdout, stderr = await cmd.run(host=host)
            if is_successful_output(returncode, stdout):
                # `system_profiler` output is large but useful as a single blob;
                # the Linux `lscpu` blob is kept whole too. Other Linux commands
                # historically returned lists of lines.
                if platform == Platform.MACOS or name == "lscpu":
                    results[name] = stdout
                else:
                    results[name] = stdout.splitlines()
            else:
                results[name] = f"Error retrieving {name}: {stderr}"
        except FileNotFoundError:
            results[name] = f"{name} command not available"
        except Exception as e:
            raise ToolError(f"Error gathering hardware information: {str(e)}") from e

    return results
