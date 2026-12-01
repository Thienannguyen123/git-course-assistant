"""Đọc dữ liệu từ Git bằng lệnh `git` (không cần thư viện ngoài)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .models import CommitInfo

_FIELD = "\x1f"
_RECORD = "\x1e"
_LOG_FORMAT = f"--format=%H{_FIELD}%an{_FIELD}%ae{_FIELD}%cn{_FIELD}%ce{_FIELD}%P{_FIELD}%aI{_FIELD}%B{_RECORD}"
_SAFE_REF = re.compile(r"^[0-9A-Za-z_./~^@{}-]+$")
ZERO_SHA = "0" * 40


class GitError(RuntimeError):
    """Lệnh git thất bại hoặc tham số không an toàn."""


def run_git(args: list[str], cwd: str | Path | None = None, timeout: int = 60,
            input_text: str | None = None) -> str:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, timeout=timeout, input=input_text,
            encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise GitError("Không tìm thấy lệnh 'git'. Hãy cài Git và thêm vào PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"Lệnh git quá thời gian ({timeout}s): git {' '.join(args)}") from exc
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} thất bại: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def run_git_parallel(commands: list[list[str]], cwd: str | Path | None = None,
                     timeout: int = 60) -> list[tuple[int, str]]:
    """Chạy nhiều lệnh git ĐỘC LẬP cùng lúc, trả về [(mã thoát, stdout)] theo đúng thứ tự.

    Tạo tiến trình rất đắt trên Windows; chạy song song thay vì nối tiếp giúp hook nhanh hơn.
    """
    procs: list[subprocess.Popen] = []
    try:
        for args in commands:
            procs.append(subprocess.Popen(["git", *args], cwd=cwd, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL))
        results = []
        for p in procs:
            out, _ = p.communicate(timeout=timeout)
            results.append((p.returncode, out.decode("utf-8", errors="replace")))
        return results
    except FileNotFoundError as exc:
        raise GitError("Không tìm thấy lệnh 'git'. Hãy cài Git và thêm vào PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"Lệnh git quá thời gian ({timeout}s)") from exc
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()


def _check_ref(ref: str, what: str) -> str:
    # Chặn tham số bắt đầu bằng '-' để không bị hiểu thành tùy chọn của git
    if not ref or ref.startswith("-") or not _SAFE_REF.match(ref):
        raise GitError(f"{what} không hợp lệ: {ref!r}")
    return ref


def _ref_exists(ref: str, cwd) -> bool:
    try:
        run_git(["rev-parse", "--verify", "-q", ref], cwd)
        return True
    except GitError:
        return False


def range_args(base: str | None, head: str, default_branch: str = "main",
               cwd: str | Path | None = None, fallback_count: int = 100) -> list[str]:
    """Dải commit cần kiểm tra.

    - Có base thật: base..head (PR / push thông thường).
    - base rỗng hoặc toàn số 0 (push nhánh mới): các commit của head chưa có trong nhánh mặc định.
    """
    head = _check_ref(head, "HEAD_SHA")
    if base and set(base) != {"0"}:
        return [f"{_check_ref(base, 'BASE_SHA')}..{head}"]
    _check_ref(default_branch, "default_branch")
    for candidate in (f"origin/{default_branch}", default_branch):
        if _ref_exists(candidate, cwd):
            return [head, "--not", candidate]
    return [head, f"--max-count={fallback_count}"]


def read_commits(rev_args: list[str], cwd: str | Path | None = None) -> list[CommitInfo]:
    """Đọc commit theo thứ tự thời gian (cũ -> mới)."""
    out = run_git(["log", _LOG_FORMAT, *rev_args], cwd)
    commits: list[CommitInfo] = []
    for chunk in out.split(_RECORD):
        chunk = chunk.lstrip("\n")
        if not chunk.strip():
            continue
        parts = chunk.split(_FIELD, 7)
        if len(parts) != 8:
            raise GitError("Không phân tích được kết quả git log (số trường không đúng)")
        sha, an, ae, cn, ce, parents, date, body = parts
        commits.append(CommitInfo(
            sha=sha, author_name=an, author_email=ae, committer_name=cn, committer_email=ce,
            message=body.rstrip("\n"), parents=tuple(parents.split()), date=date))
    commits.reverse()
    return commits


def current_branch(cwd: str | Path | None = None) -> str:
    """Tên nhánh hiện tại; chuỗi rỗng nếu đang detached HEAD."""
    try:
        return run_git(["symbolic-ref", "--short", "-q", "HEAD"], cwd).strip()
    except GitError:
        return ""


def parse_ident(out: str) -> tuple[str, str]:
    """'Tên <email> 1700000000 +0700' -> (tên, email)."""
    m = re.match(r"^(?P<name>.*?) <(?P<email>[^>]*)>", out.strip())
    return (m["name"], m["email"]) if m else ("", "")


def get_ident(kind: str, cwd: str | Path | None = None) -> tuple[str, str]:
    """Danh tính Git sẽ dùng cho commit sắp tạo (đã tính cả biến môi trường). kind: AUTHOR|COMMITTER"""
    if kind not in ("AUTHOR", "COMMITTER"):
        raise GitError("kind phải là AUTHOR hoặc COMMITTER")
    try:
        out = run_git(["var", f"GIT_{kind}_IDENT"], cwd)
    except GitError:
        return ("", "")  # chưa cấu hình user.name/email
    return parse_ident(out)


# ---------- Hỗ trợ cho Git Hooks ----------
def repo_root(cwd: str | Path | None = None) -> Path:
    return Path(run_git(["rev-parse", "--show-toplevel"], cwd).strip())


def git_path(name: str, cwd: str | Path | None = None) -> Path:
    """Đường dẫn tuyệt đối tới một mục trong thư mục git (đúng cả khi dùng core.hooksPath/worktree)."""
    out = Path(run_git(["rev-parse", "--git-path", name], cwd).strip())
    return out if out.is_absolute() else (Path(cwd or ".") / out).resolve()


def is_merging(cwd: str | Path | None = None) -> bool:
    return git_path("MERGE_HEAD", cwd).exists()


STAGED_NAMES_CMD = ["-c", "core.quotepath=off", "diff", "--cached", "--name-only",
                    "--diff-filter=ACMR", "-z"]


def parse_name_list(out: str) -> list[str]:
    return [p for p in out.split("\0") if p]


def staged_paths(cwd: str | Path | None = None) -> list[str]:
    return parse_name_list(run_git(STAGED_NAMES_CMD, cwd))


def staged_sizes(paths: list[str], cwd: str | Path | None = None) -> dict[str, int]:
    """Kích thước (byte) của nội dung đã stage, hỏi Git một lần cho tất cả file."""
    if not paths:
        return {}
    out = run_git(["cat-file", "--batch-check=%(objectsize)"], cwd,
                  input_text="".join(f":0:{p}\n" for p in paths))
    sizes: dict[str, int] = {}
    for path, line in zip(paths, out.split("\n")):
        if line.strip().isdigit():
            sizes[path] = int(line)
    return sizes


def staged_diff(cwd: str | Path | None = None, exclude: list[str] | None = None) -> str:
    """Diff của phần đã stage (-U0). `exclude`: các file bỏ qua (ví dụ file quá lớn)."""
    args = ["-c", "core.quotepath=off", "diff", "--cached", "-U0", "--no-color", "--no-ext-diff",
            "--diff-filter=ACMR"]
    if exclude:
        args += ["--", ":/"] + [f":(top,exclude,literal){p}" for p in exclude]
    return run_git(args, cwd)


def parse_added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    """Từ diff -U0 lấy các dòng được THÊM: [(đường dẫn, số dòng, nội dung)]."""
    out: list[tuple[str, int, str]] = []
    path: str | None = None
    lineno = 0
    in_header = False
    for line in diff_text.split("\n"):
        if line.startswith("diff --git "):
            in_header, path = True, None
        elif in_header and line.startswith("+++ "):
            p = line[4:].rstrip("\t").strip('"')
            path = None if p == "/dev/null" else (p[2:] if p.startswith("b/") else p)
        elif line.startswith("@@"):
            in_header = False
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            lineno = int(m.group(1)) if m else 0
        elif not in_header and path is not None and line.startswith("+"):
            out.append((path, lineno, line[1:]))
            lineno += 1
    return out
