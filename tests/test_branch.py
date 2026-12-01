import pytest

from repo_guard.checks.branch import (check_branch_name, check_direct_push, short_ref,
                                      suggest_branch_name)


@pytest.mark.parametrize("name", [
    "feature/login", "bugfix/null-pointer", "hotfix/crash1", "docs/readme",
    "refactor/user_service", "test/unit-2.0", "feature/g01-2400000000001-login",
    "main", "master",
])
def test_valid_names(name, cfg):
    assert check_branch_name(name, cfg) == []


@pytest.mark.parametrize("name", [
    "feature/Đăng nhập", "feature/dang nhap", "feature/Login", "Feature/login", "login",
    "feat/login", "feature/", "feature/ab~c", "feature/a:b", "feature//x", "release/1.0",
    "feature/đăng-nhập",
])
def test_invalid_names(name, cfg):
    vs = check_branch_name(name, cfg)
    assert [v.code for v in vs] == ["BRANCH_NAME"]
    assert vs[0].fix and "git branch -m" in vs[0].example


@pytest.mark.parametrize("name", ["feature/a..b", "feature/x.lock", "feature/x."])
def test_git_ref_rules(name, cfg):
    assert [v.code for v in check_branch_name(name, cfg)] == ["BRANCH_GIT_RULE"]


@pytest.mark.parametrize("name", ["", "   ", None])
def test_empty_name(name, cfg):
    assert [v.code for v in check_branch_name(name, cfg)] == ["BRANCH_EMPTY"]


def test_reasons_are_specific(cfg):
    cause = check_branch_name("feature/dang nhap", cfg)[0].cause
    assert "khoảng trắng" in cause
    cause = check_branch_name("feature/đăng", cfg)[0].cause
    assert "dấu" in cause
    cause = check_branch_name("login", cfg)[0].cause
    assert "tiền tố" in cause


def test_suggestions_are_themselves_valid(cfg):
    for bad in ["feature/Đăng nhập", "Đăng nhập", "Login Page", "fix/Lỗi Đăng Nhập", "bugfix/a b", "x"]:
        suggestion = suggest_branch_name(bad, cfg)
        assert check_branch_name(suggestion, cfg) == [], (bad, suggestion)
    assert suggest_branch_name("feature/Đăng nhập", cfg) == "feature/dang-nhap"


def test_direct_push(cfg):
    assert [v.code for v in check_direct_push("main", cfg)] == ["PUSH_DIRECT_MAIN"]
    assert check_direct_push("master", cfg)
    assert check_direct_push("feature/x", cfg) == []


def test_short_ref():
    assert short_ref("refs/heads/feature/x") == "feature/x"
    assert short_ref("main") == "main"
