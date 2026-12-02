"""Kiểm tra tĩnh workflow: bắt các lỗi cấu hình nguy hiểm (không thay thế việc chạy thật trên GitHub)."""
import re
import shlex

import pytest

yaml = pytest.importorskip("yaml", reason="cần PyYAML: pip install -r requirements-dev.txt")

from conftest import ROOT  # noqa: E402
from repo_guard.__main__ import build_parser  # noqa: E402

WF = ROOT / ".github" / "workflows" / "guard.yml"
# Các biểu thức ${{ }} được phép. Mọi thứ khác (tên nhánh, tiêu đề PR, nội dung commit...) là dữ liệu
# do người dùng điều khiển và không được nội suy vào workflow.
ALLOWED_EXPR = {
    "github.event.pull_request.number || github.ref", "github.event.pull_request.number",
    "secrets.REPO_GUARD_HMAC_KEY", "secrets.GITHUB_TOKEN", "vars.ASSIGNED_GROUP_ID",
}


@pytest.fixture(scope="module")
def wf():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))


def triggers(wf):
    return wf.get("on") or wf.get(True)   # PyYAML (YAML 1.1) đọc khóa 'on' thành True


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)


def steps(job):
    return job["steps"]


def test_only_expected_triggers(wf):
    assert set(triggers(wf)) == {"push", "pull_request_target"}   # không pull_request, workflow_run, issue_comment...


def test_default_permissions_are_none(wf):
    assert wf["permissions"] == {}


def test_each_job_has_explicit_minimal_permissions(wf):
    assert wf["jobs"]["check-push"]["permissions"] == {"contents": "read"}
    assert wf["jobs"]["check-pr"]["permissions"] == {"contents": "read", "pull-requests": "write", "statuses": "write"}
    for job in wf["jobs"].values():
        assert "write-all" not in str(job["permissions"]) and "id-token" not in job["permissions"]
        assert job["permissions"].get("contents") != "write"


def test_push_job_is_untrusted_so_it_touches_no_secret_or_environment(wf):
    job = wf["jobs"]["check-push"]
    assert "environment" not in job
    text = "\n".join(strings(job))
    assert "secrets." not in text and "vars." not in text
    assert any("--mode local" in s.get("run", "") for s in steps(job))
    assert all(s.get("with", {}).get("persist-credentials") is False for s in steps(job) if "checkout" in s.get("uses", ""))


def test_pr_job_uses_environment_and_secrets_only_at_step_level(wf):
    job = wf["jobs"]["check-pr"]
    assert job["environment"] == "repo-guard"
    assert "env" not in job                                         # không có biến môi trường cấp job
    holders = [s for s in steps(job) if "secrets.REPO_GUARD_HMAC_KEY" in "\n".join(strings(s))]
    assert len(holders) == 1 and "--mode hmac" in holders[0]["run"]
    assert "secrets.REPO_GUARD_HMAC_KEY" not in "\n".join(strings(wf["jobs"]["check-push"]))


def test_pr_code_is_never_checked_out_or_executed(wf):
    for job in wf["jobs"].values():
        for s in steps(job):
            if "checkout" in s.get("uses", ""):
                w = s.get("with", {})
                assert "ref" not in w and "repository" not in w and "path" not in w, "checkout phải lấy nhánh đích mặc định"
    fetches = [s["run"] for s in steps(wf["jobs"]["check-pr"]) if "git fetch" in s.get("run", "")]
    assert len(fetches) == 1 and "refs/pull/${PR_NUMBER}/head:refs/remotes/" in fetches[0]
    for s in steps(wf["jobs"]["check-pr"]):                         # chỉ được chạy mã của repo đích
        run = s.get("run", "")
        assert not re.search(r"\b(checkout|pip install|npm|make|bash \S+\.sh|\./)", run.replace("git fetch", ""))


def test_no_expression_is_interpolated_into_run_scripts(wf):
    for job in wf["jobs"].values():
        for s in steps(job):
            assert "${{" not in s.get("run", ""), f"dùng env: thay vì nội suy trong run: {s.get('name')}"


def test_every_expression_is_on_the_allowlist(wf):
    for text in strings(wf):
        for expr in re.findall(r"\$\{\{\s*(.*?)\s*\}\}", text):
            assert expr in ALLOWED_EXPR, f"biểu thức không được phép: {expr}"


def test_actions_are_first_party_and_pinned_to_node24_majors(wf):
    for job in wf["jobs"].values():
        for s in steps(job):
            uses = s.get("uses")
            if not uses:
                continue
            m = re.fullmatch(r"(actions/[a-z-]+)@(v(\d+)(?:\.\d+\.\d+)?|[0-9a-f]{40})", uses)
            assert m, f"action phải thuộc actions/* và ghim phiên bản: {uses}"
            if m.group(1) == "actions/checkout" and m.group(3):
                assert int(m.group(3)) >= 5, "checkout < v5 dùng Node 20, đã bị gỡ khỏi runner của GitHub"


def test_jobs_are_pinned_and_bounded(wf):
    for job in wf["jobs"].values():
        assert job["runs-on"] == "ubuntu-24.04" and isinstance(job["timeout-minutes"], int)
    assert wf["concurrency"]["cancel-in-progress"] is True


def test_commands_in_workflow_are_valid_repo_guard_invocations(wf):
    """Mọi lệnh `python3 -m repo_guard ...` trong workflow phải được CLI thật chấp nhận."""
    seen = 0
    for job in wf["jobs"].values():
        for s in steps(job):
            run = s.get("run", "")
            if run.startswith("python3 -m repo_guard"):
                args = build_parser().parse_args(shlex.split(run)[3:])
                assert args.command == "ci" and args.mode in ("local", "hmac")
                seen += 1
    assert seen == 2


def test_workflow_file_is_utf8_lf():
    raw = WF.read_bytes()
    assert b"\r" not in raw and raw.decode("utf-8")
