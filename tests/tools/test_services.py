"""Tests for service management tools."""

import sys

import pytest


class TestMacOSServices:
    async def test_list_services_includes_launchd_domains(
        self, mocker, mock_platform_macos, mock_execute_with_fallback, mcp_client
    ):
        mocker.patch(
            "linux_mcp_server.connection.ssh.execute_with_fallback",
            autospec=True,
            return_value=(0, "501\n", ""),
        )

        def run_command(command, **kwargs):
            del kwargs
            match command:
                case ("launchctl", "print", "system"):
                    return (0, "470 - com.apple.mDNSResponder.reloaded\n", "")
                case ("launchctl", "print", "gui/501"):
                    return (0, "123 - com.apple.Finder\n", "")
                case ("launchctl", "print", "user/501"):
                    return (0, "0 0 com.apple.csrutil.report\n", "")
                case _:
                    return (1, "", f"unexpected command: {command}")

        mock_execute_with_fallback.side_effect = run_command

        result = await mcp_client.call_tool("list_services")
        result_text = result.content[0].text

        assert "system" in result_text
        assert "gui/501" in result_text
        assert "com.apple.mDNSResponder.reloaded" in result_text
        assert "com.apple.Finder" in result_text

    async def test_get_service_status_resolves_launchd_label_variant(
        self, mocker, mock_platform_macos, mock_execute_with_fallback, mcp_client
    ):
        mocker.patch(
            "linux_mcp_server.connection.ssh.execute_with_fallback",
            autospec=True,
            return_value=(0, "501\n", ""),
        )

        def run_command(command, **kwargs):
            del kwargs
            match command:
                case ("launchctl", "print", "system/com.apple.mDNSResponder"):
                    return (1, "", "not found")
                case ("launchctl", "print", "gui/501/com.apple.mDNSResponder"):
                    return (1, "", "not found")
                case ("launchctl", "print", "user/501/com.apple.mDNSResponder"):
                    return (1, "", "not found")
                case ("launchctl", "print", "system"):
                    return (0, "470 - com.apple.mDNSResponder.reloaded\n", "")
                case ("launchctl", "print", "system/com.apple.mDNSResponder.reloaded"):
                    return (
                        0,
                        "system/com.apple.mDNSResponder.reloaded = {\n"
                        "  state = running\n"
                        "  program = /usr/sbin/mDNSResponder\n"
                        "}\n",
                        "",
                    )
                case _:
                    return (1, "", f"unexpected command: {command}")

        mock_execute_with_fallback.side_effect = run_command

        result = await mcp_client.call_tool(
            "get_service_status",
            arguments={"service_name": "com.apple.mDNSResponder"},
        )
        result_text = result.content[0].text

        assert "com.apple.mDNSResponder.reloaded" in result_text
        assert "mDNSResponder" in result_text

    async def test_get_service_logs_resolves_launchd_label_to_process(
        self, mocker, mock_platform_macos, mock_execute_with_fallback, mcp_client
    ):
        mocker.patch(
            "linux_mcp_server.connection.ssh.execute_with_fallback",
            autospec=True,
            return_value=(0, "501\n", ""),
        )

        def run_command(command, **kwargs):
            del kwargs
            match command:
                case ("launchctl", "print", "system/com.apple.Finder"):
                    return (1, "", "not found")
                case ("launchctl", "print", "gui/501/com.apple.Finder"):
                    return (
                        0,
                        "gui/501/com.apple.Finder = {\n"
                        "  state = running\n"
                        "  program = /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder\n"
                        "}\n",
                        "",
                    )
                case ("log", "show", "--last", "1h", "--style", "syslog", "--process", "Finder"):
                    return (0, "2026-01-01 Finder[123]: hello\n", "")
                case _:
                    return (1, "", f"unexpected command: {command}")

        mock_execute_with_fallback.side_effect = run_command

        result = await mcp_client.call_tool("get_service_logs", arguments={"service_name": "com.apple.Finder"})
        result_text = result.content[0].text

        assert "com.apple.Finder (Finder)" in result_text
        assert "hello" in result_text


