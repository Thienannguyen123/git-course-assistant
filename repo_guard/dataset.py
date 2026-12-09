"""Dựng dữ liệu cho Dashboard: chạy LẠI các bộ kiểm tra của lõi trên từng commit rồi gom thành một tập JSON.

Dashboard không có logic kiểm tra riêng: một commit "hợp lệ/vi phạm" ở đây là kết quả của đúng các hàm mà Git Hooks
và GitHub Actions dùng (checker.check_commit).

Quyền riêng tư: dữ liệu đầu ra KHÔNG chứa email, tên, thông điệp commit. Thành viên được thay bằng mã giả danh
'SV-<8 ký tự đầu của HMAC(MSSV)>'; việc tra ngược ra tên thật dùng bảng ánh xạ ngoại tuyến của giảng viên.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

from .analytics import ANOMALY_NOTE, SCHEMA_VERSION, UNLISTED, AnomalyConfig, detect_anomalies, label_for
from .checker import check_commit
from .config import Config
from .hmac_roster import Roster, RosterEntry
from .models import CommitInfo
from .timeutil import parse_iso, to_z, week_start


@dataclass
class PullInfo:
    number: int
    state: str                 # open | closed | merged
    created: str               # ISO 8601
    merged: str | None = None


@dataclass
class RepoInput:
    repo: str
    group_id: str
    deadline: str | None = None
    commits: list[CommitInfo] = field(default_factory=list)
    pulls: list[PullInfo] = field(default_factory=list)
    pr_shas: set[str] = field(default_factory=set)      # commit nằm trong ít nhất một Pull Request


def member_id(entry: RosterEntry) -> str:
    return "SV-" + entry.hmac_mssv[:8]


def build_dataset(inputs: list[RepoInput], cfg: Config, roster: Roster, key: bytes, generated_at: datetime,
                  source: str, utc_offset_hours: float = 7, since: str | None = None,
                  anomaly: AnomalyConfig | None = None, errors: list[dict] | None = None) -> dict:
    since_dt = parse_iso(since, utc_offset_hours) if since else None
    repos, commits, violations, prs, notes = [], [], [], [], []
    for inp in inputs:
        deadline = to_z(parse_iso(inp.deadline, utc_offset_hours, end_of_day=True)) if inp.deadline else None
        repos.append({"repo": inp.repo, "group_id": inp.group_id, "deadline": deadline,
                      "members": sorted({member_id(e) for e in roster.entries if e.group_id == inp.group_id})})
        seen: set[str] = set()
        for c in inp.commits:
            if c.sha in seen:
                continue
            seen.add(c.sha)
            try:
                when = parse_iso(c.date, utc_offset_hours)
            except ValueError:
                notes.append(f"{inp.repo}: bỏ qua commit {c.sha[:7]} do ngày không hợp lệ")
                continue
            if since_dt and when < since_dt:
                continue
            result = check_commit(c, cfg, roster, key, inp.group_id)
            if result.skipped:                       # commit merge / của giảng viên: không tính vào thống kê
                continue
            entry = roster.find_by_email(c.author_email, key)
            member = member_id(entry) if entry else UNLISTED
            base = {"repo": inp.repo, "sha": c.sha[:7], "member": member, "date": to_z(when)}
            commits.append({**base, "week": week_start(when, utc_offset_hours), "valid": result.passed,
                            "errors": len(result.errors), "warnings": len(result.warnings),
                            "codes": sorted({v.code for v in result.violations}), "in_pr": c.sha in inp.pr_shas})
            violations += [{**base, "code": v.code, "severity": v.severity, "message": label_for(v.code)}
                           for v in result.violations]
        prs += [{"repo": inp.repo, "number": p.number, "state": p.state,
                 "created": to_z(parse_iso(p.created)), "merged": to_z(parse_iso(p.merged)) if p.merged else None}
                for p in inp.pulls]
    commits.sort(key=lambda c: (c["date"], c["repo"], c["sha"]))
    violations.sort(key=lambda v: (v["date"], v["repo"], v["sha"], v["code"]))
    anomaly = anomaly or AnomalyConfig()
    data = {"schema": SCHEMA_VERSION, "generated_at": to_z(generated_at), "source": source,
            "utc_offset_hours": utc_offset_hours, "since": since, "repos": repos, "commits": commits,
            "violations": violations, "pull_requests": prs, "collect_errors": errors or [], "notes": notes,
            "anomaly_config": asdict(anomaly), "anomaly_note": ANOMALY_NOTE}
    data["anomalies"] = detect_anomalies(data, anomaly, generated_at)
    return data
