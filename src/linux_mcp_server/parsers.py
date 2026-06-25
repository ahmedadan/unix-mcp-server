"""Shared output parsers for command results.

This module provides functions to parse raw command output into
structured data that can be used by formatters.
"""

import plistlib
import re

from pathlib import Path

from linux_mcp_server.models import BlockDevice
from linux_mcp_server.models import BlockDevices
from linux_mcp_server.models import CpuInfo
from linux_mcp_server.models import DiskUsage
from linux_mcp_server.models import FilesystemInfo
from linux_mcp_server.models import LaunchdService
from linux_mcp_server.models import LaunchdServiceStatus
from linux_mcp_server.models import ListeningPort
from linux_mcp_server.models import MemoryInfo
from linux_mcp_server.models import NetworkConnection
from linux_mcp_server.models import NetworkInterface
from linux_mcp_server.models import NodeEntry
from linux_mcp_server.models import ProcessInfo
from linux_mcp_server.models import SwapInfo
from linux_mcp_server.models import SystemInfo
from linux_mcp_server.models import SystemMemory


def parse_ss_connections(stdout: str) -> list[NetworkConnection]:
    """Parse ss -tunap output into NetworkConnection objects.

    Args:
        stdout: Raw output from ss -tunap command.

    Returns:
        List of NetworkConnection objects.
    """
    connections = []
    lines = stdout.strip().split("\n")

    # Skip header line
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue

        # ss output format: Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process
        protocol = parts[0].upper()
        state = parts[1] if protocol == "TCP" else "UNCONN"

        # Parse local address
        local = parts[4] if len(parts) > 4 else ""
        if ":" in local:
            local_addr, local_port = local.rsplit(":", 1)
        else:
            local_addr, local_port = local, ""

        # Parse remote address
        remote = parts[5] if len(parts) > 5 else ""
        if ":" in remote:
            remote_addr, remote_port = remote.rsplit(":", 1)
        else:
            remote_addr, remote_port = remote, ""

        # Parse process info (last column if present)
        process = ""
        if len(parts) > 6:
            process = " ".join(parts[6:])

        connections.append(
            NetworkConnection(
                protocol=protocol,
                state=state,
                local_address=local_addr,
                local_port=local_port,
                remote_address=remote_addr,
                remote_port=remote_port,
                process=process,
            )
        )

    return connections


def parse_ss_listening(stdout: str) -> list[ListeningPort]:
    """Parse ss -tulnp output into ListeningPort objects.

    Args:
        stdout: Raw output from ss -tulnp command.

    Returns:
        List of ListeningPort objects.
    """
    ports = []
    lines = stdout.strip().split("\n")

    # Skip header line
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue

        protocol = parts[0].upper()

        # Parse local address
        local = parts[4] if len(parts) > 4 else ""
        if ":" in local:
            local_addr, local_port = local.rsplit(":", 1)
        else:
            local_addr, local_port = local, ""

        # Parse process info
        process = ""
        if len(parts) > 6:
            process = " ".join(parts[6:])

        ports.append(
            ListeningPort(
                protocol=protocol,
                local_address=local_addr,
                local_port=local_port,
                process=process,
            )
        )

    return ports


def parse_ps_output(stdout: str) -> list[ProcessInfo]:
    """Parse ps aux output into ProcessInfo objects.

    Args:
        stdout: Raw output from ps aux command.

    Returns:
        List of ProcessInfo objects.
    """
    processes = []
    lines = stdout.strip().split("\n")

    # Skip header line
    for line in lines[1:]:
        parts = line.split(None, 10)  # Split into max 11 parts
        if len(parts) < 11:
            continue

        try:
            processes.append(
                ProcessInfo(
                    user=parts[0],
                    pid=int(parts[1]),
                    cpu_percent=float(parts[2]),
                    mem_percent=float(parts[3]),
                    vsz=int(parts[4]),
                    rss=int(parts[5]),
                    tty=parts[6],
                    stat=parts[7],
                    start=parts[8],
                    time=parts[9],
                    command=parts[10] if len(parts) > 10 else "",
                )
            )
        except ValueError:
            # Silently skip invalid process lines
            continue

    return processes


def parse_os_release(stdout: str) -> dict[str, str]:
    """Parse /etc/os-release content into key-value pairs.

    Args:
        stdout: Raw content of /etc/os-release file.

    Returns:
        Dictionary of key-value pairs.
    """
    result = {}
    for line in stdout.strip().split("\n"):
        line = line.strip()
        if "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip('"')
    return result


