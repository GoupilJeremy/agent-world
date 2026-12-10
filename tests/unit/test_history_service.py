"""Tests for the HistoryService (Épic 4)."""

import pytest

from backend.app import create_app
from backend.models.agent import Agent
from backend.models.agent_history import ActionType
from backend.models.base import db
from backend.models.user import User
from backend.services.history_service import HistoryService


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
            email="history@example.com", username="history_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def agent_id(app, user_id):
    with app.app_context():
        agent = Agent.create(
            name="History Agent",
            model="mistral-tiny",
            description="Agent for history tests",
            created_by=user_id,
        )
        return agent.id


@pytest.fixture
def service(app):
    return HistoryService()


class TestHistoryService:
    def test_log_agent_change(self, app, service, user_id, agent_id):
        with app.app_context():
            entry = service.log_agent_change(
                agent_id=agent_id,
                action_type=ActionType.UPDATE,
                author_id=user_id,
                old_values={"name": "Old"},
                new_values={"name": "New"},
                reason="rename test",
                ip_address="127.0.0.1",
            )
            assert entry.id is not None
            assert entry.version_id is not None
            assert entry.change_data["old_values"] == {"name": "Old"}

    def test_log_agent_change_without_version(self, app, service, agent_id):
        with app.app_context():
            entry = service.log_agent_change(
                agent_id=agent_id,
                action_type=ActionType.CREATE,
                generate_version=False,
            )
            assert entry.version_id is None

    def test_get_agent_history_with_filters(self, app, service, user_id, agent_id):
        with app.app_context():
            service.log_agent_change(
                agent_id=agent_id, action_type=ActionType.CREATE, author_id=user_id
            )
            service.log_agent_change(
                agent_id=agent_id, action_type=ActionType.UPDATE, author_id=user_id
            )

            entries, total = service.get_agent_history(agent_id)
            assert total == 2
            assert len(entries) == 2

            updates, total = service.get_agent_history(
                agent_id, action_type=ActionType.UPDATE
            )
            assert total == 1
            assert updates[0]["action_type"] == "update"

            limited, total = service.get_agent_history(agent_id, limit=1)
            assert total == 2
            assert len(limited) == 1

    def test_get_agent_history_by_version(self, app, service, agent_id):
        with app.app_context():
            entry = service.log_agent_change(
                agent_id=agent_id, action_type=ActionType.UPDATE
            )
            found = service.get_agent_history_by_version(entry.version_id)
            assert found is not None
            assert found["id"] == entry.id

            assert service.get_agent_history_by_version("missing") is None

    def test_create_and_restore_snapshot(self, app, service, user_id, agent_id):
        with app.app_context():
            snapshot = service.create_agent_snapshot(
                agent_id=agent_id, author_id=user_id
            )
            assert snapshot["version_id"]

            agent = db.session.get(Agent, agent_id)
            agent.name = "Changed Name"
            db.session.commit()

            restored, message = service.restore_agent_version(snapshot["version_id"])
            assert restored is True
            assert db.session.get(Agent, agent_id).name == "History Agent"

            missing, message = service.restore_agent_version("missing")
            assert missing is False

    def test_get_agent_versions(self, app, service, user_id, agent_id):
        with app.app_context():
            service.create_agent_snapshot(agent_id=agent_id, author_id=user_id)
            service.create_agent_snapshot(agent_id=agent_id, author_id=user_id)
            versions = service.get_agent_versions(agent_id)
            assert len(versions) == 2

    def test_get_execution_history(self, app, service, agent_id):
        with app.app_context():
            entries, total = service.get_execution_history(agent_id=agent_id)
            assert total == 0
            assert entries == []

            all_entries, total = service.get_execution_history()
            assert total == 0

    def test_log_execution(self, app, service, agent_id):
        with app.app_context():
            from backend.models.execution import Execution, ExecutionStatus

            execution = Execution(
                agent_id=agent_id,
                input_data={"prompt": "hello"},
                model_used="mistral-tiny",
            )
            execution.output_data = {"response": "hi"}
            execution.status = ExecutionStatus.COMPLETED
            execution.duration_ms = 123
            db.session.add(execution)
            db.session.commit()
            service.log_execution(
                execution_id=execution.id,
                agent_id=agent_id,
                status=ExecutionStatus.COMPLETED,
                duration_ms=123,
                tokens_used=10,
                cost=0.001,
            )
            entries, total = service.get_execution_history(agent_id=agent_id)
            assert total == 1
            assert entries[0]["duration_ms"] == 123
