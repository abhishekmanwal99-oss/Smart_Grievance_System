from sqlalchemy.exc import IntegrityError
from extensions import db
from models import Notification
from utils.time_utils import utc_now


def create_notification(
    user_id,
    complaint_id,
    title,
    message,
    level="info",
    event_key=None,
    created_at=None,
):
    """
    Create an in-app notification safely. If event_key is provided and already
    exists for this user, skip creation to guarantee zero duplicates.
    """
    if event_key:
        existing = Notification.query.filter_by(
            user_id=user_id,
            event_key=event_key,
        ).first()
        if existing:
            return None

    notif = Notification(
        user_id=user_id,
        complaint_id=complaint_id,
        title=title[:150],
        message=message,
        level=level,
        is_read=False,
        event_key=event_key,
        created_at=created_at or utc_now(),
    )
    try:
        with db.session.begin_nested():
            db.session.add(notif)
            db.session.flush()
        return notif
    except IntegrityError:
        return None


def notify_users(
    user_ids,
    complaint,
    title,
    message,
    level="info",
    event_key=None,
    created_at=None,
):
    """Send deduplicated notifications to a list of unique user IDs."""
    created = []
    for uid in sorted({u for u in user_ids if u is not None}):
        notif = create_notification(
            user_id=uid,
            complaint_id=complaint.id,
            title=title,
            message=message,
            level=level,
            event_key=event_key,
            created_at=created_at,
        )
        if notif:
            created.append(notif)
    return created