def parse_free_output(stdout: str) -> SystemMemory:
    """Parse free -b -w output into SystemMemory object.

    Args:
        stdout: Raw output from free -b -w command.

    Returns:
        SystemMemory object containing RAM and swap info.
    """
    ram = MemoryInfo(total=0, used=0, free=0)
    swap = None

    lines = stdout.strip().split("\n")
    for line in lines:
        if line.startswith("Mem:"):
            parts = line.split()
            if len(parts) >= 4:
                ram = MemoryInfo(
                    total=int(parts[1]),
                    used=int(parts[2]),
                    free=int(parts[3]),
                    shared=int(parts[4]) if len(parts) > 4 else 0,
                    buffers=int(parts[5]) if len(parts) > 5 else 0,
                    cached=int(parts[6]) if len(parts) > 6 else 0,
                    available=int(parts[7]) if len(parts) > 7 else int(parts[3]),
                )
        elif line.startswith("Swap:"):
            parts = line.split()
            if len(parts) >= 4:
                swap = SwapInfo(
                    total=int(parts[1]),
                    used=int(parts[2]),
                    free=int(parts[3]),
                )

    return SystemMemory(ram=ram, swap=swap)


def parse_proc_net_dev(stdout: str) -> dict[str, NetworkInterface]:
    """Parse /proc/net/dev content into NetworkInterface objects.

    Args:
        stdout: Raw content of /proc/net/dev file.

    Returns:
        Dictionary mapping interface names to NetworkInterface objects.
    """
    interfaces: dict[str, NetworkInterface] = {}
    lines = stdout.strip().split("\n")

    # Skip first two header lines
    for line in lines[2:]:
        if ":" not in line:
            continue

        name, stats = line.split(":", 1)
        name = name.strip()
        parts = stats.split()

        if len(parts) >= 16:
            interfaces[name] = NetworkInterface(
                name=name,
                rx_bytes=int(parts[0]),
                rx_packets=int(parts[1]),
                rx_errors=int(parts[2]),
                rx_dropped=int(parts[3]),
                tx_bytes=int(parts[8]),
                tx_packets=int(parts[9]),
                tx_errors=int(parts[10]),
                tx_dropped=int(parts[11]),
            )

    return interfaces


def parse_ip_brief(stdout: str) -> dict[str, NetworkInterface]:
    """Parse ip -brief address output.

    Args:
        stdout: Raw output from ip -brief address command.

    Returns:
        Dictionary mapping interface names to NetworkInterface objects.
    """
    interfaces: dict[str, NetworkInterface] = {}
    lines = stdout.strip().split("\n")

    for line in lines:
        parts = line.split()
        if len(parts) >= 2:
            name = parts[0]
            status = parts[1]
            addresses = parts[2:] if len(parts) > 2 else []

            interfaces[name] = NetworkInterface(
                name=name,
                status=status,
                addresses=addresses,
            )

    return interfaces


def parse_system_info(results: dict[str, str]) -> SystemInfo:
    """Parse system info command results into SystemInfo object.

    Args:
        results: Dictionary of command name to output.

    Returns:
        SystemInfo object.
    """
    hostname = ""
    os_name = ""
    os_version = ""
    kernel = ""
    arch = ""
    uptime = ""
    boot_time = ""

    if "hostname" in results:
        hostname = results["hostname"].strip()

    if "os_release" in results:
        os_data = parse_os_release(results["os_release"])
        os_name = os_data.get("PRETTY_NAME", "Unknown")
        os_version = os_data.get("VERSION_ID", "")

    if "kernel" in results:
        kernel = results["kernel"].strip()

    if "arch" in results:
        arch = results["arch"].strip()

    if "uptime" in results:
        uptime = results["uptime"].strip()

    if "boot_time" in results:
        boot_time = results["boot_time"].strip()

    return SystemInfo(
        hostname=hostname,
        os_name=os_name,
        os_version=os_version,
        kernel=kernel,
        arch=arch,
        uptime=uptime,
        boot_time=boot_time,
    )


def _parse_load_avg(load_avg_str: str) -> tuple[float, float, float]:
    """Parse load average string into tuple of floats."""
    parts = load_avg_str.strip().split()
    if len(parts) >= 3:
        try:
            return float(parts[0]), float(parts[1]), float(parts[2])
        except ValueError:
            pass
    return 0.0, 0.0, 0.0


def _count_physical_cores(physical_cores_str: str) -> int:
    """Count unique physical core IDs."""
    core_ids = set()
    for line in physical_cores_str.strip().split("\n"):
        if ":" in line:
            core_id = line.split(":", 1)[1].strip()
            core_ids.add(core_id)
    return len(core_ids)


def _extract_cpu_line(top_snapshot: str) -> str:
    """Extract CPU usage line from top snapshot."""
    for line in top_snapshot.split("\n"):
        if "Cpu(s):" in line or "%Cpu" in line:
            return line.strip()
    return ""


