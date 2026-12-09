from datetime import timedelta

import pytest

from repo_guard import analytics as an
from repo_guard.timeutil import parse_iso, to_z, week_start

NOW = "2026-12-03T00:00:00Z"


# ---------------- thời gian ----------------
@pytest.mark.parametrize("text,expect", [
    ("2026-09-01T10:00:00Z", "2026-09-01T10:00:00Z"), ("2026-09-01T10:00:00+07:00", "2026-09-01T03:00:00Z"),
    ("2026-09-01T10:00:00", "2026-09-01T10:00:00Z"), ("2026-09-01", "2026-09-01T00:00:00Z"),
    ("2026-09-01T10:00:00.123Z", "2026-09-01T10:00:00Z"),
])
def test_parse_iso(text, expect):
    assert to_z(parse_iso(text)) == expect


def test_parse_iso_offset_and_end_of_day():
    assert to_z(parse_iso("2026-09-01", 7)) == "2026-08-31T17:00:00Z"                       # 00:00 giờ VN
    assert to_z(parse_iso("2026-09-01", 7, end_of_day=True)) == "2026-09-01T16:59:59Z"      # 23:59:59 giờ VN
    assert to_z(parse_iso("2026-09-01T10:00:00", 7)) == "2026-09-01T03:00:00Z"


@pytest.mark.parametrize("bad", ["", "   ", "không phải ngày", "2026-13-45", None, 5])
def test_parse_iso_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_iso(bad)


def test_week_boundary_uses_local_time():
    assert week_start(parse_iso("2026-09-13T16:30:00Z")) == "2026-09-07"   # Chủ nhật 23:30 giờ VN
    assert week_start(parse_iso("2026-09-13T17:30:00Z")) == "2026-09-14"   # thứ Hai 00:30 giờ VN
    assert week_start(parse_iso("2026-09-13T17:30:00Z"), offset_hours=0) == "2026-09-07"


# ---------------- dữ liệu mẫu nhỏ ----------------
def commit(member, date, repo="o/r", valid=True, sha=None, week=None):
    d = parse_iso(date)
    return {"repo": repo, "sha": sha or f"{abs(hash((member, date, repo))) % 16**7:07x}", "member": member,
            "date": to_z(d), "week": week or week_start(d), "valid": valid, "errors": 0 if valid else 1,
            "warnings": 0, "codes": [] if valid else ["MSG_FORMAT"], "in_pr": False}


def dataset(commits, members=("A", "B"), deadline=None, generated=NOW, repo="o/r", group="G01"):
    return {"schema": 1, "generated_at": generated, "utc_offset_hours": 7, "repos": [
        {"repo": repo, "group_id": group, "deadline": deadline, "members": list(members)}],
        "commits": commits, "violations": [], "pull_requests": []}


def spread(member, n, end="2026-12-01T05:00:00Z", days=1):
    """n commit của `member`, cách nhau `days` ngày, commit cuối vào `end`."""
    e = parse_iso(end)
    return [commit(member, to_z(e - timedelta(days=days * i)), sha=f"{member}{i:03d}"[:7].ljust(7, "0")) for i in range(n)]


def rules(data, **cfg):
    return [(a["rule"], a["member"]) for a in an.detect_anomalies(data, an.AnomalyConfig(**cfg) if cfg else None)]


# ---------------- cấu hình ngưỡng ----------------
def test_anomaly_config_defaults_and_overrides():
    assert an.AnomalyConfig.from_dict(None).dominant_share == 0.6
    assert an.AnomalyConfig.from_dict({"inactive_days": 30}).inactive_days == 30


@pytest.mark.parametrize("raw", [{"nope": 1}, {"inactive_days": 0}, {"inactive_days": -3}, {"inactive_days": "14"},
                                 {"dominant_share": 1.5}, {"last_minute_share": 0}, {"imbalance_ratio": True}])
def test_anomaly_config_rejects_bad_values(raw):
    with pytest.raises(an.DatasetError):
        an.AnomalyConfig.from_dict(raw)


