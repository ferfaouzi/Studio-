import uuid
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import Device, User

DbSession = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user: User
    device: Device


def get_principal(
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "invalid or missing token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized
    try:
        claims = decode_access_token(creds.credentials)
        user_id, device_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["dev"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise unauthorized from None
    device = db.get(Device, device_id)
    if device is None or device.revoked or device.user_id != user_id:
        raise unauthorized
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return Principal(user=user, device=device)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_admin(p: CurrentPrincipal) -> Principal:
    if not p.user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return p
