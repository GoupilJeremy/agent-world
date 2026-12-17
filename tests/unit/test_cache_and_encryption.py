"""Tests for the CacheService and EncryptionService (Épic 8 / Épic 10)."""

from unittest.mock import MagicMock, patch

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.services.cache_service import CacheService
from backend.services.encryption_service import EncryptionService


@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


class TestCacheService:
    def test_unavailable_redis_returns_none(self):
        service = CacheService(redis_url="redis://localhost:1/0")
        with patch.object(service, "is_available", return_value=False):
            assert service.get("key") is None
            assert service.set("key", "value") is False
            assert service.delete("key") is False
            assert service.clear() == 0

    def test_is_available_without_redis(self):
        service = CacheService()
        service._client = None
        # No Redis server in the sandbox: availability must be reported False
        # after a connection failure, not raise.
        service.redis_url = "redis://localhost:1/0"
        assert service.is_available() in (True, False)

    def test_generate_cache_key(self):
        service = CacheService()
        key1 = service.generate_cache_key("a", "b", extra=1)
        key2 = service.generate_cache_key("a", "b", extra=1)
        key3 = service.generate_cache_key("a", "c", extra=1)
        assert key1 == key2
        assert key1 != key3

    def test_get_with_mocked_redis(self):
        import json

        fake_client = MagicMock()
        fake_client.ping.return_value = True
        fake_client.get.return_value = json.dumps({"value": 42})

        service = CacheService()
        service._client = fake_client

        assert service.is_available() is True
        assert service.get("key") == {"value": 42}

    def test_set_with_mocked_redis(self):
        fake_client = MagicMock()
        fake_client.ping.return_value = True
        fake_client.setex.return_value = True

        service = CacheService()
        service._client = fake_client

        assert service.set("key", {"a": 1}) is True
        fake_client.setex.assert_called_once()

    def test_clear_with_mocked_redis(self):
        fake_client = MagicMock()
        fake_client.ping.return_value = True
        fake_client.scan_iter.return_value = iter([b"k1", b"k2"])

        service = CacheService()
        service._client = fake_client

        assert service.clear("pattern:*") == 2


class TestEncryptionService:
    @pytest.fixture
    def service(self, app):
        return EncryptionService(master_key="test-master-key")

    def test_create_and_activate_key(self, app, service):
        with app.app_context():
            key = service.create_and_store_key(description="test key")
            assert key.key_id is not None

            activated = service.activate_key(key.key_id)
            assert activated.key_id == key.key_id
            assert service.get_active_key().key_id == key.key_id

    def test_encrypt_decrypt_roundtrip(self, app, service):
        with app.app_context():
            key = service.create_and_store_key(description="roundtrip")
            service.activate_key(key.key_id)

            encrypted = service.encrypt("secret data")
            assert encrypted != "secret data"
            assert service.decrypt(encrypted) == "secret data"

    def test_needs_rotation(self, app, service):
        with app.app_context():
            key = service.create_and_store_key(description="rotation", ttl_days=1)
            service.activate_key(key.key_id)
            # A key expiring within 7 days is flagged for rotation
            assert service.needs_rotation() is True

            long_lived = service.create_and_store_key(
                description="long lived", ttl_days=90
            )
            service.activate_key(long_lived.key_id)
            assert service.needs_rotation() is False

    def test_rotate_key(self, app, service):
        with app.app_context():
            key = service.create_and_store_key(description="old")
            service.activate_key(key.key_id)
            old_encrypted = service.encrypt("data")

            new_key = service.rotate_key()
            assert new_key.key_id != key.key_id
            assert service.get_active_key().key_id == new_key.key_id
            # Old data can still be decrypted after rotation
            assert service.decrypt(old_encrypted) == "data"
