"""Kiểm thử Git Hooks THẬT: cài hook vào repo Git thật rồi chạy git commit / git push."""
import os
import stat
import subprocess

import pytest

from repo_guard import hooks
from conftest import A, B, find_sh, git, git_env, run_cli

GH_TOKEN = "gh" + "p_" + "a" * 36


def gx(repo, *args, email=A, committer=None, extra=None):
    """Chạy git (không raise) với danh tính chỉ định; trả về CompletedProcess."""
    env = git_env({"GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_EMAIL": committer or email, **(extra or {})})
    return subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True,
                          text=True, encoding="utf-8")


def stage(repo, name, content="x\n", binary=False):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content if binary else content.encode("utf-8"))
    git(repo, "add", "-f", name)


def commits(repo):
    r = gx(repo, "rev-list", "--count", "HEAD")
    return int(r.stdout.strip()) if r.returncode == 0 else 0


@pytest.fixture
def hooked(repo):
    hooks.install(cwd=repo)
    return repo


# ---------------- cài đặt / gỡ ----------------
def test_install_creates_three_executable_lf_hooks(repo):
    hooks.install(cwd=repo)
    for n in hooks.HOOK_NAMES:
        f = repo / ".git" / "hooks" / n
        raw = f.read_bytes()
        assert raw.startswith(b"#!/bin/sh\n") and b"\r" not in raw
        assert hooks.MARKER.encode() in raw
        assert os.name == "nt" or f.stat().st_mode & stat.S_IXUSR
    assert set(hooks.status(repo).values()) == {"repo-guard"}


def test_install_is_idempotent(repo):
    hooks.install(cwd=repo)
    hooks.install(cwd=repo)
    assert set(hooks.status(repo).values()) == {"repo-guard"}


def test_does_not_overwrite_foreign_hook_without_force(repo):
    foreign = repo / ".git" / "hooks" / "pre-commit"
    foreign.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    with pytest.raises(hooks.HookError):
        hooks.install(cwd=repo)
    assert foreign.read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"
    assert not (repo / ".git" / "hooks" / "commit-msg").exists()  # không cài dở dang


def test_force_backs_up_and_uninstall_restores(repo):
    foreign = repo / ".git" / "hooks" / "pre-commit"
    foreign.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    hooks.install(cwd=repo, force=True)
    assert (repo / ".git" / "hooks" / "pre-commit.repo-guard-backup").exists()
    assert hooks.MARKER in foreign.read_text(encoding="utf-8")
    hooks.uninstall(cwd=repo)
    assert foreign.read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"
    assert not (repo / ".git" / "hooks" / "commit-msg").exists()


def test_uninstall_leaves_foreign_hooks_alone(repo):
    foreign = repo / ".git" / "hooks" / "pre-push"
    foreign.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    msgs = hooks.uninstall(cwd=repo)
    assert foreign.exists() and any("Bỏ qua pre-push" in m for m in msgs)


def test_respects_core_hooks_path(repo):
    git(repo, "config", "core.hooksPath", ".githooks")
    hooks.install(cwd=repo)
    assert (repo / ".githooks" / "pre-commit").exists()
    assert gx(repo, "commit", "--allow-empty", "-m", "bad message").returncode != 0


@pytest.mark.parametrize("py,parent", [
    ("/usr/bin/python3", "/home/me/repo-guard"),
    ("C:/Users/Nguyễn Văn A/AppData/python.exe", "C:/Users/Nguyễn Văn A/it's here/repo"),
    ("/tmp/with space/py", "/tmp/a\"b$c`d"),
])
@pytest.mark.skipif(find_sh() is None, reason="không tìm thấy sh (cần Git for Windows)")
def test_hook_script_is_valid_sh_for_awkward_paths(py, parent, tmp_path):
    f = tmp_path / "h"
    f.write_text(hooks.render_hook_script("pre-commit", py, parent), encoding="utf-8", newline="\n")
    assert subprocess.run([find_sh(), "-n", str(f)], capture_output=True).returncode == 0


