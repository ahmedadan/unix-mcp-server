"""Tests for platform detection utilities."""

import pytest

from linux_mcp_server.utils.platform import detect_local_platform
from linux_mcp_server.utils.platform import parse_uname_output
from linux_mcp_server.utils.platform import Platform


class TestPlatform:
    """Test Platform enum."""

    def test_platform_values(self):
        """Test that platform values are correct."""
        assert Platform.LINUX.value == "linux"
        assert Platform.MACOS.value == "macos"
        assert Platform.UNKNOWN.value == "unknown"


class TestDetectLocalPlatform:
    """Test local platform detection."""

    def test_detect_local_platform(self):
        """Test that local platform detection returns a valid Platform."""
        result = detect_local_platform()
        assert isinstance(result, Platform)
        # Should be one of the known platforms on a real system
        assert result in (Platform.LINUX, Platform.MACOS, Platform.UNKNOWN)


class TestParseUnameOutput:
    """Test parsing uname -s output."""

    @pytest.mark.parametrize(
        "uname_output, expected",
        [
            ("Darwin", Platform.MACOS),
            ("darwin", Platform.MACOS),
            ("DARWIN", Platform.MACOS),
            ("Darwin\n", Platform.MACOS),
            ("Linux", Platform.LINUX),
            ("linux", Platform.LINUX),
            ("LINUX", Platform.LINUX),
            ("Linux\n", Platform.LINUX),
            ("FreeBSD", Platform.UNKNOWN),
            ("Windows", Platform.UNKNOWN),
            ("", Platform.UNKNOWN),
            ("  ", Platform.UNKNOWN),
        ],
    )
    def test_parse_uname_output(self, uname_output, expected):
        """Test parsing various uname outputs."""
        result = parse_uname_output(uname_output)
        assert result == expected
