"""Authentication API: login, logout, register, refresh, me, and isolated public demo session."""
from datetime import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.rate_limit import limiter
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.models.conversation import AuditEvent
from app.models.user import User, UserRole

router = APIRouter()
logger = structlog.get_logger(__name__)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user_id: str
    email: str
    full_name: str
    role: str
    is_demo: bool = False


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool
    is_demo: bool = False
    created_at: datetime


@router.post("/login", response_model=TokenResponse, summary="Login")
@limiter.limit("20/minute")
async def login(
    request: Request,
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate user credentials and return signed JWT access + refresh tokens."""
    result = await db.execute(select(User).where(User.email == data.email.lower().strip()))
    user = result.scalar_one_or_none()

    if not user or not verify_password(data.password, user.hashed_password):
        logger.warning("Login failed", email=data.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is inactive")

    access_token = create_access_token(data={"sub": user.id, "role": user.role.value})
    refresh_token = create_refresh_token(data={"sub": user.id, "role": user.role.value})

    audit = AuditEvent(
        id=str(uuid.uuid4()),
        user_id=user.id,
        event_type="login",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.add(audit)
    await db.commit()

    logger.info("User logged in", user_id=user.id, role=user.role.value)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        is_demo=user.role == UserRole.DEMO,
    )


@router.post("/demo-session", response_model=TokenResponse, status_code=201, summary="Start isolated public demo session")
@limiter.limit("15/minute")
async def create_demo_session(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Create an isolated, read-only anonymous visitor session for the public live demo.
    Each visitor receives an isolated user_id so conversations cannot be viewed by others,
    access is restricted to public synthetic demo documents, and daily quotas are enforced.
    """
    if not settings.PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=403, detail="Public demo mode is disabled.")

    session_code = uuid.uuid4().hex[:10]
    demo_user = User(
        id=str(uuid.uuid4()),
        email=f"visitor-{session_code}@demo.ekia.local",
        full_name=f"Demo Visitor ({session_code[:6].upper()})",
        hashed_password=hash_password(uuid.uuid4().hex + "!Demo"),
        role=UserRole.DEMO,
        is_active=True,
    )
    db.add(demo_user)
    await db.flush()

    audit = AuditEvent(
        id=str(uuid.uuid4()),
        user_id=demo_user.id,
        event_type="demo_session_started",
        resource_type="user",
        resource_id=demo_user.id,
        details={"role": UserRole.DEMO.value},
        ip_address=request.client.host if request.client else None,
    )
    db.add(audit)
    await db.commit()

    token = create_access_token(data={"sub": demo_user.id, "role": demo_user.role.value})
    return TokenResponse(
        access_token=token,
        user_id=demo_user.id,
        email=demo_user.email,
        full_name=demo_user.full_name,
        role=demo_user.role.value,
        is_demo=True,
    )


@router.post("/refresh", response_model=TokenResponse, summary="Refresh access token")
@limiter.limit("30/minute")
async def refresh_token_endpoint(
    request: Request,
    data: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """Issue a new access token from a valid refresh token."""
    payload = decode_token(data.refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    user_id = payload.get("sub")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")

    new_access = create_access_token(data={"sub": user.id, "role": user.role.value})
    new_refresh = create_refresh_token(data={"sub": user.id, "role": user.role.value})
    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        is_demo=user.role == UserRole.DEMO,
    )


@router.post("/logout", summary="Logout")
async def logout(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Record logout audit event and instruct client to discard stored tokens."""
    audit = AuditEvent(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        event_type="logout",
        resource_type="user",
        resource_id=current_user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.add(audit)
    await db.commit()
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse, summary="Current user")
async def me(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role.value,
        is_active=current_user.is_active,
        is_demo=current_user.role == UserRole.DEMO,
        created_at=current_user.created_at,
    )


@router.post("/register", response_model=TokenResponse, status_code=201, summary="Register")
@limiter.limit("10/minute")
async def register(
    request: Request,
    data: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """Self-registration for new users (employee role by default) when enabled."""
    if not settings.ALLOW_SELF_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration is currently disabled. Use the Public Demo or contact an administrator.",
        )

    clean_email = data.email.lower().strip()
    result = await db.execute(select(User).where(User.email == clean_email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(
        id=str(uuid.uuid4()),
        email=clean_email,
        full_name=data.full_name.strip(),
        hashed_password=hash_password(data.password),
        role=UserRole.EMPLOYEE,
    )
    db.add(user)
    await db.flush()

    audit = AuditEvent(
        id=str(uuid.uuid4()),
        user_id=user.id,
        event_type="user_registered",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.add(audit)
    await db.commit()

    access_token = create_access_token(data={"sub": user.id, "role": user.role.value})
    refresh_token = create_refresh_token(data={"sub": user.id, "role": user.role.value})
    logger.info("New user registered", user_id=user.id)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        is_demo=False,
    )