def parse_cpu_info(results: dict[str, str]) -> CpuInfo:
    """Parse CPU info command results into CpuInfo object.

    Args:
        results: Dictionary of command name to output.

    Returns:
        CpuInfo object.
    """
    model = ""
    logical_cores = 0
    physical_cores = 0
    frequency_mhz = 0.0
    load_avg_1m, load_avg_5m, load_avg_15m = 0.0, 0.0, 0.0
    cpu_line = ""

    if "model" in results and ":" in results["model"]:
        model = results["model"].split(":", 1)[1].strip()

    if "logical_cores" in results:
        try:
            logical_cores = int(results["logical_cores"].strip())
        except ValueError:
            pass

    if "physical_cores" in results:
        physical_cores = _count_physical_cores(results["physical_cores"])

    if "frequency" in results and ":" in results["frequency"]:
        try:
            frequency_mhz = float(results["frequency"].split(":", 1)[1].strip())
        except ValueError:
            pass

    if "load_avg" in results:
        load_avg_1m, load_avg_5m, load_avg_15m = _parse_load_avg(results["load_avg"])

    if "top_snapshot" in results:
        cpu_line = _extract_cpu_line(results["top_snapshot"])

    return CpuInfo(
        model=model,
        logical_cores=logical_cores,
        physical_cores=physical_cores,
        frequency_mhz=frequency_mhz,
        load_avg_1m=load_avg_1m,
        load_avg_5m=load_avg_5m,
        load_avg_15m=load_avg_15m,
        cpu_line=cpu_line,
    )


def parse_proc_status(stdout: str) -> dict[str, str]:
    """Parse /proc/{pid}/status content into key-value pairs.

    Args:
        stdout: Raw content of /proc/{pid}/status file.

    Returns:
        Dictionary of relevant fields.
    """
    result = {}
    relevant_fields = {
        "Name",
        "State",
        "Tgid",
        "Pid",
        "PPid",
        "Threads",
        "VmPeak",
        "VmSize",
        "VmRSS",
    }

    for line in stdout.strip().split("\n"):
        if ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            if key in relevant_fields:
                result[key] = value.strip()

    return result


def parse_service_count(stdout: str) -> int:
    """Count services from systemctl list-units output.

    Args:
        stdout: Raw output from systemctl list-units command.

    Returns:
        Number of services found.
    """
    count = 0
    for line in stdout.split("\n"):
        if ".service" in line:
            count += 1
    return count


def parse_directory_listing(
    stdout: str,
    sort_by: str,
    macos: bool = False,
) -> list[NodeEntry]:
    """Parse directory listing output into NodeEntry objects.

    Args:
        stdout: Raw output from find/du command.
        sort_by: Sort field - "size", "name", or "modified".
        macos: True when output came from BSD `du -k` (multiply size by 1024).

    Returns:
        List of NodeEntry objects.
    """
    entries = []
    lines = stdout.strip().split("\n")
    last = len(lines)

    for idx, line in enumerate(lines, 1):
        if not line.strip():
            continue

        if sort_by == "size":
            # Format: SIZE\tNAME (from du -b on Linux, du -k on macOS)
            size, path = line.split("\t", 1)
            size = int(size) * (1024 if macos else 1)
            path = Path(path)
            # Omit the last line since it contains the parent directory
            if idx < last:
                entries.append(NodeEntry(size=size, name=path.name))
        elif sort_by == "modified":
            # Format: TIMESTAMP\tPATH (find -printf "%T@\t%f\n" or stat -f "%m\t%N")
            parts = line.split("\t", 1)
            if len(parts) == 2:
                try:
                    modified = float(parts[0])
                    name = Path(parts[1]).name
                    entries.append(NodeEntry(modified=modified, name=name))
                except ValueError:
                    continue
        else:
            # Format: PATH (basename from GNU -printf; full path from BSD find)
            entries.append(NodeEntry(name=Path(line.strip()).name))

    return entries


def parse_file_listing(
    stdout: str,
    sort_by: str,
    macos: bool = False,
) -> list[NodeEntry]:
    """Parse file listing output into NodeEntry objects.

    Args:
        stdout: Raw output from find command.
        sort_by: Sort field - "size", "name", or "modified".
        macos: Unused for files (kept for signature parity with parse_directory_listing).

    Returns:
        List of NodeEntry objects.
    """
    del macos  # files parsing is identical on Linux and macOS
    entries = []
    lines = stdout.strip().split("\n")

    for line in lines:
        if not line.strip():
            continue

        if sort_by == "size":
            # Format: SIZE\tPATH (find -printf "%s\t%f\n" or stat -f "%z\t%N")
            parts = line.split("\t", 1)
            if len(parts) == 2:
                try:
                    size = int(parts[0])
                    name = Path(parts[1]).name
                    entries.append(NodeEntry(size=size, name=name))
                except ValueError:
                    continue
        elif sort_by == "modified":
            # Format: TIMESTAMP\tPATH (find -printf "%T@\t%f\n" or stat -f "%m\t%N")
            parts = line.split("\t", 1)
            if len(parts) == 2:
                try:
                    modified = float(parts[0])
                    name = Path(parts[1]).name
                    entries.append(NodeEntry(modified=modified, name=name))
                except ValueError:
                    continue
        else:
            # Format: PATH (basename from GNU -printf; full path from BSD find)
            entries.append(NodeEntry(name=Path(line.strip()).name))

    return entries


