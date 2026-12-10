"""Tests for OAuthService, BenchmarkService and AgentCacheService."""

import pytest

from backend.app import create_app
from backend.integrations.oauth.oauth_service import OAuthService, OAuthStateStore
from backend.integrations.oauth.oauth_types import OAuthProvider
from backend.models.base import db
from backend.services.benchmark_service import BenchmarkService


@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


class TestOAuthStateStore:
    def test_generate_and_validate_state(self):
        store = OAuthStateStore()
        state = store.generate_state(
            OAuthProvider.GITHUB, redirect_path="/oauth/callback", user_id=1
        )
        assert state.state

        retrieved = store.get_state(state.state)
        assert retrieved is not None
        assert retrieved.provider == OAuthProvider.GITHUB

        assert store.validate_state(state.state, OAuthProvider.GITHUB) is True
        assert store.validate_state("unknown", OAuthProvider.GITHUB) is False

    def test_remove_state(self):
        store = OAuthStateStore()
        state = store.generate_state(OAuthProvider.GITHUB, "/cb")
        assert store.remove_state(state.state) is True
        assert store.get_state(state.state) is None
        assert store.remove_state(state.state) is False

    def test_clear(self):
        store = OAuthStateStore()
        store.generate_state(OAuthProvider.GITHUB, "/cb")
        store.generate_state(OAuthProvider.SLACK, "/cb")
        store.clear()
        assert store.get_state("whatever") is None

    def test_expired_state_is_invalid(self):
        from datetime import datetime, timedelta

        store = OAuthStateStore()
        state = store.generate_state(OAuthProvider.GITHUB, "/cb")
        state.created_at = datetime.utcnow() - timedelta(hours=1)
        assert store.get_state(state.state) is None


class TestOAuthService:
    def test_default_provider_config(self):
        service = OAuthService()
        config = service.get_provider_config(OAuthProvider.GITHUB)
        assert config.provider == OAuthProvider.GITHUB

    def test_set_provider_config(self):
        from backend.integrations.oauth.oauth_types import OAuthProviderConfig

        service = OAuthService()
        custom = OAuthProviderConfig(
            provider=OAuthProvider.GITHUB,
            client_id="id",
            client_secret="secret",
            redirect_uri="http://localhost/cb",
            scope=["repo"],
            authorization_url="https://github.com/login/oauth/authorize",
            token_url="https://github.com/login/oauth/access_token",
        )
        service.set_provider_config(OAuthProvider.GITHUB, custom)
        assert service.get_provider_config(OAuthProvider.GITHUB).client_id == "id"


class TestBenchmarkService:
    def test_run_benchmark(self, app):
        with app.app_context():
            service = BenchmarkService()
            result = service.run_benchmark(
                "Say hello", model_ids=["mistral-tiny", "mistral-small"]
            )
        assert result["models_tested"] == 2
        assert set(result["rankings"]) == {"by_cost", "by_latency", "by_tokens"}

    def test_get_benchmark_run_not_found(self, app):
        with app.app_context():
            service = BenchmarkService()
            result = service.get_benchmark_run("missing-run")
            assert result is None or "error" in result

    def test_list_benchmark_runs_empty(self, app):
        with app.app_context():
            service = BenchmarkService()
            assert service.list_benchmark_runs() == []


class TestAgentCacheService:
    def test_cache_disabled_without_redis(self):
        from backend.services.agent_cache_service import AgentCacheService

        service = AgentCacheService()
        if service._cache.is_available():
            pytest.skip("Redis available: passthrough test not applicable")
        assert service.cache_execution_result(1, {"p": 1}, "result") is False
        assert service.get_execution_result(1, {"p": 1}) is None
        assert service.cache_agent_metadata(1, {"name": "a"}) is False
        assert service.get_agent_metadata(1) is None

    def test_key_generation_is_deterministic(self):
        from backend.services.agent_cache_service import AgentCacheService

        service = AgentCacheService()
        key1 = service._generate_result_key(1, {"p": "x"}, "mistral-tiny", {})
        key2 = service._generate_result_key(1, {"p": "x"}, "mistral-tiny", {})
        key3 = service._generate_result_key(1, {"p": "y"}, "mistral-tiny", {})
        assert key1 == key2
        assert key1 != key3
        assert service._generate_agent_metadata_key(42).endswith("42")
