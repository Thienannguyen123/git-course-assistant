import json
import os

import pytest

from fake_github import FakeGitHub, api_commit, api_pull
from repo_guard import collect
from repo_guard.github_api import GitHubClient, GitHubError
from repo_guard.hmac_roster import build_roster
from conftest import A, B, FAKE_ROWS, TEST_KEY, commit, git, run_cli

TOKEN = "test-token"  # repo-guard: allow-secret (token giả của máy chủ giả lập)


@pytest.fixture
def gh():
    with FakeGitHub(page_cap=2) as fake:
        yield fake


@pytest.fixture
def workdir(tmp_path):
    roster, _ = build_roster(FAKE_ROWS, TEST_KEY)
    (tmp_path / "roster.hmac.json").write_text(roster.to_json(), encoding="utf-8")
    return tmp_path


def write_cfg(workdir, repos, **extra):
    p = workdir / "dashboard.config.json"
    p.write_text(json.dumps({"repos": repos, **extra}), encoding="utf-8")
    return p


def run(workdir, gh, cfg_path, env_extra=None):
    env = {"REPO_GUARD_HMAC_KEY": TEST_KEY, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": gh.url if gh else "",
           **(env_extra or {})}
    return run_cli("collect", "--config-file", str(cfg_path), "--out", str(workdir / "out"), cwd=workdir, env_extra=env)


def load(workdir):
    return json.loads((workdir / "out" / "data.json").read_text(encoding="utf-8"))


def sha(n):
    return f"{n:07x}".ljust(40, "0")


def seed_repo(gh, name="org/g01"):
    """5 commit trên nhánh mặc định; PR #1 (merged) có thêm 1 commit riêng; PR #2 (open) dùng lại commit chung."""
    cs = [api_commit(sha(i), A if i % 2 else B, f"2026-10-0{i}T10:00:00Z", "feat: ok" if i != 3 else "update") for i in range(1, 6)]
    pr_only = api_commit(sha(9), A, "2026-10-08T10:00:00Z", "feat: only in pr")
    gh.repos[name] = {"commits": cs[::-1],         # GitHub trả mới nhất trước
                      "pulls": [api_pull(1, "closed", "2026-10-02T00:00:00Z", "2026-10-09T00:00:00Z"), api_pull(2, "open")],
                      "pull_commits": {1: [cs[0], pr_only], 2: [cs[4]]}}


# ---------------- thu thập qua GitHub API ----------------
def test_collect_happy_path_with_pagination_and_pull_requests(workdir, gh):
    seed_repo(gh)
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]))
    assert r.returncode == 0, r.stderr
    d = load(workdir)
    by = {c["sha"]: c for c in d["commits"]}
    assert len(d["commits"]) == 6 and sha(9)[:7] in by                       # 5 commit + 1 commit chỉ có trong PR
    assert by[sha(9)[:7]]["in_pr"] is True and by[sha(1)[:7]]["in_pr"] is True and by[sha(2)[:7]]["in_pr"] is False
    assert by[sha(3)[:7]]["valid"] is False and by[sha(3)[:7]]["codes"] == ["MSG_FORMAT"]
    assert [(p["number"], p["state"]) for p in d["pull_requests"]] == [(1, "merged"), (2, "open")]
    assert d["source"] == "github-api" and d["collect_errors"] == []
    assert ("GET", "/repos/org/g01/pulls/1/commits") in gh.requests


def test_since_is_sent_to_api_and_applied(workdir, gh):
    seed_repo(gh)
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}], since="2026-10-04"))
    assert r.returncode == 0
    assert {c["sha"] for c in load(workdir)["commits"]} == {sha(4)[:7], sha(5)[:7], sha(9)[:7]}
    # 'since' phải được GỬI LÊN API (tiết kiệm hạn mức), không chỉ lọc ở phía sau; "2026-10-04" giờ VN = 17:00Z ngày 03
    sent = [q for path, q in gh.queries if path == "/repos/org/g01/commits"]
    assert sent and all("since=2026-10-03T17%3A00%3A00Z" in q for q in sent)


def test_one_failing_repo_does_not_break_the_others(workdir, gh):
    seed_repo(gh)
    gh.repo_fail["org/denied"] = (403, "Resource not accessible by personal access token")
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/denied", "group_id": "G02"},
                                             {"repo": "org/missing", "group_id": "G02"},
                                             {"repo": "org/g01", "group_id": "G01"}]))
    assert r.returncode == 1
    d = load(workdir)
    assert len(d["commits"]) == 6                                             # repo tốt vẫn được thu thập
    errs = {e["repo"]: e["message"] for e in d["collect_errors"]}
    assert set(errs) == {"org/denied", "org/missing"} and "403" in errs["org/denied"] and "quyền của token" in errs["org/denied"]
    assert "[lỗi] org/denied" in r.stderr and "[ok]  org/g01" in r.stdout


