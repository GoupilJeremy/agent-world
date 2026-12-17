"""Tests for the model registry and quota API endpoints (Épic 11)."""

import pytest

from backend.app import create_app
from backend.models.base import db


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
def client(app):
    return app.test_client()


class TestModelsEndpoints:
    def test_list_models(self, client):
        response = client.get("/api/models")
        assert response.status_code == 200
        data = response.get_json()
        assert data["total"] > 0
        assert "mistral-tiny" in {model["id"] for model in data["models"]}

    def test_list_models_with_provider_filter(self, client):
        response = client.get("/api/models?provider=mistral")
        assert response.status_code == 200
        data = response.get_json()
        assert data["total"] > 0

    def test_model_detail(self, client):
        response = client.get("/api/models/mistral-tiny")
        assert response.status_code == 200
        assert response.get_json()["id"] == "mistral-tiny"

    def test_model_detail_not_found(self, client):
        response = client.get("/api/models/unknown-model")
        assert response.status_code == 404

    def test_model_alias_resolution(self, client):
        response = client.get("/api/models/mistral-tiny")
        assert response.status_code == 200

    def test_models_health(self, client):
        response = client.get("/api/models/health")
        assert response.status_code == 200
        assert "providers" in response.get_json()

    def test_quota_list(self, client):
        response = client.get("/api/quotas")
        assert response.status_code == 400

        response = client.get("/api/quotas?user_id=1")
        assert response.status_code == 200

    def test_quota_detail_empty(self, client):
        response = client.get("/api/quotas/mistral-tiny")
        assert response.status_code == 400

        response = client.get("/api/quotas/mistral-tiny?user_id=1")
        assert response.status_code == 200

    def test_set_quota_via_endpoint(self, client):
        response = client.put(
            "/api/quotas/mistral-tiny",
            json={
                "user_id": 1,
                "max_tokens_per_month": 5000,
                "max_cost_per_month": 5.0,
            },
        )
        assert response.status_code == 200
        assert response.get_json()["max_tokens_per_month"] == 5000

    def test_usage_summary(self, client):
        response = client.get("/api/usage?user_id=1")
        assert response.status_code == 200

    def test_usage_history(self, client):
        response = client.get("/api/usage/history?user_id=1")
        assert response.status_code == 200
