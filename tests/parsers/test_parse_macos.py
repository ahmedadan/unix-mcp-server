"""Tests for macOS-specific output parsers."""

from linux_mcp_server.parsers import enrich_block_device_with_info
from linux_mcp_server.parsers import parse_df_posix
from linux_mcp_server.parsers import parse_diskutil_plist
from linux_mcp_server.parsers import parse_ifconfig
from linux_mcp_server.parsers import parse_kern_boottime
from linux_mcp_server.parsers import parse_lsof_listening
from linux_mcp_server.parsers import parse_macos_cpu_info
from linux_mcp_server.parsers import parse_macos_memory_info
from linux_mcp_server.parsers import parse_macos_system_info
from linux_mcp_server.parsers import parse_netstat_ibn
from linux_mcp_server.parsers import parse_sw_vers
from linux_mcp_server.parsers import parse_swapusage
from linux_mcp_server.parsers import parse_sysctl_loadavg
from linux_mcp_server.parsers import parse_vm_stat


def test_parse_sw_vers():
    text = "ProductName:\tmacOS\nProductVersion:\t26.4.1\nBuildVersion:\t25E253\n"
    result = parse_sw_vers(text)
    assert result == {"ProductName": "macOS", "ProductVersion": "26.4.1", "BuildVersion": "25E253"}


def test_parse_kern_boottime_strips_struct():
    raw = "{ sec = 1745523486, usec = 547168 } Thu Apr 24 13:18:06 2026"
    assert parse_kern_boottime(raw) == "Thu Apr 24 13:18:06 2026"


def test_parse_macos_system_info_combines_sources():
    info = parse_macos_system_info(
        {
            "hostname": "studio.local\n",
            "sw_vers": "ProductName:\tmacOS\nProductVersion:\t26.4.1\n",
            "kernel": "25.4.0\n",
            "arch": "arm64\n",
            "uptime": "12:17  up 22 days, 17:34, 4 users, load averages: 5.26 9.76 9.50\n",
            "boot_time": "{ sec = 1745523486 } Thu Apr 24 13:18:06 2026",
        }
    )
    assert info.hostname == "studio.local"
    assert info.os_name == "macOS"
    assert info.os_version == "26.4.1"
    assert info.kernel == "25.4.0"
    assert info.arch == "arm64"
    assert "22 days" in info.uptime
    assert info.boot_time == "Thu Apr 24 13:18:06 2026"


def test_parse_sysctl_loadavg():
    assert parse_sysctl_loadavg("{ 6.12 6.32 7.55 }") == (6.12, 6.32, 7.55)
    assert parse_sysctl_loadavg("garbage") == (0.0, 0.0, 0.0)


def test_parse_macos_cpu_info_apple_silicon_has_no_frequency():
    info = parse_macos_cpu_info(
        {
            "model": "Apple M1 Max\n",
            "logical_cores": "10\n",
            "physical_cores": "10\n",
            "frequency": "",  # missing on Apple Silicon
            "load_avg": "{ 1.0 2.0 3.0 }",
            "top_snapshot": "Processes: 100 total\nCPU usage: 50.00% user, 10.00% sys, 40.00% idle\n",
        }
    )
    assert info.model == "Apple M1 Max"
    assert info.logical_cores == 10
    assert info.physical_cores == 10
    assert info.frequency_mhz == 0.0
    assert info.load_avg_1m == 1.0
    assert "CPU usage" in info.cpu_line


def test_parse_vm_stat_extracts_page_size_and_counts():
    text = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               23933.
