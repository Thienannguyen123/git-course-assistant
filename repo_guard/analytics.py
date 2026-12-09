"""Thống kê và nhận diện hoạt động bất thường trên dữ liệu Dashboard (hàm thuần, không đụng mạng/Git).

Cảnh báo bất thường chỉ để GIẢNG VIÊN XEM XÉT: không kết luận gian lận. Số commit không đo lường chính xác
mức đóng góp (commit lớn/nhỏ, gộp commit, làm việc nhóm cùng một máy...). Ngày dùng là ngày của tác giả commit,
có thể bị chỉnh sửa; GitHub API không cung cấp thời điểm push thật.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta

from .timeutil import parse_iso

SCHEMA_VERSION = 1
UNLISTED = "unlisted"
ANOMALY_NOTE = ("Cảnh báo chỉ để giảng viên xem xét, không phải kết luận gian lận. Số commit không phản ánh "
                "chính xác mức đóng góp; ngày commit là ngày của tác giả và có thể bị chỉnh sửa.")

VIOLATION_LABELS = {  # nhãn chung, KHÔNG chứa email/nội dung commit (tránh dữ liệu cá nhân trong báo cáo)
    "ID_MISSING": "Commit thiếu email tác giả",
    "ID_NOREPLY": "Dùng email ẩn danh của GitHub (noreply)",
    "ID_EMAIL_FORMAT": "Email không đúng định dạng email sinh viên",
    "ID_UNLISTED": "Email không có trong danh sách lớp",
    "ID_CROSS_GROUP": "Email thuộc nhóm khác",
    "ID_MISMATCH": "Author và Committer khác nhau",
    "MSG_EMPTY": "Thông điệp commit rỗng",
    "MSG_FORMAT": "Thông điệp sai cấu trúc Conventional Commits",
    "MSG_BAD_TYPE": "Type của commit không hợp lệ",
    "MSG_NO_DESCRIPTION": "Thiếu phần mô tả sau type",
    "MSG_TOO_LONG": "Dòng đầu vượt độ dài tối đa",
    "MSG_BODY_SEPARATOR": "Thiếu dòng trống trước phần body",
}
RULE_LABELS = {
    "dominant_member": "Một thành viên chiếm tỷ lệ commit quá cao",
    "inactive_member": "Thành viên không có hoạt động trong thời gian dài",
    "last_minute": "Nhiều commit dồn sát hạn nộp bài",
    "imbalance": "Chênh lệch lớn số commit giữa các thành viên",
}
_RULE_ORDER = {k: i for i, k in enumerate(RULE_LABELS)}


class DatasetError(ValueError):
    """Dữ liệu Dashboard không đúng định dạng."""


def label_for(code: str) -> str:
    return VIOLATION_LABELS.get(code, code)


@dataclass
class AnomalyConfig:
    dominant_share: float = 0.6          # một thành viên > 60% commit của nhóm (nhóm 2 người: tối thiểu 1/n + 20%)
    min_total_commits: int = 10          # ít commit hơn mức này thì chưa đủ dữ liệu để kết luận gì
    inactive_days: int = 14              # không có commit trong ngần này ngày
    last_minute_hours: int = 24          # "sát hạn" = trong ngần này giờ cuối trước hạn nộp
    last_minute_min_commits: int = 8
    last_minute_share: float = 0.4       # và chiếm ít nhất ngần này tỷ lệ tổng commit
    imbalance_ratio: float = 4.0         # thành viên nhiều nhất gấp >= ngần này lần thành viên ít nhất (>= 1 commit)

    @classmethod
    def from_dict(cls, raw: dict | None) -> "AnomalyConfig":
        raw = raw or {}
        names = {f.name for f in fields(cls)}
        unknown = set(raw) - names
        if unknown:
            raise DatasetError(f"Ngưỡng cảnh báo không hợp lệ: {', '.join(sorted(unknown))}")
        cfg = cls(**raw)
        for name in names:
            v = getattr(cfg, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                raise DatasetError(f"Ngưỡng '{name}' phải là số dương")
        if not 0 < cfg.dominant_share < 1 or not 0 < cfg.last_minute_share <= 1:
            raise DatasetError("dominant_share và last_minute_share phải nằm trong (0, 1]")
        return cfg


# ======================= kiểm tra định dạng =======================
def validate_dataset(data: object) -> dict:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION:
        raise DatasetError(f"Không phải dữ liệu repo-guard (schema {SCHEMA_VERSION}).")
    for key, kind in (("repos", list), ("commits", list), ("violations", list), ("pull_requests", list)):
        if not isinstance(data.get(key), kind):
            raise DatasetError(f"Dữ liệu thiếu hoặc sai kiểu trường '{key}'.")
    for c in data["commits"]:
        if not isinstance(c, dict) or not all(k in c for k in ("repo", "sha", "member", "date", "week", "valid")):
            raise DatasetError("Có bản ghi commit thiếu trường bắt buộc.")
    return data


# ======================= bộ lọc =======================
def filter_data(data: dict, repo: str | None = None, group: str | None = None, member: str | None = None,
                since: str | None = None, until: str | None = None) -> dict:
    """Lọc theo repository, nhóm, thành viên, khoảng thời gian (since/until: ISO hoặc YYYY-MM-DD theo giờ địa phương)."""
    off = data.get("utc_offset_hours", 7)
    lo = parse_iso(since, off) if since else None
    hi = parse_iso(until, off, end_of_day=True) if until else None

    def in_time(iso: str) -> bool:
        t = parse_iso(iso)
        return (lo is None or t >= lo) and (hi is None or t <= hi)

    repos = [r for r in data["repos"] if (not repo or r["repo"] == repo) and (not group or r["group_id"] == group)]
    names = {r["repo"] for r in repos}
    commits = [c for c in data["commits"] if c["repo"] in names and (not member or c["member"] == member)
               and in_time(c["date"])]
    violations = [v for v in data["violations"] if v["repo"] in names and (not member or v["member"] == member)
                  and in_time(v["date"])]
    prs = [p for p in data["pull_requests"] if p["repo"] in names and in_time(p["created"])]
    return {"repos": repos, "commits": commits, "violations": violations, "pull_requests": prs,
            "utc_offset_hours": off, "filters": {"repo": repo, "group": group, "member": member,
                                                  "since": since, "until": until}}


# ======================= thống kê =======================
def _weeks_between(first: str, last: str) -> list[str]:
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    out, cur = [], a
    while cur <= b:
        out.append(cur.isoformat())
        cur += timedelta(days=7)
    return out


def summarize(view: dict) -> dict:
    """Các chỉ số tổng quan cho một 'lát cắt' dữ liệu (kết quả của filter_data)."""
    commits, violations = view["commits"], view["violations"]
    total = len(commits)
    valid = sum(1 for c in commits if c["valid"])
    roster = {m for r in view["repos"] for m in r["members"]}
    member_filter = (view.get("filters") or {}).get("member")

    per_member: dict[str, Counter] = {}
    for c in commits:
        per_member.setdefault(c["member"], Counter())["commits"] += 1
        per_member[c["member"]]["valid" if c["valid"] else "invalid"] += 1
    if not member_filter:
        for m in roster:
            per_member.setdefault(m, Counter())
    by_member = sorted(({"member": m, "commits": v["commits"], "valid": v["valid"], "invalid": v["invalid"]}
                        for m, v in per_member.items()), key=lambda x: (-x["commits"], x["member"]))

    per_week: dict[str, Counter] = {}
    cell: dict[str, Counter] = {}
    for c in commits:
        w = per_week.setdefault(c["week"], Counter())
        w["commits"] += 1
        w["valid" if c["valid"] else "invalid"] += 1
        cell.setdefault(c["member"], Counter())[c["week"]] += 1
    weeks = _weeks_between(min(per_week), max(per_week)) if per_week else []
    by_week = [{"week": w, "commits": per_week.get(w, Counter())["commits"], "valid": per_week.get(w, Counter())["valid"],
                "invalid": per_week.get(w, Counter())["invalid"]} for w in weeks]
    activity = [{"member": m["member"], "weeks": [cell.get(m["member"], Counter())[w] for w in weeks]} for m in by_member]

    codes = Counter(v["code"] for v in violations)
    prs = view["pull_requests"]
    return {
        "total_commits": total, "valid_commits": valid, "invalid_commits": total - valid,
        "compliance_rate": (valid / total) if total else None,
        "members_total": 1 if member_filter else len(roster),
        "unlisted_commits": sum(1 for c in commits if c["member"] == UNLISTED),
        "pull_requests": {"total": len(prs), "open": sum(p["state"] == "open" for p in prs),
                          "merged": sum(p["state"] == "merged" for p in prs),
                          "closed": sum(p["state"] == "closed" for p in prs)},
        "by_member": by_member, "by_week": by_week, "weeks": weeks, "activity": activity,
        "violations_by_code": [{"code": k, "label": label_for(k), "count": n}
                               for k, n in sorted(codes.items(), key=lambda kv: (-kv[1], kv[0]))],
    }


# ======================= hoạt động bất thường =======================
def _msg(rule: str, repo: dict, member: str | None, text: str, detail: dict) -> dict:
    return {"repo": repo["repo"], "group_id": repo["group_id"], "rule": rule, "rule_label": RULE_LABELS[rule],
            "member": member, "severity": "warning", "message": text, "detail": detail}


def detect_anomalies(data: dict, cfg: AnomalyConfig | None = None, as_of: datetime | None = None) -> list[dict]:
    cfg = cfg or AnomalyConfig()
    as_of = as_of or parse_iso(data["generated_at"])
    out: list[dict] = []
    for repo in data["repos"]:
        members = repo["members"]
        deadline = parse_iso(repo["deadline"]) if repo.get("deadline") else None
        ref = min(as_of, deadline) if deadline else as_of
        mine = [(parse_iso(c["date"]), c) for c in data["commits"] if c["repo"] == repo["repo"]]
        in_period = [(t, c) for t, c in mine if t <= ref]
        counts = Counter(c["member"] for _, c in in_period if c["member"] in members)
        total_roster = sum(counts.values())
        n = len(members)

        # 1) một thành viên chiếm tỷ lệ quá cao
        if n >= 2 and total_roster >= cfg.min_total_commits:
            top, top_n = max(((m, counts[m]) for m in members), key=lambda x: (x[1], x[0]))
            thr = max(cfg.dominant_share, 1 / n + 0.2)
            if top_n / total_roster > thr:
                out.append(_msg("dominant_member", repo, top,
                                f"Thành viên {top} chiếm {top_n / total_roster:.0%} số commit của nhóm "
                                f"({top_n}/{total_roster}), vượt ngưỡng {thr:.0%}.",
                                {"commits": top_n, "total": total_roster, "share": round(top_n / total_roster, 4),
                                 "threshold": round(thr, 4)}))

        # 2) thành viên không hoạt động lâu
        if len(in_period) >= cfg.min_total_commits:
            first = min(t for t, _ in in_period)
            for m in members:
                times = [t for t, c in in_period if c["member"] == m]
                if not times:
                    if (ref - first).days >= cfg.inactive_days:
                        out.append(_msg("inactive_member", repo, m, f"Thành viên {m} chưa có commit nào.",
                                        {"last_commit": None, "days": None}))
                    continue
                days = (ref - max(times)).days
                if days >= cfg.inactive_days:
                    last = max(times)
                    out.append(_msg("inactive_member", repo, m,
                                    f"Thành viên {m} không có commit trong {days} ngày gần nhất "
                                    f"(lần cuối: {last.date().isoformat()}).",
                                    {"last_commit": last.strftime("%Y-%m-%dT%H:%M:%SZ"), "days": days}))

        # 3) dồn commit sát hạn nộp
        if deadline:
            before = [(t, c) for t, c in mine if t <= deadline]
            window = [(t, c) for t, c in before if t > deadline - timedelta(hours=cfg.last_minute_hours)]
            if before and len(window) >= cfg.last_minute_min_commits \
                    and len(window) / len(before) >= cfg.last_minute_share:
                top = Counter(c["member"] for _, c in window).most_common(1)[0]
                out.append(_msg("last_minute", repo, None,
                                f"{len(window)} commit ({len(window) / len(before):.0%} tổng số) được đẩy lên trong "
                                f"{cfg.last_minute_hours} giờ cuối trước hạn nộp.",
                                {"window_commits": len(window), "total": len(before),
                                 "share": round(len(window) / len(before), 4), "hours": cfg.last_minute_hours,
                                 "top_member": top[0], "top_member_commits": top[1]}))

        # 4) chênh lệch lớn giữa các thành viên (thành viên 0 commit đã thuộc quy tắc 2)
        if n >= 2 and total_roster >= cfg.min_total_commits:
            values = [counts[m] for m in members]
            hi_n, lo_n = max(values), min(values)
            if lo_n >= 1 and hi_n / lo_n >= cfg.imbalance_ratio:
                out.append(_msg("imbalance", repo, None,
                                f"Chênh lệch lớn: thành viên nhiều nhất có {hi_n} commit, ít nhất {lo_n} commit "
                                f"(gấp {hi_n / lo_n:.1f} lần).",
                                {"max": hi_n, "min": lo_n, "ratio": round(hi_n / lo_n, 2)}))
    out.sort(key=lambda a: (a["repo"], _RULE_ORDER[a["rule"]], a["member"] or ""))
    return out
