from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def to_local(value: datetime | None, tz: ZoneInfo) -> datetime | None:
    aware = ensure_aware(value)
    if aware is None:
        return None
    return aware.astimezone(tz)


def format_datetime(value: datetime | None, tz: ZoneInfo, fmt: str = "%d.%m.%Y %H:%M") -> str:
    local = to_local(value, tz)
    if local is None:
        return "—"
    return local.strftime(fmt)


def format_date(value: datetime | None, tz: ZoneInfo) -> str:
    return format_datetime(value, tz, "%d.%m.%Y")


def format_countdown(seconds: int | float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def split_duration(seconds: int | float | None) -> tuple[int, int]:
    total = max(0, int(seconds or 0))
    minutes, secs = divmod(total, 60)
    return minutes, secs


def local_day_start_utc(tz: ZoneInfo, now: datetime | None = None) -> datetime:
    current = ensure_aware(now) or utcnow()
    local = current.astimezone(tz)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(UTC)


def local_week_start_utc(tz: ZoneInfo, now: datetime | None = None) -> datetime:
    current = ensure_aware(now) or utcnow()
    local = current.astimezone(tz)
    start = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return start.astimezone(UTC)


def parse_user_datetime(text: str, tz: ZoneInfo) -> datetime:
    """Parse ``YYYY-MM-DD HH:MM`` in the configured local timezone into UTC."""
    raw = " ".join(text.strip().split())
    last_error: Exception | None = None
    for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M", "%Y-%m-%d"):
        try:
            local = datetime.strptime(raw, fmt)
            break
        except ValueError as exc:  # try next format
            last_error = exc
    else:
        raise ValueError("invalid datetime format") from last_error
    if fmt == "%Y-%m-%d":
        local = local.replace(hour=23, minute=59)
    return local.replace(tzinfo=tz).astimezone(UTC)
