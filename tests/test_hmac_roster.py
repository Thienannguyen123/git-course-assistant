import json

import pytest

from repo_guard import hmac_roster as h
from repo_guard.hmac_roster import RosterError
from conftest import FAKE_ROWS, TEST_KEY


def test_hmac_matches_rfc4231_test_vector():
    # RFC 4231, Test Case 2 (nguồn độc lập, không tự tham chiếu)
    assert h.hmac_hex(b"Jefe", "what do ya want for nothing?") == \
        "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"


def test_normalize_email():
    assert h.normalize_email("  AbC@X.Com \n") == "abc@x.com"


def test_digest_ignores_case_and_spaces():
    key = TEST_KEY.encode()
    assert h.email_digest("  A@B.vn ", key) == h.email_digest("a@b.vn", key)


def test_different_key_gives_different_digest():
    assert h.email_digest("a@b.vn", b"k" * 32) != h.email_digest("a@b.vn", b"j" * 32)


def test_short_key_rejected():
    with pytest.raises(RosterError):
        h.validate_key("short")


def test_generated_key_is_256_bit_and_valid():
    k = h.generate_key()
    assert len(k) == 64 and int(k, 16) >= 0
    h.validate_key(k)
    assert h.generate_key() != k


def test_build_roster_contains_no_raw_data():
    roster, mapping = h.build_roster(FAKE_ROWS, TEST_KEY)
    text = roster.to_json()
    for row in FAKE_ROWS:
        assert row["email"] not in text and row["mssv"] not in text and row["name"] not in text
    assert len(json.loads(text)["entries"]) == 3
    # bảng ánh xạ ngoại tuyến thì có dữ liệu thật và khớp với roster
    assert {m["hmac_mssv"] for m in mapping} == {e.hmac_mssv for e in roster.entries}
    assert mapping[0]["name"] == "Sinh Vien A"


def test_build_roster_rejects_duplicates():
    dup_email = FAKE_ROWS + [dict(FAKE_ROWS[0], mssv="2400000000009")]
    with pytest.raises(RosterError):
        h.build_roster(dup_email, TEST_KEY)
    dup_mssv = FAKE_ROWS + [dict(FAKE_ROWS[0], email="other@x.vn")]
    with pytest.raises(RosterError):
        h.build_roster(dup_mssv, TEST_KEY)


def test_lookup_found_missing_and_empty():
    roster, _ = h.build_roster(FAKE_ROWS, TEST_KEY)
    key = TEST_KEY.encode()
    assert roster.find_by_email(" 2400000000001@STUDENT.tdmu.edu.vn", key).group_id == "G01"
    assert roster.find_by_email("nobody@gmail.com", key) is None
    assert roster.find_by_email("", key) is None
    # sai khóa => không tìm thấy (đúng bản chất HMAC)
    assert roster.find_by_email(FAKE_ROWS[0]["email"], b"x" * 40) is None


def test_roster_roundtrip(tmp_path):
    roster, _ = h.build_roster(FAKE_ROWS, TEST_KEY)
    p = tmp_path / "r.json"
    p.write_text(roster.to_json(), encoding="utf-8")
    assert h.Roster.load(p).entries == roster.entries


def test_load_rejects_bad_files(tmp_path):
    with pytest.raises(RosterError):
        h.Roster.load(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RosterError):
        h.Roster.load(bad)
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(RosterError):
        h.Roster.load(wrong)


def test_read_csv_handles_excel_bom(tmp_path):
    p = tmp_path / "roster.csv"
    p.write_bytes("\ufeffmssv,name,email,group_id\n1,A,a@x.vn,G1\n".encode("utf-8"))
    assert h.read_roster_csv(p)[0]["email"] == "a@x.vn"


def test_read_csv_rejects_missing_column_blank_cell_and_empty(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("mssv,name,email\n1,A,a@x.vn\n", encoding="utf-8")
    with pytest.raises(RosterError):
        h.read_roster_csv(p)
    p.write_text("mssv,name,email,group_id\n1,A,,G1\n", encoding="utf-8")
    with pytest.raises(RosterError):
        h.read_roster_csv(p)
    p.write_text("mssv,name,email,group_id\n", encoding="utf-8")
    with pytest.raises(RosterError):
        h.read_roster_csv(p)


def test_key_from_env(monkeypatch):
    monkeypatch.delenv(h.KEY_ENV_VAR, raising=False)
    with pytest.raises(RosterError):
        h.get_key_from_env()
    monkeypatch.setenv(h.KEY_ENV_VAR, "short")
    with pytest.raises(RosterError):
        h.get_key_from_env()
    monkeypatch.setenv(h.KEY_ENV_VAR, TEST_KEY)
    assert h.get_key_from_env() == TEST_KEY.encode()


def test_lookup_requires_full_digest_match():
    """Mã chỉ trùng phần đầu (hoặc bị sửa ở đuôi) không được coi là khớp."""
    key = TEST_KEY.encode()
    real = h.email_digest("2400000000001@student.tdmu.edu.vn", key)
    flipped_tail = real[:-1] + ("0" if real[-1] != "0" else "1")
    roster = h.Roster([h.RosterEntry(flipped_tail, "m", "G01")])
    assert roster.find_by_email("2400000000001@student.tdmu.edu.vn", key) is None
    assert h.Roster([h.RosterEntry(real, "m", "G01")]).find_by_email(
        "2400000000001@student.tdmu.edu.vn", key) is not None
