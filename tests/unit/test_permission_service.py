"""Tests for the RBAC PermissionService (EPIC 10 - US-066)."""

import pytest

from backend.app import create_app
from backend.models.base import db
from backend.models.user import User
from backend.services.permission_service import (
    PermissionDeniedError,
    PermissionError,
    PermissionNotFoundError,
    PermissionService,
    RoleNotFoundError,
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
def service(app):
    svc = PermissionService()
    with app.app_context():
        svc.initialize_defaults()
    return svc


@pytest.fixture
def user_id(app):
    with app.app_context():
        user = User.create(
            email="rbac@example.com", username="rbac_user", password="pass1234"
        )
        return user.id


class TestDefaultSetup:
    def test_initialize_defaults_creates_roles(self, app, service):
        with app.app_context():
            for name in ["admin", "member", "guest"]:
                role = service.get_role_by_name(name)
                assert role is not None

    def test_initialize_defaults_is_idempotent(self, app, service):
        with app.app_context():
            service.initialize_defaults()
            roles = service.list_roles()
            names = [r.name for r in roles]
            assert names.count("admin") == 1


class TestRolesAndPermissions:
    def test_create_and_delete_permission(self, app, service):
        with app.app_context():
            permission = service.create_permission("custom_perm", "A custom permission")
            assert permission.id is not None
            assert service.get_permission_by_name("custom_perm").name == "custom_perm"

            permissions = service.list_permissions(category="general")
            assert any(p.name == "custom_perm" for p in permissions)

            assert service.delete_permission(permission.id) is True
            with pytest.raises(PermissionNotFoundError):
                service.get_permission_by_name("custom_perm")

    def test_create_role_with_permissions(self, app, service):
        with app.app_context():
            role = service.create_role("editor", "Editor role")
            assert role.name == "editor"
            permission = service.get_permission_by_name("read_agent")
            assert service.assign_permission_to_role(role.id, permission.id) is True
            assert role.has_permission("read_agent") is True
            assert service.remove_permission_from_role(role.id, permission.id) is True
            assert role.has_permission("read_agent") is False

    def test_delete_system_role_forbidden(self, app, service):
        with app.app_context():
            role = service.get_role_by_name("admin")
            with pytest.raises(PermissionError):
                service.delete_role(role.id)

            custom = service.create_role("temporary", "Temporary role")
            assert service.delete_role(custom.id) is True

    def test_delete_unknown_role(self, app, service):
        with app.app_context():
            with pytest.raises(RoleNotFoundError):
                service.delete_role(999999)

    def test_delete_unknown_permission(self, app, service):
        with app.app_context():
            with pytest.raises(PermissionNotFoundError):
                service.delete_permission(999999)


class TestUserRoles:
    def test_assign_and_remove_role(self, app, service, user_id):
        with app.app_context():
            role = service.get_role_by_name("member")
            assert service.assign_role_to_user(user_id, role.id) is True
            assert service.has_permission(user_id, "read_agent") is True

            admin_role = service.get_role_by_name("admin")
            service.assign_role_to_user(user_id, admin_role.id)
            assert service.has_permission(user_id, "manage_roles") is True

            assert service.remove_role_from_user(user_id, admin_role.id) is True
            assert service.has_permission(user_id, "manage_roles") is False

    def test_default_member_permissions(self, app, service, user_id):
        with app.app_context():
            role = service.get_role_by_name("member")
            service.assign_role_to_user(user_id, role.id)
            assert service.has_permission(user_id, "create_agent") is True
            assert service.has_permission(user_id, "manage_roles") is False

    def test_guest_is_read_only(self, app, service, user_id):
        with app.app_context():
            role = service.get_role_by_name("guest")
            service.assign_role_to_user(user_id, role.id)
            assert service.has_permission(user_id, "read_agent") is True
            assert service.has_permission(user_id, "delete_agent") is False

    def test_check_permission_raises(self, app, service, user_id):
        with app.app_context():
            with pytest.raises(PermissionDeniedError):
                service.check_permission(user_id, "manage_roles")

    def test_user_permissions_set(self, app, service, user_id):
        with app.app_context():
            role = service.get_role_by_name("admin")
            service.assign_role_to_user(user_id, role.id)
            permissions = service.get_user_permissions(user_id)
            assert "manage_roles" in permissions
            assert service.get_user_roles(user_id)[0].name == "admin"

    def test_is_admin(self, app, service, user_id):
        with app.app_context():
            admin_role = service.get_role_by_name("admin")
            service.assign_role_to_user(user_id, admin_role.id)
            assert service.is_admin(user_id) is True
