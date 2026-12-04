"""Authentication fixtures for endpoint tests that focus on other behavior."""

from uuid import UUID

from fastapi import Request
from fastapi import FastAPI

from app.api.dependencies import get_current_user
from app.models.entities import User
from app.models.enums import UserRole

TEST_ADMIN_ID = UUID("20c9b5b4-c9c9-4c64-a77f-dcecc0d144e5")


def configure_test_admin(app: FastAPI) -> None:
    def authenticated_admin(request: Request) -> User:
        with request.app.state.database.session_factory() as session:
            user = session.get(User, TEST_ADMIN_ID)
            if user is None:
                user = User(
                    id=TEST_ADMIN_ID,
                    email="test-admin@example.test",
                    password_hash="test-only-hash",
                    role=UserRole.ADMIN,
                    is_active=True,
                )
                session.add(user)
                session.commit()
                session.refresh(user)
            return user

    app.dependency_overrides[get_current_user] = authenticated_admin