def test_missing_token_is_reported_per_api_repo(workdir, gh):
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]), {"GITHUB_TOKEN": ""})
    assert r.returncode == 1 and "GITHUB_TOKEN" in r.stderr
    assert load(workdir)["collect_errors"][0]["repo"] == "org/g01"
    assert gh.requests == []


def test_token_and_key_never_reach_the_output_files(workdir, gh):
    seed_repo(gh)
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]))
    blob = r.stdout + r.stderr + "".join(p.read_text(encoding="utf-8") for p in (workdir / "out").iterdir())
    assert TOKEN not in blob and TEST_KEY not in blob
    for row in FAKE_ROWS:
        assert row["email"] not in blob and row["name"] not in blob


def test_wrong_token_gives_401_hint_not_a_crash(workdir, gh):
    seed_repo(gh)
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]), {"GITHUB_TOKEN": "wrong-token-value"})  # repo-guard: allow-secret (token sai cố ý)
    assert r.returncode == 1 and "401" in load(workdir)["collect_errors"][0]["message"]


# ---------------- thiếu điều kiện tiên quyết: dừng rõ ràng, không ghi file dở ----------------
def test_missing_key_stops_with_exit_2(workdir, gh):
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]), {"REPO_GUARD_HMAC_KEY": ""})
    assert r.returncode == 2 and "REPO_GUARD_HMAC_KEY" in r.stderr and not (workdir / "out").exists()


def test_missing_roster_stops_with_exit_2(workdir, gh):
    cfg = write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}])
    (workdir / "roster.hmac.json").unlink()
    r = run(workdir, gh, cfg)
    assert r.returncode == 2 and "danh sách lớp" in r.stderr


@pytest.mark.parametrize("raw,needle", [
    ("{không phải json", "Không đọc được"), ("[]", "đối tượng JSON"), ('{"repos": []}', "danh sách không rỗng"),
    ('{"repos": [{"repo": "bad", "group_id": "G"}]}', "owner/repo"),
    ('{"repos": [{"repo": "a/b"}]}', "group_id"),
    ('{"repos": [{"repo": "a/b", "group_id": "G"}, {"repo": "a/b", "group_id": "H"}]}', "trùng"),
    ('{"repos": [{"repo": "a/b", "group_id": "G", "deadline": "hôm qua"}]}', "deadline"),
    ('{"repos": [{"repo": "a/b", "group_id": "G", "extra": 1}]}', "khóa"),
    ('{"repos": [{"repo": "a/b", "group_id": "G"}], "since": "xyz"}', "since"),
    ('{"repos": [{"repo": "a/b", "group_id": "G"}], "utc_offset_hours": 99}', "utc_offset_hours"),
    ('{"repos": [{"repo": "a/b", "group_id": "G"}], "anomaly": {"inactive_days": -1}}', "inactive_days"),
    ('{"repos": [{"repo": "a/b", "group_id": "G"}], "typo_key": 1}', "typo_key"),
])
def test_bad_config_is_rejected_with_clear_message(workdir, gh, raw, needle):
    p = workdir / "dashboard.config.json"
    p.write_text(raw, encoding="utf-8")
    r = run(workdir, gh, p)
    assert r.returncode == 2 and needle in r.stderr and not (workdir / "out").exists()


# ---------------- nguồn cục bộ (không cần mạng/token) ----------------
def test_local_source_reads_all_branches_without_network(workdir, repo):
    commit(repo, "chore: init", author=A)
    git(repo, "switch", "-q", "-c", "feature/x")
    commit(repo, "feat: on branch", author=B)
    commit(repo, "update", author=B)
    git(repo, "switch", "-q", "main")
    r = run(workdir, None, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01", "path": str(repo)}]),
            {"GITHUB_TOKEN": "", "GITHUB_API_URL": ""})
    assert r.returncode == 0, r.stderr
    d = load(workdir)
    assert d["source"] == "local" and len(d["commits"]) == 3 and d["pull_requests"] == []
    assert sum(not c["valid"] for c in d["commits"]) == 1


def test_local_path_missing_is_a_per_repo_error(workdir):
    r = run(workdir, None, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01", "path": str(workdir / "nope")}]),
            {"GITHUB_TOKEN": "", "GITHUB_API_URL": ""})
    assert r.returncode == 1 and "Không thấy thư mục" in load(workdir)["collect_errors"][0]["message"]


