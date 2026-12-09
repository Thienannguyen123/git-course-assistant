import json

from repo_guard import demo_data
from repo_guard.analytics import summarize, filter_data, validate_dataset
from conftest import run_cli


def test_demo_data_is_valid_deterministic_and_synthetic():
    a, b = demo_data.generate(), demo_data.generate()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    validate_dataset(a)
    assert a["source"] == "demo" and len(a["repos"]) == 3 and len(a["commits"]) > 200
    blob = json.dumps(a, ensure_ascii=False)
    assert "@" not in blob and "student.tdmu" not in blob           # không email nào trong dữ liệu


def test_demo_data_produces_exactly_the_designed_anomalies():
    d = demo_data.generate()
    found = {}
    for a in d["anomalies"]:
        found.setdefault(a["group_id"], set()).add(a["rule"])
    assert "G01" not in found                                        # nhóm làm đều: không cảnh báo
    assert found["G02"] == {"dominant_member", "inactive_member", "imbalance"}
    assert found["G03"] == {"last_minute", "inactive_member"}


def test_demo_compliance_orders_groups_as_designed():
    d = demo_data.generate()
    rate = {g: summarize(filter_data(d, group=g))["compliance_rate"] for g in ("G01", "G02", "G03")}
    assert rate["G01"] > rate["G02"] > rate["G03"]


def test_every_violation_kind_appears_in_demo():
    codes = {v["code"] for v in demo_data.generate()["violations"]}
    assert {"MSG_FORMAT", "MSG_BAD_TYPE", "ID_UNLISTED", "ID_CROSS_GROUP", "ID_NOREPLY", "ID_MISMATCH"} <= codes


def test_cli_demo_data_writes_loadable_files(tmp_path):
    r = run_cli("demo-data", "--out", str(tmp_path / "d"), cwd=tmp_path)
    assert r.returncode == 0 and "MẪU" in r.stdout
    js = (tmp_path / "d" / "data.js").read_text(encoding="utf-8")
    assert js.startswith("window.REPO_GUARD_DATA = ") and js.rstrip().endswith(";")
    assert json.loads(js[len("window.REPO_GUARD_DATA = "):].rstrip().rstrip(";")) == json.loads(
        (tmp_path / "d" / "data.json").read_text(encoding="utf-8"))
    mapping = (tmp_path / "d" / "mapping.demo.csv").read_text(encoding="utf-8-sig")
    assert "Sinh viên G01-1" in mapping and mapping.splitlines()[0] == "hmac_mssv,mssv,name,email,group_id"
