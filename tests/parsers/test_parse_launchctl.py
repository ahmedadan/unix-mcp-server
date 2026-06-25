"""Tests for launchctl output parsing."""

import textwrap

from linux_mcp_server.models import LaunchdService
from linux_mcp_server.models import LaunchdServiceStatus
from linux_mcp_server.parsers import parse_launchctl_list
from linux_mcp_server.parsers import parse_launchctl_print
from linux_mcp_server.parsers import parse_launchctl_print_domain
from linux_mcp_server.parsers import parse_launchd_service_count


class TestParseLaunchctlList:
    """Test parsing launchctl list output."""

    def test_parse_basic_output(self):
        """Test parsing basic launchctl list output."""
        stdout = textwrap.dedent("""
            PID	Status	Label
            -	0	com.apple.some.service
            1234	0	com.apple.running.service
            -	78	com.example.failed.service
        """).strip()

        services = parse_launchctl_list(stdout)

        assert len(services) == 3

        # First service - stopped, exit 0
        assert services[0].label == "com.apple.some.service"
        assert services[0].pid is None
        assert services[0].status == LaunchdServiceStatus.STOPPED
        assert services[0].last_exit_status == 0

        # Second service - running, exit 0
        assert services[1].label == "com.apple.running.service"
        assert services[1].pid == 1234
        assert services[1].status == LaunchdServiceStatus.RUNNING
        assert services[1].last_exit_status == 0

        # Third service - stopped, exit 78
        assert services[2].label == "com.example.failed.service"
        assert services[2].pid is None
        assert services[2].status == LaunchdServiceStatus.STOPPED
        assert services[2].last_exit_status == 78

    def test_parse_without_header(self):
        """Test parsing launchctl list output without header."""
        stdout = textwrap.dedent("""
            -	0	com.apple.service1
            5678	0	com.apple.service2
        """).strip()

        services = parse_launchctl_list(stdout)

        assert len(services) == 2
        assert services[0].label == "com.apple.service1"
        assert services[1].label == "com.apple.service2"
        assert services[1].pid == 5678

    def test_parse_empty_output(self):
        """Test parsing empty output."""
        services = parse_launchctl_list("")
        assert len(services) == 0

    def test_parse_whitespace_separated(self):
        """Test parsing output with whitespace instead of tabs."""
        stdout = "-   0   com.apple.service"

        services = parse_launchctl_list(stdout)

        assert len(services) == 1
        assert services[0].label == "com.apple.service"

    def test_parse_negative_exit_status(self):
        """Test parsing services with negative exit status."""
        stdout = "PID\tStatus\tLabel\n-\t-15\tcom.apple.crashed.service"

        services = parse_launchctl_list(stdout)

        assert len(services) == 1
        assert services[0].last_exit_status == -15


class TestParseLaunchctlPrint:
    """Test parsing launchctl print output."""

    def test_parse_running_service(self):
        """Test parsing launchctl print output for a running service."""
        stdout = textwrap.dedent("""
            com.apple.finder = {
                active count = 1
                pid = 1234
                state = running
                program = /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder
                path = /System/Library/LaunchAgents/com.apple.finder.plist
            }
        """).strip()

        service = parse_launchctl_print(stdout, "com.apple.finder")

        assert service.label == "com.apple.finder"
        assert service.pid == 1234
        assert service.status == LaunchdServiceStatus.RUNNING
        assert service.program == "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"
        assert service.plist_path == "/System/Library/LaunchAgents/com.apple.finder.plist"

    def test_parse_stopped_service(self):
        """Test parsing launchctl print output for a stopped service."""
        stdout = textwrap.dedent("""
            com.example.stopped = {
                state = waiting
                program = /usr/bin/example
            }
        """).strip()

        service = parse_launchctl_print(stdout, "com.example.stopped")

        assert service.label == "com.example.stopped"
        assert service.pid is None
        assert service.status == LaunchdServiceStatus.STOPPED
        assert service.program == "/usr/bin/example"

    def test_parse_minimal_output(self):
        """Test parsing minimal launchctl print output."""
        stdout = "com.example.service = {}"

        service = parse_launchctl_print(stdout, "com.example.service")

        assert service.label == "com.example.service"
        assert service.status == LaunchdServiceStatus.UNKNOWN

    def test_parse_domain_and_arguments(self):
        """Test parsing a fully-qualified launchctl print output with arguments."""
        stdout = textwrap.dedent("""
            gui/501/com.apple.Finder = {
                state = running
                arguments = {
                    /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder
                }
            }
        """).strip()

        service = parse_launchctl_print(stdout, "com.apple.Finder")

        assert service.domain == "gui/501"
        assert service.program_arguments == ["/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"]


class TestParseLaunchctlPrintDomain:
    """Test parsing launchctl print <domain> service tables."""

    def test_parse_domain_services(self):
        stdout = textwrap.dedent("""
            system = {
                service count = 3
                     470      -     com.apple.mDNSResponder.reloaded
                       0      0     com.apple.csrutil.report
                       0   (pe)     com.apple.on-demand
            }
        """).strip()

        services = parse_launchctl_print_domain(stdout, "system")

        assert [svc.label for svc in services] == [
            "com.apple.mDNSResponder.reloaded",
            "com.apple.csrutil.report",
            "com.apple.on-demand",
        ]
        assert services[0].pid == 470
        assert services[0].status == LaunchdServiceStatus.RUNNING
        assert services[1].last_exit_status == 0
        assert services[2].last_exit_status is None
        assert all(svc.domain == "system" for svc in services)


class TestParseLaunchdServiceCount:
    """Test counting launchd services."""

    def test_count_mixed_services(self):
        """Test counting running and total services."""
        services = [
            LaunchdService(label="svc1", pid=123, status=LaunchdServiceStatus.RUNNING),
            LaunchdService(label="svc2", status=LaunchdServiceStatus.STOPPED),
            LaunchdService(label="svc3", pid=456, status=LaunchdServiceStatus.RUNNING),
            LaunchdService(label="svc4", status=LaunchdServiceStatus.UNKNOWN),
        ]

        running, total = parse_launchd_service_count(services)

        assert running == 2
        assert total == 4

    def test_count_empty_list(self):
        """Test counting empty service list."""
        running, total = parse_launchd_service_count([])

        assert running == 0
        assert total == 0

    def test_count_all_running(self):
        """Test counting when all services are running."""
        services = [
            LaunchdService(label="svc1", pid=1, status=LaunchdServiceStatus.RUNNING),
            LaunchdService(label="svc2", pid=2, status=LaunchdServiceStatus.RUNNING),
        ]

        running, total = parse_launchd_service_count(services)

        assert running == 2
        assert total == 2

    def test_count_none_running(self):
        """Test counting when no services are running."""
        services = [
            LaunchdService(label="svc1", status=LaunchdServiceStatus.STOPPED),
            LaunchdService(label="svc2", status=LaunchdServiceStatus.STOPPED),
        ]

        running, total = parse_launchd_service_count(services)

        assert running == 0
        assert total == 2
