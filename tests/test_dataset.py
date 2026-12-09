import json
import random

import pytest

from repo_guard.analytics import UNLISTED
from repo_guard.dataset import PullInfo, RepoInput, build_dataset, member_id
from repo_guard.models import CommitInfo
from repo_guard.timeutil import parse_iso
from conftest import A, B, C_OTHER_GROUP, FAKE_ROWS, TEST_KEY

NOW = parse_iso("2026-12-03T00:00:00Z")


def ci(author, msg, date, sha, committer=None, parents=("p",)):
    return CommitInfo(sha=sha, author_name="Tên Thật", author_email=author, committer_name="Tên Thật",
                      committer_email=committer or author, message=msg, parents=tuple(parents), date=date)


def sha(n):
    return f"{n:07x}".ljust(40, "0")


def build(commits, cfg, rk, group="G01", pulls=(), pr_shas=(), **kw):
    roster, key = rk
    return build_dataset([RepoInput("org/g01", group, kw.pop("deadline", None), commits, list(pulls), set(pr_shas))],
                         cfg, roster, key, NOW, kw.pop("source", "test"), **kw)


def by_sha(data):
    return {c["sha"]: c for c in data["commits"]}


# ---------------- phân loại dùng đúng bộ kiểm tra của lõi ----------------
def test_classification_matches_core_checks(cfg, roster_and_key):
    cs = [ci(A, "feat: ok", "2026-10-05T10:00:00+07:00", sha(1)),
          ci(A, "update stuff", "2026-10-05T11:00:00+07:00", sha(2)),
          ci("2499999999999@student.tdmu.edu.vn", "feat: x", "2026-10-05T12:00:00+07:00", sha(3)),
          ci(C_OTHER_GROUP, "feat: x", "2026-10-05T13:00:00+07:00", sha(4)),
          ci(A, "feat: pair", "2026-10-05T14:00:00+07:00", sha(5), committer=B),
          ci(A, "feat: web merge", "2026-10-05T15:00:00+07:00", sha(6), committer="noreply@github.com")]
    c = by_sha(build(cs, cfg, roster_and_key))
    assert (c[sha(1)[:7]]["valid"], c[sha(1)[:7]]["codes"]) == (True, [])
    assert (c[sha(2)[:7]]["valid"], c[sha(2)[:7]]["codes"]) == (False, ["MSG_FORMAT"])
    assert c[sha(3)[:7]]["member"] == UNLISTED and c[sha(3)[:7]]["codes"] == ["ID_UNLISTED"]
    assert c[sha(4)[:7]]["codes"] == ["ID_CROSS_GROUP"] and c[sha(4)[:7]]["member"] != UNLISTED
    assert c[sha(5)[:7]]["valid"] is True and (c[sha(5)[:7]]["errors"], c[sha(5)[:7]]["warnings"]) == (0, 1)
    assert c[sha(6)[:7]]["valid"] is True and c[sha(6)[:7]]["codes"] == []


def test_violation_rows_cover_every_code_with_generic_labels(cfg, roster_and_key):
    d = build([ci(A, "Feat: " + "x" * 80, "2026-10-05T10:00:00+07:00", sha(1))], cfg, roster_and_key)
    assert {v["code"] for v in d["violations"]} == {"MSG_BAD_TYPE", "MSG_TOO_LONG"}
    assert all(v["message"] and "@" not in v["message"] and v["severity"] == "error" for v in d["violations"])


def test_merge_commits_and_instructor_commits_are_excluded(cfg, roster_and_key):
    cfg.exempt_author_emails = ["gv@example.edu"]
    cs = [ci(A, "Merge branch x", "2026-10-05T10:00:00+07:00", sha(1), parents=("a", "b")),
          ci("gv@example.edu", "starter", "2026-10-05T11:00:00+07:00", sha(2)),
          ci(A, "feat: real", "2026-10-05T12:00:00+07:00", sha(3))]
    assert [c["sha"] for c in build(cs, cfg, roster_and_key)["commits"]] == [sha(3)[:7]]


def test_member_ids_are_stable_pseudonyms(cfg, roster_and_key):
    roster, _ = roster_and_key
    d = build([ci(A, "feat: a", "2026-10-05T10:00:00+07:00", sha(1)), ci(B, "feat: b", "2026-10-05T11:00:00+07:00", sha(2))],
             cfg, roster_and_key)
    ids = {e.hmac_mssv[:8] for e in roster.entries if e.group_id == "G01"}
    assert d["repos"][0]["members"] == sorted("SV-" + i for i in ids)
    assert {c["member"] for c in d["commits"]} == {"SV-" + i for i in ids}
    assert member_id(roster.entries[0]) == "SV-" + roster.entries[0].hmac_mssv[:8]


