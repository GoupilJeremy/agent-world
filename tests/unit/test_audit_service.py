"""Tests for the AuditService (EPIC 10 - US-068)."""

import pytest

from backend.app import create_app
from backend.models.audit_log import AuditAction, AuditResourceType
from backend.models.base import db
from backend.models.user import User
from backend.services.audit_service import AuditLogNotFoundError, AuditService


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
            email="audit@example.com", username="audit_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def service(app):
    return AuditService()


class TestAuditService:
    def test_log_action(self, app, service, user_id):
        with app.app_context():
            log = service.log_action(
                action=AuditAction.AGENT_CREATED,
                user_id=user_id,
                resource_type=AuditResourceType.AGENT,
                resource_id=42,
                resource_name="My Agent",
                metadata={"key": "value"},
                ip_address="127.0.0.1",
                user_agent="pytest",
            )
            assert log.id is not None
            assert log.action == AuditAction.AGENT_CREATED.value
            assert log.resource_type == AuditResourceType.AGENT.value
            assert log.status == "success"

    def test_log_action_with_string_values(self, app, service, user_id):
        with app.app_context():
            log = service.log_action(
                action="custom_action",
                user_id=user_id,
                resource_type="agent",
                status="failure",
                error_message="boom",
            )
            assert log.action == "custom_action"
            assert log.status == "failure"
            assert log.error_message == "boom"

    def test_get_log_not_found(self, app, service):
        with app.app_context():
            with pytest.raises(AuditLogNotFoundError):
                service.get_log(999999)

    def test_get_logs_by_user_and_action(self, app, service, user_id):
        with app.app_context():
            service.log_action(action="action_a", user_id=user_id)
            service.log_action(action="action_a", user_id=user_id)
            service.log_action(action="action_b", user_id=user_id)

            by_user = service.get_logs_by_user(user_id)
            assert len(by_user) == 3

            by_action = service.get_logs_by_action("action_a")
            assert len(by_action) == 2

    def test_get_recent_logs(self, app, service, user_id):
        with app.app_context():
            for i in range(5):
                service.log_action(action=f"action_{i}", user_id=user_id)
            recent = service.get_recent_logs(limit=3)
            assert len(recent) == 3

    def test_search_logs(self, app, service, user_id):
        with app.app_context():
            service.log_action(
                action="searchable_action",
                user_id=user_id,
                resource_name="findme",
            )
            results = service.search_logs("findme")
            assert len(results) == 1
            assert results[0].resource_name == "findme"

    def test_statistics(self, app, service, user_id):
        with app.app_context():
            service.log_action(action="stat_action", user_id=user_id)
            service.log_action(action="stat_action", user_id=user_id, status="failure")
            stats = service.get_statistics()
            assert stats["total_logs"] == 2
            assert stats["action_counts"]["stat_action"] == 2

    def test_export_to_json(self, app, service, user_id):
        import json

        with app.app_context():
            service.log_action(action="exported_action", user_id=user_id)
            data = json.loads(service.export_to_json())
            assert len(data) == 1
            assert data[0]["action"] == "exported_action"

    def test_get_logs_filters(self, app, service, user_id):
        from datetime import datetime as dt

        with app.app_context():
            service.log_action(action="filtered_action", user_id=user_id)
            logs = service.get_logs(user_id=user_id, action="filtered_action")
            assert len(logs) == 1

            start = dt(2020, 1, 1)
            end = dt(2099, 1, 1)
            logs = service.get_logs(start_date=start, end_date=end)
            assert len(logs) == 1
