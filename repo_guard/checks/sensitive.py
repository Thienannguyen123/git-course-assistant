"""Kiểm tra file không hợp lệ và thông tin nhạy cảm trong nội dung sắp commit (pre-commit).

Đây là kiểm tra theo mẫu (heuristic): bắt các dạng bí mật phổ biến, không thay thế được
việc thu hồi (rotate) khóa nếu lỡ lộ. Giá trị bí mật KHÔNG bao giờ được in ra màn hình.
Một dòng có chứa 'repo-guard: allow-secret' sẽ được bỏ qua (dùng khi báo nhầm).
"""
from __future__ import annotations

import fnmatch
import re
from collections import Counter

from ..config import Config
from ..models import ERROR, Violation
from ..utils import safe_shell_arg

ALLOW_MARKER = "repo-guard: allow-secret"
MAX_LINE_LEN = 2000
MAX_LISTED = 10   # mỗi loại lỗi chỉ liệt kê tối đa ngần này mục, phần còn lại gộp lại

_PLACEHOLDER_WORDS = ("example", "changeme", "change-me", "placeholder", "your", "xxxx",
                      "dummy", "<", ">", "${", "{{", "todo", "none", "null", "redacted")

CONTENT_RULES: list[tuple[str, re.Pattern]] = [
    ("khóa riêng tư (private key)", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY")),
    ("token GitHub", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("khóa truy cập AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("token Slack", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
]
# name = "giá trị"  /  "name": "giá trị"
_ASSIGN_RE = re.compile(
    r"""(?ix)[A-Za-z0-9_]*(?:password|passwd|secret|api[_-]?key|token|hmac[_-]?key|private[_-]?key)
        [A-Za-z0-9_]*["']?\s*[:=]\s*["'](?P<value>[^'"\s]{8,})["']""")
# NAME=giá_trị trong file .env / cấu hình dạng KEY=VALUE
_ENVLINE_RE = re.compile(
    r"(?i)^\s*(?:export\s+)?[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*\s*=\s*"
    r"(?P<value>[A-Za-z0-9+/=_-]{16,})\s*$")


def _is_placeholder(value: str) -> bool:
    low = value.lower()
    return (any(w in low for w in _PLACEHOLDER_WORDS) or len(set(value)) <= 2
            or value.startswith(("$", "%")) or ("{" in value and "}" in value))  # f-string/template


def scan_line(line: str) -> str | None:
    """Tên loại bí mật nếu dòng nghi ngờ chứa bí mật, ngược lại None."""
    if ALLOW_MARKER in line:
        return None
    line = line[:MAX_LINE_LEN]
    for label, rx in CONTENT_RULES:
        if rx.search(line):
            return label
    m = _ASSIGN_RE.search(line) or _ENVLINE_RE.search(line)
    if m and not _is_placeholder(m.group("value")):
        return "mật khẩu/khóa gán trực tiếp trong mã"
    return None


def _classify_path(path: str, cfg: Config) -> tuple[str, str] | None:
    p = path.replace("\\", "/")
    base = p.rsplit("/", 1)[-1]
    low = base.lower()

    def hit(patterns: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(low, pat.lower()) for pat in patterns)

    if hit(cfg.file_allowlist):
        return None
    for d in p.split("/")[:-1]:
        if d in cfg.forbidden_dirs:
            return ("dir", d)
    if hit(cfg.secret_file_patterns):
        return ("secret", base)
    if hit(cfg.forbidden_file_patterns):
        return ("file", base)
    return None


def _cap(items: list[Violation], code: str, noun: str) -> list[Violation]:
    if len(items) <= MAX_LISTED:
        return items
    rest = len(items) - MAX_LISTED
    first = items[0]
    return items[:MAX_LISTED] + [Violation(
        code, ERROR, f"... và {rest} {noun} tương tự khác", first.cause, first.fix, "")]


def check_staged_paths(paths: list[str], sizes: dict[str, int], cfg: Config) -> list[Violation]:
    limit = cfg.max_file_size_mb * 1024 * 1024
    dirs: Counter = Counter()
    secrets: list[Violation] = []
    junk: list[Violation] = []
    big: list[Violation] = []
    for path in paths:
        kind = _classify_path(path, cfg)
        if kind and kind[0] == "dir":
            dirs[kind[1]] += 1
        elif kind and kind[0] == "secret":
            secrets.append(Violation(
                "FILE_SECRET", ERROR, f"Tệp không được commit: {path}",
                "Tên tệp cho thấy có thể chứa bí mật (khóa, mật khẩu, .env) hoặc dữ liệu cá nhân.",
                "Bỏ tệp khỏi commit và thêm vào .gitignore. Nếu đã từng push lên GitHub, "
                "phải thu hồi/đổi khóa vì lịch sử vẫn còn.",
                f"git rm --cached \"{safe_shell_arg(path)}\"\n"
                f"echo \"{safe_shell_arg(path.rsplit('/', 1)[-1])}\" >> .gitignore"))
        elif kind:
            junk.append(Violation(
                "FILE_FORBIDDEN", ERROR, f"Tệp không hợp lệ: {path}",
                "Tệp biên dịch/tạm/hệ thống không thuộc mã nguồn.",
                "Bỏ tệp khỏi commit và thêm mẫu tương ứng vào .gitignore.",
                f"git rm --cached \"{safe_shell_arg(path)}\""))
        if sizes.get(path, 0) > limit:
            big.append(Violation(
                "FILE_TOO_LARGE", ERROR,
                f"Tệp quá lớn: {path} ({sizes[path] / 1024 / 1024:.1f} MB, tối đa {cfg.max_file_size_mb} MB)",
                "Tệp lớn làm kho mã nguồn phình to và khó dọn khỏi lịch sử.",
                "Không commit tệp này (hoặc dùng Git LFS nếu giảng viên cho phép).",
                f"git rm --cached \"{safe_shell_arg(path)}\""))
    dir_violations = [Violation(
        "FILE_FORBIDDEN", ERROR, f"Thư mục không được commit: {d}/ ({n} tệp)",
        "Thư mục sinh ra tự động (thư viện, bộ nhớ đệm, môi trường ảo), không thuộc mã nguồn.",
        "Bỏ thư mục khỏi commit và thêm vào .gitignore.",
        f"git rm -r --cached {safe_shell_arg(d)}\necho \"{safe_shell_arg(d)}/\" >> .gitignore") for d, n in sorted(dirs.items())]
    return (_cap(dir_violations, "FILE_FORBIDDEN", "thư mục")
            + _cap(secrets, "FILE_SECRET", "tệp")
            + _cap(junk, "FILE_FORBIDDEN", "tệp")
            + _cap(big, "FILE_TOO_LARGE", "tệp"))


def scan_added_lines(added: list[tuple[str, int, str]], cfg: Config,
                     skip_paths: set[str] | None = None) -> list[Violation]:
    found: list[Violation] = []
    skip_paths = skip_paths or set()
    for path, lineno, text in added:
        if path in skip_paths:
            continue
        kind = _classify_path(path, cfg)
        if kind and kind[0] == "dir":
            continue  # đã báo ở mức thư mục
        label = scan_line(text)
        if label:
            found.append(Violation(
                "SECRET_IN_CONTENT", ERROR, f"Nghi ngờ lộ {label} tại {path}:{lineno}",
                "Dòng này khớp mẫu của thông tin bí mật (giá trị được ẩn, không hiển thị).",
                "Xóa giá trị khỏi mã, đọc từ biến môi trường/GitHub Secrets. Nếu đã push, "
                "phải thu hồi khóa. Nếu là báo nhầm, thêm chú thích 'repo-guard: allow-secret' vào dòng đó.",
                'os.environ["TEN_BIEN"]   # thay cho giá trị gõ cứng'))
    return _cap(found, "SECRET_IN_CONTENT", "vị trí")
