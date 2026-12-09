import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from repo_guard import demo_data, report
from repo_guard.analytics import DatasetError, summarize
from conftest import run_cli

openpyxl = pytest.importorskip("openpyxl", reason="cần openpyxl: pip install -r requirements-dev.txt")
from openpyxl import load_workbook  # noqa: E402


@pytest.fixture(scope="module")
def data():
    return demo_data.generate()


def read_csv(path):
    raw = Path(path).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "CSV phải có BOM để Excel trên Windows mở đúng tiếng Việt"
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.reader(fh))


# ---------------- CSV ----------------
def test_csv_files_headers_and_row_counts(data, tmp_path):
    view = report.make_view(data, group="G02")
    paths = report.write_csv_dir(data, view, tmp_path)
    assert sorted(p.name for p in paths) == sorted(
        ["canh-bao.csv", "commit.csv", "theo-tuan.csv", "thanh-vien.csv", "tong-quan.csv", "vi-pham.csv"])
    commits = read_csv(tmp_path / "commit.csv")
    assert commits[0][:4] == ["Repo", "Nhóm", "SHA", "Thành viên"] and len(commits) - 1 == len(view["commits"])
    assert all(r[1] == "G02" for r in commits[1:])
    assert len(read_csv(tmp_path / "vi-pham.csv")) - 1 == len(view["violations"])
    s = summarize(view)
    overview = dict(read_csv(tmp_path / "tong-quan.csv")[1:])
    assert overview["Tổng số commit"] == str(s["total_commits"]) and overview["Tỷ lệ tuân thủ"] == f"{s['compliance_rate']:.4f}"
    assert len(read_csv(tmp_path / "canh-bao.csv")) - 1 == 3


@pytest.mark.parametrize("evil", ["=HYPERLINK(\"http://x\",\"y\")", "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"])
def test_csv_injection_is_neutralised(data, tmp_path, evil):
    mapping = {m: evil for m in data["repos"][0]["members"]}
    report.write_csv_dir(data, report.make_view(data, group="G01"), tmp_path, mapping)
    cells = [c for f in tmp_path.glob("*.csv") for row in read_csv(f)[1:] for c in row]
    assert cells and not any(c.startswith(("=", "+", "-", "@", "\t", "\r")) for c in cells)
    assert any(c.startswith("'") for c in cells)


def test_safe_cell_leaves_normal_values_alone():
    assert [report.safe_cell(v) for v in ("SV-ab12", 5, 0.5, "2026-09-07", "Tuần 2026-09-07", None)] == [
        "SV-ab12", 5, 0.5, "2026-09-07", "Tuần 2026-09-07", None]
    assert report.safe_cell("=1") == "'=1"


def test_mapping_replaces_pseudonyms_in_tables_and_messages(data, tmp_path):
    members = data["repos"][1]["members"]
    labels = {m: f"Tên {i} (MSSV{i})" for i, m in enumerate(members)}
    t = report.build_tables(data, report.make_view(data, group="G02"), labels)
    blob = json.dumps([t["commits"], t["members"], t["anomalies"]], default=str, ensure_ascii=False)
    assert not any(m in blob for m in members) and "Tên 0 (MSSV0)" in blob
    assert any("Tên" in row[4] for row in t["anomalies"])                       # cả trong câu mô tả cảnh báo


