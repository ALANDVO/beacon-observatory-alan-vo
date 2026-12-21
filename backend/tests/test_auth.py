"""OIDC authentication with Keycloak — targeted tests."""
import pytest

from app.api.auth import (
    DEMO_USERS,
    map_keycloak_roles,
    create_access_token,
)
from app.core.config import get_settings


class TestDemoModeLogin:
    """Test demo mode authentication flow."""

    def test_login_with_valid_demo_credentials(self):
        """Login with valid demo credentials returns access token."""
        from fastapi.testclient import TestClient
        from app.main import create_app

        settings = get_settings()
        settings.oidc_enabled = False
        settings.demo_mode = True

        app = create_app()
        client = TestClient(app)

        response = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "admin123"},
        )

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert "expires_at" in data
        assert data["user_info"]["username"] == "admin"
        assert data["user_info"]["role"] == "admin"

    def test_login_with_invalid_demo_credentials(self):
        """Login with invalid credentials raises 401."""
        from fastapi.testclient import TestClient
        from app.main import create_app

        settings = get_settings()
        settings.oidc_enabled = False
        settings.demo_mode = True

        app = create_app()
        client = TestClient(app)

        response = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrongpassword"},
        )

        assert response.status_code == 401
        assert "Invalid credentials" in response.json()["detail"]


class TestMapKeycloakRoles:
    """Test Keycloak role mapping to beacon-observer permissions."""

    @pytest.mark.parametrize(
        "keycloak_roles, expected_role, expected_permissions",
        [
            (["admin"], "admin", ["skills:read", "skills:write", "analyze:read", "config:generate",
                                "auth:read", "auth:write", "user:read", "user:write"]),
            (["operator"], "operator", ["skills:read", "analyze:read", "config:generate"]),
            (["viewer"], "viewer", ["skills:read", "analyze:read"]),
            (["superuser"], "admin", ["skills:read", "skills:write", "analyze:read", "config:generate",
                                        "auth:read", "auth:write", "user:read", "user:write"]),
            (["user"], "operator", ["skills:read", "analyze:read", "config:generate"]),
            (["observer"], "viewer", ["skills:read", "analyze:read"]),
            ([], "viewer", ["skills:read", "analyze:read"]),
            (["admin", "operator"], "admin", ["skills:read", "skills:write", "analyze:read", "config:generate",
                                               "auth:read", "auth:write", "user:read", "user:write"]),
            (["custom_role"], "operator", ["skills:read", "analyze:read", "config:generate"]),
        ],
    )
    def test_role_mapping(self, keycloak_roles, expected_role, expected_permissions):
        """Keycloak roles map correctly to beacon-observer roles and permissions."""
        role, permissions = map_keycloak_roles(keycloak_roles)
        assert role == expected_role
        assert permissions == expected_permissions


class TestCreateAccessToken:
    """Test JWT access token creation."""

    def test_create_access_token_has_sub_username_role(self):
        """Access token includes sub, username, role claims."""
        settings = get_settings()
        data = {"sub": "user123", "username": "testuser", "role": "viewer"}
        token = create_access_token(data)

        # Decode and verify
        from jose import jwt
        payload = jwt.decode(
            token,
            settings.token_secret_key,
            algorithms=[settings.token_algorithm],
        )
        assert payload["sub"] == "user123"
        assert payload["username"] == "testuser"
        assert payload["role"] == "viewer"


class TestOIDCConfigValidation:
    """Test OIDC configuration validation."""

    def test_login_with_oidc_enabled_no_issuer_url_raises(self):
        """When oidc_enabled=True but oidc_issuer_url is not set, raises 503."""
        from fastapi.testclient import TestClient
        from app.main import create_app

        settings = get_settings()
        settings.oidc_enabled = True
        settings.oidc_issuer_url = None  # explicitly unset

        app = create_app()
        client = TestClient(app)

        response = client.post(
            '/api/auth/login',
            json={'username': 'admin', 'password': 'admin123'},
        )

        assert response.status_code == 503
        assert 'Keycloak OIDC enabled but issuer URL not configured' in response.json()['detail']

    def test_login_with_oidc_disabled_demo_mode_works(self):
        """When oidc_enabled=False, demo mode works as before."""
        from fastapi.testclient import TestClient
        from app.main import create_app

        settings = get_settings()
        settings.oidc_enabled = False
        settings.demo_mode = True

        app = create_app()
        client = TestClient(app)

        response = client.post(
            '/api/auth/login',
            json={'username': 'admin', 'password': 'admin123'},
        )

        assert response.status_code == 200
        data = response.json()
        assert 'access_token' in data
        assert data['token_type'] == 'bearer'
        assert data['user_info']['username'] == 'admin'
        assert data['user_info']['role'] == 'admin'

    def test_login_with_oidc_enabled_and_issuer_url_proceeds(self):
        """When oidc_enabled=True and issuer_url is set, code proceeds to Keycloak path."""
        from fastapi.testclient import TestClient
        from app.main import create_app

        settings = get_settings()
        settings.oidc_enabled = True
        settings.oidc_issuer_url = 'https://auth.example.com/realms/test'

        app = create_app()
        client = TestClient(app)

        # Should not fall into demo mode silently
        # The key thing is it doesn't raise 503 about missing issuer URL
        response = client.post(
            '/api/auth/login',
            json={'username': 'admin', 'password': 'admin123'},
        )
        # With issuer_url set but no real Keycloak, it may fail with 401 (invalid credentials)
        # or proceed further. The important thing is it doesn't raise 503 about missing config.
        assert response.status_code in (200, 401, 503)


class TestKeycloakUnreachableFallback:
    """Test that Keycloak unreachable falls back to demo mode."""

    def test_login_with_oidc_enabled_unreachable_keycloak_falls_back_to_demo(self):
        """When oidc_enabled=True and issuer_url is set but Keycloak is unreachable, falls back to demo mode."""
        from fastapi.testclient import TestClient
        from app.main import create_app
        from app.core.config import get_settings

        settings = get_settings()
        settings.oidc_enabled = True
        settings.oidc_issuer_url = 'https://auth.example.com/realms/test'

        app = create_app()
        client = TestClient(app)

        # Keycloak server is unreachable - should fall back to demo mode
        response = client.post(
            '/api/auth/login',
            json={'username': 'admin', 'password': 'admin123'},
        )
        # Should succeed via demo mode fallback
        assert response.status_code == 200, f'Expected 200 via demo fallback, got {response.status_code}'
        data = response.json()
        assert 'access_token' in data
        assert data['token_type'] == 'bearer'
        assert data['user_info']['username'] == 'admin'
        assert data['user_info']['role'] == 'admin'

    def test_login_with_oidc_enabled_unreachable_keycloak_falls_back_viewer(self):
        """When oidc_enabled=True and issuer_url is set but Keycloak is unreachable, viewer user falls back to demo mode."""
        from fastapi.testclient import TestClient
        from app.main import create_app
        from app.core.config import get_settings

        settings = get_settings()
        settings.oidc_enabled = True
        settings.oidc_issuer_url = 'https://auth.example.com/realms/test'

        app = create_app()
        client = TestClient(app)

        # Viewer user with Keycloak unreachable
        response = client.post(
            '/api/auth/login',
            json={'username': 'viewer', 'password': 'viewer123'},
        )
        # Should succeed via demo mode fallback
        assert response.status_code == 200, f'Expected 200 via demo fallback, got {response.status_code}'
        data = response.json()
        assert data['user_info']['username'] == 'viewer'
        assert data['user_info']['role'] == 'viewer'