# === macOS launchd parsers ===


def parse_launchctl_list(stdout: str) -> list[LaunchdService]:
    """Parse launchctl list output into LaunchdService objects.

    launchctl list output format:
        PID     Status  Label
        -       0       com.apple.some.service
        1234    0       com.apple.running.service
        -       78      com.example.failed.service

    Args:
        stdout: Raw output from launchctl list command.

    Returns:
        List of LaunchdService objects with basic info.
    """
    services = []
    lines = stdout.strip().split("\n")

    # Skip header line if present
    start_idx = 0
    if lines and lines[0].strip().startswith("PID"):
        start_idx = 1

    for line in lines[start_idx:]:
        if not line.strip():
            continue

        parts = line.split("\t")
        if len(parts) < 3:
            # Try splitting by whitespace if tabs don't work
            parts = line.split(None, 2)

        if len(parts) >= 3:
            pid_str, status_str, label = parts[0].strip(), parts[1].strip(), parts[2].strip()

            # Parse PID
            pid = None
            if pid_str != "-" and pid_str.isdigit():
                pid = int(pid_str)

            # Parse last exit status
            last_exit = None
            if status_str.lstrip("-").isdigit():
                last_exit = int(status_str)

            # Determine status based on PID presence
            if pid is not None:
                status = LaunchdServiceStatus.RUNNING
            else:
                status = LaunchdServiceStatus.STOPPED

            services.append(
                LaunchdService(
                    label=label,
                    pid=pid,
                    status=status,
                    last_exit_status=last_exit,
                )
            )

    return services


def parse_launchctl_print_domain(stdout: str, domain: str) -> list[LaunchdService]:
    """Parse ``launchctl print <domain>`` service table output.

    ``launchctl list`` only shows the caller's current bootstrap domain. The
    ``print`` form exposes system, GUI, and per-user domains, with service rows
    shaped like ``470  -  com.apple.mDNSResponder.reloaded`` or
    ``0  (pe)  com.apple.some-on-demand-service``.
    """
    services: list[LaunchdService] = []
    row_re = re.compile(r"^\s*(?P<pid>\d+|-)\s+(?P<status>\(pe\)|-|-?\d+)\s+(?P<label>\S+)\s*$")

    for line in stdout.splitlines():
        match = row_re.match(line)
        if not match:
            continue

        label = match.group("label").strip()
        if not label or label in {"=>", "{"}:
            continue

        pid_text = match.group("pid")
        pid = int(pid_text) if pid_text.isdigit() and int(pid_text) > 0 else None

        status_text = match.group("status")
        last_exit = int(status_text) if status_text.lstrip("-").isdigit() else None
        status = LaunchdServiceStatus.RUNNING if pid is not None else LaunchdServiceStatus.STOPPED

        services.append(
            LaunchdService(
                label=label,
                pid=pid,
                status=status,
                last_exit_status=last_exit,
                domain=domain,
            )
        )

    return services


def parse_launchctl_print(stdout: str, label: str) -> LaunchdService:
    """Parse launchctl print output for detailed service info.

    launchctl print output contains key-value pairs like:
        program = /usr/bin/something
        pid = 1234
        state = running

    Args:
        stdout: Raw output from launchctl print command.
        label: Service label being queried.

    Returns:
        LaunchdService object with extended details.
    """
    service = LaunchdService(label=label)
    in_arguments = False

    for line in stdout.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue

        if in_arguments:
            if stripped == "}":
                in_arguments = False
                continue
            if "=>" not in stripped and "=" not in stripped:
                service.program_arguments.append(stripped.strip('"'))
            continue

        if stripped.startswith(("system/", "gui/", "user/")) and stripped.endswith("= {"):
            domain_label = stripped.removesuffix("= {").strip()
            if "/" in domain_label:
                service.domain = domain_label.rsplit("/", 1)[0]
            continue

        if "=" not in stripped:
            continue

        # Parse key = value pairs
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()

        if key == "pid" and value.isdigit():
            service.pid = int(value)
            service.status = LaunchdServiceStatus.RUNNING
        elif key == "program":
            service.program = value.strip('"')
        elif key == "arguments" and value == "{":
            in_arguments = True
        elif key == "state":
            if "running" in value.lower():
                service.status = LaunchdServiceStatus.RUNNING
            elif "stopped" in value.lower() or "waiting" in value.lower():
                service.status = LaunchdServiceStatus.STOPPED
        elif key == "path":
            service.plist_path = value.strip('"')

    return service


