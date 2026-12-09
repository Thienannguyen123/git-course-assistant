"""Xuất báo cáo CSV và Excel từ dữ liệu Dashboard (đã lọc theo repository/nhóm/thành viên/thời gian).

Excel: các số tổng hợp là CÔNG THỨC tham chiếu bảng 'Commit' (đổi dữ liệu thì tự tính lại); font Arial; các số đầu vào
không suy ra được từ bảng (số thành viên, số PR) và các ngưỡng cảnh báo được ghi chú ngay cạnh.
CSV: UTF-8 có BOM (Excel trên Windows mở đúng tiếng Việt); ô bắt đầu bằng = + - @ được chèn dấu ' phía trước để
không bị Excel hiểu là công thức (CSV injection).
"""
from __future__ import annotations

import csv
import json
from datetime import timedelta
from pathlib import Path

from .analytics import RULE_LABELS, DatasetError, filter_data, summarize, validate_dataset
from .timeutil import parse_iso

STATUS_OK, STATUS_BAD = "Hợp lệ", "Vi phạm"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def load_data(path: str | Path) -> dict:
    try:
        return validate_dataset(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        if isinstance(exc, DatasetError):
            raise
        raise DatasetError(f"Không đọc được dữ liệu {path}: {exc}") from exc


def load_mapping(path: str | Path) -> dict[str, str]:
    """mapping.private.csv -> {'SV-xxxxxxxx': 'Tên (MSSV)'}. File này chứa thông tin cá nhân."""
    out: dict[str, str] = {}
    try:
        with Path(path).open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                out["SV-" + row["hmac_mssv"][:8]] = f"{row['name']} ({row['mssv']})"
    except (OSError, KeyError, csv.Error) as exc:
        raise DatasetError(f"Không đọc được bảng ánh xạ {path}: {exc}") from exc
    return out


def safe_cell(value):
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def week_label(week: str) -> str:
    return f"Tuần {week}"      # có chữ đứng trước để COUNTIFS không hiểu nhầm là ngày/số


def build_tables(data: dict, view: dict, labels: dict[str, str] | None = None) -> dict:
    """Các bảng của báo cáo (giá trị thuần). `labels` thay mã giả danh bằng tên thật nếu có bảng ánh xạ."""
    labels = labels or {}
    mem = lambda m: labels.get(m, m)                                   # noqa: E731
    group = {r["repo"]: r["group_id"] for r in data["repos"]}
    s = summarize(view)
    names = {v["member"] for v in view["violations"]} | {c["member"] for c in view["commits"]}
    scope = {r["repo"] for r in view["repos"]}
    flt = view["filters"]
    anomalies = [a for a in data.get("anomalies", []) if a["repo"] in scope
                 and (not flt["member"] or a["member"] in (None, flt["member"]))]

    def text(msg: str) -> str:
        for m in sorted(names | {m for r in view["repos"] for m in r["members"]}, key=len, reverse=True):
            msg = msg.replace(m, mem(m))
        return msg

    off = timedelta(hours=data.get("utc_offset_hours", 7))
    return {
        "summary": s, "anomalies_all": anomalies, "scope_repos": view["repos"],
        "commits": [[c["repo"], group.get(c["repo"], ""), c["sha"], mem(c["member"]),
                     (parse_iso(c["date"]) + off).replace(tzinfo=None), week_label(c["week"]),
                     STATUS_OK if c["valid"] else STATUS_BAD, c["errors"], c["warnings"],
                     "; ".join(c["codes"]), "Có" if c["in_pr"] else "Không"] for c in view["commits"]],
        "violations": [[v["repo"], group.get(v["repo"], ""), v["sha"], mem(v["member"]),
                        (parse_iso(v["date"]) + off).replace(tzinfo=None), v["code"],
                        "Lỗi" if v["severity"] == "error" else "Cảnh báo", v["message"]] for v in view["violations"]],
        "members": [[mem(m["member"]), m["commits"], m["valid"], m["invalid"]] for m in s["by_member"]],
        "weeks": [[week_label(w["week"]), w["commits"], w["valid"], w["invalid"]] for w in s["by_week"]],
        "anomalies": [[a["repo"], a["group_id"], a["rule_label"], mem(a["member"]) if a["member"] else "",
                       text(a["message"])] for a in anomalies],
    }


# ======================= CSV =======================
def write_csv_dir(data: dict, view: dict, out_dir: str | Path, labels: dict[str, str] | None = None) -> list[Path]:
    t = build_tables(data, view, labels)
    s = t["summary"]
    rate = "" if s["compliance_rate"] is None else f"{s['compliance_rate']:.4f}"
    sheets = {
        "tong-quan.csv": (["Chỉ số", "Giá trị"], [
            ["Tổng số commit", s["total_commits"]], ["Commit hợp lệ", s["valid_commits"]],
            ["Commit vi phạm", s["invalid_commits"]], ["Tỷ lệ tuân thủ", rate],
            ["Tổng số thành viên", s["members_total"]], ["Tổng số Pull Request", s["pull_requests"]["total"]],
            ["Cảnh báo bất thường", len(t["anomalies"])]]),
        "commit.csv": (["Repo", "Nhóm", "SHA", "Thành viên", "Ngày (giờ địa phương)", "Tuần", "Trạng thái",
                        "Số lỗi", "Số cảnh báo", "Mã lỗi", "Qua PR"], t["commits"]),
        "vi-pham.csv": (["Repo", "Nhóm", "SHA", "Thành viên", "Ngày (giờ địa phương)", "Mã lỗi", "Mức độ", "Mô tả"],
                        t["violations"]),
        "thanh-vien.csv": (["Thành viên", "Số commit", "Hợp lệ", "Vi phạm"], t["members"]),
        "theo-tuan.csv": (["Tuần", "Số commit", "Hợp lệ", "Vi phạm"], t["weeks"]),
        "canh-bao.csv": (["Repo", "Nhóm", "Quy tắc", "Thành viên", "Nội dung"], t["anomalies"]),
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (header, rows) in sheets.items():
        p = out / name
        with p.open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            for row in rows:
                w.writerow([safe_cell(v.strftime("%Y-%m-%d %H:%M") if hasattr(v, "strftime") else v) for v in row])
        paths.append(p)
    return paths


# ======================= Excel =======================
def write_xlsx(data: dict, view: dict, path: str | Path, labels: dict[str, str] | None = None) -> Path:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.workbook.properties import CalcProperties
    except ImportError as exc:  # pragma: no cover
        raise DatasetError("Thiếu thư viện openpyxl. Cài bằng: pip install openpyxl") from exc

    t = build_tables(data, view, labels)
    s, n_commits = t["summary"], len(t["commits"])
    last = max(n_commits + 1, 2)                           # hàng cuối của vùng công thức (luôn >= 2)
    alast = max(len(t["anomalies"]) + 1, 2)
    flt = view["filters"]
    wb = Workbook()
    ov = wb.active
    ov.title = "Tổng quan"
    sheets = {name: wb.create_sheet(name) for name in ("Thành viên", "Theo tuần", "Vi phạm", "Cảnh báo", "Commit")}
    head_fill = PatternFill("solid", start_color="D9E2F3")

    def table(ws, header, rows, widths):
        ws.append(header)
        for r in rows:
            ws.append([safe_cell(v) for v in r])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{chr(64 + len(header))}{max(len(rows) + 1, 2)}"
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for c in ws[1]:
            c.font, c.fill = Font(name="Arial", bold=True, size=10), head_fill

    # --- Commit (dữ liệu gốc; mọi công thức tham chiếu về đây) ---
    cs = sheets["Commit"]
    table(cs, ["Repo", "Nhóm", "SHA", "Thành viên", "Ngày (giờ địa phương)", "Tuần", "Trạng thái", "Số lỗi",
               "Số cảnh báo", "Mã lỗi", "Qua PR"], t["commits"], [28, 8, 10, 26, 20, 18, 12, 8, 12, 36, 8])
    for row in cs.iter_rows(min_row=2, min_col=5, max_col=5):
        row[0].number_format = "yyyy-mm-dd hh:mm"
    cs_rng = lambda col: f"Commit!${col}$2:${col}${last}"                    # noqa: E731

    # --- Thành viên ---
    ms = sheets["Thành viên"]
    table(ms, ["Thành viên", "Số commit", "Hợp lệ", "Vi phạm", "Tỷ lệ tuân thủ", "Tỷ trọng commit"],
          [[r[0]] for r in t["members"]], [30, 12, 10, 10, 16, 16])
    for i in range(2, len(t["members"]) + 2):
        ms[f"B{i}"] = f"=COUNTIFS({cs_rng('D')},$A{i})"
        ms[f"C{i}"] = f'=COUNTIFS({cs_rng("D")},$A{i},{cs_rng("G")},"{STATUS_OK}")'
        ms[f"D{i}"] = f"=B{i}-C{i}"
        ms[f"E{i}"] = f"=IF(B{i}=0,0,C{i}/B{i})"
        ms[f"F{i}"] = f"=IF('Tổng quan'!$B$4=0,0,B{i}/'Tổng quan'!$B$4)"
        ms[f"E{i}"].number_format = ms[f"F{i}"].number_format = "0.0%"

    # --- Theo tuần ---
    ws_ = sheets["Theo tuần"]
    table(ws_, ["Tuần (bắt đầu thứ Hai)", "Số commit", "Hợp lệ", "Vi phạm"], [[r[0]] for r in t["weeks"]], [26, 12, 10, 10])
    for i in range(2, len(t["weeks"]) + 2):
        ws_[f"B{i}"] = f"=COUNTIFS({cs_rng('F')},$A{i})"
        ws_[f"C{i}"] = f'=COUNTIFS({cs_rng("F")},$A{i},{cs_rng("G")},"{STATUS_OK}")'
        ws_[f"D{i}"] = f"=B{i}-C{i}"

    table(sheets["Vi phạm"], ["Repo", "Nhóm", "SHA", "Thành viên", "Ngày (giờ địa phương)", "Mã lỗi", "Mức độ", "Mô tả"],
          t["violations"], [28, 8, 10, 26, 20, 22, 10, 48])
    for row in sheets["Vi phạm"].iter_rows(min_row=2, min_col=5, max_col=5):
        row[0].number_format = "yyyy-mm-dd hh:mm"

    # --- Cảnh báo bất thường (giá trị do thuật toán quy tắc tính, không phải công thức) ---
    al = sheets["Cảnh báo"]
    table(al, ["Repo", "Nhóm", "Quy tắc", "Thành viên", "Nội dung"], t["anomalies"], [28, 8, 44, 26, 100])
    r0 = max(len(t["anomalies"]) + 1, 2) + 2
    al[f"A{r0}"] = "Ghi chú"
    al[f"A{r0}"].font = Font(name="Arial", bold=True, size=10)
    al[f"A{r0 + 1}"] = data.get("anomaly_note", "")
    al[f"A{r0 + 2}"] = "Ngưỡng đã dùng (do giảng viên cấu hình; mặc định theo repo-guard):"
    for i, (k, v) in enumerate(sorted(data.get("anomaly_config", {}).items()), start=r0 + 3):
        al[f"A{i}"], al[f"B{i}"] = k, v
    al[f"A{r0 + 3 + len(data.get('anomaly_config', {})) + 1}"] = "Quy tắc: " + "; ".join(RULE_LABELS.values())

    # --- Tổng quan ---
    ov["A1"] = "Báo cáo tuân thủ quy định Git/GitHub"
    ov["A1"].font = Font(name="Arial", bold=True, size=14)
    ov["A2"] = f"Nguồn dữ liệu: {data.get('source', '')} | Tạo lúc: {data.get('generated_at', '')}"
    rows = [
        (4, "Tổng số commit", f"=COUNTA({cs_rng('C')})", None),
        (5, "Commit hợp lệ", f'=COUNTIF({cs_rng("G")},"{STATUS_OK}")', None),
        (6, "Commit vi phạm", f'=COUNTIF({cs_rng("G")},"{STATUS_BAD}")', None),
        (7, "Tỷ lệ tuân thủ", "=IF(B4=0,0,B5/B4)", "Hợp lệ / Tổng. Commit merge và commit của giảng viên không được tính."),
        (8, "Tổng số thành viên", s["members_total"], "Số đầu vào: lấy từ danh sách lớp của các repo trong phạm vi lọc."),
        (9, "Tổng số Pull Request", s["pull_requests"]["total"], "Số đầu vào: đếm từ GitHub API theo ngày tạo PR trong phạm vi lọc."),
        (10, "Commit của email ngoài danh sách lớp", f'=COUNTIF({cs_rng("D")},"unlisted")', None),
        (11, "Số cảnh báo bất thường", f"=COUNTA('Cảnh báo'!$A$2:$A${alast})", "Chỉ để giảng viên xem xét, không kết luận gian lận."),
    ]
    for r, label, val, note in rows:
        ov[f"A{r}"], ov[f"B{r}"] = label, val
        if note:
            ov[f"C{r}"] = note
    ov["B7"].number_format = "0.0%"
    ov["A13"] = "Phạm vi lọc"
    ov["A13"].font = Font(name="Arial", bold=True, size=10)
    for i, (k, v) in enumerate([("Repository", flt["repo"]), ("Nhóm", flt["group"]), ("Thành viên", flt["member"]),
                                ("Từ ngày", flt["since"]), ("Đến ngày", flt["until"])], start=14):
        ov[f"A{i}"], ov[f"B{i}"] = k, (v or "(tất cả)")
    ov["A20"] = ("Lưu ý: số commit không phản ánh chính xác mức đóng góp; ngày commit là ngày của tác giả và có thể "
                 "bị chỉnh sửa. Thành viên được giả danh hóa trừ khi dùng bảng ánh xạ của giảng viên.")
    ov.column_dimensions["A"].width, ov.column_dimensions["B"].width, ov.column_dimensions["C"].width = 38, 18, 90

    for ws in wb.worksheets:                                   # font thống nhất; giữ nguyên chữ đậm đã đặt
        for row in ws.iter_rows():
            for c in row:
                bold = bool(c.font and c.font.bold)
                size = c.font.size if c.font and c.font.size and c.font.size != 11 else 10
                c.font = Font(name="Arial", size=size, bold=bold)
                if ws is ov and c.column == 3 and c.value:
                    c.alignment = Alignment(wrap_text=False)
    wb.calculation = CalcProperties(fullCalcOnLoad=True)       # buộc Excel tính lại công thức khi mở
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return Path(path)


def make_view(data: dict, repo=None, group=None, member=None, since=None, until=None) -> dict:
    return filter_data(data, repo, group, member, since, until)
