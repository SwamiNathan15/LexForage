"""Login, session revocation, and administrator-managed accounts."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_admin_user,
    get_current_auth_session,
    get_current_user,
    get_db_session,
    get_settings,
)
from app.config import Settings
from app.models.entities import AuthSession, User
from app.models.enums import UserRole
from app.schemas.auth import (
    ChangePasswordRequest,
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    UserResponse,
    UserStatusRequest,
)
from app.services.auth import (
    authenticate_user,
    create_access_session,
    hash_password,
    revoke_user_sessions,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/login", response_model=LoginResponse)
def login(
    request: LoginRequest,
    response: Response,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    user = authenticate_user(session, request.email, request.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    token, expires_at = create_access_session(
        session, user.id, settings.auth_session_ttl_hours
    )
    return LoginResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    auth_session: AuthSession = Depends(get_current_auth_session),
    session: Session = Depends(get_db_session),
) -> None:
    auth_session.revoked_at = datetime.now(timezone.utc)
    session.commit()


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    request: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> None:
    if not verify_password(request.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    current_user.password_hash = hash_password(request.new_password)
    revoke_user_sessions(session, current_user.id)
    session.commit()


@router.get("/users", response_model=list[UserResponse])
def list_users(
    session: Session = Depends(get_db_session),
    _: User = Depends(get_admin_user),
) -> list[UserResponse]:
    users = session.scalars(select(User).order_by(User.created_at, User.email)).all()
    return [UserResponse.model_validate(user) for user in users]


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    request: CreateUserRequest,
    session: Session = Depends(get_db_session),
    _: User = Depends(get_admin_user),
) -> UserResponse:
    if session.scalar(select(User.id).where(User.email == request.email)) is not None:
        raise HTTPException(status_code=409, detail="An account with this email exists.")
    user = User(
        email=request.email,
        password_hash=hash_password(request.password),
        role=request.role,
        is_active=True,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail="An account with this email exists.",
        ) from error
    session.refresh(user)
    return UserResponse.model_validate(user)


@router.patch("/users/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: UUID,
    request: UserStatusRequest,
    session: Session = Depends(get_db_session),
    admin: User = Depends(get_admin_user),
) -> UserResponse:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if user.id == admin.id and not request.is_active:
        raise HTTPException(status_code=400, detail="You cannot disable your own account.")
    if user.role == UserRole.ADMIN and user.is_active and not request.is_active:
        active_admins = session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.ADMIN, User.is_active.is_(True))
        ) or 0
        if active_admins <= 1:
            raise HTTPException(
                status_code=400,
                detail="At least one active administrator account is required.",
            )
    user.is_active = request.is_active
    if not user.is_active:
        revoke_user_sessions(session, user.id)
    session.commit()
    session.refresh(user)
    return UserResponse.model_validate(user)
