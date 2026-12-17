# 👥 Agent World - Project Member Model
# Version: 0.4.0 (Collaboration - US-041)
# Description: Modèle de données pour l'appartenance des utilisateurs aux projets

"""
Project Member Model for Agent World.

Ce modèle représente la relation entre un utilisateur et un projet,
avec le rôle qui lui est attribué dans ce projet.
"""

from datetime import datetime
from typing import List, Optional

from .base import BaseModel, db


class ProjectMember(BaseModel):
    """
    ProjectMember model representing a user's membership in a project.

    Attributes:
        id: Unique identifier for the membership
        project_id: ID of the project
        user_id: ID of the user
        role: Role of the user in the project (admin, member, viewer)
        created_at: Timestamp when the membership was created
        updated_at: Timestamp when the membership was last updated
    """

    __tablename__ = "project_members"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role = db.Column(db.String(50), nullable=False, default="member")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    __table_args__ = (
        db.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )

    # Relationships
    project = db.relationship("Project", backref=db.backref("members", lazy=True))
    user = db.relationship("User", backref=db.backref("project_members", lazy=True))

    def __init__(
        self,
        project_id: int,
        user_id: int,
        role: str = "member",
    ):
        """
        Initialize a new ProjectMember instance.

        Args:
            project_id: ID of the project
            user_id: ID of the user
            role: Role in the project (default: "member")
        """
        self.project_id = project_id
        self.user_id = user_id
        self.role = role

    def __repr__(self) -> str:
        return (
            f"<ProjectMember(project_id={self.project_id}, "
            f"user_id={self.user_id}, role={self.role})>"
        )

    def to_dict(self) -> dict:
        """Convert membership to dictionary for API responses."""
        return {
            "id": self.id,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "role": self.role,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @classmethod
    def create(
        cls, project_id: int, user_id: int, role: str = "member"
    ) -> "ProjectMember":
        """Create a new membership and save to database."""
        existing = cls.get_by_project_and_user(project_id, user_id)
        if existing:
            existing.role = role
            db.session.commit()
            return existing
        member = cls(project_id=project_id, user_id=user_id, role=role)
        db.session.add(member)
        db.session.commit()
        return member

    @classmethod
    def get_by_id(cls, membership_id: int) -> Optional["ProjectMember"]:
        """Get a membership by ID."""
        return cls.query.get(membership_id)

    @classmethod
    def get_by_project_and_user(
        cls, project_id: int, user_id: int
    ) -> Optional["ProjectMember"]:
        """Get a membership by project and user IDs."""
        return cls.query.filter_by(project_id=project_id, user_id=user_id).first()

    @classmethod
    def get_by_project(cls, project_id: int) -> List["ProjectMember"]:
        """Get all memberships for a project."""
        return cls.query.filter_by(project_id=project_id).all()

    @classmethod
    def get_by_user(cls, user_id: int) -> List["ProjectMember"]:
        """Get all project memberships for a user."""
        return cls.query.filter_by(user_id=user_id).all()

    def delete(self) -> None:
        """Delete the membership from database."""
        db.session.delete(self)
        db.session.commit()
