"""Tests for TwoFactorService (US-065) and FallbackHandler (Épic 11)."""

from unittest.mock import MagicMock

import pyotp
import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.user import User
from backend.services.fallback_handler import FallbackHandler
from backend.services.model_registry import get_model_registry
from backend.services.two_factor_service import (
    InvalidTwoFactorCodeError,
    TwoFactorNotEnabledError,
    TwoFactorService,
    TwoFactorServiceError,
)


@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def user_id(app):
    with app.app_context():
        user = User.create(
            email="tfa@example.com", username="tfa_user", password="pass1234"
        )
        return user.id


def fetch_user(app, user_id):
    return db.session.get(User, user_id)


@pytest.fixture
def service(app):
    import os

    key = os.environ.get("TWO_FACTOR_ENCRYPTION_KEY")
    if not key:
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
    return TwoFactorService(encryption_key=key)


class TestTwoFactorService:
    def test_setup_two_factor(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            secret, uri, codes = service.setup_two_factor(user)
            assert len(secret) >= 16
            assert "otpauth://" in uri
            assert len(codes) > 0

            status = service.get_two_factor_status(user)
            assert status["enabled"] is False

    def test_verify_and_enable(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            secret, _, _ = service.setup_two_factor(user)
            code = pyotp.TOTP(secret).now()

            assert service.verify_and_enable_two_factor(user, code) is True
            assert service.get_two_factor_status(user)["enabled"] is True

    def test_enable_with_invalid_code(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            service.setup_two_factor(user)
            with pytest.raises(InvalidTwoFactorCodeError):
                service.verify_and_enable_two_factor(user, "000000")

    def test_verify_code_requires_setup(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            with pytest.raises((TwoFactorServiceError, TwoFactorNotEnabledError)):
                service.verify_and_enable_two_factor(user, "123456")

    def test_verify_two_factor_code(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            secret, _, _ = service.setup_two_factor(user)
            code = pyotp.TOTP(secret).now()
            service.verify_and_enable_two_factor(user, code)

            new_code = pyotp.TOTP(secret).now()
            result = service.verify_two_factor_code(user, new_code)
            assert result is True

            assert service.verify_two_factor_code(user, "000000") is False

    def test_recovery_codes(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            secret, _, codes = service.setup_two_factor(user)
            code = pyotp.TOTP(secret).now()
            service.verify_and_enable_two_factor(user, code)

            assert service.verify_recovery_code(user, codes[0]) is True
            assert service.verify_recovery_code(user, codes[1]) is True

    def test_disable_two_factor(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            secret, _, _ = service.setup_two_factor(user)
            service.verify_and_enable_two_factor(user, pyotp.TOTP(secret).now())

            assert service.disable_two_factor(user) is True
            assert service.get_two_factor_status(user)["enabled"] is False

    def test_disable_without_setup(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            assert service.disable_two_factor(user) is False

    def test_regenerate_recovery_codes(self, app, service, user_id):
        with app.app_context():
            user = fetch_user(app, user_id)
            _, _, original_codes = service.setup_two_factor(user)
            new_codes = service.regenerate_recovery_codes(user)
            assert len(new_codes) == len(original_codes)
            assert set(new_codes) != set(original_codes)

    def test_totp_uri_and_qr(self, app, service):
        import pyotp

        secret = pyotp.random_base32()
        uri = service.generate_totp_uri(secret, "user@example.com")
        assert "otpauth://" in uri
        assert secret in uri

        qr = service.generate_qr_code_uri(secret, "user@example.com")
        assert isinstance(qr, str) and len(qr) > 0


class TestFallbackHandler:
    @staticmethod
    def _registry_with_connectors():
        registry = get_model_registry()
        for provider in ["mistral", "openai", "groq", "anthropic"]:
            registry.register_connector(provider, MagicMock())
        return registry

    def test_primary_model_success(self):
        registry = self._registry_with_connectors()
        handler = FallbackHandler(registry, max_retries=2, retry_delay_seconds=0)

        call_fn = MagicMock(return_value={"success": True})
        result = handler.execute_with_fallback(call_fn, "mistral-tiny", prompt="hi")

        assert result.used_fallback is False
        assert result.response == {"success": True}
        call_fn.assert_called_once()

    def test_fallback_used_on_failure(self):
        registry = self._registry_with_connectors()

        attempts = []

        def call_fn(connector, model, prompt):
            attempts.append(model)
            if len(attempts) < 2:
                raise RuntimeError("model unavailable")
            return {"success": True, "model": model}

        handler = FallbackHandler(registry, max_retries=3, retry_delay_seconds=0)
        result = handler.execute_with_fallback(call_fn, "mistral-tiny", prompt="hi")

        assert result.used_fallback is True
        assert result.response["success"] is True
        assert attempts[0] != attempts[1]

    def test_all_models_fail_raises(self):
        from backend.services.connectors.base import ConnectorError

        registry = self._registry_with_connectors()

        def call_fn(connector, model, prompt):
            raise RuntimeError("boom")

        handler = FallbackHandler(registry, max_retries=2, retry_delay_seconds=0)
        with pytest.raises(ConnectorError):
            handler.execute_with_fallback(call_fn, "mistral-tiny", prompt="hi")
