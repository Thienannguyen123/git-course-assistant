"""Cấu hình quy tắc. Mặc định theo đề cương; có thể ghi đè bằng file .repo-guard.json."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, fields
from pathlib import Path

CONFIG_FILENAME = ".repo-guard.json"


class ConfigError(ValueError):
    """Cấu hình không hợp lệ."""


@dataclass
class Config:
    # Email sinh viên: MSSV 13 chữ số @student.tdmu.edu.vn
    email_regex: str = r"^\d{13}@student\.tdmu\.edu\.vn$"
    commit_types: list[str] = field(default_factory=lambda: [
        "feat", "fix", "docs", "style", "refactor", "perf",
        "test", "build", "ci", "chore", "revert"])
    max_subject_length: int = 72
    # Tên nhánh làm việc (đề cương mục 11.5)
    branch_regex: str = r"^(feature|bugfix|hotfix|docs|refactor|test)/[a-z0-9._-]+$"
    protected_branches: list[str] = field(default_factory=lambda: ["main", "master"])
    # Committer được miễn khi merge/squash trên giao diện web GitHub
    exempt_committer_emails: list[str] = field(default_factory=lambda: ["noreply@github.com"])
    # Email giảng viên/bot: commit của họ không bị kiểm tra
    exempt_author_emails: list[str] = field(default_factory=list)
    skip_merge_commits: bool = True
    # --- Kiểm tra file / thông tin nhạy cảm (pre-commit) ---
    max_file_size_mb: int = 5
    forbidden_dirs: list[str] = field(default_factory=lambda: [
        "node_modules", "__pycache__", ".venv", "venv", ".idea"])
    forbidden_file_patterns: list[str] = field(default_factory=lambda: [
        "*.pyc", "*.pyo", "*.class", "*.exe", "*.dll", "*.o", "*.obj", "*.so", "*.jar",
        "*.log", "*.tmp", "*.swp", ".DS_Store", "Thumbs.db"])
    # File có thể chứa bí mật hoặc dữ liệu cá nhân (so khớp theo tên file, không phân biệt hoa/thường)
    secret_file_patterns: list[str] = field(default_factory=lambda: [
        ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa", "id_ed25519",
        "*.keystore", "roster.csv", "mapping.private.csv"])
    file_allowlist: list[str] = field(default_factory=lambda: [
        ".env.example", ".env.sample", ".env.template"])

    def validate(self) -> "Config":
        for name in ("email_regex", "branch_regex"):
            try:
                re.compile(getattr(self, name))
            except re.error as exc:
                raise ConfigError(f"'{name}' không phải biểu thức chính quy hợp lệ: {exc}") from exc
        if not isinstance(self.max_subject_length, int) or self.max_subject_length < 10:
            raise ConfigError("'max_subject_length' phải là số nguyên >= 10")
        if not self.commit_types or not all(isinstance(t, str) and t for t in self.commit_types):
            raise ConfigError("'commit_types' phải là danh sách chuỗi không rỗng")
        for name in ("forbidden_dirs", "forbidden_file_patterns", "secret_file_patterns",
                     "file_allowlist", "protected_branches", "exempt_committer_emails",
                     "exempt_author_emails"):
            value = getattr(self, name)
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                raise ConfigError(f"'{name}' phải là danh sách chuỗi")
        if not isinstance(self.max_file_size_mb, int) or self.max_file_size_mb < 1:
            raise ConfigError("'max_file_size_mb' phải là số nguyên >= 1")
        return self


def load_config(path: str | Path | None = None) -> Config:
    """Đọc cấu hình; nếu file không tồn tại thì dùng mặc định."""
    cfg = Config()
    if path is None:
        path = Path.cwd() / CONFIG_FILENAME
    path = Path(path)
    if not path.is_file():
        return cfg.validate()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Không đọc được {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} phải chứa một đối tượng JSON")
    allowed = {f.name for f in fields(Config)}
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"Khóa không hợp lệ trong {path}: {', '.join(sorted(unknown))}")
    for key, value in data.items():
        setattr(cfg, key, value)
    return cfg.validate()
