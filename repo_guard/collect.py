"""Thu thập dữ liệu từ GitHub (hoặc từ bản sao Git cục bộ) và ghi ra tập JSON cho Dashboard.

Chạy trên MÁY GIẢNG VIÊN (cần khóa HMAC để giả danh hóa thành viên và token đọc repo của lớp):
    $env:REPO_GUARD_HMAC_KEY = "..."   ;   $env:GITHUB_TOKEN = "..."     (đặt trong terminal, không gõ vào chat/file)
    python -m repo_guard collect --config dashboard.config.json

Giới hạn đã biết (nêu rõ trong báo cáo):
  - GitHub API chỉ liệt kê commit của nhánh MẶC ĐỊNH; commit của PR được lấy riêng qua từng PR. Commit trên nhánh
    chưa mở PR sẽ không được tính (dùng nguồn 'path' trên bản sao cục bộ nếu cần mọi nhánh).
  - Ngày là ngày của tác giả commit (có thể bị chỉnh sửa), không phải thời điểm push.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import hmac_roster
from .analytics import AnomalyConfig, DatasetError
from .config import Config, ConfigError, load_config
from .dataset import PullInfo, RepoInput, build_dataset
from .github_api import DEFAULT_API_URL, GitHubClient, GitHubError
from .gitlog import GitError, read_commits
from .models import CommitInfo
from .timeutil import UTC, parse_iso, to_z

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_TOP_KEYS = {"repos", "since", "roster", "utc_offset_hours", "anomaly", "rules_config"}
_REPO_KEYS = {"repo", "group_id", "deadline", "path"}


class CollectError(RuntimeError):
    """Cấu hình hoặc dữ liệu thu thập không hợp lệ."""


@dataclass
class RepoEntry:
    repo: str
    group_id: str
    deadline: str | None = None
    path: str | None = None          # có: đọc từ bản sao cục bộ; không: dùng GitHub API


@dataclass
class CollectConfig:
    repos: list[RepoEntry]
    roster: Path
    since: str | None = None
    utc_offset_hours: float = 7
    anomaly: AnomalyConfig = field(default_factory=AnomalyConfig)
    rules: Path | None = None


def load_collect_config(path: str | Path) -> CollectConfig:
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CollectError(f"Không đọc được cấu hình {p}: {exc}") from exc
    if not isinstance(raw, dict):
        raise CollectError("Cấu hình phải là một đối tượng JSON.")
    unknown = set(raw) - _TOP_KEYS
    if unknown:
        raise CollectError(f"Khóa không hợp lệ trong cấu hình: {', '.join(sorted(unknown))}")
    offset = raw.get("utc_offset_hours", 7)
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not -12 <= offset <= 14:
        raise CollectError("'utc_offset_hours' phải là số trong khoảng -12..14")
    items = raw.get("repos")
    if not isinstance(items, list) or not items:
        raise CollectError("'repos' phải là danh sách không rỗng.")
    entries, seen = [], set()
    for i, item in enumerate(items, start=1):
        if not isinstance(item, dict) or set(item) - _REPO_KEYS:
            raise CollectError(f"repos[{i}]: chỉ được có các khóa {sorted(_REPO_KEYS)}")
        repo, group = item.get("repo"), item.get("group_id")
        if not isinstance(repo, str) or not _REPO_RE.match(repo):
            raise CollectError(f"repos[{i}]: 'repo' phải có dạng owner/repo")
        if not isinstance(group, str) or not group.strip():
            raise CollectError(f"repos[{i}]: thiếu 'group_id'")
        if repo in seen:
            raise CollectError(f"repos[{i}]: trùng repository {repo}")
        seen.add(repo)
        for key in ("deadline", "path"):
            if item.get(key) is not None and not isinstance(item[key], str):
                raise CollectError(f"repos[{i}]: '{key}' phải là chuỗi")
        if item.get("deadline"):
            try:
                parse_iso(item["deadline"], offset, end_of_day=True)
            except ValueError as exc:
                raise CollectError(f"repos[{i}]: deadline sai: {exc}") from exc
        entries.append(RepoEntry(repo, group.strip(), item.get("deadline"), item.get("path")))
    if raw.get("since"):
        try:
            parse_iso(raw["since"], offset)
        except ValueError as exc:
            raise CollectError(f"'since' sai: {exc}") from exc
    try:
        anomaly = AnomalyConfig.from_dict(raw.get("anomaly"))
    except DatasetError as exc:
        raise CollectError(str(exc)) from exc
    rules = raw.get("rules_config")
    return CollectConfig(entries, (p.parent / raw.get("roster", "roster.hmac.json")), raw.get("since"), offset, anomaly,
                         (p.parent / rules) if rules else None)


# ======================= chuyển đổi dữ liệu API =======================
def commit_from_api(obj: dict) -> CommitInfo:
    commit = obj.get("commit") or {}
    author, committer = commit.get("author") or {}, commit.get("committer") or {}
    return CommitInfo(
        sha=str(obj.get("sha", "")), author_name=str(author.get("name") or ""),
        author_email=str(author.get("email") or ""), committer_name=str(committer.get("name") or ""),
        committer_email=str(committer.get("email") or ""), message=str(commit.get("message") or ""),
        parents=tuple(str(p.get("sha", "")) for p in (obj.get("parents") or [])), date=str(author.get("date") or ""))


def pull_from_api(obj: dict) -> PullInfo:
    state = "merged" if obj.get("merged_at") else ("open" if obj.get("state") == "open" else "closed")
    return PullInfo(int(obj["number"]), state, str(obj.get("created_at") or ""), obj.get("merged_at"))


def fetch_github(entry: RepoEntry, token: str, api_url: str, since: str | None, offset: float) -> RepoInput:
    client = GitHubClient(token, entry.repo, api_url)
    since_z = to_z(parse_iso(since, offset)) if since else None
    commits = {c.sha: c for c in map(commit_from_api, client.list_repo_commits(since_z))}
    pulls = [pull_from_api(p) for p in client.list_pulls()]
    pr_shas: set[str] = set()
    for p in pulls:
        for obj in client.list_pull_commits(p.number):
            c = commit_from_api(obj)
            pr_shas.add(c.sha)
            commits.setdefault(c.sha, c)
    return RepoInput(entry.repo, entry.group_id, entry.deadline, list(commits.values()), pulls, pr_shas)


def fetch_local(entry: RepoEntry) -> RepoInput:
    path = Path(entry.path or "")
    if not path.is_dir():
        raise CollectError(f"Không thấy thư mục bản sao: {path}")
    return RepoInput(entry.repo, entry.group_id, entry.deadline, read_commits(["--all"], cwd=path))


# ======================= ghi kết quả =======================
def write_outputs(data: dict, out_dir: str | Path) -> list[Path]:
    """Ghi data.json (cho công cụ) và data.js (để mở Dashboard bằng file:// mà không bị chặn CORS)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "data.json": json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        "data.js": "window.REPO_GUARD_DATA = " + json.dumps(data, ensure_ascii=True) + ";\n",
    }
    paths = []
    for name, text in files.items():
        target = out / name
        tmp = out / (name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, target)                     # ghi nguyên tử: không để lại file dở dang
        paths.append(target)
    return paths


