"""Điều phối: chạy các bộ kiểm tra trên từng commit. Hook, GitHub Actions, Bot và Dashboard
đều dùng chung hàm ở đây để quy tắc chỉ được định nghĩa một lần."""
from __future__ import annotations

from .checks.commit_message import check_commit_message
from .checks.identity import check_commit_identity
from .config import Config
from typing import TYPE_CHECKING

from .models import CommitInfo, CommitResult
from .utils import normalize_email

if TYPE_CHECKING:
    from .hmac_roster import Roster


def check_commit(commit: CommitInfo, cfg: Config, roster: Roster | None = None,
                 key: bytes | None = None, assigned_group: str | None = None) -> CommitResult:
    exempt_authors = {normalize_email(e) for e in cfg.exempt_author_emails}
    if normalize_email(commit.author_email) in exempt_authors or \
            (cfg.skip_merge_commits and commit.is_merge):
        return CommitResult(commit, [], skipped=True)
    found = check_commit_identity(commit, cfg, roster, key, assigned_group)
    found += check_commit_message(commit.message, cfg)
    return CommitResult(commit, [v.with_commit(commit.sha) for v in found])


def check_commits(commits: list[CommitInfo], cfg: Config, roster: Roster | None = None,
                  key: bytes | None = None, assigned_group: str | None = None) -> list[CommitResult]:
    return [check_commit(c, cfg, roster, key, assigned_group) for c in commits]


def summarize(results: list[CommitResult]) -> dict:
    checked = [r for r in results if not r.skipped]
    valid = sum(1 for r in checked if r.passed)
    return {
        "total": len(results),
        "checked": len(checked),
        "skipped": len(results) - len(checked),
        "valid": valid,
        "invalid": len(checked) - valid,
        "errors": sum(len(r.errors) for r in checked),
        "warnings": sum(len(r.warnings) for r in checked),
        "passed": all(r.passed for r in checked),
    }
