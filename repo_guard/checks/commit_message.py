"""Kiểm tra thông điệp commit theo Conventional Commits v1.0.0.

Cấu trúc:  type(scope)!: description   (scope và dấu ! là tùy chọn)
Quy định riêng của học phần (không thuộc spec quốc tế): dòng đầu <= 72 ký tự.
"""
from __future__ import annotations

import re

from ..config import Config
from ..models import ERROR, WARNING, Violation

HEADER_RE = re.compile(
    r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\r\n]+)\))?(?P<breaking>!)?: (?P<desc>.*)$")

EXAMPLE = "feat(auth): add login form"
EXAMPLES_TEXT = ("feat(auth): add login form  |  fix(api): handle empty response  |  "
                 "docs: update installation guide")


def clean_message(message: str, strip_comments: bool = False) -> str:
    """Chuẩn hóa xuống dòng; với file COMMIT_EDITMSG của hook thì bỏ các dòng chú thích '#'."""
    text = (message or "").replace("\r\n", "\n").replace("\r", "\n")
    if strip_comments:
        text = "\n".join(l for l in text.split("\n") if not l.startswith("#"))
    return text.strip("\n").rstrip()


def parse_header(subject: str) -> dict | None:
    """Trả về {type, scope, breaking, description} hoặc None nếu sai cú pháp."""
    m = HEADER_RE.match(subject)
    if not m:
        return None
    return {"type": m["type"], "scope": m["scope"],
            "breaking": bool(m["breaking"]), "description": m["desc"]}


def _diagnose_format(subject: str) -> tuple[str, str]:
    """Xác định cụ thể vì sao dòng đầu sai cú pháp -> (message, cause)."""
    if re.match(r"^[A-Za-z]+(\([^()]*\))?!?:\s*$", subject):
        return ("Thiếu phần mô tả (description) sau dấu ':'",
                "Dòng đầu chỉ có type, chưa mô tả thay đổi.")
    if ":" not in subject:
        return ("Dòng đầu không đúng dạng 'type(scope): description'",
                "Không tìm thấy dấu ':' ngăn cách type và mô tả.")
    if re.match(r"^[A-Za-z]+(\(.*\))?!?\s+:", subject):
        return ("Thừa khoảng trắng trước dấu ':'",
                "Dấu ':' phải đứng sát ngay sau type hoặc scope.")
    if re.match(r"^[A-Za-z]+(\(.*\))?!?:\S", subject):
        return ("Thiếu khoảng trắng sau dấu ':'",
                "Cần đúng một khoảng trắng giữa ':' và phần mô tả.")
    if "()" in subject.split(":", 1)[0]:
        return ("Scope rỗng", "Nếu có dấu ngoặc thì phải có nội dung scope, ví dụ (auth).")
    return ("Dòng đầu không đúng dạng 'type(scope): description'",
            "Cú pháp type/scope trước dấu ':' không hợp lệ (type chỉ gồm chữ cái).")


def check_commit_message(message: str, cfg: Config, strip_comments: bool = False) -> list[Violation]:
    text = clean_message(message, strip_comments)
    if not text.strip():
        return [Violation(
            "MSG_EMPTY", ERROR, "Thông điệp commit rỗng",
            "Commit không có nội dung mô tả.",
            "Nhập thông điệp theo dạng type(scope): description.",
            f'git commit -m "{EXAMPLE}"')]

    lines = text.split("\n")
    subject = lines[0]
    out: list[Violation] = []
    types_text = ", ".join(cfg.commit_types)

    header = parse_header(subject)
    if header is None:
        msg, cause = _diagnose_format(subject)
        code = "MSG_NO_DESCRIPTION" if msg.startswith("Thiếu phần mô tả") else "MSG_FORMAT"
        out.append(Violation(
            code, ERROR, msg, cause,
            f"Viết lại dòng đầu theo dạng type(scope): description. Type hợp lệ: {types_text}.",
            f'git commit --amend -m "{EXAMPLE}"'))
    else:
        if header["type"] not in cfg.commit_types:
            import difflib  # nạp lười: chỉ cần khi type sai
            guess = difflib.get_close_matches(header["type"].lower(), cfg.commit_types, n=1)
            hint = f" Có phải bạn muốn dùng '{guess[0]}'?" if guess else ""
            cause = (f"Type '{header['type']}' không nằm trong danh sách cho phép "
                     "(phải viết thường).")
            out.append(Violation(
                "MSG_BAD_TYPE", ERROR, f"Type không hợp lệ: '{header['type']}'",
                cause + hint, f"Chọn một type trong: {types_text}.",
                f'git commit --amend -m "{guess[0] if guess else "feat"}: {header["description"] or "mo ta thay doi"}"'))
        if not header["description"].strip():
            out.append(Violation(
                "MSG_NO_DESCRIPTION", ERROR, "Thiếu phần mô tả (description)",
                "Sau 'type:' không có nội dung.", "Thêm mô tả ngắn gọn cho thay đổi.",
                f'git commit --amend -m "{EXAMPLE}"'))

    if len(subject) > cfg.max_subject_length:
        out.append(Violation(
            "MSG_TOO_LONG", ERROR,
            f"Dòng đầu dài {len(subject)} ký tự (tối đa {cfg.max_subject_length})",
            f"Quy định của học phần giới hạn dòng đầu {cfg.max_subject_length} ký tự.",
            "Rút gọn dòng đầu; chi tiết đưa xuống phần body (cách một dòng trống).",
            'git commit --amend   # sửa lại dòng đầu trong trình soạn thảo'))

    if len(lines) > 1 and lines[1].strip():
        out.append(Violation(
            "MSG_BODY_SEPARATOR", WARNING, "Thiếu dòng trống giữa dòng đầu và body",
            "Theo spec, body phải bắt đầu sau một dòng trống.",
            "Chèn một dòng trống ngay sau dòng đầu.", ""))
    return out
