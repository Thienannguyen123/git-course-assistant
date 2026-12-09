"""Giao diện dòng lệnh: python -m repo_guard <lệnh>

Mã thoát: 0 = đạt, 1 = có vi phạm, 2 = lỗi sử dụng/cấu hình.
Git Hooks: setup / uninstall / status (lệnh 'hook' do Git tự gọi, không chạy tay).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, ci, collect, demo_data, hmac_roster, hooks, render, report
from .checker import check_commits, summarize
from .checks.identity import VALID, classify_email
from .checks.branch import check_branch_name
from .checks.commit_message import check_commit_message
from .analytics import DatasetError
from .config import ConfigError, load_config
from .gitlog import GitError, get_ident, range_args, read_commits
from .hmac_roster import RosterError
from .models import ERROR
from .utils import use_utf8_streams


def _cmd_keygen(args) -> int:
    print(hmac_roster.generate_key())
    print("# Lưu chuỗi trên vào GitHub Secrets với tên REPO_GUARD_HMAC_KEY và giữ bản sao an toàn "
          "ngoài repo. KHÔNG commit khóa.", file=sys.stderr)
    return 0


def _cmd_roster_build(args) -> int:
    key = hmac_roster.get_key_from_env(args.key_env)
    rows = hmac_roster.read_roster_csv(args.csv)
    roster, mapping = hmac_roster.build_roster(rows, key)
    Path(args.out).write_text(roster.to_json(), encoding="utf-8")
    hmac_roster.write_mapping(args.mapping, mapping)
    print(f"Đã tạo {args.out} ({len(roster)} thành viên, không chứa dữ liệu thô).")
    print(f"Đã tạo {args.mapping}: bảng ánh xạ NGOẠI TUYẾN - chỉ giữ trên máy giảng viên, "
          "không commit lên GitHub.")
    return 0


def _cmd_check_message(args) -> int:
    cfg = load_config(args.config)
    if args.file == "-":
        text = sys.stdin.read()
    else:
        try:
            text = Path(args.file).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"Không đọc được file thông điệp: {exc}", file=sys.stderr)
            return 2
    violations = check_commit_message(text, cfg, strip_comments=args.strip_comments)
    if violations:
        print(render.format_violations(violations))
    return 1 if any(v.severity == ERROR for v in violations) else 0


def _cmd_check_branch(args) -> int:
    violations = check_branch_name(args.name, load_config(args.config))
    if violations:
        print(render.format_violations(violations))
    return 1 if violations else 0


def _cmd_check_range(args) -> int:
    cfg = load_config(args.config)
    roster = key = None
    group = args.group or os.environ.get("ASSIGNED_GROUP_ID") or None
    if args.roster:
        roster = hmac_roster.Roster.load(args.roster)
        key = hmac_roster.get_key_from_env(args.key_env)
        if not group:
            print("Cảnh báo: chưa có --group/ASSIGNED_GROUP_ID, bỏ qua kiểm tra chéo nhóm.",
                  file=sys.stderr)
    base = args.base or os.environ.get("BASE_SHA")
    head = args.head or os.environ.get("HEAD_SHA") or "HEAD"
    commits = read_commits(range_args(base, head, args.default_branch))
    results = check_commits(commits, cfg, roster, key, group)
    print(render.format_json(results) if args.format == "json" else render.format_text(results))
    return 0 if summarize(results)["passed"] else 1


def _cmd_setup(args) -> int:
    for line in hooks.install(force=args.force):
        print(line)
    _, email = get_ident("AUTHOR")
    if classify_email(email, load_config(args.config)) != VALID:
        print(f"\nLưu ý: email Git hiện tại ({email or 'chưa đặt'}) chưa đúng định dạng email sinh viên, "
              "commit sẽ bị chặn. Đặt lại bằng:\n  git config user.email \"MSSV@student.tdmu.edu.vn\"")
    print("\nHoàn tất. Từ giờ mỗi lần commit/push sẽ được kiểm tra. Gỡ bằng: python -m repo_guard uninstall")
    return 0


def _cmd_uninstall(args) -> int:
    for line in hooks.uninstall():
        print(line)
    return 0


def _cmd_status(args) -> int:
    for name, state in hooks.status().items():
        print(f"{name:<11} {state}")
    return 0


def _cmd_ci(args) -> int:
    return ci.run_ci(args.mode, args.roster, comment=not args.no_comment, status=not args.no_status)


def _cmd_collect(args) -> int:
    return collect.run_collect(args.config_file, args.out, token_env=args.token_env)


def _cmd_demo_data(args) -> int:
    for p in demo_data.write_demo(args.out):
        print(f"Đã ghi {p}")
    print("Đây là dữ liệu MẪU giả lập, không có người thật.")
    return 0


def _cmd_report(args) -> int:
    data = report.load_data(args.data)
    view = report.make_view(data, args.repo, args.group, args.member, args.since, args.until)
    labels = report.load_mapping(args.mapping) if args.mapping else None
    if labels:
        print("Lưu ý: báo cáo dùng tên thật từ bảng ánh xạ nên CHỨA THÔNG TIN CÁ NHÂN; không đưa lên GitHub.")
    if not args.out and not args.csv_dir:
        args.out = "bao-cao.xlsx"
    if args.out:
        print(f"Đã ghi {report.write_xlsx(data, view, args.out, labels)}")
    if args.csv_dir:
        for p in report.write_csv_dir(data, view, args.csv_dir, labels):
            print(f"Đã ghi {p}")
    print(f"Phạm vi: {len(view['commits'])} commit, {len(view['repos'])} repo.")
    return 0


def _cmd_hook(args) -> int:
    return hooks.run_hook(args.name, args.hook_args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="repo_guard", description=__doc__.splitlines()[0])
    p.add_argument("--version", action="version", version=f"repo_guard {__version__}")
    p.add_argument("--config", help="đường dẫn .repo-guard.json (mặc định: thư mục hiện tại)")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("roster", help="quản lý danh sách lớp HMAC")
    rs = r.add_subparsers(dest="roster_command", required=True)
    rs.add_parser("keygen", help="sinh khóa HMAC 256-bit").set_defaults(func=_cmd_keygen)
    b = rs.add_parser("build", help="tạo roster.hmac.json + bảng ánh xạ ngoại tuyến từ CSV")
    b.add_argument("--csv", required=True, help="roster.csv (mssv,name,email,group_id)")
    b.add_argument("--out", default="roster.hmac.json")
    b.add_argument("--mapping", default="mapping.private.csv")
    b.add_argument("--key-env", default=hmac_roster.KEY_ENV_VAR)
    b.set_defaults(func=_cmd_roster_build)

    m = sub.add_parser("check-message", help="kiểm tra thông điệp commit")
    m.add_argument("file", help="file chứa thông điệp, hoặc '-' để đọc stdin")
    m.add_argument("--strip-comments", action="store_true", help="bỏ dòng '#' (file của commit-msg hook)")
    m.set_defaults(func=_cmd_check_message)

    br = sub.add_parser("check-branch", help="kiểm tra tên nhánh")
    br.add_argument("name")
    br.set_defaults(func=_cmd_check_branch)

    c = sub.add_parser("check-range", help="kiểm tra dải commit (dùng trong GitHub Actions)")
    c.add_argument("--base", help="BASE_SHA (mặc định: biến môi trường BASE_SHA)")
    c.add_argument("--head", help="HEAD_SHA (mặc định: biến môi trường HEAD_SHA hoặc HEAD)")
    c.add_argument("--default-branch", default="main")
    c.add_argument("--roster", help="roster.hmac.json; có thì bật đối chiếu HMAC (cần khóa trong env)")
    c.add_argument("--group", help="Group_ID của repo (mặc định: biến ASSIGNED_GROUP_ID)")
    c.add_argument("--key-env", default=hmac_roster.KEY_ENV_VAR)
    c.add_argument("--format", choices=["text", "json"], default="text")
    c.set_defaults(func=_cmd_check_range)

    st = sub.add_parser("setup", help="cài 3 Git Hooks vào kho Git hiện tại")
    st.add_argument("--force", action="store_true", help="sao lưu rồi thay hook sẵn có của bạn")
    st.set_defaults(func=_cmd_setup)
    sub.add_parser("uninstall", help="gỡ các Git Hooks của repo-guard").set_defaults(func=_cmd_uninstall)
    sub.add_parser("status", help="xem trạng thái cài đặt hook").set_defaults(func=_cmd_status)
    cp = sub.add_parser("ci", help="chạy trong GitHub Actions (đọc sự kiện từ biến môi trường)")
    cp.add_argument("--mode", choices=["hmac", "local"], required=True,
                    help="hmac: đối chiếu danh sách lớp bằng khóa bí mật; local: chỉ kiểm tra định dạng")
    cp.add_argument("--roster", default="roster.hmac.json")
    cp.add_argument("--no-comment", action="store_true", help="không bình luận trên PR")
    cp.add_argument("--no-status", action="store_true", help="không đặt trạng thái commit")
    cp.set_defaults(func=_cmd_ci)
    co = sub.add_parser("collect", help="thu thập dữ liệu từ GitHub/bản sao Git cho Dashboard (máy giảng viên)")
    co.add_argument("--config-file", "--config", dest="config_file", default="dashboard.config.json")
    co.add_argument("--out", default="dashboard/data")
    co.add_argument("--token-env", default="GITHUB_TOKEN", help="tên biến môi trường chứa token đọc repo")
    co.set_defaults(func=_cmd_collect)
    dd = sub.add_parser("demo-data", help="sinh dữ liệu MẪU giả lập để trình diễn Dashboard")
    dd.add_argument("--out", default="dashboard/data")
    dd.set_defaults(func=_cmd_demo_data)
    rp = sub.add_parser("report", help="xuất báo cáo Excel/CSV từ dữ liệu Dashboard")
    rp.add_argument("--data", default="dashboard/data/data.json")
    rp.add_argument("--out", help="file .xlsx đầu ra (mặc định bao-cao.xlsx nếu không có --csv-dir)")
    rp.add_argument("--csv-dir", help="thư mục xuất các file CSV")
    rp.add_argument("--repo"); rp.add_argument("--group"); rp.add_argument("--member")
    rp.add_argument("--since", help="YYYY-MM-DD"); rp.add_argument("--until", help="YYYY-MM-DD")
    rp.add_argument("--mapping", help="mapping.private.csv: thay mã giả danh bằng tên thật (báo cáo sẽ chứa dữ liệu cá nhân)")
    rp.set_defaults(func=_cmd_report)
    hk = sub.add_parser("hook", help=argparse.SUPPRESS)
    hk.add_argument("name")
    hk.add_argument("hook_args", nargs=argparse.REMAINDER)
    hk.set_defaults(func=_cmd_hook)
    return p


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()  # console/pipe Windows mặc định không phải UTF-8
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, RosterError, GitError, hooks.HookError, DatasetError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
