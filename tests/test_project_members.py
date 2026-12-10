# 🧪 Agent World - Project Member Tests
# Version: 0.4.0 (Collaboration)
# Description: Tests pour l'appartenance aux projets (US-041)

"""
Tests for ProjectMember functionality (US-041).

Ces tests couvrent :
- Création d'appartenances projet
- Unicité et mise à jour du rôle
- Lien invitation → appartenance à l'acceptation
"""

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.project import Project
from backend.models.project_member import ProjectMember
from backend.models.user import User
from backend.services.invitation_service import InvitationError, InvitationService


@pytest.fixture
def app():
    """Create and configure a new app instance for each test."""
    app = create_app()
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["AUTO_CREATE_DB"] = True
    app.config["WTF_CSRF_ENABLED"] = False

    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def owner_id(app):
    """Create the project owner and return their ID."""
    with app.app_context():
        user = User.create(
            email="owner@example.com",
            username="owner",
            password="testpass123",
        )
        return user.id


@pytest.fixture
def invited_id(app):
    """Create the invited user and return their ID."""
    with app.app_context():
        user = User.create(
            email="invitee@example.com",
            username="invitee",
            password="testpass123",
        )
        return user.id


@pytest.fixture
def project_id(app, owner_id):
    """Create a test project and return its ID."""
    with app.app_context():
        project = Project.create(
            name="Test Project",
            description="A test project",
            created_by=owner_id,
        )
        return project.id


@pytest.fixture
def invitation_service(app):
    """Create an InvitationService instance for testing."""
    return InvitationService()


class TestProjectMemberModel:
    """Tests for the ProjectMember model."""

    def test_create_membership(self, app, owner_id, project_id):
        """Test creating a project membership."""
        with app.app_context():
            member = ProjectMember.create(
                project_id=project_id,
                user_id=owner_id,
                role="admin",
            )
            assert member.id is not None
            assert member.role == "admin"
            assert member.project_id == project_id
            assert member.user_id == owner_id

    def test_create_membership_default_role(self, app, owner_id, project_id):
        """Test default role is member."""
        with app.app_context():
            member = ProjectMember.create(
                project_id=project_id,
                user_id=owner_id,
            )
            assert member.role == "member"

    def test_duplicate_membership_updates_role(self, app, owner_id, project_id):
        """Test that re-adding an existing member updates the role."""
        with app.app_context():
            ProjectMember.create(project_id=project_id, user_id=owner_id, role="member")
            ProjectMember.create(project_id=project_id, user_id=owner_id, role="admin")
            members = ProjectMember.get_by_project(project_id)
            assert len(members) == 1
            assert members[0].role == "admin"

    def test_get_by_project_and_user(self, app, owner_id, project_id):
        """Test lookup by project and user."""
        with app.app_context():
            ProjectMember.create(project_id=project_id, user_id=owner_id)
            found = ProjectMember.get_by_project_and_user(project_id, owner_id)
            assert found is not None
            assert ProjectMember.get_by_project_and_user(project_id, 99999) is None

    def test_get_by_user(self, app, owner_id, project_id):
        """Test lookup by user."""
        with app.app_context():
            ProjectMember.create(project_id=project_id, user_id=owner_id)
            memberships = ProjectMember.get_by_user(owner_id)
            assert len(memberships) == 1
            assert memberships[0].project_id == project_id

    def test_delete_membership(self, app, owner_id, project_id):
        """Test deleting a membership."""
        with app.app_context():
            member = ProjectMember.create(project_id=project_id, user_id=owner_id)
            member_id = member.id
            member.delete()
            assert ProjectMember.get_by_id(member_id) is None

    def test_to_dict(self, app, owner_id, project_id):
        """Test serialization."""
        with app.app_context():
            member = ProjectMember.create(
                project_id=project_id, user_id=owner_id, role="viewer"
            )
            data = member.to_dict()
            assert data["project_id"] == project_id
            assert data["user_id"] == owner_id
            assert data["role"] == "viewer"
            assert data["created_at"] is not None


class TestAcceptInvitationMembership:
    """Tests for invitation acceptance creating memberships (US-040 + US-041)."""

    def test_accept_invitation_creates_membership(
        self, app, invitation_service, owner_id, invited_id, project_id
    ):
        """Accepting an invitation must create a project membership."""
        with app.app_context():
            invitation = invitation_service.create_invitation(
                project_id=project_id,
                email="invitee@example.com",
                role="member",
                created_by=owner_id,
            )
            accepted = invitation_service.accept_invitation(
                invitation.token, invited_id
            )
            assert accepted.is_accepted

            member = ProjectMember.get_by_project_and_user(project_id, invited_id)
            assert member is not None
            assert member.role == "member"

    def test_accept_invitation_admin_role(
        self, app, invitation_service, owner_id, invited_id, project_id
    ):
        """The invitation role must be carried into the membership."""
        with app.app_context():
            invitation = invitation_service.create_invitation(
                project_id=project_id,
                email="invitee@example.com",
                role="admin",
                created_by=owner_id,
            )
            invitation_service.accept_invitation(invitation.token, invited_id)

            member = ProjectMember.get_by_project_and_user(project_id, invited_id)
            assert member.role == "admin"

    def test_accept_twice_keeps_single_membership(
        self, app, invitation_service, owner_id, invited_id, project_id
    ):
        """Re-accepting must fail and not duplicate memberships."""
        with app.app_context():
            invitation = invitation_service.create_invitation(
                project_id=project_id,
                email="invitee@example.com",
                created_by=owner_id,
            )
            invitation_service.accept_invitation(invitation.token, invited_id)

            with pytest.raises(InvitationError):
                invitation_service.accept_invitation(invitation.token, invited_id)

            members = ProjectMember.get_by_project(project_id)
            assert len(members) == 1
