"""Tests for the NotificationService (Épic 4 - US-031)."""

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.history_notification import (
    HistoryNotification,
    NotificationChannel,
    NotificationType,
)
from backend.models.user import User
from backend.services.notification_service import (
    NotificationService,
    UserNotificationPreferences,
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
            email="notify@example.com", username="notify_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def service(app):
    return NotificationService()


class TestNotificationService:
    def test_create_notification(self, app, service, user_id):
        with app.app_context():
            notification = service.create_notification(
                user_id=user_id,
                notification_type=NotificationType.AGENT_UPDATED,
                title="Agent updated",
                message="Your agent was updated",
                send_immediately=False,
            )
            assert notification.id is not None
            assert notification.channel == NotificationChannel.EMAIL
            assert notification.is_sent in (True, False)

    def test_create_notification_with_channel_override(self, app, service, user_id):
        with app.app_context():
            notification = service.create_notification(
                user_id=user_id,
                notification_type=NotificationType.AGENT_UPDATED,
                title="Slack notification",
                message="via slack",
                channel=NotificationChannel.SLACK,
                send_immediately=False,
            )
            assert notification.channel == NotificationChannel.SLACK

    def test_preferred_channel_from_preferences(self, app, service, user_id):
        with app.app_context():
            service.set_user_preferences(
                UserNotificationPreferences(
                    user_id=user_id,
                    email_notifications=False,
                    slack_notifications=True,
                )
            )
            channel = service._get_user_preferred_channel(user_id)
            assert channel == NotificationChannel.SLACK
            assert service.get_user_preferences(user_id).user_id == user_id

    def test_default_channel_is_email(self, app, service, user_id):
        with app.app_context():
            channel = service._get_user_preferred_channel(user_id)
            assert channel == NotificationChannel.EMAIL

    def test_send_notification_without_config_fails_gracefully(
        self, app, service, user_id
    ):
        with app.app_context():
            notification = service.create_notification(
                user_id=user_id,
                notification_type=NotificationType.AGENT_UPDATED,
                title="No config",
                message="nothing configured",
                send_immediately=False,
            )
            result = service.send_notification(notification)
            assert result is False
            assert notification.send_attempts >= 1

    def test_retry_pending_notifications(self, app, service, user_id):
        with app.app_context():
            retried = service.retry_pending_notifications()
            assert retried == 0

    def test_execution_failure_notification(self, app, service, user_id):
        with app.app_context():
            notification = service.create_execution_failure_notification(
                user_id=user_id,
                agent_id=1,
                execution_id=1,
                error_message="timeout",
            )
            assert notification is not None
            assert "timeout" in notification.message

    def test_execution_success_notification(self, app, service, user_id):
        with app.app_context():
            notification = service.create_execution_success_notification(
                user_id=user_id,
                agent_id=1,
                execution_id=1,
                duration=2.5,
            )
            assert notification is not None

    def test_agent_modification_notification(self, app, service, user_id):
        with app.app_context():
            notification = service.create_agent_modification_notification(
                user_id=user_id,
                agent_id=1,
                action="updated",
            )
            assert notification is not None


class TestHistoryNotificationModel:
    def test_increment_attempts_and_mark(self, app, user_id):
        with app.app_context():
            notification = HistoryNotification.create(
                user_id=user_id,
                notification_type=NotificationType.AGENT_UPDATED,
                channel=NotificationChannel.EMAIL,
                title="t",
                message="m",
            )
            notification.increment_attempts()
            assert notification.send_attempts == 1

            notification.mark_as_sent()
            assert notification.is_sent is True
            assert notification.sent_at is not None

            notification.mark_as_read()
            assert notification.read_at is not None
