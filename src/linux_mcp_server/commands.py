"""Command registry for unified local and remote execution.

This module provides a centralized registry of commands used by tools,
enabling consistent execution across local and remote systems.
"""

from collections.abc import Mapping
from collections.abc import Sequence
from types import MappingProxyType

from pydantic import BaseModel
from pydantic import ConfigDict

from linux_mcp_server.connection.ssh import execute_with_fallback
from linux_mcp_server.utils.platform import Platform


class CommandSpec(BaseModel):
    """Specification for a single command with optional fallback.

    Attributes:
        args: Command arguments as a tuple of strings.
        fallback: Alternative command arguments if primary fails.
        optional_flags: Maps parameter names to flag arguments that are added
            when the parameter is truthy. For example:
            {"unit": ["--unit", "{unit}"]} adds "--unit <value>" when unit is provided.
    """

    model_config = ConfigDict(frozen=True)

    args: tuple[str, ...]
    fallback: tuple[str, ...] | None = None
    optional_flags: Mapping[str, tuple[str, ...]] | None = None

    async def run(self, host: str | None = None, **kwargs: object) -> tuple[int, str, str]:
        """Run the command with optional fallback.

        Args:
            host: Optional remote host address.
            **kwargs: Additional arguments passed to substitute_command_args.
        """
        args = list(substitute_command_args(self.args, **kwargs))
        if self.optional_flags:
            for param_name, flag_args in self.optional_flags.items():
                if kwargs.get(param_name):
                    args.extend(substitute_command_args(flag_args, **kwargs))

        returncode, stdout, stderr = await execute_with_fallback(tuple(args), fallback=self.fallback, host=host)
        stdout = stdout if isinstance(stdout, str) else stdout.decode("utf-8", errors="replace")
        stderr = stderr if isinstance(stderr, str) else stderr.decode("utf-8", errors="replace")
        return returncode, stdout, stderr

    async def run_bytes(self, host: str | None = None, **kwargs: object) -> tuple[int, bytes, bytes]:
        """Run the command with optional fallback and return raw bytes.

        Args:
            host: Optional remote host address.
            **kwargs: Additional arguments passed to substitute_command_args.
        """
        args = list(substitute_command_args(self.args, **kwargs))
        if self.optional_flags:
            for param_name, flag_args in self.optional_flags.items():
                if kwargs.get(param_name):
                    args.extend(substitute_command_args(flag_args, **kwargs))

        returncode, stdout, stderr = await execute_with_fallback(
            tuple(args), fallback=self.fallback, host=host, encoding=None
        )
        stdout = stdout if isinstance(stdout, bytes) else stdout.encode("utf-8")
        stderr = stderr if isinstance(stderr, bytes) else stderr.encode("utf-8")
        return returncode, stdout, stderr


class CommandGroup(BaseModel):
    """Group of related commands for multi-command tool operations.

    Attributes:
        commands: Named commands within the group.
    """

    model_config = ConfigDict(frozen=True)

    commands: Mapping[str, CommandSpec]