def parse_launchd_service_count(services: list[LaunchdService]) -> tuple[int, int]:
    """Count running and total launchd services.

    Args:
        services: List of LaunchdService objects.

    Returns:
        Tuple of (running_count, total_count).
    """
    running = sum(1 for s in services if s.status == LaunchdServiceStatus.RUNNING)
    return running, len(services)


# === macOS system parsers ===


def parse_sw_vers(stdout: str) -> dict[str, str]:
    """Parse `sw_vers` output (ProductName / ProductVersion / BuildVersion)."""
    result = {}
    for line in stdout.strip().split("\n"):
        if ":" in line:
            key, value = line.split(":", 1)
            result[key.strip()] = value.strip()
    return result


def parse_kern_boottime(stdout: str) -> str:
    """Extract the human-readable boot timestamp from `sysctl -n kern.boottime`.

    Output looks like: ``{ sec = 1745523486, usec = 547168 } Thu Apr 24 13:18:06 2026``
    """
    if "}" in stdout:
        return stdout.split("}", 1)[1].strip()
    return stdout.strip()


def parse_uptime_bsd(stdout: str) -> str:
    """Strip the load-average tail off BSD `uptime` output, leaving the up-time phrase."""
    text = stdout.strip()
    if "load average" in text:
        text = text.split(",", text.count(",") - 2)[0] if text.count(",") >= 2 else text
    return text


def parse_macos_system_info(results: dict[str, str]) -> SystemInfo:
    """Build a :class:`SystemInfo` from the macOS command battery."""
    hostname = results.get("hostname", "").strip()
    kernel = results.get("kernel", "").strip()
    arch = results.get("arch", "").strip()

    os_name = ""
    os_version = ""
    if "sw_vers" in results:
        data = parse_sw_vers(results["sw_vers"])
        os_name = data.get("ProductName", "macOS")
        os_version = data.get("ProductVersion", "")

    uptime = results.get("uptime", "").strip()
    boot_time = parse_kern_boottime(results["boot_time"]) if "boot_time" in results else ""

    return SystemInfo(
        hostname=hostname,
        os_name=os_name,
        os_version=os_version,
        kernel=kernel,
        arch=arch,
        uptime=uptime,
        boot_time=boot_time,
    )


def parse_sysctl_loadavg(stdout: str) -> tuple[float, float, float]:
    """Parse ``sysctl -n vm.loadavg`` output ``{ 6.12 6.32 7.55 }``."""
    text = stdout.strip().strip("{}").strip()
    parts = text.split()
    if len(parts) >= 3:
        try:
            return float(parts[0]), float(parts[1]), float(parts[2])
        except ValueError:
            pass
    return 0.0, 0.0, 0.0


def parse_apple_silicon_max_freq(ioreg_plist: str | bytes) -> float:
    """Extract the max P-core frequency (MHz) from Apple Silicon IORegistry.

    ``ioreg -arc AppleARMIODevice -k voltage-states5-sram`` emits a plist whose
    ``voltage-states5-sram`` key is a binary blob of (frequency_hz_u32,
    voltage_u32) pairs for the performance cluster. Returns the highest
    frequency in MHz, or 0.0 if the data isn't present (e.g. on Intel Macs).
    """
    import struct

    if not ioreg_plist:
        return 0.0
    raw = ioreg_plist.encode("utf-8") if isinstance(ioreg_plist, str) else ioreg_plist
    try:
        entries = plistlib.loads(raw)
    except (ValueError, TypeError, plistlib.InvalidFileException):
        return 0.0
    if not isinstance(entries, list):
        return 0.0
    max_hz = 0
    for entry in entries:
        blob = entry.get("voltage-states5-sram") if isinstance(entry, dict) else None
        if not blob or len(blob) < 8 or len(blob) % 4 != 0:
            continue
        pairs = struct.unpack(f"<{len(blob) // 4}I", blob)
        # Pairs are (freq_hz, voltage_mv); take frequencies at even indices.
        for hz in pairs[0::2]:
            if hz > max_hz:
                max_hz = hz
    return max_hz / 1_000_000.0