def test_setup_status_uninstall_via_cli(repo):
    res = run_cli("setup", cwd=repo, env_extra={"GIT_AUTHOR_EMAIL": A})
    assert res.returncode == 0 and "Đã cài hook: pre-commit" in res.stdout
    assert "pre-push    repo-guard" in run_cli("status", cwd=repo).stdout
    assert run_cli("uninstall", cwd=repo).returncode == 0
    assert "chưa cài" in run_cli("status", cwd=repo).stdout


def test_setup_outside_repo_is_usage_error(tmp_path):
    res = run_cli("setup", cwd=tmp_path)
    assert res.returncode == 2 and "kho Git" in res.stderr


# ---------------- commit-msg ----------------
def test_valid_commit_passes(hooked):
    stage(hooked, "a.py")
    assert gx(hooked, "commit", "-q", "-m", "feat(core): add a").returncode == 0
    assert commits(hooked) == 1


@pytest.mark.parametrize("msg,code", [("update stuff", "MSG_FORMAT"), ("Feat: x", "MSG_BAD_TYPE"),
                                      ("feat: " + "a" * 70, "MSG_TOO_LONG"), ("feat:", "MSG_NO_DESCRIPTION")])
def test_bad_message_blocked_with_guidance(hooked, msg, code):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", msg)
    assert r.returncode != 0 and code in r.stderr
    assert "Cách khắc phục" in r.stderr and "git commit" in r.stderr
    assert commits(hooked) == 0


def test_editor_style_message_with_comments_is_accepted(hooked):
    stage(hooked, "a.py")
    msgfile = hooked / "msg.txt"
    msgfile.write_text("feat: from file\n\n# comment line\n", encoding="utf-8")
    assert gx(hooked, "commit", "-q", "-F", "msg.txt", "--cleanup=verbatim").returncode == 0


def test_merge_commit_message_is_not_blocked(hooked):
    stage(hooked, "a.py")
    gx(hooked, "commit", "-q", "-m", "chore: init")
    gx(hooked, "switch", "-q", "-c", "feature/x")
    stage(hooked, "b.py")
    gx(hooked, "commit", "-q", "-m", "feat: b")
    gx(hooked, "switch", "-q", "main")
    stage(hooked, "c.py")
    gx(hooked, "commit", "-q", "-m", "feat: c")
    r = gx(hooked, "merge", "--no-ff", "-m", "Merge branch 'feature/x'", "feature/x")
    assert r.returncode == 0, r.stderr


# ---------------- pre-commit: định danh ----------------
@pytest.mark.parametrize("email,code", [("someone@gmail.com", "ID_EMAIL_FORMAT"),
                                        ("1+me@users.noreply.github.com", "ID_NOREPLY")])
def test_bad_identity_blocked(hooked, email, code):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: x", email=email)
    assert r.returncode != 0 and code in r.stderr and "git config user.email" in r.stderr
    assert commits(hooked) == 0


def test_author_committer_mismatch_warns_but_allows(hooked):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: x", email=A, committer=B)
    assert r.returncode == 0 and "cảnh báo" in r.stderr and "ID_MISMATCH" in r.stderr
    assert commits(hooked) == 1


def test_instructor_exempt_from_identity_check(hooked):
    (hooked / ".repo-guard.json").write_text('{"exempt_author_emails": ["gv@example.edu"]}', encoding="utf-8")
    stage(hooked, "a.py")
    assert gx(hooked, "commit", "-q", "-m", "chore: starter", email="gv@example.edu").returncode == 0


# ---------------- pre-commit: file & bí mật ----------------
@pytest.mark.parametrize("name", [".env", "keys/server.pem", "roster.csv"])
def test_secret_files_blocked(hooked, name):
    stage(hooked, name, "something\n")
    r = gx(hooked, "commit", "-q", "-m", "chore: add")
    assert r.returncode != 0 and "FILE_SECRET" in r.stderr and "git rm --cached" in r.stderr
    assert commits(hooked) == 0


