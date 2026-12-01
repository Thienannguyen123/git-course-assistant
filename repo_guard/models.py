"""Các cấu trúc dữ liệu dùng chung cho toàn bộ công cụ."""
from __future__ import annotations

from dataclasses import dataclass, field

ERROR = "error"      # vi phạm: làm workflow Failed
WARNING = "warning"  # cảnh báo: chỉ ghi nhận để giảng viên xem xét


@dataclass(frozen=True)
class Violation:
    """Một lỗi/cảnh báo, đủ thông tin để hiển thị cho sinh viên và để Bot bình luận."""

    code: str            # mã ổn định, ví dụ MSG_BAD_TYPE (dùng cho thống kê/Dashboard)
    severity: str        # ERROR hoặc WARNING
    message: str         # lỗi gì
    cause: str           # nguyên nhân
    fix: str             # cách khắc phục
    example: str = ""    # ví dụ đúng / lệnh Git minh họa
    commit: str = ""     # SHA rút gọn nếu lỗi gắn với một commit

    def with_commit(self, sha: str) -> "Violation":
        return Violation(self.code, self.severity, self.message, self.cause,
                         self.fix, self.example, sha[:7])

    def to_dict(self) -> dict:
        return {
            "code": self.code, "severity": self.severity, "message": self.message,
            "cause": self.cause, "fix": self.fix, "example": self.example,
            "commit": self.commit,
        }


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    author_name: str
    author_email: str
    committer_name: str
    committer_email: str
    message: str                 # toàn bộ thông điệp (subject + body)
    parents: tuple[str, ...] = ()
    date: str = ""               # ISO 8601 (ngày của author)

    @property
    def subject(self) -> str:
        return self.message.split("\n", 1)[0] if self.message else ""

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1


@dataclass
class CommitResult:
    commit: CommitInfo
    violations: list[Violation] = field(default_factory=list)
    skipped: bool = False        # commit được miễn trừ (merge, giảng viên...)

    @property
    def errors(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == ERROR]

    @property
    def warnings(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == WARNING]

    @property
    def passed(self) -> bool:
        return not self.errors
