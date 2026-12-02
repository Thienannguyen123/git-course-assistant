"""Lệnh `ci`: chạy trong GitHub Actions. Đọc sự kiện GitHub -> kiểm tra commit/nhánh -> đặt trạng thái
cho commit -> bình luận trên Pull Request.

Nguyên tắc bảo mật:
  - Mọi dữ liệu do người dùng quyết định (tên nhánh, SHA, số PR...) lấy từ FILE SỰ KIỆN JSON do
    GitHub tạo, KHÔNG nhận qua tham số dòng lệnh hay nội suy trong YAML (tránh chèn lệnh).
  - Chế độ hmac thất bại (fail-closed) nếu thiếu khóa/roster/nhóm: không bao giờ âm thầm hạ xuống
    chế độ kiểm tra yếu hơn.
  - Bình luận/trạng thái là "cố gắng hết sức": lỗi API (ví dụ PR từ fork chỉ có quyền đọc) chỉ cảnh báo,
    không làm thay đổi kết quả kiểm tra.
  - Đầu ra bị bao bởi ::stop-commands:: để văn bản do người dùng nhập không thể bị runner hiểu
    thành lệnh workflow (::add-mask::, ::set-env::...).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

from . import hmac_roster, pr_bot
from .checker import check_commits
from .checks.branch import check_branch_name
from .config import CONFIG_FILENAME, ConfigError, load_config
from .github_api import DEFAULT_API_URL, GitHubClient, GitHubError
from .gitlog import GitError, range_args, read_commits, run_git
from .models import CommitResult, Violation
from .render import format_violation

STATUS_CONTEXT = "repo-guard"
MAX_EVENT_BYTES = 25 * 1024 * 1024
MAX_COMMITS = 500
PR_EVENTS = ("pull_request", "pull_request_target")
SUPPORTED_EVENTS = PR_EVENTS + ("push",)
_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class CiError(RuntimeError):
    """Lỗi cấu hình/dữ liệu sự kiện khiến không thể kiểm tra (mã thoát 2)."""


@dataclass
class CiContext:
    event: str
    repo: str
    branch: str              # nhánh đang được kiểm tra (đầu PR, hoặc nhánh được push)
    base_branch: str
    default_branch: str
    head_sha: str
    base_sha: str | None = None
    pr_number: int | None = None
    is_fork: bool = False
    skip_reason: str | None = None

    @property
    def is_pr(self) -> bool:
        return self.event in PR_EVENTS


# ======================= đọc sự kiện =======================
def _need(obj: dict, *path: str):
    cur = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            raise CiError(f"File sự kiện thiếu trường bắt buộc: {'.'.join(path)}")
        cur = cur[key]
    return cur


def _sha(value, what: str) -> str:
    if not isinstance(value, str) or not _SHA_RE.match(value):
        raise CiError(f"{what} không phải SHA commit hợp lệ")
    return value


def load_context(env) -> CiContext:
    name = env.get("GITHUB_EVENT_NAME", "")
    if name not in SUPPORTED_EVENTS:
        raise CiError(f"Sự kiện '{name}' không được hỗ trợ (chỉ: {', '.join(SUPPORTED_EVENTS)}).")
    repo = env.get("GITHUB_REPOSITORY", "")
    if not _REPO_RE.match(repo):
        raise CiError("Thiếu hoặc sai biến GITHUB_REPOSITORY (cần dạng owner/repo).")
    path = env.get("GITHUB_EVENT_PATH", "")
    try:
        p = Path(path)
        if not path or not p.is_file() or p.stat().st_size > MAX_EVENT_BYTES:
            raise CiError("Không tìm thấy (hoặc file quá lớn) GITHUB_EVENT_PATH.")
        event = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CiError(f"Không đọc được file sự kiện: {exc}") from exc
    if not isinstance(event, dict):
        raise CiError("File sự kiện không phải đối tượng JSON.")

    default_branch = (event.get("repository") or {}).get("default_branch")
    default_branch = default_branch if isinstance(default_branch, str) and _REF_RE.match(default_branch) else "main"

    if name in PR_EVENTS:
        number = _need(event, "pull_request", "number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise CiError("Số Pull Request không hợp lệ.")
        branch = _need(event, "pull_request", "head", "ref")
        base_branch = _need(event, "pull_request", "base", "ref")
        head_repo = ((event["pull_request"]["head"].get("repo")) or {}).get("full_name")
        return CiContext(
            event=name, repo=repo, branch=str(branch), base_branch=str(base_branch),
            default_branch=default_branch,
            head_sha=_sha(_need(event, "pull_request", "head", "sha"), "head.sha"),
            base_sha=_sha(_need(event, "pull_request", "base", "sha"), "base.sha"),
            pr_number=number, is_fork=head_repo != repo)

    ref = str(_need(event, "ref"))
    if ref.startswith("refs/tags/"):
        return CiContext(name, repo, ref, default_branch, default_branch, "", skip_reason="push tag: bỏ qua")
    if not ref.startswith("refs/heads/"):
        raise CiError(f"ref không được hỗ trợ: {ref!r}")
    branch = ref[len("refs/heads/"):]
    if event.get("deleted") is True:
        return CiContext(name, repo, branch, default_branch, default_branch, "", skip_reason="xóa nhánh: không có gì để kiểm tra")
    before = event.get("before")
    base = None if (not before or set(str(before)) == {"0"}) else _sha(before, "before")
    return CiContext(name, repo, branch, default_branch, default_branch,
                     _sha(_need(event, "after"), "after"), base_sha=base)


# ======================= kiểm tra =======================
def evaluate(ctx: CiContext, mode: str, roster_path: str, env, cwd: str | Path):
    cwd = Path(cwd)
    cfg = load_config(cwd / CONFIG_FILENAME)
    roster = key = group = None
    if mode == "hmac":
        roster = hmac_roster.Roster.load(cwd / roster_path)
        key = hmac_roster.get_key_from_env(environ=env)
        group = (env.get("ASSIGNED_GROUP_ID") or "").strip()
        if not group:
            raise CiError("Thiếu ASSIGNED_GROUP_ID (khai báo trong Settings > Secrets and variables > Actions > "
                          "Variables). Thiếu mã nhóm thì không kiểm tra được thành viên có thuộc nhóm hay không.")
    try:
        run_git(["cat-file", "-e", f"{ctx.head_sha}^{{commit}}"], cwd)
    except GitError as exc:
        raise CiError("Không tìm thấy commit đầu PR/push trong kho cục bộ. Kiểm tra bước checkout "
                      "(fetch-depth: 0) và bước fetch refs/pull/<số>/head.") from exc
    notes: list[str] = []
    try:
        commits = read_commits(range_args(ctx.base_sha, ctx.head_sha, ctx.default_branch, cwd), cwd)
    except GitError:
        notes.append("Không đọc được dải base..head; dùng dải 'chưa có trong nhánh mặc định'.")
        commits = read_commits(range_args(None, ctx.head_sha, ctx.default_branch, cwd), cwd)
    if len(commits) > MAX_COMMITS:
        notes.append(f"Có {len(commits)} commit; chỉ kiểm tra {MAX_COMMITS} commit mới nhất.")
        commits = commits[-MAX_COMMITS:]
    results = check_commits(commits, cfg, roster, key, group)
    return results, check_branch_name(ctx.branch, cfg), notes


def _tally(results: list[CommitResult], bviol: list[Violation]) -> tuple[int, int, int, bool]:
    checked, errors, warnings = pr_bot._counts(results, bviol)
    return checked, errors, warnings, errors == 0


def report_text(ctx: CiContext, mode: str, results: list[CommitResult], bviol: list[Violation],
                notes: list[str]) -> str:
    checked, errors, warnings, passed = _tally(results, bviol)
    out = [f"repo-guard ci | sự kiện: {ctx.event} | chế độ: {mode} | nhánh: {ctx.branch}"]
    out += [f"Ghi chú: {n}" for n in notes]
    if bviol:
        out.append("\n[nhánh]")
        out += [format_violation(v) for v in bviol]
    for r in results:
        if r.skipped or not r.violations:
            continue
        out.append(f"\n[{'x' if not r.passed else '!'}] {r.commit.sha[:7]}  {r.commit.subject}")
        out += [format_violation(v) for v in r.violations]
    out.append(f"\nKết quả: {'PASSED' if passed else 'FAILED'} - {checked} commit được kiểm tra, "
               f"{errors} lỗi, {warnings} cảnh báo.")
    return "\n".join(out)


# ======================= đồng bộ lên GitHub =======================
def _client(env) -> GitHubClient | None:
    token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN")
    if not token:
        print("Ghi chú: không có GITHUB_TOKEN, bỏ qua trạng thái và bình luận.", file=sys.stderr)
        return None
    try:
        return GitHubClient(token, env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_API_URL") or DEFAULT_API_URL)
    except GitHubError as exc:
        print(f"Cảnh báo: không tạo được máy khách GitHub: {exc}", file=sys.stderr)
        return None


def _target_url(env) -> str | None:
    server, repo, run = env.get("GITHUB_SERVER_URL", ""), env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_RUN_ID", "")
    return f"{server}/{repo}/actions/runs/{run}" if server.startswith("https://") and run.isdigit() else None


def _try(action: str, fn) -> None:
    try:
        fn()
    except GitHubError as exc:
        hint = (" (PR từ fork hoặc thiếu quyền ghi: GITHUB_TOKEN chỉ có quyền đọc)"
                if exc.status == 403 else "")
        print(f"Cảnh báo: không thể {action}: {exc}{hint}", file=sys.stderr)


def _publish(ctx: CiContext, results, bviol, env, comment: bool, status: bool) -> None:
    client = _client(env)
    if client is None:
        return
    checked, errors, warnings, passed = _tally(results, bviol)
    if status:
        desc = (f"Passed: {checked} commit, {warnings} cảnh báo" if passed
                else f"Failed: {errors} lỗi, {warnings} cảnh báo")
        _try("đặt trạng thái commit", lambda: client.create_commit_status(
            ctx.head_sha, "success" if passed else "failure", STATUS_CONTEXT, desc, _target_url(env)))
    if comment:
        def do_comment():
            action = pr_bot.post_review(client, ctx.pr_number, results, bviol, ctx.base_branch)  # type: ignore[arg-type]
            print(f"Bình luận trên PR #{ctx.pr_number}: {action}")
        _try("bình luận trên Pull Request", do_comment)


def _publish_error(ctx: CiContext, env, message: str) -> None:
    """Lỗi cấu hình ở chế độ hmac: báo 'error' lên commit để PR không được merge nhầm."""
    client = _client(env)
    if client is not None:
        _try("đặt trạng thái lỗi", lambda: client.create_commit_status(
            ctx.head_sha, "error", STATUS_CONTEXT, f"repo-guard chưa chạy được: {message}", _target_url(env)))


# ======================= điểm vào =======================
def run_ci(mode: str, roster_path: str = "roster.hmac.json", env=None, cwd: str | Path | None = None,
           comment: bool = True, status: bool = True) -> int:
    env = os.environ if env is None else env
    cwd = Path(cwd) if cwd else Path.cwd()
    guard = None
    if env.get("GITHUB_ACTIONS") == "true":
        guard = secrets.token_hex(16)
        print(f"::stop-commands::{guard}")
    try:
        return _run(mode, roster_path, env, cwd, comment, status)
    finally:
        if guard:
            print(f"::{guard}::")


def _run(mode, roster_path, env, cwd, comment, status) -> int:
    try:
        ctx = load_context(env)
    except CiError as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    if ctx.skip_reason:
        print(f"repo-guard ci: {ctx.skip_reason}.")
        return 0
    try:
        results, bviol, notes = evaluate(ctx, mode, roster_path, env, cwd)
    except (CiError, hmac_roster.RosterError, ConfigError, GitError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        if ctx.is_pr:
            _publish_error(ctx, env, str(exc).split("\n")[0])
        return 2
    print(report_text(ctx, mode, results, bviol, notes))

    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(pr_bot.build_body(results, bviol, ctx.base_branch)[0] + "\n")
        except OSError as exc:
            print(f"Cảnh báo: không ghi được step summary: {exc}", file=sys.stderr)

    if ctx.is_pr and (comment or status):
        _publish(ctx, results, bviol, env, comment, status)
    return 0 if _tally(results, bviol)[3] else 1