@pytest.mark.skipif(sys.platform != "linux", reason="Only passes on Linux")
class TestServices:
    async def test_list_services(self, mcp_client):
        result = await mcp_client.call_tool("list_services")
        result_text = result.content[0].text.casefold()
        expected = (
            ("service", "unit"),
            ("active", "inactive", "running"),
        )

        assert all(any(n in result_text for n in case) for case in expected), "Did not find all expected values"

    @pytest.mark.parametrize(
        "service_name, expected",
        (
            ("sshd.service", ("active", "inactive", "loaded", "not found")),
            ("nonexistent-service-xyz123", ("not found", "could not", "error")),
        ),
    )
    async def test_get_service_status(self, mcp_client, service_name, expected):
        result = await mcp_client.call_tool("get_service_status", arguments={"service_name": service_name})
        result_text = result.content[0].text.casefold()

        assert any(n in result_text for n in expected), "Did not find any expected values"

    async def test_get_service_status_with_nonexistent_service(self, mcp_client):
        result = await mcp_client.call_tool(
            "get_service_status", arguments={"service_name": "nonexistent-service-xyz123"}
        )
        result_text = result.content[0].text.casefold()
        expected = (
            "not found",
            "could not",
            "error",
        )
        assert any(n in result_text for n in expected), "Did not find any expected values"

    async def test_get_service_logs(self, mcp_client):
        result = await mcp_client.call_tool("get_service_logs", arguments={"service_name": "sshd.service", "lines": 5})
        # Filter out empty lines, header lines (=), and journalctl boot markers (--)
        result_lines = [
            line
            for line in result.content[0].text.split("\n")
            if line and not line.startswith("=") and not line.startswith("--")
        ]

        assert len(result_lines) <= 5, "Got more lines than expected"

    async def test_get_service_logs_with_nonexistent_service(self, mcp_client):
        result = await mcp_client.call_tool(
            "get_service_logs", arguments={"service_name": "nonexistent-service-xyz123", "lines": 10}
        )
        result_text = result.content[0].text.casefold()
        expected = (
            "not found",
            "no entries",
            "error",
        )

        assert any(n in result_text for n in expected), "Did not find any expected values"


class TestRemoteServices:
    """Test remote service management."""

    async def test_list_services_remote(self, mock_execute_with_fallback, mcp_client):
        """Test listing services on a remote host."""
        mock_output = "UNIT                     LOAD   ACTIVE SUB     DESCRIPTION\nnginx.service           loaded active running Nginx server\n"
        mock_execute_with_fallback.return_value = (0, mock_output, "")

        result = await mcp_client.call_tool("list_services", arguments={"host": "remote.example.com"})
        result_text = result.content[0].text.casefold()

        assert "nginx.service" in result_text
        assert "system services" in result_text
        mock_execute_with_fallback.assert_called()

    async def test_get_service_status_remote(self, mock_execute_with_fallback, mcp_client):
        """Test getting service status on a remote host."""
        mock_output = "● nginx.service - Nginx HTTP Server\n   Loaded: loaded\n   Active: active (running)"
        mock_execute_with_fallback.return_value = (0, mock_output, "")

        result = await mcp_client.call_tool(
            "get_service_status", arguments={"service_name": "nginx", "host": "remote.example.com"}
        )
        result_text = result.content[0].text.casefold()

        assert "nginx.service" in result_text
        assert "active" in result_text
        mock_execute_with_fallback.assert_called()

    async def test_get_service_logs_remote(self, mock_execute_with_fallback, mcp_client):
        """Test getting service logs on a remote host."""
        mock_output = "Jan 01 12:00:00 host nginx[1234]: Starting Nginx\nJan 01 12:00:01 host nginx[1234]: Started"
        mock_execute_with_fallback.return_value = (0, mock_output, "")

        result = await mcp_client.call_tool(
            "get_service_logs", arguments={"service_name": "nginx", "host": "remote.example.com", "lines": 50}
        )
        result_text = result.content[0].text.casefold()

        assert "nginx" in result_text
        assert "starting" in result_text
        mock_execute_with_fallback.assert_called()