def parse_macos_cpu_info(results: dict[str, str]) -> CpuInfo:
    """Build a :class:`CpuInfo` from sysctl outputs.

    On Apple Silicon ``hw.cpufrequency`` is empty; fall back to the IORegistry
    P-state table extracted by :func:`parse_apple_silicon_max_freq`.
    """

    def _int(key: str) -> int:
        raw = results.get(key, "").strip()
        try:
            return int(raw)
        except ValueError:
            return 0

    model = results.get("model", "").strip()
    logical_cores = _int("logical_cores")
    physical_cores = _int("physical_cores")

    freq_raw = results.get("frequency", "").strip()
    try:
        # hw.cpufrequency is in Hz on Intel; convert to MHz.
        frequency_mhz = float(freq_raw) / 1_000_000.0 if freq_raw else 0.0
    except ValueError:
        frequency_mhz = 0.0
    if frequency_mhz == 0.0 and results.get("freq_states_plist"):
        frequency_mhz = parse_apple_silicon_max_freq(results["freq_states_plist"])

    load_avg = results.get("load_avg", "")
    load_avg_1m, load_avg_5m, load_avg_15m = parse_sysctl_loadavg(load_avg)

    cpu_line = ""
    if "top_snapshot" in results:
        for line in results["top_snapshot"].splitlines():
            if line.lstrip().startswith("CPU usage"):
                cpu_line = line.strip()
                break

    return CpuInfo(
        model=model,
        logical_cores=logical_cores,
        physical_cores=physical_cores,
        frequency_mhz=frequency_mhz,
        load_avg_1m=load_avg_1m,
        load_avg_5m=load_avg_5m,
        load_avg_15m=load_avg_15m,
        cpu_line=cpu_line,
    )


def parse_vm_stat(stdout: str) -> tuple[int, dict[str, int]]:
    """Parse ``vm_stat`` output.

    Returns the page size in bytes and a dictionary of page counts by category.
    """
    page_size = 4096  # macOS default fallback
    counts: dict[str, int] = {}
    page_size_re = re.compile(r"page size of (\d+) bytes")

    for line in stdout.splitlines():
        m = page_size_re.search(line)
        if m:
            page_size = int(m.group(1))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip().rstrip(".")
        try:
            counts[key.strip().lower()] = int(value)
        except ValueError:
            continue

    return page_size, counts


def parse_swapusage(stdout: str) -> SwapInfo:
    """Parse ``sysctl -n vm.swapusage`` output:

    ``total = 1024.00M  used = 210.31M  free = 813.69M  (encrypted)``
    """
    pattern = re.compile(r"(total|used|free)\s*=\s*([0-9.]+)([KMG])")
    values: dict[str, int] = {}
    for key, num, unit in pattern.findall(stdout):
        multiplier = {"K": 1024, "M": 1024**2, "G": 1024**3}.get(unit, 1)
        values[key] = int(float(num) * multiplier)
    return SwapInfo(
        total=values.get("total", 0),
        used=values.get("used", 0),
        free=values.get("free", 0),
    )


def parse_macos_memory_info(results: dict[str, str]) -> SystemMemory:
    """Combine sysctl + vm_stat + swapusage into a :class:`SystemMemory`."""
    total = int(results.get("memsize", "0").strip() or 0)
    page_size, counts = parse_vm_stat(results.get("vm_stat", ""))

    free_pages = counts.get("pages free", 0) + counts.get("pages speculative", 0)
    inactive_pages = counts.get("pages inactive", 0)
    cached_pages = counts.get("file-backed pages", 0) + counts.get("pages purgeable", 0)
    wired_pages = counts.get("pages wired down", 0)
    active_pages = counts.get("pages active", 0)

    free_bytes = free_pages * page_size
    cached_bytes = cached_pages * page_size
    used_bytes = (active_pages + wired_pages) * page_size
    available_bytes = free_bytes + inactive_pages * page_size

    ram = MemoryInfo(
        total=total,
        used=used_bytes,
        free=free_bytes,
        shared=0,
        buffers=0,
        cached=cached_bytes,
        available=available_bytes,
    )

    swap = parse_swapusage(results.get("swapusage", "")) if results.get("swapusage") else None
    return SystemMemory(ram=ram, swap=swap)


# === macOS storage parsers ===


def parse_mount_fstypes(stdout: str) -> dict[str, str]:
    """Map each mount target to its filesystem type from ``mount`` output.

    Lines look like ``/dev/disk3s1s1 on / (apfs, sealed, local, read-only)``;
    we extract the target and the first token inside the parentheses.
    """
    result: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        if " on " not in line or "(" not in line:
            continue
        try:
            _, rest = line.split(" on ", 1)
            target, paren = rest.split(" (", 1)
            fstype = paren.split(",", 1)[0].rstrip(")")
        except ValueError:
            continue
        result[target.strip()] = fstype.strip()
    return result


def parse_df_posix(stdout: str, mount_fstypes: dict[str, str] | None = None) -> DiskUsage:
    """Parse ``df -k -P`` output into a :class:`DiskUsage`.

    Columns: Filesystem, 1024-blocks, Used, Available, Capacity, Mounted on.
    If ``mount_fstypes`` is supplied (target → fstype), each row's fstype is
    populated from it; otherwise fstype is left empty.
    """
    fstype_map = mount_fstypes or {}
    filesystems: list[FilesystemInfo] = []
    lines = stdout.strip().splitlines()
    for line in lines[1:]:  # skip header
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        source, blocks, used, avail, capacity, target = parts
        try:
            size_bytes = int(blocks) * 1024
            used_bytes = int(used) * 1024
            avail_bytes = int(avail) * 1024
        except ValueError:
            continue
        filesystems.append(
            FilesystemInfo(
                source=source,
                fstype=fstype_map.get(target, ""),
                size=str(size_bytes),
                used=str(used_bytes),
                avail=str(avail_bytes),
                **{"use%": capacity},
                target=target,
            )
        )
    return DiskUsage(filesystems=filesystems)


