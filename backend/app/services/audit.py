from sqlalchemy.orm import Session

from app.models import AuditLog


def record(
    db: Session,
    action: str,
    *,
    user_id=None,
    device_id=None,
    target_type=None,
    target_id=None,
    ip=None,
    **details,
) -> None:
    db.add(
        AuditLog(
            action=action,
            actor_user_id=user_id,
            actor_device_id=device_id,
            target_type=target_type,
            target_id=None if target_id is None else str(target_id),
            ip_address=ip,
            details=details,
        )
    )