def test_env_example_allowed(hooked):
    stage(hooked, ".env.example", "REPO_GUARD_HMAC_KEY=\n")
    assert gx(hooked, "commit", "-q", "-m", "docs: add env example").returncode == 0


def test_forbidden_dir_and_binary_blocked(hooked):
    stage(hooked, "node_modules/x/index.js", "1\n")
    stage(hooked, "app.exe", b"MZ", binary=True)
    r = gx(hooked, "commit", "-q", "-m", "chore: add")
    assert r.returncode != 0 and r.stderr.count("FILE_FORBIDDEN") == 2


def test_secret_in_content_blocked_and_value_never_printed(hooked):
    stage(hooked, "src/cfg.py", f"import os\nTOKEN_X = '{GH_TOKEN}'\n")
    r = gx(hooked, "commit", "-q", "-m", "feat: cfg")
    assert r.returncode != 0 and "SECRET_IN_CONTENT" in r.stderr and "src/cfg.py:2" in r.stderr
    assert GH_TOKEN not in r.stderr and GH_TOKEN not in r.stdout


def test_only_added_lines_are_scanned(hooked):
    """Chỉ dòng mới thêm bị quét: sửa file cũ không bị 'tính lại' các dòng không đổi."""
    stage(hooked, "src/cfg.py", f"# repo-guard: allow-secret\nT = '{GH_TOKEN}'  # repo-guard: allow-secret\n")
    assert gx(hooked, "commit", "-q", "-m", "feat: cfg").returncode == 0
    stage(hooked, "src/cfg.py", f"# repo-guard: allow-secret\nT = '{GH_TOKEN}'  # repo-guard: allow-secret\nx = 1\n")
    assert gx(hooked, "commit", "-q", "-m", "feat: more").returncode == 0


def test_large_file_blocked_without_scanning_content(hooked):
    stage(hooked, "big.txt", "x\n" * 3_000_000)   # ~6 MB văn bản
    r = gx(hooked, "commit", "-q", "-m", "chore: big")
    assert r.returncode != 0 and "FILE_TOO_LARGE" in r.stderr


def test_unicode_and_spaces_in_paths(hooked):
    stage(hooked, "tài liệu/báo cáo cuối kỳ.md", "# ok\n")
    assert gx(hooked, "commit", "-q", "-m", "docs: report").returncode == 0
    stage(hooked, "thư mục/.env", "a\n")
    r = gx(hooked, "commit", "-q", "-m", "chore: env")
    assert r.returncode != 0 and "thư mục/.env" in r.stderr


def test_multiple_problems_reported_together(hooked):
    stage(hooked, ".env", "a\n")
    stage(hooked, "src/a.py", f"k = '{GH_TOKEN}'\n")
    r = gx(hooked, "commit", "-q", "-m", "update", email="x@gmail.com")
    assert r.returncode != 0
    assert all(c in r.stderr for c in ("ID_EMAIL_FORMAT", "FILE_SECRET", "SECRET_IN_CONTENT"))


# ---------------- pre-push ----------------
@pytest.fixture
def pushable(hooked, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True, env=git_env())
    git(hooked, "remote", "add", "origin", str(remote))
    stage(hooked, "a.py")
    assert gx(hooked, "commit", "-q", "-m", "chore: init").returncode == 0
    return hooked, remote


def remote_branches(remote):
    return set(subprocess.run(["git", "branch", "--format=%(refname:short)"], cwd=remote, env=git_env(),
                              capture_output=True, text=True).stdout.split())


def test_direct_push_to_main_blocked(pushable):
    repo, remote = pushable
    r = gx(repo, "push", "origin", "main")
    assert r.returncode != 0 and "PUSH_DIRECT_MAIN" in r.stderr and "git switch -c feature/" in r.stderr
    assert remote_branches(remote) == set()


