"""Dữ liệu MẪU để trình diễn (hoàn toàn giả lập, không có người thật).

Dữ liệu được sinh bằng cách đưa các commit giả qua ĐÚNG quy trình dựng dữ liệu thật (build_dataset), nên các con số
hợp lệ/vi phạm và các cảnh báo là kết quả tính toán, không phải số gõ tay.

Ba nhóm minh họa: G01 làm đều (không cảnh báo); G02 một người làm gần hết và một người ngừng hoạt động;
G03 dồn commit sát hạn và một thành viên chưa có commit nào.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analytics import SCHEMA_VERSION
from .config import Config
from .dataset import PullInfo, RepoInput, build_dataset
from .hmac_roster import build_roster
from .models import CommitInfo
from .timeutil import parse_iso

DEMO_KEY = "demo-only-key-0123456789abcdef0123456789"   # khóa công khai chỉ dùng cho dữ liệu mẫu
DEMO_NOW = "2026-12-03T05:00:00Z"
DEMO_START = "2026-09-07"                                 # thứ Hai đầu kỳ
_TZ = timezone(timedelta(hours=7))
_GOOD = ["feat(core): add module {n}", "fix(api): handle edge case {n}", "docs: update guide {n}",
         "test(unit): add cases {n}", "refactor(ui): simplify view {n}", "chore: update config {n}"]
_BAD = ["update code {n}", "fix bug {n}", "Feat: new thing {n}", "feat:", "done {n}"]
GROUPS = {"G01": (4, "demo-org/g01-quan-ly-sach", "2026-12-20"),
          "G02": (3, "demo-org/g02-ban-hang", "2026-12-20"),
          "G03": (3, "demo-org/g03-dat-lich", "2026-11-30")}


def _mssv(g: int, m: int) -> str:
    return f"2400000{g:02d}{m:02d}00"


def demo_rows() -> list[dict]:
    rows = []
    for gi, (gid, (size, _repo, _dl)) in enumerate(GROUPS.items(), start=1):
        for m in range(1, size + 1):
            rows.append({"mssv": _mssv(gi, m), "name": f"Sinh viên {gid}-{m}",
                         "email": f"{_mssv(gi, m)}@student.tdmu.edu.vn", "group_id": gid})
    return rows


def _sha(repo: str, i: int) -> str:
    return hashlib.sha1(f"{repo}:{i}".encode()).hexdigest()


def generate(now: str = DEMO_NOW) -> dict:
    rng = random.Random(20261203)
    rows = demo_rows()
    roster, _ = build_roster(rows, DEMO_KEY)
    emails = {gid: [r["email"] for r in rows if r["group_id"] == gid] for gid in GROUPS}
    start = datetime.fromisoformat(DEMO_START).replace(tzinfo=_TZ)
    now_dt = parse_iso(now)
    inputs = []
    for gi, (gid, (size, repo, deadline)) in enumerate(GROUPS.items(), start=1):
        plan: list[tuple[datetime, str]] = []          # (thời điểm, email tác giả)
        deadline_dt = parse_iso(deadline, 7, end_of_day=True)
        for week in range(13):
            for m, email in enumerate(emails[gid], start=1):
                if gid == "G01":
                    n = rng.randint(1, 4)
                elif gid == "G02":
                    n = rng.randint(4, 7) if m == 1 else (rng.randint(1, 2) if m == 2 and week < 9 else
                                                          (0 if m == 2 else rng.randint(1, 2)))
                else:                                   # G03: thưa thớt, thành viên 3 không làm gì
                    n = 0 if m == 3 else (1 if rng.random() < 0.8 else 0)
                for _ in range(n):
                    t = start + timedelta(weeks=week, days=rng.randint(0, 4), hours=rng.randint(8, 21),
                                          minutes=rng.randint(0, 59))
                    if t.astimezone(timezone.utc) <= min(now_dt, deadline_dt):
                        plan.append((t, email))
        if gid == "G03":                                # dồn sát hạn: 30 commit trong 20 giờ cuối
            for _ in range(30):
                t = deadline_dt.astimezone(_TZ) - timedelta(minutes=rng.randint(10, 20 * 60))
                plan.append((t, emails[gid][rng.randint(0, 1)]))
        plan.sort(key=lambda x: x[0])
        bad_rate = {"G01": 0.08, "G02": 0.25, "G03": 0.35}[gid]
        other = [e for g, es in emails.items() if g != gid for e in es]
        commits = []
        for i, (t, email) in enumerate(plan):
            good = rng.random() >= bad_rate
            msg = rng.choice(_GOOD if good else _BAD).format(n=i)
            author = committer = email
            if not good and rng.random() < 0.3:                      # lỗi định danh
                kind = rng.choice(["unlisted", "cross", "noreply", "mismatch"])
                if kind == "unlisted":
                    author = committer = "2499999999999@student.tdmu.edu.vn"
                elif kind == "cross":
                    author = committer = rng.choice(other)
                elif kind == "noreply":
                    author = committer = "10000+demo@users.noreply.github.com"
                else:
                    committer = rng.choice([e for e in emails[gid] if e != email])
            commits.append(CommitInfo(_sha(repo, i), "Demo", author, "Demo", committer, msg, ("p",),
                                      t.isoformat()))
        pulls = []
        for n in range(1, 9):
            created = (start + timedelta(weeks=n + 1)).astimezone(timezone.utc)
            state = rng.choice(["merged", "merged", "merged", "closed", "open"])
            pulls.append(PullInfo(n, state, created.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                  (created + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ") if state == "merged" else None))
        pr_shas = {c.sha for c in commits[::2]}
        inputs.append(RepoInput(repo, gid, deadline, commits, pulls, pr_shas))
    data = build_dataset(inputs, Config().validate(), roster, DEMO_KEY.encode(), now_dt, source="demo")
    assert data["schema"] == SCHEMA_VERSION
    return data


def write_demo(out_dir: str | Path) -> list[Path]:
    """Ghi data.json, data.js và mapping.demo.csv (bảng ánh xạ giả để thử chức năng hiện tên trên Dashboard)."""
    from .collect import write_outputs
    out = Path(out_dir)
    paths = write_outputs(generate(), out)
    roster, mapping = build_roster(demo_rows(), DEMO_KEY)
    mp = out / "mapping.demo.csv"
    with mp.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["hmac_mssv", "mssv", "name", "email", "group_id"])
        w.writeheader()
        w.writerows(mapping)
    return paths + [mp]


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(generate()["anomalies"], ensure_ascii=False, indent=2))
