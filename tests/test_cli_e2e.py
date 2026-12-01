"""Kiểm thử tích hợp qua CLI thật: roster build -> repo Git thật -> check-range với HMAC."""
import json

import pytest

from conftest import A, B, C_OTHER_GROUP, FAKE_ROWS, TEST_KEY, commit, run_cli

KEYENV = {"REPO_GUARD_HMAC_KEY": TEST_KEY}


@pytest.fixture
def built(tmp_path):
    csv_path = tmp_path / "roster.csv"
    lines = ["mssv,name,email,group_id"] + [
        f'{r["mssv"]},{r["name"]},{r["email"]},{r["group_id"]}' for r in FAKE_ROWS]
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out, mapping = tmp_path / "roster.hmac.json", tmp_path / "mapping.private.csv"
    res = run_cli("roster", "build", "--csv", str(csv_path), "--out", str(out),
                  "--mapping", str(mapping), cwd=tmp_path, env_extra=KEYENV)
    assert res.returncode == 0, res.stderr
    return out, mapping


def test_roster_build_outputs(built):
    out, mapping = built
    text = out.read_text(encoding="utf-8")
    assert "student.tdmu.edu.vn" not in text and "Sinh Vien" not in text   # không có PII thô
    assert "2400000000001" in mapping.read_text(encoding="utf-8")          # bảng ngoại tuyến thì có


def test_roster_build_requires_key(tmp_path):
    (tmp_path / "r.csv").write_text("mssv,name,email,group_id\n1,A,a@x.vn,G1\n", encoding="utf-8")
    res = run_cli("roster", "build", "--csv", "r.csv", cwd=tmp_path, env_extra={"REPO_GUARD_HMAC_KEY": ""})
    assert res.returncode == 2 and "REPO_GUARD_HMAC_KEY" in res.stderr


def test_keygen_prints_256_bit_key(tmp_path):
    res = run_cli("roster", "keygen", cwd=tmp_path)
    assert res.returncode == 0 and len(res.stdout.strip()) == 64


def test_check_range_passes_on_clean_history(repo, built):
    roster, _ = built
    base = commit(repo, "chore: init", author=A)
    commit(repo, "feat(auth): add login", author=A)
    head = commit(repo, "fix: handle null", author=B)
    res = run_cli("check-range", "--base", base, "--head", head, "--roster", str(roster),
                  "--group", "G01", cwd=repo, env_extra=KEYENV)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASSED" in res.stdout


def test_check_range_detects_each_violation_type(repo, built):
    roster, _ = built
    base = commit(repo, "chore: init", author=A)
    commit(repo, "feat: good commit", author=A)
    commit(repo, "feat: from other group", author=C_OTHER_GROUP)
    commit(repo, "feat: unlisted", author="2499999999999@student.tdmu.edu.vn")
    commit(repo, "update stuff", author=B)
    commit(repo, "feat: private email", author="12+x@users.noreply.github.com")
    commit(repo, "feat: pair programming", author=A, committer=B)
    head = commit(repo, "Feat: " + "a" * 80, author=A)
    res = run_cli("check-range", "--base", base, "--head", head, "--roster", str(roster),
                  "--group", "G01", "--format", "json", cwd=repo, env_extra=KEYENV)
    assert res.returncode == 1
    data = json.loads(res.stdout)
    found = {v["code"] for c in data["commits"] for v in c["violations"]}
    assert {"ID_CROSS_GROUP", "ID_UNLISTED", "MSG_FORMAT", "ID_NOREPLY", "ID_MISMATCH",
            "MSG_BAD_TYPE", "MSG_TOO_LONG"} <= found
    s = data["summary"]
    assert s["checked"] == 7 and s["valid"] == 2 and s["invalid"] == 5 and s["warnings"] == 1
    # commit tốt không bị báo lỗi
    good = next(c for c in data["commits"] if c["subject"] == "feat: good commit")
    assert good["passed"] and good["violations"] == []


def test_wrong_key_flags_everyone_unlisted(repo, built):
    roster, _ = built
    base = commit(repo, "chore: init", author=A)
    head = commit(repo, "feat: x", author=A)
    res = run_cli("check-range", "--base", base, "--head", head, "--roster", str(roster),
                  "--group", "G01", cwd=repo, env_extra={"REPO_GUARD_HMAC_KEY": "z" * 40})
    assert res.returncode == 1 and "ID_UNLISTED" in res.stdout


def test_missing_key_is_usage_error_not_silent_pass(repo, built):
    roster, _ = built
    commit(repo, "feat: x", author=A)
    res = run_cli("check-range", "--head", "HEAD", "--roster", str(roster), cwd=repo,
                  env_extra={"REPO_GUARD_HMAC_KEY": ""})
    assert res.returncode == 2 and "REPO_GUARD_HMAC_KEY" in res.stderr


def test_local_mode_without_roster(repo):
    base = commit(repo, "chore: init", author=A)
    head = commit(repo, "feat: x", author="someone@gmail.com")
    res = run_cli("check-range", "--base", base, "--head", head, cwd=repo)
    assert res.returncode == 1 and "ID_EMAIL_FORMAT" in res.stdout


def test_env_vars_base_head_and_group(repo, built):
    roster, _ = built
    base = commit(repo, "chore: init", author=A)
    head = commit(repo, "feat: x", author=C_OTHER_GROUP)
    res = run_cli("check-range", "--roster", str(roster), cwd=repo,
                  env_extra={**KEYENV, "BASE_SHA": base, "HEAD_SHA": head, "ASSIGNED_GROUP_ID": "G01"})
    assert res.returncode == 1 and "ID_CROSS_GROUP" in res.stdout


def test_text_output_contains_cause_fix_and_example(repo):
    base = commit(repo, "chore: init", author=A)
    head = commit(repo, "fix bug", author=A)
    out = run_cli("check-range", "--base", base, "--head", head, cwd=repo).stdout
    assert "Nguyên nhân:" in out and "Cách khắc phục:" in out and "git commit --amend" in out
    assert "FAILED" in out


def test_check_message_and_branch_commands(tmp_path):
    f = tmp_path / "msg.txt"
    f.write_text("feat: ok\n\n# comment\n", encoding="utf-8")
    assert run_cli("check-message", str(f), "--strip-comments", cwd=tmp_path).returncode == 0
    f.write_text("update\n", encoding="utf-8")
    bad = run_cli("check-message", str(f), cwd=tmp_path)
    assert bad.returncode == 1 and "MSG_FORMAT" in bad.stdout
    assert run_cli("check-message", str(tmp_path / "none.txt"), cwd=tmp_path).returncode == 2
    assert run_cli("check-branch", "feature/login", cwd=tmp_path).returncode == 0
    assert run_cli("check-branch", "Đăng nhập", cwd=tmp_path).returncode == 1


def test_not_a_git_repo_is_usage_error(tmp_path):
    res = run_cli("check-range", "--head", "HEAD", cwd=tmp_path)
    assert res.returncode == 2 and "Lỗi" in res.stderr


def test_cli_output_is_utf8_even_with_ansi_locale(tmp_path):
    res = run_cli("check-branch", "Đăng nhập", cwd=tmp_path, env_extra={"PYTHONIOENCODING": "cp1252"})
    assert res.returncode == 1 and "Nguyên nhân" in res.stdout
