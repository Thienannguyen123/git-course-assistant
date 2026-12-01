"""Hàm tiện ích nhỏ, không phụ thuộc module nào khác (giữ thời gian nạp của hook ở mức thấp)."""


def normalize_email(email: str) -> str:
    """Chữ thường, bỏ khoảng trắng thừa. Dùng chung cho HMAC và các phép so sánh email."""
    if not isinstance(email, str):
        from .hmac_roster import RosterError
        raise RosterError("Email phải là chuỗi")
    return email.strip().lower()


def use_utf8_streams() -> None:
    """Ép stdin/stdout/stderr dùng UTF-8.

    Python trên Windows dùng bảng mã ANSI (ví dụ cp1252) khi luồng bị chuyển hướng (Git gọi hook,
    test, CI...). Nếu không ép: tiếng Việt in ra bị sai byte, và tên nhánh có dấu đọc từ stdin của
    pre-push có thể làm lỗi giải mã -> hook báo lỗi nội bộ rồi cho phép push. errors='replace'
    bảo đảm không bao giờ ném lỗi mã hóa.
    """
    import sys
    for name in ("stdin", "stdout", "stderr"):
        try:
            getattr(sys, name).reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):   # luồng không có reconfigure (None, đã bị thay thế...)
            pass
