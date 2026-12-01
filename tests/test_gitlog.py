import pytest

from repo_guard import gitlog
from conftest import A, B, commit, git, git_env


def test_read_commits_in_chronological_order_with_fields(repo):
    c1 = commit(repo, "feat: first", author=A)
    c2 = commit(repo, "fix: second\n\nbody line 1\nbody line 2", author=A, committer=B)
    got = gitlog.read_commits(["HEAD"], cwd=repo)
    assert [c.sha for c in got] == [c1, c2]
    assert got[1].author_email == A and got[1].committer_email == B
    assert got[1].subject == "fix: second"
    assert "body line 2" in got[1].message and got[1].parents == (c1,)
    assert got[0].parents == () and got[0].date.startswith("20")


def test_unicode_message_roundtrip(repo):
    commit(repo, "feat: thêm chức năng đăng nhập")
    assert gitlog.read_commits(["HEAD"], cwd=repo)[0].subject == "feat: thêm chức năng đăng nhập"


def test_base_head_range_only_returns_new_commits(repo):
    base = commit(repo, "feat: one")
    commit(repo, "feat: two")
    head = commit(repo, "feat: three")
    got = gitlog.read_commits(gitlog.range_args(base, head, cwd=repo), cwd=repo)
    assert [c.subject for c in got] == ["feat: two", "feat: three"]


def test_new_branch_push_uses_default_branch_as_base(repo):
    commit(repo, "chore: init on main")
    git(repo, "switch", "-q", "-c", "feature/x")
    commit(repo, "feat: on branch 1")
    head = commit(repo, "feat: on branch 2")
    for zero in (gitlog.ZERO_SHA, None, ""):
        got = gitlog.read_commits(gitlog.range_args(zero, head, "main", cwd=repo), cwd=repo)
        assert [c.subject for c in got] == ["feat: on branch 1", "feat: on branch 2"]


def test_fallback_when_no_default_branch(repo):
    git(repo, "switch", "-q", "-c", "other")
    commit(repo, "feat: a")
    head = commit(repo, "feat: b")
    got = gitlog.read_commits(gitlog.range_args(None, head, "main", cwd=repo), cwd=repo)
    assert len(got) == 2


def test_merge_commit_detected(repo):
    commit(repo, "chore: init")
    git(repo, "switch", "-q", "-c", "feature/x")
    commit(repo, "feat: x", filename="on_branch.txt")
    git(repo, "switch", "-q", "main")
    commit(repo, "feat: y", filename="on_main.txt")
    env = git_env({"GIT_AUTHOR_EMAIL": A, "GIT_COMMITTER_EMAIL": A})
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'feature/x'", "feature/x", env=env)
    merge = gitlog.read_commits(["HEAD", "--max-count=1"], cwd=repo)[0]
    assert merge.is_merge and len(merge.parents) == 2


@pytest.mark.parametrize("bad", ["--output=/tmp/x", "-n1", "a b", "a;rm -rf", ""])
def test_unsafe_refs_rejected(bad, repo):
    commit(repo, "feat: a")
    with pytest.raises(gitlog.GitError):
        gitlog.range_args(bad, "HEAD", cwd=repo) if bad else gitlog.range_args("HEAD", bad, cwd=repo)
    with pytest.raises(gitlog.GitError):
        gitlog.range_args("HEAD", bad or "-x", cwd=repo)


def test_unknown_revision_raises_git_error(repo):
    commit(repo, "feat: a")
    with pytest.raises(gitlog.GitError):
        gitlog.read_commits(["deadbeef" * 5 + ".." + "HEAD"], cwd=repo)


def test_current_branch_and_detached(repo):
    sha = commit(repo, "feat: a")
    assert gitlog.current_branch(repo) == "main"
    git(repo, "checkout", "-q", "--detach", sha)
    assert gitlog.current_branch(repo) == ""


def test_get_ident_uses_env_and_handles_unset(repo, monkeypatch):
    for k, v in git_env({"GIT_AUTHOR_EMAIL": A}).items():
        monkeypatch.setenv(k, v)
    assert gitlog.get_ident("AUTHOR", repo) == ("Test", A)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL")
    monkeypatch.delenv("GIT_AUTHOR_NAME")
    git(repo, "config", "user.useConfigOnly", "true")
    assert gitlog.get_ident("AUTHOR", repo) == ("", "")
    with pytest.raises(gitlog.GitError):
        gitlog.get_ident("BOGUS", repo)


def test_not_a_repo_raises(tmp_path):
    with pytest.raises(gitlog.GitError):
        gitlog.read_commits(["HEAD"], cwd=tmp_path)


def test_staged_diff_exclude_skips_listed_files_only(repo):
    from conftest import git as _git
    (repo / "big file.txt").write_text("BIG\n" * 5, encoding="utf-8")
    (repo / "tài liệu.txt").write_text("VIETNAMESE\n", encoding="utf-8")
    (repo / "small.txt").write_text("SMALL\n", encoding="utf-8")
    _git(repo, "add", "-A")
    full = gitlog.staged_diff(repo)
    assert "BIG" in full and "SMALL" in full and "VIETNAMESE" in full
    part = gitlog.staged_diff(repo, exclude=["big file.txt", "tài liệu.txt"])
    assert "BIG" not in part and "VIETNAMESE" not in part and "SMALL" in part


def test_run_git_parallel_keeps_order_and_reports_failures(repo):
    commit(repo, "feat: a")
    res = gitlog.run_git_parallel([["rev-parse", "--abbrev-ref", "HEAD"], ["rev-parse", "no-such-ref-xyz"],
                                   ["log", "-1", "--format=%s"]], cwd=repo)
    assert [r[0] == 0 for r in res] == [True, False, True]
    assert res[0][1].strip() == "main" and res[2][1].strip() == "feat: a"


def test_run_git_parallel_empty_and_unicode(repo):
    assert gitlog.run_git_parallel([], cwd=repo) == []
    commit(repo, "feat: thêm đăng nhập")
    assert gitlog.run_git_parallel([["log", "-1", "--format=%s"]], cwd=repo)[0][1].strip() == "feat: thêm đăng nhập"


def test_parse_ident():
    assert gitlog.parse_ident("Nguyen Van A <a@x.vn> 1700000000 +0700\n") == ("Nguyen Van A", "a@x.vn")
    assert gitlog.parse_ident("garbage") == ("", "")
