"""Tests for QuotaService and quota models (Épic 11 - US-075)."""

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.model_quota import ModelQuota, ModelUsageLog
from backend.models.user import User
from backend.services.quota_service import QuotaService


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
            email="quota@example.com", username="quota_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def quota_service(app):
    return QuotaService()


class TestQuotaService:
    def test_check_quota_unlimited_when_not_configured(
        self, app, quota_service, user_id
    ):
        with app.app_context():
            status = quota_service.check_quota(user_id, "mistral-tiny")
            assert status.allowed is True
            assert status.tokens_remaining is None
            assert status.cost_remaining is None

    def test_check_quota_with_token_limit(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_tokens_per_month=1000
            )
            status = quota_service.check_quota(user_id, "mistral-tiny")
            assert status.allowed is True
            assert status.tokens_remaining == 1000

    def test_consume_quota_updates_usage(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_tokens_per_month=1000
            )
            quota_service.consume_quota(
                user_id,
                "mistral-tiny",
                tokens_input=100,
                tokens_output=50,
                cost_usd=0.01,
            )
            quota = ModelQuota.get_for_user_model(user_id, "mistral-tiny")
            assert quota.tokens_used == 150
            assert abs(quota.cost_used - 0.01) < 1e-9

            logs = ModelUsageLog.get_for_user(user_id)
            assert len(logs) == 1
            assert logs[0].tokens_input == 100
            assert logs[0].tokens_output == 50

    def test_check_quota_blocks_when_tokens_exceeded(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_tokens_per_month=100
            )
            quota_service.consume_quota(
                user_id, "mistral-tiny", tokens_input=60, tokens_output=50, cost_usd=0.0
            )
            status = quota_service.check_quota(user_id, "mistral-tiny")
            assert status.allowed is False
            assert status.tokens_remaining == 0
            assert "token limit" in status.reason

    def test_check_quota_blocks_when_cost_exceeded(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_cost_per_month=0.10
            )
            quota_service.consume_quota(
                user_id,
                "mistral-tiny",
                tokens_input=10,
                tokens_output=10,
                cost_usd=0.50,
            )
            status = quota_service.check_quota(user_id, "mistral-tiny")
            assert status.allowed is False
            assert status.cost_remaining == 0.0
            assert "cost limit" in status.reason

    def test_reset_quotas(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_tokens_per_month=10
            )
            quota_service.consume_quota(
                user_id, "mistral-tiny", tokens_input=5, tokens_output=5, cost_usd=0.0
            )
            count = quota_service.reset_quotas(user_id)
            assert count == 1
            quota = ModelQuota.get_for_user_model(user_id, "mistral-tiny")
            assert quota.tokens_used == 0
            assert quota.cost_used == 0.0

    def test_get_all_quotas_and_usage_history(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.set_quota_limit(
                user_id, "mistral-tiny", max_tokens_per_month=10
            )
            quota_service.consume_quota(
                user_id, "mistral-tiny", tokens_input=1, tokens_output=1, cost_usd=0.0
            )
            quotas = quota_service.get_all_quotas(user_id)
            assert len(quotas) == 1

            history = quota_service.get_usage_history(user_id)
            assert len(history) == 1
            assert history[0]["tokens_input"] == 1

    def test_usage_summary(self, app, quota_service, user_id):
        with app.app_context():
            quota_service.consume_quota(
                user_id,
                "mistral-tiny",
                tokens_input=100,
                tokens_output=200,
                cost_usd=0.02,
            )
            summary = quota_service.get_usage_summary(user_id)
            assert summary.total_tokens == 300
            assert abs(summary.total_cost - 0.02) < 1e-9


class TestModelQuotaModel:
    def test_quota_properties(self, app, user_id):
        with app.app_context():
            quota = ModelQuota.create(
                user_id=user_id,
                model_id="mistral-tiny",
                max_tokens_per_month=100,
                max_cost_per_month=1.0,
            )
            assert quota.is_period_active is True
            assert quota.tokens_remaining == 100
            assert quota.cost_remaining == 1.0
            assert quota.is_tokens_exceeded is False
            assert quota.is_cost_exceeded is False

            quota.consume(80, 0.5)
            assert quota.tokens_remaining == 20
            assert quota.is_tokens_exceeded is False

            quota.consume(30, 0.6)
            assert quota.is_tokens_exceeded is True
            assert quota.is_cost_exceeded is True

            quota.reset()
            assert quota.tokens_used == 0
            assert quota.cost_used == 0.0

    def test_quota_to_dict(self, app, user_id):
        with app.app_context():
            quota = ModelQuota.create(
                user_id=user_id, model_id="mistral-tiny", max_tokens_per_month=100
            )
            data = quota.to_dict()
            assert data["model_id"] == "mistral-tiny"
            assert data["tokens_remaining"] == 100

    def test_usage_log_creation(self, app, user_id):
        with app.app_context():
            log = ModelUsageLog.create(
                user_id=user_id,
                model_id="mistral-tiny",
                tokens_input=10,
                tokens_output=20,
                cost_usd=0.005,
                latency_ms=120,
            )
            assert log.id is not None
            data = log.to_dict()
            assert data["tokens_input"] == 10
            assert data["latency_ms"] == 120

            by_model = ModelUsageLog.get_for_model("mistral-tiny")
            assert len(by_model) == 1