# ---------------- quy tắc 1: một người chiếm tỷ lệ quá cao ----------------
def test_dominant_threshold_depends_on_group_size():
    a = lambda n: spread("A", n, days=2)                                             # noqa: E731
    b = lambda n: spread("B", n, days=2, end="2026-12-01T06:00:00Z")                  # noqa: E731
    assert ("dominant_member", "A") not in rules(dataset(a(7) + b(3)))               # 70% = ngưỡng 70% của nhóm 2 người
    assert ("dominant_member", "A") in rules(dataset(a(8) + b(2)))
    c = lambda n: spread("C", n, days=2, end="2026-12-01T07:00:00Z")                  # noqa: E731
    three = ("A", "B", "C")
    assert ("dominant_member", "A") not in rules(dataset(a(6) + b(2) + c(2), three))  # đúng 60%: chưa vượt
    assert ("dominant_member", "A") in rules(dataset(a(7) + b(2) + c(1), three))


def test_too_few_commits_never_flags_anything():
    assert rules(dataset(spread("A", 5) + spread("B", 1, end="2026-12-01T06:00:00Z"))) == []


def test_unlisted_commits_do_not_count_towards_roster_share():
    cs = spread("A", 5, days=2) + spread("B", 5, days=2, end="2026-12-01T06:00:00Z") + spread("unlisted", 40, days=1)
    assert ("dominant_member", "A") not in rules(dataset(cs))


# ---------------- quy tắc 2: không hoạt động ----------------
def test_inactive_boundary_14_days():
    base = spread("A", 12, days=1, end="2026-12-02T05:00:00Z")                        # A hoạt động tới sát hiện tại
    ref = parse_iso(NOW)
    for gap, flagged in ((13, False), (14, True), (20, True)):
        b = commit("B", to_z(ref - timedelta(days=gap, minutes=1)), sha="b000000")
        got = ("inactive_member", "B") in rules(dataset(base + [b]))
        assert got is flagged, gap


def test_member_with_zero_commits_flagged_only_when_project_is_old_enough():
    old = spread("A", 12, days=2, end="2026-12-02T05:00:00Z")                         # kéo dài ~22 ngày
    young = spread("A", 12, days=0.5, end="2026-12-02T05:00:00Z")                     # chỉ ~5.5 ngày
    assert ("inactive_member", "B") in rules(dataset(old))
    assert ("inactive_member", "B") not in rules(dataset(young))
    msg = [a["message"] for a in an.detect_anomalies(dataset(old)) if a["rule"] == "inactive_member"][0]
    assert "chưa có commit nào" in msg


def test_deadline_in_the_past_freezes_the_reference_date():
    """Dự án đã nộp xong: không báo 'ngừng hoạt động' chỉ vì hôm nay cách hạn nộp rất lâu."""
    deadline = "2026-09-30T16:59:59Z"
    cs = spread("A", 12, days=1, end="2026-09-30T05:00:00Z") + [commit("B", "2026-09-27T05:00:00Z", sha="b000000")]
    assert ("inactive_member", "B") not in rules(dataset(cs, deadline=deadline))      # B commit trước hạn 3 ngày
    cs2 = spread("A", 12, days=1, end="2026-09-30T05:00:00Z") + [commit("B", "2026-09-05T05:00:00Z", sha="b000000")]
    assert ("inactive_member", "B") in rules(dataset(cs2, deadline=deadline))         # B ngừng 25 ngày trước hạn


def test_commits_after_deadline_are_ignored_by_rules():
    deadline = "2026-11-01T16:59:59Z"
    late = spread("A", 30, days=0.1, end="2026-11-20T05:00:00Z")                      # toàn bộ sau hạn nộp
    ok = spread("A", 5, days=2, end="2026-10-30T05:00:00Z") + spread("B", 5, days=2, end="2026-10-30T06:00:00Z")
    assert rules(dataset(ok + late, deadline=deadline)) == []


