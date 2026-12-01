"""Git Hooks tại máy sinh viên: trình cài đặt/gỡ và logic chạy của pre-commit, commit-msg, pre-push.

Nguyên tắc:
  - Hook chỉ kiểm tra CỤC BỘ, không chứa/không cần khóa HMAC. Việc xác định "có thuộc nhóm không"
    chỉ diễn ra trên GitHub Actions.
  - Hook không phải rào chắn tuyệt đối (sinh viên có thể dùng --no-verify); GitHub Actions và
    Branch Protection mới là lớp bảo đảm cuối cùng.
  - Nếu chính công cụ gặp sự cố (không tìm thấy Python/module, lỗi nội bộ) thì CHO PHÉP commit và in
    cảnh báo, để không khóa cứng sinh viên. Riêng file cấu hình .repo-guard.json hỏng thì chặn.
"""
from __future__ import annotations

import stat
import sys
from pathlib import Path

from .config import CONFIG_FILENAME, Config, ConfigError, load_config
from .gitlog import (GitError, STAGED_NAMES_CMD, git_path, is_merging, parse_added_lines,
                     parse_ident, parse_name_list, run_git_parallel, staged_diff, staged_sizes)
from .models import ERROR, CommitInfo, Violation
from .render import format_violation
from .utils import normalize_email, use_utf8_streams

HOOK_NAMES = ("pre-commit", "commit-msg", "pre-push")
MARKER = "repo-guard managed hook"
BACKUP_SUFFIX = ".repo-guard-backup"


class HookError(RuntimeError):
    """Lỗi khi cài đặt/gỡ hook."""


# ======================= Cài đặt / gỡ cài đặt =======================
def render_hook_script(name: str, python_exe: str, package_parent: str) -> str:
    """Nội dung script sh của hook. Dùng đường dẫn tuyệt đối tới Python và tới thư mục chứa
    repo_guard; nếu một trong hai không còn, hook in cảnh báo và cho phép commit."""
    import shlex  # nạp lười: chỉ cần khi cài đặt
    py = Path(python_exe).as_posix()
    parent = Path(package_parent).as_posix()
    code = (
        "import sys\n"
        f"sys.path.insert(0, {parent!r})\n"
        "try:\n"
        "    from repo_guard.hooks import run_hook\n"
        "except ImportError as e:\n"
        "    sys.stderr.write('repo-guard: khong tai duoc cong cu (' + str(e) + '). "
        "Chay lai: python -m repo_guard setup\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(run_hook(sys.argv[1], sys.argv[2:]))\n")
    return (
        "#!/bin/sh\n"
        f"# {MARKER} - go cai dat bang: python -m repo_guard uninstall\n"
        f"PY={shlex.quote(py)}\n"
        'if [ ! -f "$PY" ]; then\n'
        '  echo "repo-guard: khong tim thay Python ($PY). Chay lai: python -m repo_guard setup" >&2\n'
        "  exit 0\n"
        "fi\n"
        f'exec "$PY" -c {shlex.quote(code)} {name} "$@"\n')


def _is_ours(path: Path) -> bool:
    try:
        return MARKER in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def hooks_dir(cwd: str | Path | None = None) -> Path:
    try:
        return git_path("hooks", cwd)
    except GitError as exc:
        raise HookError(f"Thư mục hiện tại không nằm trong một kho Git: {exc}") from exc


def install(cwd: str | Path | None = None, force: bool = False, python_exe: str | None = None,
            package_parent: str | None = None) -> list[str]:
    d = hooks_dir(cwd)
    python_exe = python_exe or sys.executable
    package_parent = package_parent or str(Path(__file__).resolve().parent.parent)
    conflicts = [n for n in HOOK_NAMES if (d / n).exists() and not _is_ours(d / n)]
    if conflicts and not force:
        raise HookError(
            f"Đã có hook khác trong {d}: {', '.join(conflicts)}. Không ghi đè. "
            "Chạy lại với --force để sao lưu hook cũ (đuôi .repo-guard-backup) rồi cài đặt.")
    for n in conflicts:
        if (d / (n + BACKUP_SUFFIX)).exists():
            raise HookError(f"Đã tồn tại bản sao lưu {n}{BACKUP_SUFFIX}; hãy xử lý thủ công trước.")
    d.mkdir(parents=True, exist_ok=True)
    messages = []
    for n in HOOK_NAMES:
        target = d / n
        if n in conflicts:
            target.rename(d / (n + BACKUP_SUFFIX))
            messages.append(f"Đã sao lưu hook cũ: {n}{BACKUP_SUFFIX}")
        # newline="\n": script sh mà có CRLF sẽ lỗi trên Git for Windows
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render_hook_script(n, python_exe, package_parent))
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        messages.append(f"Đã cài hook: {n}")
    return messages


def uninstall(cwd: str | Path | None = None) -> list[str]:
    d = hooks_dir(cwd)
    messages = []
    for n in HOOK_NAMES:
        target = d / n
        if target.exists() and _is_ours(target):
            target.unlink()
            messages.append(f"Đã gỡ hook: {n}")
            backup = d / (n + BACKUP_SUFFIX)
            if backup.exists():
                backup.rename(target)
                messages.append(f"Đã khôi phục hook cũ: {n}")
        elif target.exists():
            messages.append(f"Bỏ qua {n}: không phải hook của repo-guard")
    return messages or ["Không có hook nào của repo-guard để gỡ."]


def status(cwd: str | Path | None = None) -> dict[str, str]:
    d = hooks_dir(cwd)
    out = {}
    for n in HOOK_NAMES:
        t = d / n
        out[n] = "repo-guard" if t.exists() and _is_ours(t) else ("hook khác" if t.exists() else "chưa cài")
    return out


