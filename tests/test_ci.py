"""Kiểm thử tích hợp lệnh `ci`: repo Git thật + file sự kiện GitHub + máy chủ GitHub giả lập (HTTP thật)."""
import json

import pytest

from fake_github import FakeGitHub
from repo_guard import ci
from repo_guard.hmac_roster import build_roster
from repo_guard.models import CommitInfo
from conftest import A, B, C_OTHER_GROUP, FAKE_ROWS, TEST_KEY, commit, git, run_cli

ZERO = "0" * 40


@pytest.fixture
def gh():
    with FakeGitHub() as fake:
        yield fake


@pytest.fixture
def roster_file(tmp_path):
    roster, _ = build_roster(FAKE_ROWS, TEST_KEY)
    p = tmp_path / "roster.hmac.json"        # ngoài repo để không lẫn vào commit
    p.write_text(roster.to_json(), encoding="utf-8")
    return p


def pr_payload(number, base, head, head_ref="feature/x", fork=False):
    return {"pull_request": {"number": number, "base": {"sha": base, "ref": "main"},
                             "head": {"sha": head, "ref": head_ref,
                                      "repo": {"full_name": "someone/repo" if fork else "org/repo"}}},
            "repository": {"default_branch": "main"}}


def push_payload(ref, before, after, deleted=False):
    return {"ref": ref, "before": before, "after": after, "deleted": deleted,
            "repository": {"default_branch": "main"}}


def run(repo, gh, tmp_path, roster_file, payload, event="pull_request_target", mode="hmac",
        extra_env=None, args=(), raw=None):
    ev = tmp_path / "event.json"
    ev.write_text(raw if raw is not None else json.dumps(payload), encoding="utf-8")
    env = {"GITHUB_EVENT_NAME": event, "GITHUB_EVENT_PATH": str(ev), "GITHUB_REPOSITORY": "org/repo",
           "GITHUB_TOKEN": gh.token, "GITHUB_API_URL": gh.url, "REPO_GUARD_HMAC_KEY": TEST_KEY,
           "ASSIGNED_GROUP_ID": "G01", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
           "GITHUB_RUN_ID": "42", "GITHUB_SERVER_URL": "https://github.com", "GITHUB_ACTIONS": "",
           **(extra_env or {})}
    return run_cli("ci", "--mode", mode, "--roster", str(roster_file), *args, cwd=repo, env_extra=env)


def failing_pr(repo):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    commit(repo, "update stuff", author=A)                   # sai thông điệp
    head = commit(repo, "feat: ok", author=C_OTHER_GROUP)    # sai nhóm
    return base, head


def comment_writes(gh):
    return [(m, p) for m, p in gh.requests if m in ("POST", "PATCH") and "/comments" in p]


# ---------------- Pull Request: luồng chính ----------------
def test_failing_pr_reports_everywhere(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head))
    assert r.returncode == 1, r.stderr
    assert "FAILED" in r.stdout and "MSG_FORMAT" in r.stdout and "ID_CROSS_GROUP" in r.stdout
    assert len(gh.bot_comments(12)) == 1 and "Failed" in gh.bot_comments(12)[0]["body"]
    s = gh.statuses[-1]
    assert (s["sha"], s["state"], s["context"]) == (head, "failure", "repo-guard")
    assert s["target_url"] == "https://github.com/org/repo/actions/runs/42"
    assert "Failed" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_rerun_does_not_spam(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    for _ in range(3):
        assert run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head)).returncode == 1
    assert len(gh.bot_comments(12)) == 1
    assert comment_writes(gh) == [("POST", "/repos/org/repo/issues/12/comments")]   # đúng 1 lần ghi


def test_fixing_the_pr_flips_comment_and_status_to_passed(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head))
    git(repo, "switch", "-q", "-c", "feature/fixed", base)
    good_head = commit(repo, "feat(auth): add login", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, good_head, "feature/fixed"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(gh.bot_comments(12)) == 1 and "Passed" in gh.bot_comments(12)[0]["body"]
    assert gh.statuses[-1]["state"] == "success" and gh.statuses[-1]["sha"] == good_head


def test_clean_pr_posts_status_but_no_comment(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "feat: fine", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head))
    assert r.returncode == 0 and "PASSED" in r.stdout
    assert gh.comments == {} and gh.statuses[-1]["state"] == "success"


def test_bad_branch_name_is_reported(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "Login")
    head = commit(repo, "feat: fine", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head, head_ref="Login"))
    assert r.returncode == 1 and "BRANCH_NAME" in r.stdout and "BRANCH_NAME" in gh.bot_comments(3)[0]["body"]


def test_fork_pr_under_pull_request_target_is_checked_and_commented(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(9, base, head, fork=True))
    assert r.returncode == 1 and len(gh.bot_comments(9)) == 1


def test_flags_disable_comment_and_status(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head), args=("--no-comment", "--no-status"))
    assert r.returncode == 1 and gh.requests == []