# All commands are wrapped in CommandGroup for consistency and future expandability.
# Single-command tools use the "default" subcommand pattern, while multi-command
# tools (e.g., system_info, cpu_info, hardware_info) use named subcommands.
# This unified structure eliminates type-checking boilerplate in consuming code.
COMMANDS: Mapping[str, CommandGroup] = MappingProxyType(
    {
        # === Services ===
        # Platform-specific commands use "linux" and "macos" subcommands
        # "default" is kept for backward compatibility and defaults to Linux behavior
        "list_services": CommandGroup(
            commands={
                "default": CommandSpec(args=("systemctl", "list-units", "--type=service", "--all", "--no-pager")),
                "linux": CommandSpec(args=("systemctl", "list-units", "--type=service", "--all", "--no-pager")),
                "macos": CommandSpec(args=("launchctl", "list")),
            }
        ),
        "running_services": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("systemctl", "list-units", "--type=service", "--state=running", "--no-pager")
                ),
                "linux": CommandSpec(
                    args=("systemctl", "list-units", "--type=service", "--state=running", "--no-pager")
                ),
                # launchctl list shows all loaded services; filtering done in code
                "macos": CommandSpec(args=("launchctl", "list")),
            }
        ),
        "list_services_macos_domain": CommandGroup(
            commands={
                # launchctl list only covers the caller's current bootstrap domain.
                # launchctl print <domain> exposes system, GUI, and user domains.
                "default": CommandSpec(args=("launchctl", "print", "{domain}")),
            }
        ),
        "service_status": CommandGroup(
            commands={
                "default": CommandSpec(args=("systemctl", "status", "{service_name}", "--no-pager", "--full")),
                "linux": CommandSpec(args=("systemctl", "status", "{service_name}", "--no-pager", "--full")),
                # launchctl print requires domain/label format (e.g., system/com.apple.service)
                "macos": CommandSpec(args=("launchctl", "print", "{domain}/{service_name}")),
            }
        ),
        "service_logs": CommandGroup(
            commands={
                "default": CommandSpec(args=("journalctl", "-u", "{service_name}", "-n", "{lines}", "--no-pager")),
                "linux": CommandSpec(args=("journalctl", "-u", "{service_name}", "-n", "{lines}", "--no-pager")),
                # macOS uses log command with process filter
                "macos": CommandSpec(
                    args=("log", "show", "--last", "{time_spec}", "--style", "syslog"),
                    optional_flags={
                        "process": ("--process", "{process}"),
                        "predicate": ("--predicate", "{predicate}"),
                    },
                ),
            }
        ),
        # === Network ===
        "network_connections": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("ss", "-tunap"),
                    fallback=("netstat", "-tunap"),
                ),
                "linux": CommandSpec(
                    args=("ss", "-tunap"),
                    fallback=("netstat", "-tunap"),
                ),
                # lsof gives us protocol/state/local/remote/process in one shot.
                "macos": CommandSpec(args=("lsof", "-nP", "-iTCP", "-iUDP")),
            }
        ),
        "listening_ports": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("ss", "-tulnp"),
                    fallback=("netstat", "-tulnp"),
                ),
                "linux": CommandSpec(
                    args=("ss", "-tulnp"),
                    fallback=("netstat", "-tulnp"),
                ),
                "macos": CommandSpec(args=("lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-iUDP")),
            }
        ),
        "network_interfaces": CommandGroup(
            commands={
                "brief": CommandSpec(args=("ip", "-brief", "address")),
                "detail": CommandSpec(args=("ip", "address")),
                "stats": CommandSpec(args=("cat", "/proc/net/dev")),
            }
        ),
        "network_interfaces_macos": CommandGroup(
            commands={
                "ifconfig": CommandSpec(args=("ifconfig", "-a")),
                # netstat -ibn gives byte counters per interface.
                "stats": CommandSpec(args=("netstat", "-ibn")),
            }
        ),
        # === Logs ===
        # Platform-specific log commands
        "journal_logs": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("journalctl", "-n", "{lines}", "--no-pager"),
                    optional_flags={
                        "unit": ("--unit", "{unit}"),
                        "priority": ("--priority", "{priority}"),
                        "since": ("--since", "{since}"),
                        "transport": ("_TRANSPORT={transport}",),
                    },
                ),
                "linux": CommandSpec(
                    args=("journalctl", "-n", "{lines}", "--no-pager"),
                    optional_flags={
                        "unit": ("--unit", "{unit}"),
                        "priority": ("--priority", "{priority}"),
                        "since": ("--since", "{since}"),
                        "transport": ("_TRANSPORT={transport}",),
                    },
                ),
                # macOS unified logging system. The time flag is parameterised so the
                # tool can pass either ``--last 1h`` (relative) or ``--start "..."``
                # (absolute).  ``--style syslog`` keeps the output parseable.
                "macos": CommandSpec(
                    args=("log", "show", "{time_flag}", "{time_value}", "--style", "syslog"),
                    optional_flags={
                        "subsystem": ("--subsystem", "{subsystem}"),
                        "process": ("--process", "{process}"),
                        "predicate": ("--predicate", "{predicate}"),
                        "level": ("--level", "{level}"),
                    },
                ),
            }
        ),
        "read_log_file": CommandGroup(
            commands={
                "default": CommandSpec(args=("tail", "-n", "{lines}", "{log_path}")),
            }
        ),
        # === Processes ===
        "list_processes": CommandGroup(
            commands={
                "default": CommandSpec(args=("ps", "aux", "--sort=-%cpu")),
                "linux": CommandSpec(args=("ps", "aux", "--sort=-%cpu")),
                # BSD ps rejects GNU's --sort flag; -r sorts by current CPU usage.
                "macos": CommandSpec(args=("ps", "aux", "-r")),
            }
        ),
        "process_info": CommandGroup(
            commands={
                "ps_detail": CommandSpec(
                    args=("ps", "-p", "{pid}", "-o", "pid,user,stat,pcpu,pmem,vsz,rss,etime,comm,args")
                ),
                "proc_status": CommandSpec(args=("cat", "/proc/{pid}/status")),
            }
        ),
        # === Storage ===
        "list_block_devices": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=(
                        "lsblk",
                        "-o",
                        "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL",
                        "--json",
                    )
                ),
                "linux": CommandSpec(
                    args=(
                        "lsblk",
                        "-o",
                        "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL",
                        "--json",
                    )
                ),
                # diskutil emits a plist; parser turns it into the BlockDevices shape.
                "macos": CommandSpec(args=("diskutil", "list", "-plist")),
            }
        ),
        # Per-disk metadata (Internal / MediaName / VirtualOrPhysical). The list
        # command above doesn't carry these, so the tool fans out one info call
        # per whole-disk to enrich the result.
        "disk_info_macos": CommandGroup(
            commands={
                "default": CommandSpec(args=("diskutil", "info", "-plist", "{disk_id}")),
            }
        ),
        "disk_usage": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("findmnt", "--df", "--json"),
                ),
                "linux": CommandSpec(
                    args=("findmnt", "--df", "--json"),
                ),
                # findmnt is Linux-only; df -k -P gives portable, parseable columns.
                "macos": CommandSpec(args=("df", "-k", "-P")),
            }
        ),
        # macOS df doesn't include fstype; `mount` does. The tool joins these.
        "disk_fstype_macos": CommandGroup(
            commands={
                "default": CommandSpec(args=("mount",)),
            }
        ),
        "list_directories_size": CommandGroup(
            commands={
                "default": CommandSpec(args=("du", "-b", "--one-file-system", "--max-depth=1", "{path}")),
                "linux": CommandSpec(args=("du", "-b", "--one-file-system", "--max-depth=1", "{path}")),
                # BSD du has no -b; -k reports KB (parser multiplies by 1024).
                # -L follows symlinks so paths like /etc (-> /private/etc) resolve.
                "macos": CommandSpec(args=("du", "-L", "-k", "-x", "-d", "1", "{path}")),
            }
        ),
        "list_directories_name": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-printf", "%f\\n")
                ),
                "linux": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-printf", "%f\\n")
                ),
                # BSD find has no -printf; emits full paths — parser strips basename.
                # -L follows symlinks so paths like /etc (-> /private/etc) resolve.
                "macos": CommandSpec(args=("find", "-L", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "d")),
            }
        ),
        "list_directories_modified": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-printf", "%T@\\t%f\\n")
                ),
                "linux": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-printf", "%T@\\t%f\\n")
                ),
                "macos": CommandSpec(
                    args=(
                        "find",
                        "-L",
                        "{path}",
                        "-mindepth",
                        "1",
                        "-maxdepth",
                        "1",
                        "-type",
                        "d",
                        "-exec",
                        "stat",
                        "-f",
                        "%m\t%N",
                        "{{}}",
                        "+",
                    )
                ),
            }
        ),
        "list_files_size": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%s\\t%f\\n")
                ),
                "linux": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%s\\t%f\\n")
                ),
                "macos": CommandSpec(
                    args=(
                        "find",
                        "-L",
                        "{path}",
                        "-mindepth",
                        "1",
                        "-maxdepth",
                        "1",
                        "-type",
                        "f",
                        "-exec",
                        "stat",
                        "-f",
                        "%z\t%N",
                        "{{}}",
                        "+",
                    )
                ),
            }
        ),
        "list_files_name": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%f\\n")
                ),
                "linux": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%f\\n")
                ),
                "macos": CommandSpec(args=("find", "-L", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f")),
            }
        ),
        "list_files_modified": CommandGroup(
            commands={
                "default": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%T@\\t%f\\n")
                ),
                "linux": CommandSpec(
                    args=("find", "{path}", "-mindepth", "1", "-maxdepth", "1", "-type", "f", "-printf", "%T@\\t%f\\n")
                ),
                "macos": CommandSpec(
                    args=(
                        "find",
                        "-L",
                        "{path}",
                        "-mindepth",
                        "1",
                        "-maxdepth",
                        "1",
                        "-type",
                        "f",
                        "-exec",
                        "stat",
                        "-f",
                        "%m\t%N",
                        "{{}}",
                        "+",
                    )
                ),
            }
        ),
        "read_file": CommandGroup(
            commands={
                "default": CommandSpec(args=("head", "--bytes", "{max_bytes}", "--", "{path}")),
            }
        ),
        "read_file_size": CommandGroup(
            commands={
                "default": CommandSpec(args=("stat", "--dereference", "--format", "%s", "--", "{path}")),
            }
        ),
        # === System Info ===
        "system_info": CommandGroup(
            commands={
                "hostname": CommandSpec(args=("hostname",)),
                "os_release": CommandSpec(args=("cat", "/etc/os-release")),
                "kernel": CommandSpec(args=("uname", "-r")),
                "arch": CommandSpec(args=("uname", "-m")),
                "uptime": CommandSpec(args=("uptime", "-p")),
                "boot_time": CommandSpec(args=("uptime", "-s")),
            }
        ),
        "system_info_macos": CommandGroup(
            commands={
                "hostname": CommandSpec(args=("hostname",)),
                "sw_vers": CommandSpec(args=("sw_vers",)),
                "kernel": CommandSpec(args=("uname", "-r")),
                "arch": CommandSpec(args=("uname", "-m")),
                "uptime": CommandSpec(args=("uptime",)),
                "boot_time": CommandSpec(args=("sysctl", "-n", "kern.boottime")),
            }
        ),
        "cpu_info": CommandGroup(
            commands={
                "model": CommandSpec(args=("grep", "-m", "1", "model name", "/proc/cpuinfo")),
                "logical_cores": CommandSpec(args=("grep", "-c", "^processor", "/proc/cpuinfo")),
                "physical_cores": CommandSpec(args=("grep", "^core id", "/proc/cpuinfo")),
                "frequency": CommandSpec(args=("grep", "-m", "1", "cpu MHz", "/proc/cpuinfo")),
                "load_avg": CommandSpec(args=("cat", "/proc/loadavg")),
                "top_snapshot": CommandSpec(args=("top", "-bn1")),
            }
        ),
        "cpu_info_macos": CommandGroup(
            commands={
                # sysctl -n returns just the value; one call per attribute keeps parsing trivial.
                "model": CommandSpec(args=("sysctl", "-n", "machdep.cpu.brand_string")),
                "logical_cores": CommandSpec(args=("sysctl", "-n", "hw.logicalcpu")),
                "physical_cores": CommandSpec(args=("sysctl", "-n", "hw.physicalcpu")),
                # Intel Macs only — hw.cpufrequency is absent on Apple Silicon.
                "frequency": CommandSpec(args=("sysctl", "-n", "hw.cpufrequency")),
                # Apple Silicon exposes per-core P-state tables via the IORegistry.
                # voltage-states5-sram (P-cluster) is a binary blob of (Hz, mV) pairs.
                # Parser extracts the max frequency; this is the same source fastfetch uses.
                "freq_states_plist": CommandSpec(
                    args=("ioreg", "-arc", "AppleARMIODevice", "-k", "voltage-states5-sram")
                ),
                "load_avg": CommandSpec(args=("sysctl", "-n", "vm.loadavg")),
                # top on macOS is interactive without -l; -l 1 takes a one-shot sample.
                "top_snapshot": CommandSpec(args=("top", "-l", "1", "-n", "0")),
            }
        ),
        "memory_info": CommandGroup(
            commands={
                "free": CommandSpec(args=("free", "-b", "-w")),
            }
        ),
        "memory_info_macos": CommandGroup(
            commands={
                "memsize": CommandSpec(args=("sysctl", "-n", "hw.memsize")),
                "vm_stat": CommandSpec(args=("vm_stat",)),
                "swapusage": CommandSpec(args=("sysctl", "-n", "vm.swapusage")),
            }
        ),
        "hardware_info": CommandGroup(
            commands={
                "lscpu": CommandSpec(args=("lscpu",)),
                "lspci": CommandSpec(args=("lspci",)),
                "lsusb": CommandSpec(args=("lsusb",)),
            }
        ),
        "hardware_info_macos": CommandGroup(
            commands={
                "hardware": CommandSpec(args=("system_profiler", "SPHardwareDataType")),
                # SPUSBDataType returns empty on recent macOS without elevation; ioreg works reliably.
                "usb": CommandSpec(args=("ioreg", "-p", "IOUSB", "-l", "-w", "0")),
                # SPPCIDataType is empty on Apple Silicon; Thunderbolt/USB4 is the modern equivalent.
                "pci": CommandSpec(args=("system_profiler", "SPThunderboltDataType")),
            }
        ),
        "macos_diagnostics": CommandGroup(
            commands={
                "battery": CommandSpec(args=("pmset", "-g", "batt")),
                "thermal": CommandSpec(args=("pmset", "-g", "therm")),
                "sip": CommandSpec(args=("csrutil", "status")),
                "gatekeeper": CommandSpec(args=("spctl", "--status")),
                "filevault": CommandSpec(args=("fdesetup", "status")),
                "time_machine_snapshots": CommandSpec(args=("tmutil", "listlocalsnapshots", "/")),
                "dns": CommandSpec(args=("scutil", "--dns")),
                "network_hardware": CommandSpec(args=("networksetup", "-listallhardwareports")),
                "network_state": CommandSpec(args=("scutil", "--nwi")),
                # This can be slow/network-dependent, so the tool only runs it when requested.
                "software_updates": CommandSpec(args=("softwareupdate", "-l")),
            }
        ),
    }
)