def test_deadline_and_anomaly_thresholds_flow_into_dataset(workdir, repo):
    commit(repo, "chore: init", author=A)
    cfg = write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01", "path": str(repo), "deadline": "2026-12-20"}],
                    anomaly={"inactive_days": 30}, utc_offset_hours=0)
    run(workdir, None, cfg, {"GITHUB_TOKEN": "", "GITHUB_API_URL": ""})
    d = load(workdir)
    assert d["repos"][0]["deadline"] == "2026-12-20T23:59:59Z" and d["anomaly_config"]["inactive_days"] == 30
    assert d["utc_offset_hours"] == 0


# ---------------- đơn vị ----------------
def test_commit_from_api_tolerates_missing_fields():
    c = collect.commit_from_api({"sha": "abc", "commit": {"message": "m"}})
    assert (c.sha, c.author_email, c.committer_email, c.date, c.parents, c.message) == ("abc", "", "", "", (), "m")
    c = collect.commit_from_api({"sha": "abc", "commit": {"author": {"email": None}}, "parents": [{"sha": "p1"}, {"sha": "p2"}]})
    assert c.author_email == "" and c.is_merge


@pytest.mark.parametrize("obj,state", [
    ({"number": 1, "state": "open", "created_at": "2026-01-01T00:00:00Z"}, "open"),
    ({"number": 1, "state": "closed", "created_at": "2026-01-01T00:00:00Z"}, "closed"),
    ({"number": 1, "state": "closed", "created_at": "2026-01-01T00:00:00Z", "merged_at": "2026-01-02T00:00:00Z"}, "merged"),
])
def test_pull_from_api_states(obj, state):
    assert collect.pull_from_api(obj).state == state


def test_write_outputs_is_atomic_valid_and_unicode_safe(tmp_path):
    data = {"schema": 1, "note": "đề tài </script> ✅"}
    paths = collect.write_outputs(data, tmp_path / "a" / "b")
    assert sorted(p.name for p in paths) == ["data.js", "data.json"]
    assert sorted(p.name for p in (tmp_path / "a" / "b").iterdir()) == ["data.js", "data.json"]   # không còn .tmp
    assert "đề tài" in paths[0].read_text(encoding="utf-8")            # data.json giữ nguyên tiếng Việt
    js = paths[1].read_text(encoding="utf-8")
    assert js.isascii()                                                  # data.js chỉ ASCII (\uXXXX): an toàn mọi bảng mã
    assert json.loads(js[len("window.REPO_GUARD_DATA = "):].rstrip().rstrip(";")) == data
    assert os.path.getsize(paths[0]) > 0


def test_strict_pagination_fails_loudly_instead_of_truncating(gh):
    gh.repos["org/g01"] = {"commits": [api_commit(sha(i), A, "2026-10-01T00:00:00Z", "m") for i in range(1, 8)],
                           "pulls": [], "pull_commits": {}}
    gh.page_cap = 1
    c = GitHubClient(TOKEN, "org/g01", api_url=gh.url)
    assert len(c._paginate("/repos/org/g01/commits", per_page=1, max_pages=3)) == 3            # kiểu cũ: cắt im lặng
    with pytest.raises(GitHubError) as e:
        c._paginate("/repos/org/g01/commits", per_page=1, max_pages=3, strict=True)
    assert "vượt giới hạn" in str(e.value)


def test_collect_reports_incomplete_history_instead_of_silently_truncating(workdir, gh):
    """Vượt giới hạn 50 trang: số liệu sẽ thiếu commit, nên phải báo lỗi chứ không được im lặng cắt bớt."""
    gh.page_cap = 1
    gh.repos["org/g01"] = {"commits": [api_commit(sha(i), A, "2026-10-01T10:00:00Z", "feat: x") for i in range(1, 60)],
                           "pulls": [], "pull_commits": {}}
    r = run(workdir, gh, write_cfg(workdir, [{"repo": "org/g01", "group_id": "G01"}]))
    assert r.returncode == 1
    assert "vượt giới hạn" in load(workdir)["collect_errors"][0]["message"] and load(workdir)["commits"] == []


def test_example_config_in_the_repo_is_valid():
    from conftest import ROOT
    cc = collect.load_collect_config(ROOT / "dashboard.config.example.json")
    assert [r.group_id for r in cc.repos] == ["G01", "G02", "G03"] and cc.repos[2].path and cc.anomaly.inactive_days == 14
