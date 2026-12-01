import json

import pytest

from repo_guard.checker import check_commit, check_commits, summarize
from repo_guard.config import Config, ConfigError, load_config
from conftest import A, B, make_commit


def test_good_commit_passes(cfg):
    r = check_commit(make_commit(A, message="feat: add x"), cfg)
    assert r.passed and not r.violations and not r.skipped


def test_violations_carry_short_sha(cfg):
    r = check_commit(make_commit("x@gmail.com", message="update", sha="abcdef1234" + "0" * 30), cfg)
    assert not r.passed and {v.commit for v in r.violations} == {"abcdef1"}
    assert {"ID_EMAIL_FORMAT", "MSG_FORMAT"} <= {v.code for v in r.violations}


def test_merge_commits_skipped_by_default(cfg):
    r = check_commit(make_commit("x@gmail.com", message="Merge branch 'a' into main", parents=("p1", "p2")), cfg)
    assert r.skipped and r.passed
    cfg.skip_merge_commits = False
    assert not check_commit(make_commit("x@gmail.com", message="Merge branch 'a'", parents=("p1", "p2")), cfg).passed


def test_instructor_commits_exempt(cfg):
    cfg.exempt_author_emails = ["Giang.Vien@Example.edu"]
    r = check_commit(make_commit("giang.vien@example.edu", message="starter code"), cfg)
    assert r.skipped


def test_summary_counts_warning_separately(cfg):
    results = check_commits([
        make_commit(A, message="feat: ok", sha="1" * 40),
        make_commit(A, committer=B, message="fix: ok", sha="2" * 40),       # chỉ cảnh báo
        make_commit(A, message="bad", sha="3" * 40),                          # lỗi
        make_commit(A, message="x", parents=("p", "q"), sha="4" * 40),        # merge
    ], cfg)
    s = summarize(results)
    assert (s["total"], s["checked"], s["skipped"], s["valid"], s["invalid"]) == (4, 3, 1, 2, 1)
    assert s["errors"] == 1 and s["warnings"] == 1 and s["passed"] is False


def test_warnings_alone_do_not_fail(cfg):
    results = check_commits([make_commit(A, committer=B)], cfg)
    assert summarize(results)["passed"] is True


# ---- config ----
def test_default_config_values():
    c = Config().validate()
    assert c.max_subject_length == 72 and "feat" in c.commit_types and "main" in c.protected_branches


def test_load_config_missing_file_gives_defaults(tmp_path):
    assert load_config(tmp_path / "nope.json").max_subject_length == 72


def test_load_config_override(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"max_subject_length": 50, "exempt_author_emails": ["t@x.vn"]}), encoding="utf-8")
    c = load_config(p)
    assert c.max_subject_length == 50 and c.exempt_author_emails == ["t@x.vn"]


@pytest.mark.parametrize("content", [
    "{bad json", "[]", json.dumps({"unknown_key": 1}), json.dumps({"email_regex": "("}),
    json.dumps({"max_subject_length": 3}), json.dumps({"commit_types": []}),
])
def test_load_config_rejects_bad_input(tmp_path, content):
    p = tmp_path / "c.json"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)
