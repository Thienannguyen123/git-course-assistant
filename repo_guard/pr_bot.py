"""Bot phản hồi Pull Request: soạn bình luận từ kết quả kiểm tra và đồng bộ lên GitHub.

Chống spam: mỗi PR chỉ có MỘT bình luận của bot. Chạy lại thì SỬA bình luận đó (hoặc bỏ qua nếu nội
dung không đổi), không tạo bình luận mới. Khi lỗi đã được sửa, bình luận chuyển sang trạng thái Passed.

Bảo mật nội dung: tên nhánh, thông điệp commit, email... do người dùng quyết định, nên mọi văn bản
đó đều được vô hiệu hóa trước khi đưa vào Markdown (không @mention, không HTML, không phá khối mã).
"""
from __future__ import annotations

import hashlib
import re

from .github_api import GitHubClient, GitHubError
from .models import ERROR, CommitResult, Violation

MARKER = "<!-- repo-guard-bot -->"
_HASH_RE = re.compile(r"<!-- repo-guard-hash:([0-9a-f]{16}) -->")
MAX_BODY = 60000            # GitHub cho tối đa 65536 ký tự mỗi bình luận
_SAFE_BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_ZWSP = "\u200b"


def esc(text: object) -> str:
    """Văn bản thường: gộp xuống dòng, thoát ký tự Markdown, chặn @mention."""
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = t.replace("\\", "\\\\")
    for ch in "`*_[]()<>#|~!&":
        t = t.replace(ch, "\\" + ch)
    return t.replace("@", "@" + _ZWSP)


def code(text: object, limit: int = 100) -> str:
    """Mã nội dòng an toàn (dấu ` bị thay để không thoát khỏi khối mã)."""
    t = re.sub(r"\s+", " ", str(text)).strip()[:limit].replace("`", "'")
    # Phòng thủ hai lớp: kể cả trong khối mã cũng không để @mention hay thẻ HTML nguyên vẹn
    t = t.replace("@", "@" + _ZWSP).replace("<", "<" + _ZWSP)
    return f"`{t}`" if t else "`(trống)`"


def _fence(text: str) -> str:
    safe = "\n".join(l.replace("`", "'") for l in str(text).splitlines())
    return f"```text\n{safe}\n```"


def _violation_md(v: Violation) -> str:
    icon = "❌" if v.severity == ERROR else "⚠️"
    parts = [f"- {icon} **{code(v.code)}**: {esc(v.message)}",
             f"  - *Nguyên nhân:* {esc(v.cause)}",
             f"  - *Cách khắc phục:* {esc(v.fix)}"]
    if v.example:
        parts.append("\n" + _fence(v.example))
    return "\n".join(parts)


def _counts(results: list[CommitResult], branch_violations: list[Violation]) -> tuple[int, int, int]:
    checked = [r for r in results if not r.skipped]
    errors = sum(len(r.errors) for r in checked) + sum(v.severity == ERROR for v in branch_violations)
    warnings = sum(len(r.warnings) for r in checked) + sum(v.severity != ERROR for v in branch_violations)
    return len(checked), errors, warnings


def build_body(results: list[CommitResult], branch_violations: list[Violation] | None = None,
               base_branch: str = "main") -> tuple[str, bool]:
    """Trả về (nội dung bình luận, có_phát_hiện). Nội dung đã gồm dấu nhận diện và mã băm."""
    branch_violations = branch_violations or []
    checked, errors, warnings = _counts(results, branch_violations)
    findings = bool(errors or warnings)
    passed = errors == 0
    base = base_branch if _SAFE_BRANCH.match(base_branch or "") else "main"

    head = (f"## {'✅' if passed else '❌'} repo-guard: {'Passed' if passed else 'Failed'}\n\n"
            f"Đã kiểm tra **{checked}** commit: **{errors}** lỗi, **{warnings}** cảnh báo.\n")
    if not findings:
        head += "\nTất cả commit trong Pull Request này đều đạt quy định. 🎉\n"

    sections: list[str] = []
    if branch_violations:
        sections.append("### Tên nhánh\n\n" + "\n".join(_violation_md(v) for v in branch_violations))
    for r in results:
        if r.skipped or not r.violations:
            continue
        sections.append(f"### Commit {code(r.commit.sha[:7])} {code(r.commit.subject, 80)}\n\n"
                        + "\n".join(_violation_md(v) for v in r.violations))

    footer = ""
    if findings:
        footer = (
            "\n\n---\n**Sửa lại nhiều commit** (thông điệp hoặc email sai ở commit cũ):\n"
            f"```bash\ngit fetch origin\ngit rebase -i origin/{base}\n"
            "# đổi 'pick' thành 'reword' ở commit cần sửa thông điệp;\n"
            "# với email sai: git rebase -r origin/" + base + " --exec \"git commit --amend --reset-author --no-edit\"\n"
            "git push --force-with-lease\n```\n"
            "> ⚠️ Cảnh báo không làm Pull Request thất bại; giảng viên sẽ xem xét. "
            "Bình luận này tự cập nhật sau mỗi lần bạn push.\n")

    body_parts = [head]
    used = len(head) + len(footer) + 400
    omitted = 0
    for i, sec in enumerate(sections):
        if used + len(sec) + 2 > MAX_BODY:
            omitted = len(sections) - i
            break
        body_parts.append(sec)
        used += len(sec) + 2
    if omitted:
        body_parts.append(f"_… còn {omitted} mục nữa không hiển thị do giới hạn độ dài. "
                          "Xem log của workflow để biết đầy đủ._")
    content = "\n\n".join(body_parts) + footer
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    return f"{MARKER}\n<!-- repo-guard-hash:{digest} -->\n{content}", findings


def _is_bot_comment(c: dict) -> bool:
    """Chỉ nhận bình luận do tài khoản Bot đăng; người dùng thường dán dấu nhận diện thì bỏ qua."""
    return MARKER in str(c.get("body", "")) and (c.get("user") or {}).get("type") == "Bot"


def _hash_of(body: str) -> str | None:
    m = _HASH_RE.search(body or "")
    return m.group(1) if m else None


def post_review(client: GitHubClient, number: int, results: list[CommitResult],
                branch_violations: list[Violation] | None = None, base_branch: str = "main") -> str:
    """Đồng bộ bình luận của bot. Trả về: none | created | updated | unchanged."""
    body, findings = build_body(results, branch_violations, base_branch)
    mine = sorted((c for c in client.list_issue_comments(number) if _is_bot_comment(c)),
                  key=lambda c: c["id"])
    if not findings and not mine:
        return "none"                       # PR sạch từ đầu: không bình luận gì
    for extra in mine[1:]:                  # dọn bình luận trùng (ví dụ do hai lần chạy đồng thời)
        try:
            client.delete_issue_comment(extra["id"])
        except GitHubError:
            pass
    if not mine:
        client.create_issue_comment(number, body)
        return "created"
    if _hash_of(mine[0].get("body", "")) == _hash_of(body):
        return "unchanged"
    client.update_issue_comment(mine[0]["id"], body)
    return "updated"