def test_push_of_other_local_branch_into_main_blocked(pushable):
    repo, remote = pushable
    gx(repo, "switch", "-q", "-c", "feature/x")
    assert gx(repo, "push", "origin", "feature/x:main").returncode != 0
    assert remote_branches(remote) == set()


def test_valid_feature_branch_push_allowed(pushable):
    repo, remote = pushable
    assert gx(repo, "push", "origin", "HEAD:refs/heads/feature/login").returncode == 0
    assert remote_branches(remote) == {"feature/login"}


@pytest.mark.parametrize("target", ["login", "Feature/Login", "release/1.0", "feature/a..b"])
def test_invalid_branch_name_push_blocked(pushable, target):
    repo, remote = pushable
    r = gx(repo, "push", "origin", f"HEAD:refs/heads/{target}")
    assert r.returncode != 0
    assert remote_branches(remote) == set()


def test_bad_branch_name_gives_rename_hint(pushable):
    repo, _ = pushable
    gx(repo, "switch", "-q", "-c", "Login")
    r = gx(repo, "push", "origin", "Login")
    assert "BRANCH_NAME" in r.stderr and "git branch -m login" in r.stderr.replace("feature/", "")


def test_delete_branch_and_tag_push_allowed(pushable):
    repo, remote = pushable
    gx(repo, "push", "origin", "HEAD:refs/heads/feature/tmp")
    assert gx(repo, "push", "origin", "--delete", "feature/tmp").returncode == 0
    gx(repo, "tag", "v1")
    assert gx(repo, "push", "origin", "v1").returncode == 0


def test_no_verify_bypasses_local_hook(pushable):
    """Ghi nhận giới hạn: hook cục bộ có thể bị bỏ qua; GitHub Actions/Rulesets mới là lớp cuối."""
    repo, remote = pushable
    assert gx(repo, "push", "--no-verify", "origin", "main").returncode == 0
    assert remote_branches(remote) == {"main"}


# ---------------- độ bền khi công cụ gặp sự cố ----------------
def test_missing_python_fails_open_with_warning(hooked):
    hook = hooked / ".git" / "hooks" / "commit-msg"
    text = hook.read_text(encoding="utf-8")
    first = [l for l in text.split("\n") if l.startswith("PY=")][0]
    hook.write_text(text.replace(first, "PY=/nonexistent/python"), encoding="utf-8", newline="\n")
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "update stuff")
    assert r.returncode == 0 and "khong tim thay Python" in r.stderr


def test_missing_module_fails_open_with_warning(hooked):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "update stuff", extra={"PYTHONPATH": ""})
    # hook nhúng sẵn đường dẫn gói nên vẫn chạy được: bị chặn đúng quy tắc
    assert r.returncode != 0 and "MSG_FORMAT" in r.stderr
    hook = hooked / ".git" / "hooks" / "commit-msg"
    broken = hooks.render_hook_script("commit-msg", hook.read_text().split("PY=")[1].split("\n")[0].strip("'"),
                                      "/nonexistent/dir")
    hook.write_text(broken, encoding="utf-8", newline="\n")
    r = gx(hooked, "commit", "-q", "-m", "update stuff", extra={"PYTHONPATH": ""})
    assert r.returncode == 0 and "khong tai duoc cong cu" in r.stderr


