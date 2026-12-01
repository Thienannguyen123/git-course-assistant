"""Kiểm tra tên nhánh và push trực tiếp vào nhánh chính."""
from __future__ import annotations

import re
import unicodedata

from ..config import Config
from ..models import ERROR, Violation

DEFAULT_PREFIXES = ["feature", "bugfix", "hotfix", "docs", "refactor", "test"]
EXAMPLE_NAME = "feature/ten-chuc-nang"


def short_ref(ref: str) -> str:
    """refs/heads/feature/x -> feature/x"""
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref


def _prefixes(cfg: Config) -> list[str]:
    m = re.match(r"^\^\(([a-z|]+)\)/", cfg.branch_regex)
    return m.group(1).split("|") if m else DEFAULT_PREFIXES


def suggest_branch_name(name: str, cfg: Config) -> str:
    """Gợi ý tên nhánh hợp lệ từ tên sai (bỏ dấu tiếng Việt, đổi khoảng trắng thành '-')."""
    s = name.strip().replace("đ", "d").replace("Đ", "D")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"\s+", "-", s.lower())
    s = re.sub(r"[^a-z0-9._/-]", "", s).strip("/-.")
    prefixes = _prefixes(cfg)
    head = s.split("/", 1)[0]
    if "/" not in s or head not in prefixes:
        s = f"{prefixes[0]}/{s.replace('/', '-') or 'ten-chuc-nang'}"
    return s


def check_branch_name(name: str, cfg: Config) -> list[Violation]:
    if name is None or not name.strip():
        return [Violation("BRANCH_EMPTY", ERROR, "Tên nhánh rỗng",
                          "Không xác định được tên nhánh hiện tại (có thể đang ở trạng thái detached HEAD).",
                          "Tạo nhánh có tên đúng quy ước.", f"git switch -c {EXAMPLE_NAME}")]
    if name in cfg.protected_branches:
        return []  # tên nhánh chính hợp lệ; việc push thẳng do check_direct_push xử lý

    prefixes = _prefixes(cfg)
    if re.match(cfg.branch_regex, name):
        # Khớp quy ước học phần, nhưng vẫn phải thỏa luật ref của Git
        if ".." in name or name.endswith(".") or any(p.endswith(".lock") for p in name.split("/")):
            return [Violation(
                "BRANCH_GIT_RULE", ERROR, f"Tên nhánh '{name}' vi phạm quy tắc đặt tên ref của Git",
                "Git không cho phép '..', kết thúc bằng '.' hoặc '.lock'.",
                "Đổi tên nhánh, bỏ các mẫu trên.", f"git branch -m {suggest_branch_name(name, cfg)}")]
        return []

    reasons: list[str] = []
    if re.search(r"\s", name):
        reasons.append("chứa khoảng trắng")
    if re.search(r"[^\x00-\x7f]", name):
        reasons.append("chứa ký tự có dấu / không phải ASCII (ví dụ tiếng Việt có dấu)")
    if re.search(r"[A-Z]", name):
        reasons.append("chứa chữ hoa (chỉ dùng chữ thường)")
    bad = sorted({c for c in name if c.isascii() and not c.isspace()
                  and not re.match(r"[a-zA-Z0-9._/-]", c)})
    if bad:
        reasons.append("chứa ký tự không hợp lệ: " + " ".join(bad))
    if "/" not in name:
        reasons.append("thiếu tiền tố loại nhánh (ví dụ feature/)")
    else:
        head, rest = name.split("/", 1)
        if head not in prefixes:
            reasons.append(f"tiền tố '{head}' không hợp lệ")
        if not rest:
            reasons.append("thiếu phần tên sau dấu '/'")
    if not reasons:
        reasons.append("không khớp biểu thức quy ước của học phần")

    suggestion = suggest_branch_name(name, cfg)
    return [Violation(
        "BRANCH_NAME", ERROR, f"Tên nhánh '{name}' không đúng quy ước",
        "Tên nhánh " + "; ".join(reasons) + ".",
        f"Đặt tên dạng <loại>/<ten-viet-thuong-khong-dau>, loại thuộc: {', '.join(prefixes)}.",
        f"git branch -m {suggestion}")]


def check_direct_push(target_branch: str, cfg: Config) -> list[Violation]:
    """Cấm đẩy trực tiếp vào nhánh chính (pre-push và phân tích sự kiện push)."""
    if target_branch in cfg.protected_branches:
        return [Violation(
            "PUSH_DIRECT_MAIN", ERROR, f"Đẩy trực tiếp vào nhánh '{target_branch}'",
            "Quy định học phần: mọi thay đổi vào nhánh chính phải đi qua Pull Request.",
            "Tạo nhánh tính năng, đẩy nhánh đó lên rồi mở Pull Request trên GitHub.",
            f"git switch -c {EXAMPLE_NAME}\ngit push -u origin {EXAMPLE_NAME}")]
    return []