def test_load_mapping_roundtrip_and_errors(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("hmac_mssv,mssv,name,email,group_id\nabcdef0123456789,240,Tên A,a@x,G1\n", encoding="utf-8-sig")
    assert report.load_mapping(p) == {"SV-abcdef01": "Tên A (240)"}
    p.write_text("sai,cột\n1,2\n", encoding="utf-8")
    with pytest.raises(DatasetError):
        report.load_mapping(p)
    with pytest.raises(DatasetError):
        report.load_mapping(tmp_path / "none.csv")


# ---------------- Excel: cấu trúc ----------------
@pytest.fixture(scope="module")
def xlsx(data, tmp_path_factory):
    p = tmp_path_factory.mktemp("x") / "r.xlsx"
    report.write_xlsx(data, report.make_view(data), p)
    return p


def test_workbook_sheets_and_calc_on_load(xlsx):
    wb = load_workbook(xlsx)
    assert wb.sheetnames == ["Tổng quan", "Thành viên", "Theo tuần", "Vi phạm", "Cảnh báo", "Commit"]
    assert wb.calculation.fullCalcOnLoad is True


def test_totals_are_formulas_not_hardcoded_numbers(xlsx, data):
    ov = load_workbook(xlsx)["Tổng quan"]
    n = len(data["commits"])
    assert ov["B4"].value == f"=COUNTA(Commit!$C$2:$C${n + 1})"
    assert ov["B5"].value.startswith("=COUNTIF(") and ov["B6"].value.startswith("=COUNTIF(")
    assert ov["B7"].value == "=IF(B4=0,0,B5/B4)" and ov["B7"].number_format == "0.0%"
    assert ov["B10"].value.startswith("=COUNTIF(") and ov["B11"].value.startswith("=COUNTA('Cảnh báo'!")
    assert isinstance(ov["B8"].value, int) and "đầu vào" in ov["C8"].value        # số đầu vào được ghi chú rõ


def test_member_and_week_sheets_use_formulas_over_commit_sheet(xlsx, data):
    wb = load_workbook(xlsx)
    ms, ws = wb["Thành viên"], wb["Theo tuần"]
    assert ms["B2"].value.startswith("=COUNTIFS(Commit!$D$2:$D$") and ms["E2"].value == "=IF(B2=0,0,C2/B2)"
    assert "'Tổng quan'!$B$4" in ms["F2"].value
    assert ws["B2"].value.startswith("=COUNTIFS(Commit!$F$2:$F$") and ws["A2"].value.startswith("Tuần ")


def test_commit_sheet_holds_all_rows_with_real_datetimes(xlsx, data):
    cs = load_workbook(xlsx)["Commit"]
    assert cs.max_row == len(data["commits"]) + 1 and cs.freeze_panes == "A2" and cs.auto_filter.ref
    assert cs["E2"].number_format == "yyyy-mm-dd hh:mm" and hasattr(cs["E2"].value, "year")
    assert {cs.cell(r, 7).value for r in range(2, cs.max_row + 1)} == {"Hợp lệ", "Vi phạm"}


def test_every_cell_uses_arial(xlsx):
    for ws in load_workbook(xlsx).worksheets:
        assert all(c.font.name == "Arial" for row in ws.iter_rows() for c in row if c.value is not None), ws.title


def test_anomaly_sheet_documents_thresholds_and_disclaimer(xlsx, data):
    al = load_workbook(xlsx)["Cảnh báo"]
    text = " ".join(str(c.value) for row in al.iter_rows() for c in row if c.value is not None)
    assert "không phải kết luận gian lận" in text and "inactive_days" in text and "14" in text
    assert al.max_row > len(data["anomalies"]) + 5


def test_filter_scope_is_recorded_on_overview(data, tmp_path):
    p = tmp_path / "f.xlsx"
    report.write_xlsx(data, report.make_view(data, group="G03", since="2026-10-01"), p)
    ov = load_workbook(p)["Tổng quan"]
    cells = {ov[f"A{r}"].value: ov[f"B{r}"].value for r in range(14, 19)}
    assert cells["Nhóm"] == "G03" and cells["Từ ngày"] == "2026-10-01" and cells["Repository"] == "(tất cả)"


def test_empty_selection_still_produces_valid_workbook(data, tmp_path):
    p = tmp_path / "e.xlsx"
    report.write_xlsx(data, report.make_view(data, repo="khong/ton-tai"), p)
    wb = load_workbook(p)
    assert wb["Tổng quan"]["B4"].value == "=COUNTA(Commit!$C$2:$C$2)" and wb["Commit"].max_row == 1


def test_names_from_mapping_appear_in_the_workbook(data, tmp_path):
    # như file mapping.private.csv thật: chứa CẢ LỚP (kể cả người nhóm khác từng commit nhầm vào repo này)
    everyone = sorted({m for r in data["repos"] for m in r["members"]})
    labels = {m: f"Họ Tên {i}" for i, m in enumerate(everyone)}
    p = tmp_path / "n.xlsx"
    report.write_xlsx(data, report.make_view(data, group="G01"), p, labels)
    wb = load_workbook(p)
    names = {wb["Commit"].cell(r, 4).value for r in range(2, wb["Commit"].max_row + 1)}
    assert names <= set(labels.values()) | {"unlisted"} and not any(str(n).startswith("SV-") for n in names)


# ---------------- Excel: tính lại bằng LibreOffice và đối chiếu với Python ----------------
def _recalc_script():
    for cand in (os.environ.get("REPO_GUARD_RECALC"), "/mnt/skills/public/xlsx/scripts/recalc.py"):
        if cand and Path(cand).is_file() and (shutil.which("soffice") or shutil.which("libreoffice")):
            return cand
    return None


@pytest.mark.skipif(_recalc_script() is None, reason="cần LibreOffice và script recalc (chỉ chạy khi có sẵn)")
@pytest.mark.parametrize("flt", [{}, {"group": "G02", "since": "2026-10-01", "until": "2026-11-15"}, {"member": None, "group": "G03"}])
def test_formulas_recalculate_to_the_same_numbers_as_python(data, tmp_path, flt):
    view = report.make_view(data, **flt)
    p = tmp_path / "r.xlsx"
    report.write_xlsx(data, view, p)
    out = subprocess.run([sys.executable, _recalc_script(), str(p), "120"], capture_output=True, text=True)
    res = json.loads(out.stdout)
    assert res["status"] == "success" and res["total_errors"] == 0 and res["total_formulas"] > 0
    s = summarize(view)
    wb = load_workbook(p, data_only=True)
    ov = wb["Tổng quan"]
    assert (ov["B4"].value, ov["B5"].value, ov["B6"].value) == (s["total_commits"], s["valid_commits"], s["invalid_commits"])
    assert abs(ov["B7"].value - s["compliance_rate"]) < 1e-9
    for row, m in enumerate(s["by_member"], start=2):
        assert (wb["Thành viên"][f"B{row}"].value, wb["Thành viên"][f"C{row}"].value) == (m["commits"], m["valid"])
    for row, w in enumerate(s["by_week"], start=2):
        assert [wb["Theo tuần"][f"{c}{row}"].value for c in "BCD"] == [w["commits"], w["valid"], w["invalid"]]


# ---------------- CLI ----------------
def test_cli_report_end_to_end(tmp_path):
    assert run_cli("demo-data", "--out", str(tmp_path / "d"), cwd=tmp_path).returncode == 0
    r = run_cli("report", "--data", str(tmp_path / "d" / "data.json"), "--out", str(tmp_path / "bc.xlsx"),
                "--csv-dir", str(tmp_path / "csv"), "--group", "G02", cwd=tmp_path)
    assert r.returncode == 0 and (tmp_path / "bc.xlsx").is_file() and (tmp_path / "csv" / "commit.csv").is_file()
    assert "Phạm vi:" in r.stdout and "CHỨA THÔNG TIN CÁ NHÂN" not in r.stdout
    r = run_cli("report", "--data", str(tmp_path / "d" / "data.json"), "--out", str(tmp_path / "t.xlsx"),
                "--mapping", str(tmp_path / "d" / "mapping.demo.csv"), cwd=tmp_path)
    assert r.returncode == 0 and "CHỨA THÔNG TIN CÁ NHÂN" in r.stdout
    names = load_workbook(tmp_path / "t.xlsx")["Thành viên"]
    assert any("Sinh viên G01" in str(names.cell(r_, 1).value) for r_ in range(2, names.max_row + 1))


def test_cli_report_default_output_name(tmp_path):
    run_cli("demo-data", "--out", str(tmp_path / "d"), cwd=tmp_path)
    assert run_cli("report", "--data", str(tmp_path / "d" / "data.json"), cwd=tmp_path).returncode == 0
    assert (tmp_path / "bao-cao.xlsx").is_file()


@pytest.mark.parametrize("content", [None, "{không phải json", '{"schema": 7}', '{"schema": 1, "repos": []}'])
def test_cli_report_rejects_bad_data_files(tmp_path, content):
    p = tmp_path / "data.json"
    if content is not None:
        p.write_text(content, encoding="utf-8")
    r = run_cli("report", "--data", str(p), cwd=tmp_path)
    assert r.returncode == 2 and r.stderr.startswith("Lỗi") and not (tmp_path / "bao-cao.xlsx").exists()
