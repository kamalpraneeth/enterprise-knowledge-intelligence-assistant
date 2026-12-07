"""
FastAPI dependency functions for authentication and role-based authorization.
"""
from typing import Optional
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.core.security import decode_token
from app.db.session import get_db
from app.models.conversation import AuditEvent
from app.models.user import User, UserRole

logger = structlog.get_logger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Extract and validate JWT access token, return the authenticated active user."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not credentials:
        raise credentials_exception

    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise credentials_exception

    user_id: Optional[str] = payload.get("sub")
    if not user_id:
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise credentials_exception

    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


def require_role(*roles: UserRole):
    """Dependency factory that enforces RBAC and persists an AuditEvent on denial."""
    async def role_checker(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if current_user.role not in roles:
            try:
                audit = AuditEvent(
                    id=str(uuid.uuid4()),
                    user_id=current_user.id,
                    event_type="rbac_denied",
                    resource_type="endpoint",
                    resource_id=request.url.path[:255],
                    details={
                        "attempted_role": current_user.role.value,
                        "required_roles": [r.value for r in roles],
                        "method": request.method,
                        "path": request.url.path,
                    },
                    ip_address=request.client.host if request.client else None,
                )
                db.add(audit)
                await db.commit()
            except Exception as e:
                logger.error("Failed to persist RBAC denial audit event", error=str(e))

            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required: {[r.value for r in roles]}",
            )
        return current_user
    return role_checker


def require_admin():
    return require_role(UserRole.ADMIN)


def require_knowledge_manager():
    return require_role(UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER)


def require_non_demo():
    return require_role(UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER, UserRole.EMPLOYEE)