def test_internal_error_fails_open(repo, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("hỏng giả lập")
    monkeypatch.setattr(hooks, "run_pre_commit", boom)
    assert hooks.run_hook("pre-commit", [], cwd=repo) == 0
    assert "lỗi nội bộ" in capsys.readouterr().err


def test_broken_config_blocks_with_clear_message(hooked):
    (hooked / ".repo-guard.json").write_text("{bad json", encoding="utf-8")
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: x")
    assert r.returncode != 0 and "file cấu hình hỏng" in r.stderr


def test_custom_config_is_honoured_by_hooks(hooked):
    (hooked / ".repo-guard.json").write_text('{"max_subject_length": 20}', encoding="utf-8")
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: " + "a" * 20)
    assert r.returncode != 0 and "MSG_TOO_LONG" in r.stderr


def test_unknown_hook_name(capsys):
    assert hooks.run_hook("post-merge", []) == 2


def test_can_delete_remote_branch_with_bad_name(pushable):
    """Nhánh sai tên tạo từ trước (bỏ qua hook) vẫn phải xóa được qua hook."""
    repo, remote = pushable
    assert gx(repo, "push", "--no-verify", "origin", "HEAD:refs/heads/BadName").returncode == 0
    assert "BadName" in remote_branches(remote)
    assert gx(repo, "push", "origin", "--delete", "BadName").returncode == 0
    assert "BadName" not in remote_branches(remote)


# ---------------- hiệu năng: số lần gọi git ----------------
@pytest.fixture
def git_calls(monkeypatch):
    """Đếm các lần gọi run_git (nối tiếp) và run_git_parallel (một đợt) trong gitlog."""
    from repo_guard import gitlog
    calls = {"serial": 0, "parallel": 0}
    real_serial, real_parallel = gitlog.run_git, gitlog.run_git_parallel

    def serial(*a, **k):
        calls["serial"] += 1
        return real_serial(*a, **k)

    def parallel(*a, **k):
        calls["parallel"] += 1
        return real_parallel(*a, **k)
    monkeypatch.setattr(gitlog, "run_git", serial)
    monkeypatch.setattr(hooks, "run_git_parallel", parallel)
    return calls


def test_valid_commit_msg_needs_no_git_call(repo, cfg, git_calls, monkeypatch):
    monkeypatch.setattr(hooks, "is_merging", lambda *a, **k: (_ for _ in ()).throw(AssertionError("không được gọi")))
    f = repo / "m.txt"
    f.write_text("feat: ok\n", encoding="utf-8")
    assert hooks.run_commit_msg(cfg, str(f), repo) == 0
    assert git_calls == {"serial": 0, "parallel": 0}


def test_invalid_commit_msg_checks_merge_state_only_then(repo, cfg, monkeypatch):
    seen = []
    monkeypatch.setattr(hooks, "is_merging", lambda *a, **k: seen.append(1) or True)
    f = repo / "m.txt"
    f.write_text("Merge branch 'x'\n", encoding="utf-8")
    assert hooks.run_commit_msg(cfg, str(f), repo) == 0 and seen == [1]


def test_pre_push_needs_no_git_and_no_repo(tmp_path, capsys):
    line = "refs/heads/main " + "a" * 40 + " refs/heads/main " + "b" * 40 + "\n"
    assert hooks.run_hook("pre-push", ["origin", "u"], cwd=tmp_path, stdin_text=line) == 1
    assert "PUSH_DIRECT_MAIN" in capsys.readouterr().err


def test_pre_commit_uses_one_parallel_wave_plus_two_serial_calls(hooked, cfg, git_calls):
    stage(hooked, "a.py")
    assert gx(hooked, "add", "-A").returncode == 0
    from repo_guard.hooks import run_pre_commit
    os.environ.update({"GIT_AUTHOR_EMAIL": A, "GIT_COMMITTER_EMAIL": A,
                       "GIT_AUTHOR_NAME": "T", "GIT_COMMITTER_NAME": "T",
                       "GIT_CONFIG_GLOBAL": os.devnull})
    try:
        assert run_pre_commit(cfg, hooked) == 0
    finally:
        for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_CONFIG_GLOBAL"):
            os.environ.pop(k, None)
    assert git_calls == {"serial": 2, "parallel": 1}   # sizes + diff nối tiếp, phần còn lại song song


def test_pre_commit_with_nothing_staged_skips_content_calls(hooked, cfg, git_calls, monkeypatch):
    for k, v in {"GIT_AUTHOR_EMAIL": A, "GIT_COMMITTER_EMAIL": A, "GIT_AUTHOR_NAME": "T",
                 "GIT_COMMITTER_NAME": "T", "GIT_CONFIG_GLOBAL": os.devnull}.items():
        monkeypatch.setenv(k, v)
    assert hooks.run_pre_commit(cfg, hooked) == 0
    assert git_calls == {"serial": 0, "parallel": 1}


def test_hook_script_calls_run_hook_directly_without_argparse():
    script = hooks.render_hook_script("pre-commit", "/usr/bin/python3", "/x")
    assert "from repo_guard.hooks import run_hook" in script and "argparse" not in script


# ---------------- Author và Committer không bị nhầm vai (hook đọc hai danh tính song song) ----------------
def test_bad_author_with_good_committer_is_blocked_as_author(hooked):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: x", email="bad@gmail.com", committer=A)
    assert r.returncode != 0 and "Email Author không đúng" in r.stderr


def test_good_author_with_bad_committer_only_warns(hooked):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "feat: x", email=A, committer="bad@gmail.com")
    assert r.returncode == 0 and "ID_MISMATCH" in r.stderr