# ---------------- fail-closed ----------------
@pytest.mark.parametrize("env_override,needle", [
    ({"REPO_GUARD_HMAC_KEY": ""}, "REPO_GUARD_HMAC_KEY"),
    ({"REPO_GUARD_HMAC_KEY": "short"}, "quá ngắn"),
    ({"ASSIGNED_GROUP_ID": ""}, "ASSIGNED_GROUP_ID"),
])
def test_hmac_mode_fails_closed_and_marks_commit_as_error(repo, gh, tmp_path, roster_file, env_override, needle):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "feat: fine", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head), extra_env=env_override)
    assert r.returncode == 2 and needle in r.stderr
    assert gh.statuses[-1]["state"] == "error" and gh.statuses[-1]["sha"] == head
    assert gh.comments == {}                                  # không bình luận khi chưa kiểm tra được


def test_missing_roster_file_fails_closed(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "feat: fine", author=B)
    roster_file.unlink()
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head))
    assert r.returncode == 2 and "danh sách lớp" in r.stderr and gh.statuses[-1]["state"] == "error"


def test_head_commit_not_present_gives_actionable_error(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, "f" * 40))
    assert r.returncode == 2 and "fetch" in r.stderr and gh.statuses[-1]["state"] == "error"


def test_wrong_key_flags_every_member_as_unlisted(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "feat: fine", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head),
            extra_env={"REPO_GUARD_HMAC_KEY": "another-key-" + "x" * 30})  # repo-guard: allow-secret (khóa giả)
    assert r.returncode == 1 and "ID_UNLISTED" in r.stdout


# ---------------- push (chế độ cục bộ, không dùng khóa) ----------------
def test_push_local_mode_checks_format_and_never_calls_the_api(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    head = commit(repo, "fix bug", author="x@gmail.com")
    r = run(repo, gh, tmp_path, roster_file, push_payload("refs/heads/feature/x", base, head),
            event="push", mode="local", extra_env={"REPO_GUARD_HMAC_KEY": ""})
    assert r.returncode == 1 and "chế độ: local" in r.stdout
    assert "MSG_FORMAT" in r.stdout and "ID_EMAIL_FORMAT" in r.stdout
    assert gh.requests == []


def test_new_branch_push_checks_only_the_branch_commits(repo, gh, tmp_path, roster_file):
    commit(repo, "old bad message on main", author=A)            # lịch sử cũ của main: không được tính
    git(repo, "switch", "-q", "-c", "feature/x")
    commit(repo, "feat: one", author=A)
    head = commit(repo, "feat: two", author=A)
    r = run(repo, gh, tmp_path, roster_file, push_payload("refs/heads/feature/x", ZERO, head),
            event="push", mode="local")
    assert r.returncode == 0 and "2 commit được kiểm tra" in r.stdout


@pytest.mark.parametrize("payload,expected", [
    (push_payload("refs/tags/v1", ZERO, "a" * 40), "push tag: bỏ qua"),
    (push_payload("refs/heads/feature/x", "a" * 40, ZERO, True), "không có gì để kiểm tra"),
])
def test_push_tag_and_branch_delete_are_skipped(repo, gh, tmp_path, roster_file, payload, expected):
    commit(repo, "chore: init", author=A)
    r = run(repo, gh, tmp_path, roster_file, payload, event="push", mode="local")
    assert r.returncode == 0 and expected in r.stdout and gh.requests == []


# ---------------- API hỏng không được làm đổi kết quả kiểm tra ----------------
def test_comment_403_is_a_warning_not_a_different_verdict(repo, gh, tmp_path, roster_file):
    gh.fail["create_comment"] = (403, "Resource not accessible by integration")
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head))
    assert r.returncode == 1 and "không thể bình luận" in r.stderr and "quyền đọc" in r.stderr
    assert gh.statuses[-1]["state"] == "failure"              # trạng thái vẫn được đặt


def test_status_403_does_not_break_a_passing_run(repo, gh, tmp_path, roster_file):
    gh.fail["status"] = (403, "Resource not accessible by integration")
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "feat: fine", author=B)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head))
    assert r.returncode == 0 and "không thể đặt trạng thái" in r.stderr


def test_missing_token_skips_api_with_note(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head), extra_env={"GITHUB_TOKEN": ""})
    assert r.returncode == 1 and "GITHUB_TOKEN" in r.stderr and gh.requests == []


# ---------------- sự kiện không hợp lệ ----------------
@pytest.mark.parametrize("kwargs", [
    {"raw": "{không phải json"},
    {"raw": "[]"},
    {"payload": {"pull_request": {"number": "12"}}},
    {"payload": {"pull_request": {"number": True, "base": {}, "head": {}}}},
    {"payload": {"pull_request": {"number": 1, "base": {"sha": "zz", "ref": "main"}, "head": {"sha": "a" * 40, "ref": "x"}}}},
    {"payload": {}},
    {"payload": {"ref": "refs/pull/1/merge", "after": "a" * 40}, "event": "push"},
    {"payload": {}, "event": "workflow_dispatch"},
])
def test_invalid_events_exit_2_with_clear_error(repo, gh, tmp_path, roster_file, kwargs):
    commit(repo, "chore: init", author=A)
    kwargs = {"payload": {}, **kwargs}
    r = run(repo, gh, tmp_path, roster_file, **kwargs)
    assert r.returncode == 2 and r.stderr.startswith("Lỗi")


