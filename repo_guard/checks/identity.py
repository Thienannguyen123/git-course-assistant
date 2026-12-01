"""Kiểm tra định danh commit (Author / Committer).

Hai chế độ:
  - Cục bộ (hook, không có khóa HMAC): chỉ kiểm tra định dạng email sinh viên và tính nhất quán
    Author/Committer.
  - Đám mây (GitHub Actions, có roster + khóa từ Secrets): đối chiếu HMAC(email) với danh sách
    lớp và kiểm tra Group_ID theo luồng 5 bước của đề cương.

Trạng thái: Valid | Unlisted Email | Cross-group | Missing (+ hai trạng thái phụ trợ ở chế độ
cục bộ: sai định dạng, email noreply của GitHub).
"""
from __future__ import annotations

import re

from ..config import Config
from typing import TYPE_CHECKING

from ..models import ERROR, WARNING, CommitInfo, Violation
from ..utils import normalize_email

if TYPE_CHECKING:  # chỉ để chú thích kiểu, tránh nạp hmac_roster (csv, hashlib...) khi chạy hook
    from ..hmac_roster import Roster

VALID = "Valid"
UNLISTED = "Unlisted Email"
CROSS_GROUP = "Cross-group"
MISSING = "Missing"
BAD_FORMAT = "Bad Format"      # chỉ ở chế độ cục bộ
NOREPLY = "GitHub Noreply"     # email ẩn danh của GitHub

_NOREPLY_RE = re.compile(r"@users\.noreply\.github\.com$", re.IGNORECASE)
_FIX_CMD = 'git config user.email "MSSV@student.tdmu.edu.vn"'
_AMEND_CMD = "git commit --amend --reset-author --no-edit"


def classify_email(email: str, cfg: Config, roster: Roster | None = None,
                   key: bytes | None = None, assigned_group: str | None = None) -> str:
    email = (email or "").strip()
    if not email:
        return MISSING
    if _NOREPLY_RE.search(email):
        return NOREPLY
    if roster is None or key is None:                      # chế độ cục bộ
        return VALID if re.match(cfg.email_regex, email.lower()) else BAD_FORMAT
    entry = roster.find_by_email(email, key)               # chế độ đám mây
    if entry is None:
        return UNLISTED
    if assigned_group and entry.group_id != assigned_group:
        return CROSS_GROUP
    return VALID


def _violation_for(status: str, email: str, role: str, other_bad: bool) -> Violation:
    extra = f" Cả {'Committer' if role == 'Author' else 'Author'} cũng không hợp lệ." if other_bad else ""
    shown = email or "(trống)"
    if status == MISSING:
        return Violation("ID_MISSING", ERROR, f"{role} không có email",
                         "Git chưa được cấu hình user.email." + extra,
                         "Cấu hình email sinh viên rồi sửa lại commit.", f"{_FIX_CMD}\n{_AMEND_CMD}")
    if status == NOREPLY:
        return Violation("ID_NOREPLY", ERROR, f"{role} dùng email ẩn danh của GitHub ({shown})",
                         "Thường do bật 'Keep my email addresses private' hoặc commit trực tiếp "
                         "trên giao diện web GitHub." + extra,
                         "Đặt email sinh viên trong Git (và thêm vào tài khoản GitHub), "
                         "rồi tạo lại commit.", f"{_FIX_CMD}\n{_AMEND_CMD}")
    if status == BAD_FORMAT:
        return Violation("ID_EMAIL_FORMAT", ERROR,
                         f"Email {role} không đúng định dạng email sinh viên ({shown})",
                         "Email phải có dạng MSSV(13 chữ số)@student.tdmu.edu.vn." + extra,
                         "Cấu hình lại email rồi sửa commit.", f"{_FIX_CMD}\n{_AMEND_CMD}")
    if status == UNLISTED:
        return Violation("ID_UNLISTED", ERROR,
                         f"Email {role} không có trong danh sách lớp ({shown})",
                         "Email không khớp với bất kỳ thành viên nào trong danh sách lớp." + extra,
                         "Dùng đúng email sinh viên đã đăng ký với giảng viên; nếu vẫn sai, "
                         "liên hệ giảng viên.", f"{_FIX_CMD}\n{_AMEND_CMD}")
    # CROSS_GROUP
    return Violation("ID_CROSS_GROUP", ERROR, f"Email {role} thuộc nhóm khác ({shown})",
                     "Email hợp lệ nhưng thuộc nhóm đồ án khác với repository này." + extra,
                     "Chỉ thành viên của nhóm mới được commit vào repository của nhóm.", "")


def check_commit_identity(commit: CommitInfo, cfg: Config, roster: Roster | None = None,
                          key: bytes | None = None,
                          assigned_group: str | None = None) -> list[Violation]:
    def status(e: str) -> str:
        return classify_email(e, cfg, roster, key, assigned_group)

    author = commit.author_email.strip()
    committer = commit.committer_email.strip()
    exempt = {normalize_email(e) for e in cfg.exempt_committer_emails}
    same = normalize_email(author) == normalize_email(committer)
    committer_exempt = normalize_email(committer) in exempt

    a_status = status(author)
    c_status = None if (same or committer_exempt) else status(committer)

    if a_status != VALID:
        other_bad = c_status is not None and c_status != VALID
        return [_violation_for(a_status, author, "Author", other_bad)]

    if not same and not committer_exempt:
        detail = ("Committer cũng là một thành viên hợp lệ." if c_status == VALID
                  else f"Email Committer không hợp lệ ({c_status}).")
        return [Violation(
            "ID_MISMATCH", WARNING, "Author và Committer khác nhau (Mismatched Committer/Author)",
            f"Commit được tạo bởi {author} nhưng được ghi bởi {committer}. {detail} "
            "Có thể là commit hộ, hoặc cấu hình Git khác nhau giữa các máy.",
            "Kiểm tra cấu hình user.email trên máy tạo commit; giảng viên sẽ xem xét cảnh báo này.",
            "git config --list | findstr user   (Windows)")]
    return []
