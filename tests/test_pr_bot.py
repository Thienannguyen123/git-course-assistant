import pytest

from fake_github import FakeGitHub
from repo_guard import pr_bot
from repo_guard.checker import check_commits
from repo_guard.checks.branch import check_branch_name
from repo_guard.github_api import GitHubClient, GitHubError
from conftest import A, B, make_commit


@pytest.fixture
def gh():
    with FakeGitHub() as fake:
        yield fake


def results(cfg, *commits):
    return check_commits(list(commits), cfg)


def bad(cfg, n=1, msg="update stuff"):
    # 7 ký tự đầu của SHA phải khác nhau giữa các commit (đây là phần bot hiển thị)
    return results(cfg, *[make_commit(A, message=msg, sha=f"{i:07x}".ljust(40, "0")) for i in range(1, n + 1)])


def good(cfg):
    return results(cfg, make_commit(A, message="feat: ok", sha="a" * 40))


# ---------------- nội dung ----------------
def test_failed_body_has_all_required_parts(cfg):
    body, findings = pr_bot.build_body(bad(cfg))
    assert findings and body.startswith(pr_bot.MARKER)
    for needle in ("Failed", "MSG_FORMAT", "Nguyên nhân", "Cách khắc phục", "git commit --amend",
                   "`0000001`", "1** lỗi", "git rebase -i origin/main"):
        assert needle in body, needle


def test_body_includes_branch_problems(cfg):
    body, _ = pr_bot.build_body(good(cfg), check_branch_name("Đăng nhập", cfg))
    assert "Tên nhánh" in body and "BRANCH_NAME" in body and "git branch -m" in body and "Failed" in body


def test_passed_body_when_clean(cfg):
    body, findings = pr_bot.build_body(good(cfg))
    assert not findings and "Passed" in body and "1** commit" in body


def test_warnings_only_is_passed_but_listed(cfg):
    body, findings = pr_bot.build_body(results(cfg, make_commit(A, committer=B, message="feat: x", sha="b" * 40)))
    assert findings and "Passed" in body and "ID_MISMATCH" in body and "0** lỗi" in body


def test_body_is_deterministic_and_hash_changes_with_content(cfg):
    a1, _ = pr_bot.build_body(bad(cfg))
    a2, _ = pr_bot.build_body(bad(cfg))
    b1, _ = pr_bot.build_body(bad(cfg, 2))
    assert a1 == a2 and pr_bot._hash_of(a1) != pr_bot._hash_of(b1)


def test_skipped_commits_are_not_counted_or_listed(cfg):
    r = results(cfg, make_commit(A, message="Merge x", parents=("p", "q"), sha="c" * 40))
    body, findings = pr_bot.build_body(r)
    assert not findings and "0** commit" in body


def test_unsafe_base_branch_falls_back_to_main(cfg):
    body, _ = pr_bot.build_body(bad(cfg), base_branch="x; rm -rf /")
    assert "origin/main" in body and "rm -rf" not in body


# ---------------- vô hiệu hóa nội dung do người dùng nhập ----------------
def test_user_text_cannot_mention_inject_html_or_break_out(cfg):
    evil = "Feat: @everyone @octocat <img src=x onerror=alert(1)> `` ``` [x](http://evil.example)"
    body, _ = pr_bot.build_body(results(cfg, make_commit("@evil<b>@gmail.com", message=evil, sha="d" * 40)))
    assert "@everyone" not in body and "@octocat" not in body and "@evil" not in body
    assert "<img" not in body and "<b>" not in body
    assert "](http://evil.example)" not in body
    # mọi dấu ``` trong thân bình luận chỉ có thể là hàng rào do bot tự tạo (số lượng chẵn, mở/đóng đủ cặp)
    assert body.count("```") % 2 == 0


def test_inline_code_cannot_be_broken(cfg):
    assert pr_bot.code("a`b`c") == "`a'b'c`" and pr_bot.code("") == "`(trống)`"
    assert len(pr_bot.code("x" * 500)) == 102