def get_command_group(name: str) -> CommandGroup:
    """Get a command group from the registry.

    Use this when you need to iterate over all subcommands in a group.

    Args:
        name: The command group name in the registry.

    Returns:
        The CommandGroup for the given name.

    Raises:
        KeyError: If the command name is not found in the registry.
    """
    try:
        return COMMANDS[name]
    except KeyError as e:
        available = ", ".join(sorted(COMMANDS.keys()))
        raise KeyError(f"Command '{name}' not found in registry. Available: {available}") from e


def get_command(
    name: str,
    subcommand: str = "default",
    platform: Platform | None = None,
) -> CommandSpec:
    """Get a command spec from the registry.

    Args:
        name: The command name in the registry.
        subcommand: The subcommand key within the group (default: "default").
        platform: Optional platform to get platform-specific command variant.
            If provided, uses the platform value (e.g., "linux", "macos") as
            the subcommand key if available.

    Returns:
        The CommandSpec for the given name and subcommand/platform.

    Raises:
        KeyError: If the command name or subcommand is not found.

    Examples:
        # Get default (Linux) command
        >>> get_command("list_services")

        # Get macOS-specific command
        >>> get_command("list_services", platform=Platform.MACOS)

        # Get a specific subcommand
        >>> get_command("network_interfaces", subcommand="brief")
    """
    group = get_command_group(name)

    # If platform is specified, try to use platform-specific subcommand
    if platform is not None:
        platform_key = platform.value  # "linux" or "macos"
        if platform_key in group.commands:
            return group.commands[platform_key]
        # Fall back to default if platform-specific version not available
        if "default" in group.commands:
            return group.commands["default"]

    try:
        return group.commands[subcommand]
    except KeyError as e:
        available = ", ".join(sorted(group.commands.keys()))
        raise KeyError(f"Subcommand '{subcommand}' not found for '{name}'. Available: {available}") from e


def substitute_command_args(args: Sequence[str], **kwargs: object) -> tuple[str, ...]:
    """Substitute placeholder values in command arguments.

    Args:
        args: Sequence of command arguments, possibly with {placeholder} values.
        **kwargs: Key-value pairs to substitute into placeholders.

    Returns:
        Tuple of command arguments with placeholders replaced.

    Raises:
        ValueError: If any placeholders are missing from kwargs or remain
            unsubstituted after replacement.

    Example:
        >>> substitute_command_args(("ps", "-p", "{pid}"), pid=1234)
        ("ps", "-p", "1234")
    """
    try:
        result = tuple(arg.format(**kwargs) for arg in args)
    except KeyError as e:
        raise ValueError(f"Missing required placeholder: {e}") from e

    # Validate that all *named* placeholders were replaced. Bare ``{}`` is allowed —
    # it appears in shell idioms like ``find ... -exec stat ... {} +`` (where the
    # spec uses ``"{{}}"`` to produce a literal ``{}``).
    import re

    placeholder_re = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
    for arg in result:
        if placeholder_re.search(arg):
            raise ValueError(f"Unsubstituted placeholder in command argument: {arg}")

    return result
