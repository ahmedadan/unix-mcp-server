import pytest

from pydantic import SecretStr

from unix_mcp_server.auth import create_auth_provider
from unix_mcp_server.config import AuthConfig
from unix_mcp_server.config import AuthProvider
from unix_mcp_server.config import GitHubAuthConfig
from unix_mcp_server.config import GoogleAuthConfig
from unix_mcp_server.config import IntrospectionAuthConfig
from unix_mcp_server.config import JWTAuthConfig


class TestCreateAuthProvider:
    def test_no_auth_config_returns_none(self, mocker):
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=None, host="localhost", port=8000)
        provider = create_auth_provider()
        assert provider is None

    def test_no_provider_selected_returns_none(self, mocker):
        auth_config = AuthConfig(provider=None)
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)
        provider = create_auth_provider()
        assert provider is None

    def test_google_provider(self, mocker):
        google_config = GoogleAuthConfig(
            client_id="test-client-id",
            client_secret=SecretStr("test-secret"),
        )
        auth_config = AuthConfig(
            provider=AuthProvider.GOOGLE,
            google=google_config,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        provider = create_auth_provider()
        assert provider is not None
        # Verify it's a GoogleProvider
        from fastmcp.server.auth.providers.google import GoogleProvider

        assert isinstance(provider, GoogleProvider)

    def test_google_provider_missing_config_raises(self, mocker):
        auth_config = AuthConfig(
            provider=AuthProvider.GOOGLE,
            google=None,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        with pytest.raises(ValueError, match="Google auth provider selected"):
            create_auth_provider()

    def test_github_provider(self, mocker):
        github_config = GitHubAuthConfig(
            client_id="test-client-id",
            client_secret=SecretStr("test-secret"),
        )
        auth_config = AuthConfig(
            provider=AuthProvider.GITHUB,
            github=github_config,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        provider = create_auth_provider()
        assert provider is not None
        # Verify it's a GitHubProvider
        from fastmcp.server.auth.providers.github import GitHubProvider

        assert isinstance(provider, GitHubProvider)

    def test_github_provider_missing_config_raises(self, mocker):
        auth_config = AuthConfig(
            provider=AuthProvider.GITHUB,
            github=None,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        with pytest.raises(ValueError, match="GitHub auth provider selected"):
            create_auth_provider()

    def test_jwt_provider(self, mocker):
        jwt_config = JWTAuthConfig(
            jwks_uri="https://example.com/.well-known/jwks.json",
            issuer="https://example.com",
            audience="test-audience",
        )
        auth_config = AuthConfig(
            provider=AuthProvider.JWT,
            jwt=jwt_config,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        provider = create_auth_provider()
        assert provider is not None
        # RemoteAuthProvider should have token_verifier
        assert hasattr(provider, "token_verifier")

    def test_jwt_provider_missing_config_raises(self, mocker):
        auth_config = AuthConfig(
            provider=AuthProvider.JWT,
            jwt=None,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        with pytest.raises(ValueError, match="JWT auth provider selected"):
            create_auth_provider()

    def test_introspection_provider(self, mocker):
        introspection_config = IntrospectionAuthConfig(
            introspection_url="https://example.com/introspect",
            client_id="test-client-id",
            client_secret=SecretStr("test-secret"),
            issuer="https://example.com",
            timeout_seconds=10,
        )
        auth_config = AuthConfig(
            provider=AuthProvider.INTROSPECTION,
            introspection=introspection_config,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        provider = create_auth_provider()
        assert provider is not None
        assert hasattr(provider, "token_verifier")

    def test_introspection_provider_missing_config_raises(self, mocker):
        auth_config = AuthConfig(
            provider=AuthProvider.INTROSPECTION,
            introspection=None,
        )
        mocker.patch("unix_mcp_server.auth.CONFIG", auth=auth_config, host="localhost", port=8000)

        with pytest.raises(ValueError, match="UNIX_MCP_AUTH__INTROSPECTION__"):
            create_auth_provider()
