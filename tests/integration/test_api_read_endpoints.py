"""Smoke tests for read API endpoints (history, audit, permissions, notifications)."""

import pytest

from backend.app import create_app
from backend.models.agent import Agent
from backend.models.base import db
from backend.models.user import User
from backend.services.auth_service import AuthService
from backend.services.permission_service import PermissionService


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


@pytest.fixture
def user_id(app):
    with app.app_context():
        user = User.create(
            email="routes@example.com", username="routes_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def agent_id(app, user_id):
    with app.app_context():
        agent = Agent.create(
            name="Routes Agent",
            model="mistral-tiny",
            description="agent for route tests",
            created_by=user_id,
        )
        return agent.id


@pytest.fixture
def auth_headers(app, user_id):
    with app.app_context():
        auth_service = AuthService(secret_key=app.config["SECRET_KEY"])
        user = db.session.get(User, user_id)
        token = auth_service.issue_access_token(user)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def audit_headers(app, user_id, auth_headers):
    with app.app_context():
        permission_service = PermissionService()
        permission_service.initialize_defaults()
        try:
            permission = permission_service.get_permission_by_name("audit:read")
        except Exception:
            permission = None
        if permission is None:
            permission = permission_service.create_permission(
                "audit:read", "Read audit logs"
            )
        admin_role = permission_service.get_role_by_name("admin")
        permission_service.assign_permission_to_role(admin_role.id, permission.id)
        permission_service.assign_role_to_user(user_id, admin_role.id)
    return auth_headers


class TestHistoryEndpoints:
    def test_agent_history_empty(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/history")
        assert response.status_code == 200
        data = response.get_json()
        assert data["entries"] == []
        assert data["total"] == 0

    def test_execution_history_empty(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/executions")
        assert response.status_code == 200
        assert response.get_json()["total"] == 0

    def test_agent_versions_empty(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/versions")
        assert response.status_code == 200
        assert response.get_json()["versions"] == []

    def test_agent_statistics(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/statistics")
        assert response.status_code == 200

    def test_history_not_found(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/history/999")
        assert response.status_code == 404

    def test_execution_not_found(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/executions/999")
        assert response.status_code == 404

    def test_version_not_found_on_restore(self, client, agent_id):
        response = client.post(f"/api/agents/{agent_id}/versions/missing/restore")
        assert response.status_code in (400, 404)

    def test_history_search(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/history/search?query=test")
        assert response.status_code == 200

    def test_history_export(self, client, agent_id):
        response = client.get(f"/api/agents/{agent_id}/history/export")
        assert response.status_code == 200


class TestAuditEndpoints:
    def test_audit_requires_authentication(self, client):
        response = client.get("/api/audit/logs")
        assert response.status_code == 401

    def test_audit_logs_list(self, client, audit_headers):
        response = client.get("/api/audit/logs", headers=audit_headers)
        assert response.status_code == 200
        assert response.get_json()["logs"] == []

    def test_audit_recent(self, client, audit_headers):
        response = client.get("/api/audit/logs/recent", headers=audit_headers)
        assert response.status_code == 200

    def test_audit_statistics(self, client, audit_headers):
        response = client.get("/api/audit/statistics", headers=audit_headers)
        assert response.status_code == 200

    def test_audit_actions_listed(self, client, audit_headers):
        response = client.get("/api/audit/actions", headers=audit_headers)
        assert response.status_code == 200
        assert len(response.get_json()["actions"]) > 0

    def test_audit_log_not_found(self, client, audit_headers):
        response = client.get("/api/audit/logs/999999", headers=audit_headers)
        assert response.status_code == 404

    def test_audit_logs_by_user(self, client, audit_headers, user_id):
        response = client.get(f"/api/audit/users/{user_id}/logs", headers=audit_headers)
        assert response.status_code == 200


class TestPermissionEndpoints:
    def test_list_permissions(self, client, audit_headers):
        response = client.get("/api/permissions", headers=audit_headers)
        assert response.status_code == 200
        assert len(response.get_json()["permissions"]) > 0

    def test_list_roles(self, client, audit_headers):
        response = client.get("/api/roles", headers=audit_headers)
        assert response.status_code == 200
        role_names = [role["name"] for role in response.get_json()["roles"]]
        assert "admin" in role_names

    def test_role_not_found(self, client, audit_headers):
        response = client.get("/api/roles/999999", headers=audit_headers)
        assert response.status_code == 404

    def test_permission_not_found(self, client, audit_headers):
        response = client.get("/api/permissions/999999", headers=audit_headers)
        assert response.status_code == 404

    def test_user_roles_and_permissions(self, client, audit_headers, user_id):
        response = client.get(f"/api/users/{user_id}/roles", headers=audit_headers)
        assert response.status_code == 200

        response = client.get(
            f"/api/users/{user_id}/permissions", headers=audit_headers
        )
        assert response.status_code == 200

    def test_initialize_defaults_endpoint(self, client, audit_headers):
        response = client.post("/api/permissions/initialize", headers=audit_headers)
        assert response.status_code in (200, 201)


class TestNotificationEndpoints:
    def test_list_notifications(self, client, user_id):
        response = client.get("/api/notifications", query_string={"user_id": user_id})
        assert response.status_code == 200

    def test_notification_types_and_channels(self, client):
        response = client.get("/api/notifications/types")
        assert response.status_code == 200
        response = client.get("/api/notifications/channels")
        assert response.status_code == 200

    def test_notification_not_found(self, client):
        response = client.get("/api/notifications/999999")
        assert response.status_code == 404
