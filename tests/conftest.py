import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from repo_guard.config import Config
from repo_guard.hmac_roster import build_roster
from repo_guard.models import CommitInfo

ROOT = Path(__file__).resolve().parent.parent
TEST_KEY = "unit-test-key-0123456789abcdef0123456789"  # >= 32 ký tự, chỉ dùng cho test

# Dữ liệu GIẢ hoàn toàn (không phải người thật)
FAKE_ROWS = [
    {"mssv": "2400000000001", "name": "Sinh Vien A", "email": "2400000000001@student.tdmu.edu.vn", "group_id": "G01"},
    {"mssv": "2400000000002", "name": "Sinh Vien B", "email": "2400000000002@student.tdmu.edu.vn", "group_id": "G01"},
    {"mssv": "2400000000003", "name": "Sinh Vien C", "email": "2400000000003@student.tdmu.edu.vn", "group_id": "G02"},
]
A = FAKE_ROWS[0]["email"]
B = FAKE_ROWS[1]["email"]
C_OTHER_GROUP = FAKE_ROWS[2]["email"]


@pytest.fixture
def cfg():
    return Config().validate()


@pytest.fixture
def roster_and_key():
    roster, _ = build_roster(FAKE_ROWS, TEST_KEY)
    return roster, TEST_KEY.encode()


def make_commit(author=A, committer=None, message="feat: add feature", parents=("p1",), sha="a" * 40):
    return CommitInfo(sha=sha, author_name="X", author_email=author,
                      committer_name="X", committer_email=committer if committer is not None else author,
                      message=message, parents=tuple(parents))


def git_env(extra=None):
    env = dict(os.environ)
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
                "PYTHONPATH": str(ROOT)})
    env.update(extra or {})
    return env


def git(repo, *args, env=None):
    return subprocess.run(["git", *args], cwd=repo, env=env or git_env(), check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    return path


def commit(repo, message, author=A, committer=None, filename=None):
    """Tạo một commit thật trong repo thử."""
    n = len(list(repo.glob("f*.txt")))
    f = repo / (filename or f"f{n}.txt")
    f.write_text(f"{message}\n{n}\n", encoding="utf-8")
    env = git_env({"GIT_AUTHOR_EMAIL": author, "GIT_COMMITTER_EMAIL": committer or author})
    git(repo, "add", "-A", env=env)
    git(repo, "commit", "-q", "-m", message, env=env)
    return git(repo, "rev-parse", "HEAD", env=env).strip()


def run_cli(*args, cwd, env_extra=None):
    env = git_env(env_extra)
    return subprocess.run([sys.executable, "-m", "repo_guard", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def find_sh():
    """'sh' trong PATH, hoặc sh đi kèm Git for Windows (cạnh thư mục chứa git.exe). None nếu không có."""
    found = shutil.which("sh")
    if found:
        return found
    git_exe = shutil.which("git")
    if git_exe:
        base = Path(git_exe).resolve().parent.parent
        for rel in ("usr/bin/sh.exe", "bin/sh.exe"):
            if (base / rel).exists():
                return str(base / rel)
    return None