Pages active:                            680442.
"""
    page_size, counts = parse_vm_stat(text)
    assert page_size == 16384
    assert counts["pages free"] == 23933
    assert counts["pages active"] == 680442


def test_parse_swapusage():
    swap = parse_swapusage("total = 1024.00M  used = 210.31M  free = 813.69M  (encrypted)")
    assert swap.total == int(1024.0 * 1024 * 1024)
    assert swap.used == int(210.31 * 1024 * 1024)
    assert swap.free == int(813.69 * 1024 * 1024)


def test_parse_macos_memory_info():
    sysmem = parse_macos_memory_info(
        {
            "memsize": "34359738368\n",
            "vm_stat": "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100.\nPages active: 200.\nPages wired down: 50.\nPages inactive: 30.\n",
            "swapusage": "total = 1024.00M  used = 0.00M  free = 1024.00M",
        }
    )
    assert sysmem.ram.total == 34359738368
    # used = (active 200 + wired 50) * 16384
    assert sysmem.ram.used == (200 + 50) * 16384
    assert sysmem.swap is not None and sysmem.swap.total == 1024 * 1024 * 1024


def test_parse_df_posix():
    text = (
        "Filesystem                     1024-blocks       Used  Available Capacity  Mounted on\n"
        "/dev/disk3s1s1                   482797652   12263788   30232144    29%    /\n"
        "devfs                                  219        219          0   100%    /dev\n"
    )
    usage = parse_df_posix(text)
    assert len(usage.filesystems) == 2
    root = usage.filesystems[0]
    assert root.source == "/dev/disk3s1s1"
    assert root.target == "/"
    assert root.size == str(482797652 * 1024)
    assert root.use_percent == "29%"


def test_parse_diskutil_plist_distinguishes_physical_from_apfs_container():
    """Physical disks have type 'disk' and Partitions; APFS containers have
    'apfs_container', a physical_store pointer, and APFSVolumes as children."""
    plist_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>AllDisksAndPartitions</key>
    <array>
        <dict>
            <key>DeviceIdentifier</key><string>disk6</string>
            <key>Size</key><integer>2000000000000</integer>
            <key>Content</key><string>GUID_partition_scheme</string>
            <key>Partitions</key>
            <array>
                <dict>
                    <key>DeviceIdentifier</key><string>disk6s2</string>
                    <key>Size</key><integer>1999000000000</integer>
                    <key>Content</key><string>Apple_APFS</string>
                </dict>
            </array>
        </dict>
        <dict>
            <key>DeviceIdentifier</key><string>disk9</string>
            <key>Size</key><integer>1999000000000</integer>
            <key>Content</key><string>Apple_APFS_Container</string>
            <key>APFSPhysicalStores</key>
            <array>
                <dict><key>DeviceIdentifier</key><string>disk6s2</string></dict>
            </array>
            <key>APFSVolumes</key>
            <array>
                <dict>
                    <key>DeviceIdentifier</key><string>disk9s1</string>
                    <key>Size</key><integer>1999000000000</integer>
                    <key>MountPoint</key><string>/Volumes/T7</string>
                </dict>
            </array>
            <key>Partitions</key>
            <array/>
        </dict>
    </array>
</dict>
</plist>
"""
    devices = parse_diskutil_plist(plist_xml.decode())
    assert len(devices.block_devices) == 2

    physical = devices.block_devices[0]
    assert physical.name == "disk6"
    assert physical.type == "disk"
    assert physical.physical_store is None
    assert physical.children[0].name == "disk6s2"

    container = devices.block_devices[1]
    assert container.name == "disk9"
    assert container.type == "apfs_container"
    assert container.physical_store == "disk6s2"
    assert len(container.children) == 1
    volume = container.children[0]
    assert volume.name == "disk9s1"
    assert volume.type == "apfs_volume"
    assert volume.mountpoint == "/Volumes/T7"
    assert volume.fstype == "APFS"


def test_enrich_block_device_with_info_sets_internal_and_model():
    """`diskutil info -plist <disk>` fills in the Internal flag and MediaName."""
    from linux_mcp_server.models import BlockDevice

    device = BlockDevice(name="disk6", size="2.0T", type="disk")
    info_plist = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Internal</key><false/>
    <key>MediaName</key><string>PSSD T7</string>
</dict>
</plist>
"""
    enrich_block_device_with_info(device, info_plist)
    assert device.internal is False
    assert device.model == "PSSD T7"


def test_parse_ifconfig_extracts_addresses_and_status():
    text = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.1.17 netmask 0xffffff00 broadcast 192.168.1.255
\tstatus: active
gif0: flags=8010<POINTOPOINT,MULTICAST> mtu 1280
"""
    ifs = parse_ifconfig(text)
    assert "lo0" in ifs and "en0" in ifs and "gif0" in ifs
    assert "127.0.0.1" in ifs["lo0"].addresses
    assert "192.168.1.17" in ifs["en0"].addresses
    assert ifs["en0"].status == "active"


def test_parse_netstat_ibn_keeps_first_row_per_interface():
    text = (
        "Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll\n"
        "lo0        16384 <Link#1>                      100     0 200 50     0 60     0\n"
        "lo0        16384 127           127.0.0.1       9999    - 9999 9999    - 9999    -\n"
    )
    stats = parse_netstat_ibn(text)
    assert stats["lo0"] == (100, 0, 200, 50, 0, 60)


def test_parse_lsof_listening():
    text = (
        "COMMAND   PID USER   FD   TYPE             DEVICE SIZE/OFF NODE NAME\n"
        "ControlCe 698 aadan  20u  IPv4 0xabc123                  0t0  TCP *:7000 (LISTEN)\n"
    )
    ports = parse_lsof_listening(text)
    assert len(ports) == 1
    assert ports[0].protocol == "tcp"
    assert ports[0].local_address == "*"
    assert ports[0].local_port == "7000"
    assert "ControlCe" in ports[0].process