def test_long_body_is_truncated_with_notice(cfg):
    body, _ = pr_bot.build_body(bad(cfg, 400))
    assert len(body) <= pr_bot.MAX_BODY and "không hiển thị" in body


# ---------------- đồng bộ lên GitHub (không spam) ----------------
def client(gh):
    return GitHubClient("test-token", "org/repo", api_url=gh.url)


def writes(gh):
    return [(m, p) for m, p in gh.requests if m in ("POST", "PATCH", "DELETE")]


def test_clean_pr_gets_no_comment(gh, cfg):
    assert pr_bot.post_review(client(gh), 5, good(cfg)) == "none"
    assert writes(gh) == []


def test_first_failure_creates_exactly_one_comment(gh, cfg):
    assert pr_bot.post_review(client(gh), 5, bad(cfg)) == "created"
    assert len(gh.bot_comments(5)) == 1


def test_rerun_with_same_result_does_nothing(gh, cfg):
    c = client(gh)
    pr_bot.post_review(c, 5, bad(cfg))
    before = len(writes(gh))
    for _ in range(3):
        assert pr_bot.post_review(c, 5, bad(cfg)) == "unchanged"
    assert len(writes(gh)) == before and len(gh.bot_comments(5)) == 1


def test_changed_result_edits_in_place(gh, cfg):
    c = client(gh)
    pr_bot.post_review(c, 5, bad(cfg, 1))
    first_id = gh.bot_comments(5)[0]["id"]
    assert pr_bot.post_review(c, 5, bad(cfg, 2)) == "updated"
    assert [x["id"] for x in gh.bot_comments(5)] == [first_id] and "`0000002`" in gh.bot_comments(5)[0]["body"]


def test_fixing_everything_updates_comment_to_passed(gh, cfg):
    c = client(gh)
    pr_bot.post_review(c, 5, bad(cfg))
    assert pr_bot.post_review(c, 5, good(cfg)) == "updated"
    assert "Passed" in gh.bot_comments(5)[0]["body"] and len(gh.bot_comments(5)) == 1
    assert pr_bot.post_review(c, 5, good(cfg)) == "unchanged"


def test_duplicate_bot_comments_are_cleaned_up(gh, cfg):
    c = client(gh)
    body, _ = pr_bot.build_body(bad(cfg))
    for _ in range(3):
        c.create_issue_comment(5, body)
    assert len(gh.bot_comments(5)) == 3
    pr_bot.post_review(c, 5, bad(cfg))
    assert len(gh.bot_comments(5)) == 1


def test_student_cannot_hijack_by_pasting_the_marker(gh, cfg):
    gh.add_user_comment(5, pr_bot.MARKER + "\n<!-- repo-guard-hash:0000000000000000 -->\nfake")
    assert pr_bot.post_review(client(gh), 5, bad(cfg)) == "created"
    assert len(gh.bot_comments(5)) == 1 and len(gh.comments[5]) == 2
    assert gh.comments[5][0]["body"].endswith("fake")           # bình luận của sinh viên nguyên vẹn


def test_comments_on_different_prs_are_independent(gh, cfg):
    c = client(gh)
    pr_bot.post_review(c, 1, bad(cfg))
    pr_bot.post_review(c, 2, bad(cfg))
    assert len(gh.bot_comments(1)) == 1 and len(gh.bot_comments(2)) == 1


def test_api_errors_propagate_for_caller_to_handle(gh, cfg):
    gh.fail["create_comment"] = (403, "Resource not accessible by integration")
    with pytest.raises(GitHubError) as e:
        pr_bot.post_review(client(gh), 5, bad(cfg))
    assert e.value.status == 403


def test_bot_finds_its_comment_beyond_first_page(gh, cfg):
    gh.page_cap = 2
    c = client(gh)
    for i in range(5):
        gh.add_user_comment(5, f"chat {i}")
    pr_bot.post_review(c, 5, bad(cfg))
    assert pr_bot.post_review(c, 5, bad(cfg)) == "unchanged" and len(gh.bot_comments(5)) == 1
