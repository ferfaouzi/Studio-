"""Guest Mode: a device registers with its client-generated installation id, no account needed."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.assistant import Limiter
from app.api.v1.schemas import DeviceRegisterIn, DeviceRegisterOut, DeviceTokenIn, MeOut, TokenOut
from app.core.config import get_settings
from app.core.security import create_access_token, hash_secret, new_device_secret, verify_secret
from app.models import Device, Subscription, User
from app.services import audit

router = APIRouter(prefix="/devices", tags=["devices"])

GUEST_NOTICE = {
    "fr": "Mode invité : vos données locales peuvent être perdues si vous désinstallez "
    "l'application sans sauvegarde.",
    "en": "Guest mode: local data can be lost if you uninstall the app without a backup.",
    "ar": "وضع الضيف: قد تُفقد بياناتك المحلية عند إلغاء تثبيت التطبيق دون نسخة احتياطية.",
}


@router.post("/register", response_model=DeviceRegisterOut, status_code=status.HTTP_201_CREATED)
def register_device(
    body: DeviceRegisterIn, db: DbSession, request: Request, limiter: Limiter
) -> DeviceRegisterOut:
    s = get_settings()
    ip = (s.client_ip_header and request.headers.get(s.client_ip_header)) or (
        request.client.host if request.client else "unknown"
    )
    ok, retry = limiter.hit(f"register:{ip}", s.registrations_per_ip_hour, 3600)
    if not ok:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many new devices from this network, try later",
            headers={"Retry-After": str(retry)},
        )
    existing = db.scalar(select(Device).where(Device.installation_id == body.installation_id))
    if existing is not None:
        # Re-registration would let anyone who guesses an installation id take it over.
        raise HTTPException(status.HTTP_409_CONFLICT, "installation already registered")

    user = User(is_guest=True, locale=body.locale)
    db.add(user)
    db.flush()
    db.add(Subscription(user_id=user.id))
    secret = new_device_secret()
    device = Device(
        user_id=user.id,
        installation_id=body.installation_id,
        platform=body.platform,
        name=body.name,
        app_version=body.app_version,
        secret_hash=hash_secret(secret),
        last_seen_at=datetime.now(UTC),
    )
    db.add(device)
    db.flush()
    audit.record(
        db,
        "device.register",
        user_id=user.id,
        device_id=device.id,
        target_type="device",
        target_id=device.id,
        ip=request.client.host if request.client else None,
        platform=body.platform,
    )
    return DeviceRegisterOut(
        user_id=user.id,
        device_id=device.id,
        device_secret=secret,
        access_token=create_access_token(user_id=user.id, device_id=device.id, guest=True),
        guest=True,
        notice=GUEST_NOTICE.get(body.locale[:2], GUEST_NOTICE["en"]),
    )


@router.post("/token", response_model=TokenOut)
def refresh_token(body: DeviceTokenIn, db: DbSession) -> TokenOut:
    device = db.get(Device, body.device_id)
    if (
        device is None
        or device.revoked
        or not verify_secret(body.device_secret, device.secret_hash)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid device credentials")
    device.last_seen_at = datetime.now(UTC)
    user = db.get(User, device.user_id)
    return TokenOut(
        access_token=create_access_token(
            user_id=device.user_id, device_id=device.id, guest=user.is_guest
        )
    )


@router.get("/me", response_model=MeOut)
def me(p: CurrentPrincipal) -> User:
    return p.user