# ---------------- quy tắc 3: dồn sát hạn ----------------
def window_data(in_window, outside, hours_before=3):
    deadline = "2026-12-01T16:59:59Z"
    end = parse_iso(deadline)
    cs = [commit("A", to_z(end - timedelta(hours=hours_before, minutes=i)), sha=f"w{i:05d}") for i in range(in_window)]
    cs += [commit("B", to_z(end - timedelta(days=3 + i)), sha=f"o{i:05d}") for i in range(outside)]
    return dataset(cs, deadline=deadline, generated="2026-12-05T00:00:00Z")


@pytest.mark.parametrize("inside,outside,flagged", [
    (8, 12, True),      # 8/20 = 40%: đúng ngưỡng, đủ số commit
    (8, 13, False),     # 8/21 = 38%
    (7, 3, False),      # 70% nhưng chỉ 7 commit: chưa đủ số lượng
    (9, 5, True),
])
def test_last_minute_thresholds(inside, outside, flagged):
    assert (("last_minute", None) in rules(window_data(inside, outside))) is flagged


def test_last_minute_window_edge():
    end = parse_iso("2026-12-01T16:59:59Z")
    inside = [commit("A", to_z(end - timedelta(hours=23, minutes=59, seconds=i % 59)), sha=f"i{i:05d}") for i in range(8)]
    outside = [commit("A", to_z(end - timedelta(hours=24, minutes=1 + i)), sha=f"x{i:05d}") for i in range(8)]
    d = dataset(inside + outside, deadline="2026-12-01T16:59:59Z", generated="2026-12-05T00:00:00Z")
    found = [a for a in an.detect_anomalies(d) if a["rule"] == "last_minute"]
    assert found and found[0]["detail"]["window_commits"] == 8 and found[0]["detail"]["total"] == 16


def test_no_deadline_means_no_last_minute_rule():
    d = window_data(20, 0)
    assert ("last_minute", None) in rules(d)                  # có hạn nộp thì quy tắc chạy

    d["repos"][0]["deadline"] = None
    assert ("last_minute", None) not in rules(d)


# ---------------- quy tắc 4: chênh lệch ----------------
@pytest.mark.parametrize("hi,lo,flagged", [(8, 2, True), (7, 2, False), (40, 1, True), (10, 0, False)])
def test_imbalance_boundary(hi, lo, flagged):
    cs = spread("A", hi, days=1, end="2026-12-02T05:00:00Z") + spread("B", lo, days=1, end="2026-12-02T06:00:00Z")
    assert (("imbalance", None) in rules(dataset(cs))) is flagged


# ---------------- thông điệp ----------------
def test_messages_are_neutral_and_always_warnings():
    d = window_data(20, 2)
    d["commits"] += spread("A", 30, days=1, end="2026-11-20T05:00:00Z")
    for a in an.detect_anomalies(d):
        assert a["severity"] == "warning" and "gian lận" not in a["message"].lower()
        assert a["rule_label"] in an.RULE_LABELS.values()
    assert "không phải kết luận gian lận" in an.ANOMALY_NOTE


# ---------------- bộ lọc ----------------
def multi():
    cs = [commit("A", "2026-11-15T16:30:00Z", sha="a000001"),          # 23:30 ngày 15 giờ VN
          commit("A", "2026-11-15T17:30:00Z", sha="a000002"),          # 00:30 ngày 16 giờ VN
          commit("B", "2026-11-10T05:00:00Z", repo="o/q", sha="b000001"),
          commit("B", "2026-10-01T05:00:00Z", repo="o/q", valid=False, sha="b000002")]
    d = dataset(cs)
    d["repos"].append({"repo": "o/q", "group_id": "G02", "deadline": None, "members": ["B", "C"]})
    d["violations"] = [{"repo": "o/q", "sha": "b000002", "member": "B", "date": "2026-10-01T05:00:00Z",
                        "code": "MSG_FORMAT", "severity": "error", "message": "x"}]
    d["pull_requests"] = [{"repo": "o/q", "number": 1, "state": "merged", "created": "2026-10-02T00:00:00Z", "merged": None},
                          {"repo": "o/r", "number": 2, "state": "open", "created": "2026-11-01T00:00:00Z", "merged": None}]
    return d