# ---------------- hoàn tất merge có xung đột ----------------
def test_conflict_merge_completion_is_not_blocked_by_inherited_content(hooked):
    """Khi hoàn tất merge, diff chứa cả nội dung của người khác; không được quét lại và chặn oan."""
    stage(hooked, "shared.py", "base\n")
    assert gx(hooked, "commit", "-q", "-m", "chore: base").returncode == 0
    gx(hooked, "switch", "-q", "-c", "feature/x")
    stage(hooked, "shared.py", f"TOKEN_X = '{GH_TOKEN}'\n")
    assert gx(hooked, "commit", "-q", "--no-verify", "-m", "feat: from teammate").returncode == 0
    gx(hooked, "switch", "-q", "main")
    stage(hooked, "shared.py", "different\n")
    assert gx(hooked, "commit", "-q", "-m", "feat: mine").returncode == 0
    assert gx(hooked, "merge", "feature/x").returncode != 0            # xung đột
    gx(hooked, "checkout", "--theirs", "shared.py")
    gx(hooked, "add", "shared.py")
    r = gx(hooked, "commit", "--no-edit")
    assert r.returncode == 0, r.stderr
    assert gx(hooked, "rev-parse", "HEAD^2").returncode == 0           # đúng là commit merge


# ---------------- Windows: bảng mã console/pipe không phải UTF-8 ----------------
# Python trên Windows dùng bảng mã ANSI (cp1252) khi stdin/stdout/stderr bị chuyển hướng.
# PYTHONIOENCODING=cp1252 tái hiện đúng tình huống đó trên mọi hệ điều hành.
CP1252 = {"PYTHONIOENCODING": "cp1252"}


def test_hook_messages_are_valid_utf8_even_with_ansi_locale(hooked):
    stage(hooked, "a.py")
    r = gx(hooked, "commit", "-q", "-m", "update stuff", extra=CP1252)
    assert r.returncode != 0
    assert "Nguyên nhân" in r.stderr and "Cách khắc phục" in r.stderr


def test_unicode_branch_name_push_is_blocked_not_silently_allowed(pushable):
    """Tên nhánh có 'ề' (UTF-8: E1 BB 81) chứa byte 0x81 - không giải mã được bằng cp1252.
    Nếu stdin của pre-push không được ép UTF-8, hook lỗi nội bộ rồi cho phép push (fail-open)."""
    repo, remote = pushable
    r = gx(repo, "push", "origin", "HEAD:refs/heads/feature/đề-tài", extra=CP1252)
    assert r.returncode != 0 and "BRANCH_NAME" in r.stderr
    assert "feature/de-tai" in r.stderr           # gợi ý bỏ dấu, hiển thị đúng tên gốc
    assert remote_branches(remote) == set()
