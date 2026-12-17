"""Tests for the GDPRService (EPIC 10 - US-069)."""

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.gdpr_compliance import ConsentType, RequestStatus, RequestType
from backend.models.user import User
from backend.services.gdpr_service import (
    GDPRNotFoundError,
    GDPRRequestError,
    GDPRService,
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
            email="gdpr@example.com", username="gdpr_user", password="pass1234"
        )
        return user.id


@pytest.fixture
def service(app):
    return GDPRService()


class TestConsentManagement:
    def test_grant_consent(self, app, service, user_id):
        with app.app_context():
            consent = service.grant_consent(
                user_id, ConsentType.MARKETING, version="1.0"
            )
            assert consent.id is not None
            assert consent.consent_type == ConsentType.MARKETING.value
            assert service.has_consent(user_id, ConsentType.MARKETING) is True

    def test_revoke_consent(self, app, service, user_id):
        with app.app_context():
            service.grant_consent(user_id, ConsentType.NEWSLETTER)
            revoked = service.revoke_consent(user_id, ConsentType.NEWSLETTER)
            assert service.has_consent(user_id, ConsentType.NEWSLETTER) is False
            assert revoked.status == "revoked"

    def test_get_consent_unknown_type(self, app, service, user_id):
        with app.app_context():
            assert service.has_consent(user_id, ConsentType.PROFILING) is False

    def test_get_all_consents(self, app, service, user_id):
        with app.app_context():
            service.grant_consent(user_id, ConsentType.MARKETING)
            service.grant_consent(user_id, ConsentType.ANALYTICS)
            consents = service.get_all_consents(user_id)
            assert len(consents) == 2

    def test_grant_consent_unknown_user(self, app, service):
        with app.app_context():
            with pytest.raises(GDPRNotFoundError):
                service.grant_consent(999999, ConsentType.MARKETING)


class TestDataSubjectRequests:
    def test_create_request(self, app, service, user_id):
        with app.app_context():
            request = service.create_request(
                user_id, RequestType.ACCESS, description="my access request"
            )
            assert request.id is not None
            assert request.request_type == RequestType.ACCESS.value

    def test_create_request_invalid_type(self, app, service, user_id):
        with app.app_context():
            with pytest.raises(GDPRRequestError):
                service.create_request(user_id, "invalid_type")

    def test_get_request_not_found(self, app, service):
        with app.app_context():
            with pytest.raises(GDPRNotFoundError):
                service.get_request(999999)

    def test_update_request_status(self, app, service, user_id):
        with app.app_context():
            request = service.create_request(user_id, RequestType.ACCESS)
            updated = service.update_request_status(
                request.id, RequestStatus.PROCESSING
            )
            assert updated.status == RequestStatus.PROCESSING.value

            completed = service.update_request_status(
                request.id, RequestStatus.COMPLETED, response_data={"result": "ok"}
            )
            assert completed.status == RequestStatus.COMPLETED.value
            import json

            assert json.loads(completed.response_data) == {"result": "ok"}

    def test_get_user_requests(self, app, service, user_id):
        with app.app_context():
            service.create_request(user_id, RequestType.ACCESS)
            service.create_request(user_id, RequestType.ERASURE)
            requests = service.get_user_requests(user_id)
            assert len(requests) == 2

    def test_get_pending_requests(self, app, service, user_id):
        with app.app_context():
            service.create_request(user_id, RequestType.ACCESS)
            pending = service.get_pending_requests()
            assert len(pending) == 1

    def test_get_overdue_requests(self, app, service, user_id):
        with app.app_context():
            assert service.get_overdue_requests() == []


class TestUserDataProcessing:
    def test_collect_user_data(self, app, service, user_id):
        with app.app_context():
            result = service.collect_user_data(user_id)
            data = result["data"]
            assert data["user"]["email"] == "gdpr@example.com"
            assert "agents" in data
            assert "projects" in data
            assert "files" in data

    def test_collect_user_data_unknown_user(self, app, service):
        with app.app_context():
            with pytest.raises(GDPRNotFoundError):
                service.collect_user_data(999999)

    def test_process_access_request(self, app, service, user_id):
        with app.app_context():
            request = service.create_request(user_id, RequestType.ACCESS)
            processed = service.process_access_request(request.id, processed_by=user_id)
            assert processed.response_data is not None
            assert processed.status == RequestStatus.COMPLETED.value