def test_missing_event_path_env(repo, gh, tmp_path, roster_file):
    r = run_cli("ci", "--mode", "local", cwd=repo, env_extra={
        "GITHUB_EVENT_NAME": "push", "GITHUB_REPOSITORY": "org/repo", "GITHUB_EVENT_PATH": ""})
    assert r.returncode == 2


# ---------------- an toàn ----------------
def test_output_is_wrapped_in_stop_commands_and_user_text_cannot_inject(repo, gh, tmp_path, roster_file):
    base = commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    head = commit(repo, "::add-mask::hunter2 ::error::pwned", author=A)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(3, base, head), event="pull_request_target",
            mode="local", extra_env={"GITHUB_ACTIONS": "true"})
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    assert lines[0].startswith("::stop-commands::")
    token = lines[0].split("::stop-commands::")[1]
    assert len(token) == 32 and lines[-1] == f"::{token}::"
    assert not any(l.lstrip().startswith("::") for l in lines[1:-1])     # không dòng nào ở giữa bắt đầu bằng ::


def test_secret_key_never_appears_in_any_output(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    r = run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head))
    everything = json.dumps([r.stdout, r.stderr, (tmp_path / "summary.md").read_text(encoding="utf-8"),
                             gh.comments, gh.statuses])
    assert TEST_KEY not in everything
    for row in FAKE_ROWS:                                       # roster không lộ thông tin thành viên khác
        assert row["name"] not in everything


def test_cross_group_message_does_not_reveal_other_group(repo, gh, tmp_path, roster_file):
    base, head = failing_pr(repo)
    run(repo, gh, tmp_path, roster_file, pr_payload(12, base, head))
    assert "G02" not in gh.bot_comments(12)[0]["body"]


# ---------------- đơn vị: đọc sự kiện & giới hạn ----------------
def make_env(tmp_path, name, payload):
    ev = tmp_path / "e.json"
    ev.write_text(json.dumps(payload), encoding="utf-8")
    return {"GITHUB_EVENT_NAME": name, "GITHUB_EVENT_PATH": str(ev), "GITHUB_REPOSITORY": "org/repo"}


def test_load_context_pr_and_fork_detection(tmp_path):
    ctx = ci.load_context(make_env(tmp_path, "pull_request_target", pr_payload(5, "a" * 40, "b" * 40, fork=True)))
    assert (ctx.pr_number, ctx.is_fork, ctx.branch, ctx.base_branch, ctx.is_pr) == (5, True, "feature/x", "main", True)
    ctx = ci.load_context(make_env(tmp_path, "pull_request", pr_payload(5, "a" * 40, "b" * 40)))
    assert ctx.is_fork is False


def test_load_context_deleted_fork_repo_counts_as_fork(tmp_path):
    p = pr_payload(5, "a" * 40, "b" * 40)
    p["pull_request"]["head"]["repo"] = None                     # fork đã bị xóa
    assert ci.load_context(make_env(tmp_path, "pull_request_target", p)).is_fork is True


def test_load_context_push_variants(tmp_path):
    c = ci.load_context(make_env(tmp_path, "push", push_payload("refs/heads/feature/x", ZERO, "c" * 40)))
    assert c.base_sha is None and c.branch == "feature/x" and not c.is_pr
    assert ci.load_context(make_env(tmp_path, "push", push_payload("refs/tags/v1", ZERO, "c" * 40))).skip_reason


def test_default_branch_from_event_is_validated(tmp_path):
    p = push_payload("refs/heads/x", ZERO, "c" * 40)
    p["repository"]["default_branch"] = "evil; rm -rf /"
    assert ci.load_context(make_env(tmp_path, "push", p)).default_branch == "main"


def test_commit_count_is_capped(tmp_path, monkeypatch):
    fake = [CommitInfo(f"{i:040x}", "n", A, "n", A, "feat: x", ("p",)) for i in range(600)]
    monkeypatch.setattr(ci, "read_commits", lambda *a, **k: fake)
    monkeypatch.setattr(ci, "run_git", lambda *a, **k: "")
    monkeypatch.setattr(ci, "range_args", lambda *a, **k: ["HEAD"])
    ctx = ci.CiContext("push", "org/repo", "feature/x", "main", "main", "a" * 40)
    results, _, notes = ci.evaluate(ctx, "local", "x", {}, tmp_path)
    assert len(results) == ci.MAX_COMMITS and results[-1].commit.sha == fake[-1].sha
    assert any("500" in n for n in notes)


@pytest.mark.parametrize("repo", ["", "no-slash", "a/b/c", "../../etc", "org/re po", "org/repo; id"])
def test_invalid_repository_env_is_rejected(tmp_path, repo):
    env = make_env(tmp_path, "push", push_payload("refs/heads/x", ZERO, "c" * 40))
    env["GITHUB_REPOSITORY"] = repo
    with pytest.raises(ci.CiError):
        ci.load_context(env)