# ---------------- quyền riêng tư ----------------
def test_output_contains_no_personal_data(cfg, roster_and_key):
    secret_subject = "feat: thêm chức năng của bạn Nguyễn Văn Bí Mật"
    cs = [ci(A, secret_subject, "2026-10-05T10:00:00+07:00", sha(1)),
          ci("stranger@gmail.com", "update", "2026-10-05T11:00:00+07:00", sha(2))]
    d = build(cs, cfg, roster_and_key, errors=[])
    blob = json.dumps(d, ensure_ascii=False)
    for forbidden in [r["email"] for r in FAKE_ROWS] + [r["mssv"] for r in FAKE_ROWS] + [r["name"] for r in FAKE_ROWS] + [
            "stranger@gmail.com", "gmail", "Nguyễn Văn Bí Mật", secret_subject, "Tên Thật", sha(1), TEST_KEY]:
        assert forbidden not in blob, forbidden
    assert sha(1)[:7] in blob           # chỉ giữ 7 ký tự đầu của SHA


# ---------------- lọc, khử trùng, ngày giờ ----------------
def test_since_filter_dedupe_and_bad_dates(cfg, roster_and_key):
    cs = [ci(A, "feat: old", "2026-09-01T10:00:00+07:00", sha(1)),
          ci(A, "feat: new", "2026-10-05T10:00:00+07:00", sha(2)),
          ci(A, "feat: new", "2026-10-05T10:00:00+07:00", sha(2)),          # trùng SHA
          ci(A, "feat: bad date", "không phải ngày", sha(3))]
    d = build(cs, cfg, roster_and_key, since="2026-10-01")
    assert [c["sha"] for c in d["commits"]] == [sha(2)[:7]]
    assert any(sha(3)[:7] in n for n in d["notes"])


def test_dates_weeks_and_deadline_are_normalised(cfg, roster_and_key):
    d = build([ci(A, "feat: a", "2026-09-13T23:30:00+07:00", sha(1)),      # Chủ nhật 23:30 giờ VN
               ci(A, "feat: b", "2026-09-14T00:30:00+07:00", sha(2))], cfg, roster_and_key, deadline="2026-12-20")
    c = by_sha(d)
    assert c[sha(1)[:7]]["date"] == "2026-09-13T16:30:00Z" and c[sha(1)[:7]]["week"] == "2026-09-07"
    assert c[sha(2)[:7]]["week"] == "2026-09-14"
    assert d["repos"][0]["deadline"] == "2026-12-20T16:59:59Z"               # hết ngày 20 giờ VN


def test_pull_requests_and_in_pr_flag(cfg, roster_and_key):
    d = build([ci(A, "feat: a", "2026-10-05T10:00:00+07:00", sha(1)), ci(A, "feat: b", "2026-10-06T10:00:00+07:00", sha(2))],
              cfg, roster_and_key, pulls=[PullInfo(1, "merged", "2026-10-05T00:00:00Z", "2026-10-07T00:00:00Z"),
                                          PullInfo(2, "open", "2026-10-08T00:00:00+07:00")], pr_shas={sha(1)})
    c = by_sha(d)
    assert c[sha(1)[:7]]["in_pr"] is True and c[sha(2)[:7]]["in_pr"] is False
    assert [(p["number"], p["state"], p["created"], p["merged"]) for p in d["pull_requests"]] == [
        (1, "merged", "2026-10-05T00:00:00Z", "2026-10-07T00:00:00Z"), (2, "open", "2026-10-07T17:00:00Z", None)]


def test_output_is_deterministic_and_order_independent(cfg, roster_and_key):
    cs = [ci(A if i % 2 else B, "feat: x" if i % 3 else "bad", f"2026-10-{5 + i % 20:02d}T10:00:00+07:00", sha(i)) for i in range(1, 30)]
    first = build(cs, cfg, roster_and_key)
    shuffled = list(cs)
    random.Random(1).shuffle(shuffled)
    assert json.dumps(build(shuffled, cfg, roster_and_key), sort_keys=True) == json.dumps(first, sort_keys=True)


def test_metadata_errors_and_anomalies_are_included(cfg, roster_and_key):
    d = build([ci(A, "feat: a", "2026-10-05T10:00:00+07:00", sha(1))], cfg, roster_and_key, source="github-api",
              errors=[{"repo": "org/x", "message": "boom"}])
    assert d["schema"] == 1 and d["source"] == "github-api" and d["generated_at"] == "2026-12-03T00:00:00Z"
    assert d["collect_errors"] == [{"repo": "org/x", "message": "boom"}] and d["anomalies"] == []
    assert d["anomaly_config"]["inactive_days"] == 14 and "gian lận" in d["anomaly_note"]


@pytest.mark.parametrize("bad_deadline", ["không phải ngày", "2026-99-99"])
def test_bad_deadline_is_rejected(cfg, roster_and_key, bad_deadline):
    with pytest.raises(ValueError):
        build([], cfg, roster_and_key, deadline=bad_deadline)