# ======================= Logic chạy hook =======================
def _report(title: str, violations: list[Violation]) -> int:
    """In kết quả ra stderr; trả về 1 nếu có lỗi (chặn), 0 nếu chỉ có cảnh báo/không có gì."""
    if not violations:
        return 0
    errors = [v for v in violations if v.severity == ERROR]
    head = (f"repo-guard: {title} bị CHẶN do {len(errors)} lỗi:" if errors
            else f"repo-guard: {title} có {len(violations)} cảnh báo (không chặn):")
    print(head, file=sys.stderr)
    for v in violations:
        print(format_violation(v, indent="  "), file=sys.stderr)
    if errors:
        print("\nSửa các lỗi trên rồi thực hiện lại.", file=sys.stderr)
    return 1 if errors else 0


def run_pre_commit(cfg: Config, cwd: str | Path | None = None) -> int:
    from .checks.identity import check_commit_identity
    from .checks.sensitive import check_staged_paths, scan_added_lines

    # Đợt 1: các lệnh độc lập chạy song song (danh tính, trạng thái merge, danh sách file đã stage)
    (_, out_a), (_, out_c), (rc_m, out_m), (rc_p, out_p) = run_git_parallel([
        ["var", "GIT_AUTHOR_IDENT"], ["var", "GIT_COMMITTER_IDENT"],
        ["rev-parse", "--git-path", "MERGE_HEAD"], STAGED_NAMES_CMD], cwd)
    if rc_p != 0:
        raise GitError("Không đọc được danh sách file đã stage")
    a_email, c_email = parse_ident(out_a)[1], parse_ident(out_c)[1]
    merging = False
    if rc_m == 0 and out_m.strip():
        mh = Path(out_m.strip())
        merging = (mh if mh.is_absolute() else Path(cwd or ".") / mh).exists()

    violations: list[Violation] = []
    exempt = {normalize_email(e) for e in cfg.exempt_author_emails}
    if normalize_email(a_email) not in exempt:
        violations += check_commit_identity(CommitInfo("", "", a_email, "", c_email, ""), cfg)

    paths = parse_name_list(out_p)
    if paths and not (cfg.skip_merge_commits and merging):
        sizes = staged_sizes(paths, cwd)                      # đợt 2
        violations += check_staged_paths(paths, sizes, cfg)
        limit = cfg.max_file_size_mb * 1024 * 1024
        too_big = {p for p, sz in sizes.items() if sz > limit}  # không quét nội dung file quá lớn
        violations += scan_added_lines(                        # đợt 3
            parse_added_lines(staged_diff(cwd, sorted(too_big))), cfg, too_big)
    return _report("commit", violations)


def run_commit_msg(cfg: Config, msg_file: str | None, cwd: str | Path | None = None) -> int:
    from .checks.commit_message import check_commit_message

    if not msg_file:
        print("repo-guard: hook commit-msg thiếu đường dẫn file thông điệp.", file=sys.stderr)
        return 1
    try:
        text = Path(msg_file).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"repo-guard: không đọc được thông điệp commit: {exc}", file=sys.stderr)
        return 1
    violations = check_commit_message(text, cfg, strip_comments=True)
    # Commit hợp lệ (trường hợp phổ biến nhất) không cần gọi git lần nào.
    # Chỉ khi có lỗi mới kiểm tra xem có phải đang merge không (thông điệp 'Merge ...' do Git tự tạo).
    if violations and cfg.skip_merge_commits and is_merging(cwd):
        return 0
    return _report("commit", violations)


def run_pre_push(cfg: Config, stdin_text: str) -> int:
    """stdin của pre-push: '<local ref> <local sha> <remote ref> <remote sha>' mỗi dòng."""
    from .checks.branch import check_branch_name, check_direct_push, short_ref

    violations: list[Violation] = []
    seen: set[str] = set()
    for line in stdin_text.splitlines():
        parts = line.split()
        if len(parts) != 4 or not parts[2].startswith("refs/heads/"):
            continue  # bỏ qua tag và dòng lạ
        branch, is_delete = short_ref(parts[2]), set(parts[1]) == {"0"}
        if branch in seen:
            continue
        seen.add(branch)
        found = check_direct_push(branch, cfg)
        if not is_delete:
            found += check_branch_name(branch, cfg)
        violations += found
    return _report("push", violations)


def run_hook(name: str, args: list[str], cwd: str | Path | None = None,
             stdin_text: str | None = None) -> int:
    use_utf8_streams()  # phải làm trước mọi thao tác in/đọc stdin (xem docstring của hàm)
    if name not in HOOK_NAMES:
        print(f"repo-guard: hook không hợp lệ: {name}", file=sys.stderr)
        return 2
    # Git chạy hook với thư mục làm việc là gốc của working tree nên không cần hỏi git (tiết kiệm 1 tiến trình)
    root = Path(cwd) if cwd else Path.cwd()
    try:
        cfg = load_config(root / CONFIG_FILENAME)
    except ConfigError as exc:
        print(f"repo-guard: file cấu hình hỏng, cần sửa trước khi tiếp tục: {exc}", file=sys.stderr)
        return 1
    try:
        if name == "pre-commit":
            return run_pre_commit(cfg, cwd)
        if name == "commit-msg":
            return run_commit_msg(cfg, args[0] if args else None, cwd)
        return run_pre_push(cfg, stdin_text if stdin_text is not None else sys.stdin.read())
    except Exception as exc:  # noqa: BLE001 - sự cố nội bộ không được khóa cứng sinh viên
        print(f"repo-guard: lỗi nội bộ ở hook {name} (KHÔNG chặn thao tác): "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 0
