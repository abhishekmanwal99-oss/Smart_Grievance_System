from datetime import datetime, timedelta, timezone

# Indian Standard Time (IST) is fixed at UTC+05:30 with no daylight saving time
IST = timezone(timedelta(hours=5, minutes=30))


def utc_now():
    """
    Return the current UTC time as a naive datetime object for consistent
    SQLite storage across all models.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_ist(utc_dt):
    """
    Convert a stored UTC datetime (naive or aware) into an IST-aware datetime.
    Returns None if input is None.
    """
    if utc_dt is None:
        return None
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    return utc_dt.astimezone(IST)


def format_ist(utc_dt, fmt="%d %b %Y, %I:%M %p IST"):
    """
    Format a UTC datetime for display in Indian Standard Time (IST).
    Used as a Jinja template filter in the UI.
    """
    ist_dt = to_ist(utc_dt)
    if ist_dt is None:
        return "-"
    return ist_dt.strftime(fmt)


def ist_date_range_to_utc(start_date_str=None, end_date_str=None):
    """
    Convert IST YYYY-MM-DD start/end date strings into naive UTC datetime bounds
    for querying SQLite records accurately.
    """
    start_utc = None
    end_utc = None

    if start_date_str:
        start_ist = datetime.strptime(start_date_str.strip(), "%Y-%m-%d").replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=IST
        )
        start_utc = start_ist.astimezone(timezone.utc).replace(tzinfo=None)

    if end_date_str:
        end_ist = datetime.strptime(end_date_str.strip(), "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, microsecond=999999, tzinfo=IST
        )
        end_utc = end_ist.astimezone(timezone.utc).replace(tzinfo=None)

    return start_utc, end_utc
