"""Xử lý thời gian. Mọi thời điểm được chuẩn hóa về UTC; chia tuần theo múi giờ cấu hình (mặc định UTC+7)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

UTC = timezone.utc


def parse_iso(value: str, offset_hours: float = 0, end_of_day: bool = False) -> datetime:
    """Đọc chuỗi ISO 8601 (chấp nhận hậu tố 'Z') và trả về datetime UTC có múi giờ.

    - Thiếu múi giờ: coi như thuộc múi giờ `offset_hours`.
    - Chỉ có ngày (YYYY-MM-DD): lấy 00:00:00, hoặc 23:59:59 nếu `end_of_day` (dùng cho hạn nộp bài).
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("thời điểm rỗng")
    s = value.strip()
    date_only = len(s) == 10
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(f"không đọc được thời điểm: {value!r}") from exc
    if date_only and end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=offset_hours)))
    return dt.astimezone(UTC)


def to_z(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def week_start(dt: datetime, offset_hours: float = 7) -> str:
    """Ngày thứ Hai (YYYY-MM-DD) của tuần chứa `dt`, tính theo múi giờ địa phương."""
    local = dt.astimezone(UTC) + timedelta(hours=offset_hours)
    return (local.date() - timedelta(days=local.weekday())).isoformat()