def run_collect(config_path: str | Path, out_dir: str | Path, env=None, now: datetime | None = None,
                token_env: str = "GITHUB_TOKEN") -> int:
    env = os.environ if env is None else env
    try:
        cc = load_collect_config(config_path)
        roster = hmac_roster.Roster.load(cc.roster)
        key = hmac_roster.get_key_from_env(environ=env)
        rules = load_config(cc.rules) if cc.rules else Config().validate()
    except (CollectError, hmac_roster.RosterError, ConfigError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    token = (env.get(token_env) or "").strip()
    api_url = env.get("GITHUB_API_URL") or DEFAULT_API_URL
    inputs: list[RepoInput] = []
    errors: list[dict] = []
    for entry in cc.repos:
        try:
            if entry.path:
                inputs.append(fetch_local(entry))
            elif not token:
                raise CollectError(f"Thiếu biến môi trường {token_env} để đọc repo qua GitHub API.")
            else:
                inputs.append(fetch_github(entry, token, api_url, cc.since, cc.utc_offset_hours))
            print(f"[ok]  {entry.repo}: {len(inputs[-1].commits)} commit, {len(inputs[-1].pulls)} PR")
        except (GitHubError, GitError, CollectError, OSError) as exc:
            hint = " (kiểm tra quyền của token với repo này)" if getattr(exc, "status", 0) in (401, 403, 404) else ""
            errors.append({"repo": entry.repo, "message": f"{exc}{hint}"})
            print(f"[lỗi] {entry.repo}: {exc}{hint}", file=sys.stderr)
    source = "local" if all(e.path for e in cc.repos) else "github-api"
    data = build_dataset(inputs, rules, roster, key, now or datetime.now(UTC), source, cc.utc_offset_hours,
                         cc.since, cc.anomaly, errors)
    for p in write_outputs(data, out_dir):
        print(f"Đã ghi {p}")
    print(f"Tổng: {len(data['commits'])} commit, {len(data['violations'])} vi phạm/cảnh báo, "
          f"{len(data['anomalies'])} cảnh báo bất thường, {len(errors)} repo lỗi.")
    return 1 if errors else 0