def test_filter_by_repo_group_member():
    d = multi()
    assert len(an.filter_data(d, repo="o/q")["commits"]) == 2
    assert len(an.filter_data(d, group="G01")["commits"]) == 2
    assert [c["sha"] for c in an.filter_data(d, member="B")["commits"]] == ["b000001", "b000002"]
    assert an.filter_data(d, repo="o/q", member="A")["commits"] == []
    assert len(an.filter_data(d)["commits"]) == 4


def test_date_only_bounds_use_local_day_and_are_inclusive():
    d = multi()
    assert {c["sha"] for c in an.filter_data(d, until="2026-11-15")["commits"]} == {"a000001", "b000001", "b000002"}
    assert {c["sha"] for c in an.filter_data(d, since="2026-11-16")["commits"]} == {"a000002"}
    assert {c["sha"] for c in an.filter_data(d, since="2026-11-01", until="2026-11-30")["commits"]} == {"a000001", "a000002", "b000001"}


def test_filter_applies_to_violations_and_pull_requests():
    d = multi()
    v = an.filter_data(d, repo="o/q")
    assert len(v["violations"]) == 1 and [p["number"] for p in v["pull_requests"]] == [1]
    assert an.filter_data(d, since="2026-10-15")["violations"] == []
    assert [p["number"] for p in an.filter_data(d, since="2026-10-15")["pull_requests"]] == [2]


# ---------------- thống kê ----------------
def test_summary_numbers_and_rate():
    s = an.summarize(an.filter_data(multi()))
    assert (s["total_commits"], s["valid_commits"], s["invalid_commits"]) == (4, 3, 1)
    assert s["compliance_rate"] == 0.75 and s["members_total"] == 3        # A, B, C theo danh sách lớp
    assert s["pull_requests"] == {"total": 2, "open": 1, "merged": 1, "closed": 0}
    assert [v["code"] for v in s["violations_by_code"]] == ["MSG_FORMAT"]


def test_empty_view_has_no_rate_and_no_crash():
    s = an.summarize(an.filter_data(multi(), repo="nope/none"))
    assert s["total_commits"] == 0 and s["compliance_rate"] is None and s["by_week"] == [] and s["activity"] == []


def test_members_with_zero_commits_are_listed_but_not_under_member_filter():
    s = an.summarize(an.filter_data(multi()))
    assert {m["member"]: m["commits"] for m in s["by_member"]} == {"A": 2, "B": 2, "C": 0}
    s = an.summarize(an.filter_data(multi(), member="A"))
    assert [m["member"] for m in s["by_member"]] == ["A"] and s["members_total"] == 1


def test_weekly_series_fills_gaps_with_zero():
    s = an.summarize(an.filter_data(multi()))
    weeks = {w["week"]: w["commits"] for w in s["by_week"]}
    # a000001 (CN 23:30 giờ VN) và b000001 (thứ Ba) cùng tuần 09/11; a000002 (thứ Hai 00:30) sang tuần 16/11
    assert weeks["2026-09-28"] == 1 and weeks["2026-11-09"] == 2 and weeks["2026-11-16"] == 1
    assert weeks["2026-10-12"] == 0 and sum(weeks.values()) == 4          # tuần không có commit vẫn xuất hiện
    assert s["weeks"][0] == "2026-09-28" and len(s["weeks"]) == len(s["by_week"])


def test_activity_matrix_matches_weeks():
    s = an.summarize(an.filter_data(multi()))
    for row in s["activity"]:
        assert len(row["weeks"]) == len(s["weeks"])
    assert sum(sum(r["weeks"]) for r in s["activity"]) == 4


def test_validate_dataset_errors():
    for bad in (None, [], {}, {"schema": 2}, {"schema": 1, "repos": []}, {**dataset([]), "commits": "x"},
                {**dataset([]), "commits": [{"repo": "x"}]}):
        with pytest.raises(an.DatasetError):
            an.validate_dataset(bad)
    assert an.validate_dataset(dataset([]))


def test_labels_never_contain_personal_data_placeholders():
    assert all("@" not in v for v in an.VIOLATION_LABELS.values())
    assert an.label_for("UNKNOWN_CODE") == "UNKNOWN_CODE"