def parse_diskutil_plist(stdout: str) -> BlockDevices:
    """Parse ``diskutil list -plist`` into :class:`BlockDevices`.

    Each whole-disk entry surfaces its children. The diskutil plist uses two
    different lists for children:

    - ``Partitions`` for physical (GPT/MBR) disks
    - ``APFSVolumes`` for APFS synthesized containers — the actual mounted
      volumes live here, while ``Partitions`` is empty

    APFS containers also carry an ``APFSPhysicalStores`` reference back to the
    partition they sit on (e.g. ``disk6s2``). ``OSInternal`` distinguishes
    internal storage from removable / external drives.
    """
    data = plistlib.loads(stdout.encode("utf-8") if isinstance(stdout, str) else stdout)
    devices: list[BlockDevice] = []
    for entry in data.get("AllDisksAndPartitions", []):
        partitions = [
            BlockDevice(
                name=p.get("DeviceIdentifier", ""),
                size=_format_size(p.get("Size", 0)),
                type="partition",
                mountpoint=p.get("MountPoint") or None,
                fstype=p.get("Content") or None,
                model=None,
                children=[],
            )
            for p in entry.get("Partitions", [])
        ]
        volumes = [
            BlockDevice(
                name=v.get("DeviceIdentifier", ""),
                size=_format_size(v.get("Size", 0)),
                type="apfs_volume",
                mountpoint=v.get("MountPoint") or None,
                fstype="APFS",
                model=None,
                children=[],
            )
            for v in entry.get("APFSVolumes", [])
        ]
        physical_stores = entry.get("APFSPhysicalStores", [])
        physical_store = physical_stores[0].get("DeviceIdentifier") if physical_stores else None
        is_synthesized = bool(physical_store)
        devices.append(
            BlockDevice(
                name=entry.get("DeviceIdentifier", ""),
                size=_format_size(entry.get("Size", 0)),
                type="apfs_container" if is_synthesized else "disk",
                mountpoint=None,
                fstype=entry.get("Content") or None,
                model=None,
                physical_store=physical_store,
                children=partitions + volumes,
            )
        )
    return BlockDevices.model_validate({"blockdevices": devices})


def enrich_block_device_with_info(device: BlockDevice, info_plist: bytes | str) -> BlockDevice:
    """Merge ``diskutil info -plist <disk>`` into an existing BlockDevice.

    Sets ``internal`` and ``model`` for physical whole-disks. Returns the same
    instance for convenience.
    """
    info = plistlib.loads(info_plist.encode("utf-8") if isinstance(info_plist, str) else info_plist)
    if "Internal" in info:
        device.internal = bool(info["Internal"])
    media_name = info.get("MediaName") or info.get("IORegistryEntryName")
    if media_name:
        device.model = media_name
    return device


def _format_size(num_bytes: int) -> str:
    """Format byte count to a short human-readable string (e.g. ``500.1G``)."""
    if not num_bytes:
        return "0B"
    units = ("B", "K", "M", "G", "T", "P")
    size = float(num_bytes)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f}{unit}"
        size /= 1024.0
    return f"{size:.1f}P"


# === macOS network parsers ===


def parse_ifconfig(stdout: str) -> dict[str, NetworkInterface]:
    """Parse ``ifconfig -a`` output into :class:`NetworkInterface` objects.

    Statistics aren't included here — combine with :func:`parse_netstat_ibn`.
    """
    interfaces: dict[str, NetworkInterface] = {}
    current: str | None = None
    for raw_line in stdout.splitlines():
        if not raw_line:
            continue
        if not raw_line.startswith((" ", "\t")):
            # New interface block: "lo0: flags=8049<UP,LOOPBACK,...> mtu 16384"
            name = raw_line.split(":", 1)[0].strip()
            status = "up" if "UP," in raw_line or "UP>" in raw_line else "down"
            interfaces[name] = NetworkInterface(name=name, status=status, addresses=[])
            current = name
            continue
        if current is None:
            continue
        line = raw_line.strip()
        if line.startswith("inet "):
            parts = line.split()
            if len(parts) >= 2:
                interfaces[current].addresses.append(parts[1])
        elif line.startswith("inet6 "):
            parts = line.split()
            if len(parts) >= 2:
                # Strip zone id like %en0
                interfaces[current].addresses.append(parts[1].split("%", 1)[0])
        elif line.startswith("status:"):
            interfaces[current].status = line.split(":", 1)[1].strip()
    return interfaces


def parse_netstat_ibn(stdout: str) -> dict[str, tuple[int, int, int, int, int, int]]:
    """Parse ``netstat -ibn`` byte/packet counters.

    Columns: ``Name Mtu Network Address Ipkts Ierrs Ibytes Opkts Oerrs Obytes [Coll]``.
    The Network/Address fields can be empty (e.g. ``<Link#N>`` rows), so anchor on
    the *trailing* six counters: Ipkts, Ierrs, Ibytes, Opkts, Oerrs, Obytes.
    Returns a dict keyed by interface name; the first row per interface wins.
    """
    stats: dict[str, tuple[int, int, int, int, int, int]] = {}
    lines = stdout.strip().splitlines()
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        name = parts[0].rstrip("*")
        if name in stats:
            continue
        # Walk back through the trailing numeric tokens (Coll may or may not be
        # present). The 6 counters we want are the last 6 numeric tokens before
        # any optional trailing Coll value.
        trailing_nums: list[int] = []
        for token in reversed(parts):
            if token.isdigit():
                trailing_nums.append(int(token))
            else:
                break
        if len(trailing_nums) < 6:
            continue
        trailing_nums.reverse()
        # If 7 numbers, the last is Coll; keep the first 6 either way.
        rx_packets, rx_errors, rx_bytes, tx_packets, tx_errors, tx_bytes = trailing_nums[:6]
        stats[name] = (rx_packets, rx_errors, rx_bytes, tx_packets, tx_errors, tx_bytes)
    return stats


def merge_macos_interfaces(
    interfaces: dict[str, NetworkInterface],
    stats: dict[str, tuple[int, int, int, int, int, int]],
) -> dict[str, NetworkInterface]:
    """Fold per-interface stats into the NetworkInterface objects from ifconfig."""
    for name, iface in interfaces.items():
        if name in stats:
            rx_packets, rx_errors, rx_bytes, tx_packets, tx_errors, tx_bytes = stats[name]
            iface.rx_packets = rx_packets
            iface.rx_errors = rx_errors
            iface.rx_bytes = rx_bytes
            iface.tx_packets = tx_packets
            iface.tx_errors = tx_errors
            iface.tx_bytes = tx_bytes
    return interfaces


def parse_lsof_listening(stdout: str) -> list[ListeningPort]:
    """Parse ``lsof -nP -iTCP -sTCP:LISTEN -iUDP`` output into listening ports."""
    return [_lsof_to_listening(row) for row in _iter_lsof_rows(stdout) if row]


def parse_lsof_connections(stdout: str) -> list[NetworkConnection]:
    """Parse ``lsof -nP -iTCP -iUDP`` output into network connections."""
    out: list[NetworkConnection] = []
    for row in _iter_lsof_rows(stdout):
        if not row:
            continue
        out.append(_lsof_to_connection(row))
    return out


def _iter_lsof_rows(stdout: str) -> list[dict[str, str]]:
    """Convert lsof rows into dicts keyed by header column."""
    lines = stdout.strip().splitlines()
    if not lines:
        return []
    header = lines[0].split()
    rows: list[dict[str, str]] = []
    for line in lines[1:]:
        parts = line.split(None, len(header) - 1)
        if len(parts) < len(header):
            continue
        rows.append(dict(zip(header, parts)))
    return rows


def _lsof_to_listening(row: dict[str, str]) -> ListeningPort:
    proto = row.get("NODE", "").lower()  # TCP / UDP
    name_field = row.get("NAME", "")
    local = name_field.split("->", 1)[0]
    # Strip "(LISTEN)" suffix
    local = local.split(" ", 1)[0]
    if ":" in local:
        addr, _, port = local.rpartition(":")
    else:
        addr, port = local, ""
    return ListeningPort(
        protocol=proto,
        local_address=addr,
        local_port=port,
        process=f"{row.get('COMMAND', '')} ({row.get('PID', '')})",
    )


def _lsof_to_connection(row: dict[str, str]) -> NetworkConnection:
    proto = row.get("NODE", "").lower()
    name_field = row.get("NAME", "")
    state = ""
    if "(" in name_field and ")" in name_field:
        state = name_field[name_field.rfind("(") + 1 : name_field.rfind(")")]
        name_field = name_field[: name_field.rfind("(")].strip()
    if "->" in name_field:
        local, remote = name_field.split("->", 1)
    else:
        local, remote = name_field, ""
    local_addr, _, local_port = local.rpartition(":")
    remote_addr, _, remote_port = remote.rpartition(":") if remote else ("", "", "")
    return NetworkConnection(
        protocol=proto,
        state=state,
        local_address=local_addr,
        local_port=local_port,
        remote_address=remote_addr,
        remote_port=remote_port,
        process=f"{row.get('COMMAND', '')} ({row.get('PID', '')})",
    )
