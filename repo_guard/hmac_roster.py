"""HMAC-SHA-256 cho danh sách lớp bảo mật.

Luồng hoạt động:
  1. Giảng viên có roster.csv (mssv,name,email,group_id) và khóa bí mật (256-bit).
  2. `roster build` tạo:
       - roster.hmac.json   : chỉ chứa HMAC(email), HMAC(mssv), group_id -> được commit vào repo.
       - mapping.private.csv: bảng ánh xạ ngoại tuyến (HMAC(mssv) -> thông tin thật),
                              CHỈ lưu trên máy giảng viên, không đưa lên GitHub.
  3. Khóa bí mật chỉ nằm trong GitHub Secrets (REPO_GUARD_HMAC_KEY), không có trong repo
     hay trên máy sinh viên.
  4. Trên GitHub Actions, email của commit được chuẩn hóa -> HMAC bằng khóa từ Secrets ->
     so khớp với roster.hmac.json.

HMAC là hàm băm có khóa một chiều: không thể giải ngược ra email; việc tra ngược chỉ làm
được bằng bảng ánh xạ ngoại tuyến.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from .utils import normalize_email  # noqa: F401  (xuất lại để các nơi khác dùng)

KEY_ENV_VAR = "REPO_GUARD_HMAC_KEY"
MIN_KEY_LENGTH = 32          # ký tự; khóa sinh tự động dài 64 ký tự hex = 256 bit
ROSTER_VERSION = 1
ALGORITHM = "HMAC-SHA256"
CSV_COLUMNS = ("mssv", "name", "email", "group_id")


class RosterError(ValueError):
    """Lỗi dữ liệu/khóa/định dạng danh sách lớp."""


def normalize_mssv(mssv: str) -> str:
    if not isinstance(mssv, str):
        raise RosterError("MSSV phải là chuỗi")
    return mssv.strip()


def hmac_hex(key: bytes, message: str) -> str:
    """HMAC-SHA-256 mức thấp (không kiểm tra độ dài khóa, dùng được với test vector chuẩn)."""
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def validate_key(key: str | bytes) -> bytes:
    raw = key.encode("utf-8") if isinstance(key, str) else key
    if len(raw) < MIN_KEY_LENGTH:
        raise RosterError(
            f"Khóa HMAC quá ngắn (cần >= {MIN_KEY_LENGTH} ký tự). "
            "Hãy tạo khóa mới bằng: python -m repo_guard roster keygen")
    return raw


def generate_key() -> str:
    """Khóa ngẫu nhiên 256-bit dạng hex."""
    return secrets.token_hex(32)


def get_key_from_env(env_var: str = KEY_ENV_VAR, environ=None) -> bytes:
    value = (os.environ if environ is None else environ).get(env_var, "").strip()
    if not value:
        raise RosterError(
            f"Thiếu biến môi trường {env_var}. Trên GitHub Actions khóa phải nằm trong environment secret "
            "của job (xem docs/github-setup.md); PR từ fork và job không gắn environment sẽ không nhận được khóa.")
    return validate_key(value)


def email_digest(email: str, key: bytes) -> str:
    return hmac_hex(key, normalize_email(email))


def mssv_digest(mssv: str, key: bytes) -> str:
    return hmac_hex(key, normalize_mssv(mssv))


@dataclass(frozen=True)
class RosterEntry:
    hmac_email: str
    hmac_mssv: str
    group_id: str


class Roster:
    """Danh sách lớp đã giả danh hóa (không chứa dữ liệu thô)."""

    def __init__(self, entries: list[RosterEntry]):
        self.entries = list(entries)

    def __len__(self) -> int:
        return len(self.entries)

    def find_by_email(self, email: str, key: bytes) -> RosterEntry | None:
        """Bước 2-3: tính HMAC(email) rồi tra trong danh sách (so sánh thời gian hằng số)."""
        if not email or not email.strip():
            return None
        digest = email_digest(email, key)
        found = None
        for entry in self.entries:  # duyệt hết, không dừng sớm
            if hmac.compare_digest(entry.hmac_email, digest):
                found = entry
        return found

    @classmethod
    def load(cls, path: str | Path) -> "Roster":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise RosterError(f"Không tìm thấy danh sách lớp: {path}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise RosterError(f"Không đọc được {path}: {exc}") from exc
        if not isinstance(data, dict) or data.get("version") != ROSTER_VERSION \
                or data.get("algorithm") != ALGORITHM:
            raise RosterError(f"{path} không đúng định dạng roster (version/algorithm)")
        try:
            entries = [RosterEntry(e["hmac_email"], e["hmac_mssv"], e["group_id"])
                       for e in data["entries"]]
        except (KeyError, TypeError) as exc:
            raise RosterError(f"{path}: bản ghi thiếu trường bắt buộc ({exc})") from exc
        return cls(entries)

    def to_json(self) -> str:
        return json.dumps({
            "version": ROSTER_VERSION,
            "algorithm": ALGORITHM,
            "entries": [e.__dict__ for e in self.entries],
        }, indent=2, ensure_ascii=False) + "\n"


def read_roster_csv(path: str | Path) -> list[dict]:
    """Đọc roster.csv gốc (utf-8-sig để chịu được file lưu từ Excel trên Windows)."""
    path = Path(path)
    try:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            missing = set(CSV_COLUMNS) - set(reader.fieldnames or [])
            if missing:
                raise RosterError(
                    f"{path} thiếu cột: {', '.join(sorted(missing))} "
                    f"(cần: {', '.join(CSV_COLUMNS)})")
            rows = []
            for line_no, row in enumerate(reader, start=2):
                clean = {c: (row.get(c) or "").strip() for c in CSV_COLUMNS}
                if not all(clean.values()):
                    raise RosterError(f"{path} dòng {line_no}: có ô trống")
                if "@" not in clean["email"]:
                    raise RosterError(f"{path} dòng {line_no}: email không hợp lệ")
                rows.append(clean)
    except FileNotFoundError as exc:
        raise RosterError(f"Không tìm thấy file: {path}") from exc
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise RosterError(f"Không đọc được {path}: {exc}") from exc
    if not rows:
        raise RosterError(f"{path} không có dữ liệu")
    return rows


def build_roster(rows: list[dict], key: str | bytes) -> tuple[Roster, list[dict]]:
    """Trả về (Roster giả danh hóa, các dòng ánh xạ ngoại tuyến)."""
    raw_key = validate_key(key)
    seen_email: set[str] = set()
    seen_mssv: set[str] = set()
    entries: list[RosterEntry] = []
    mapping: list[dict] = []
    for row in rows:
        email = normalize_email(row["email"])
        mssv = normalize_mssv(row["mssv"])
        if email in seen_email:
            raise RosterError(f"Email trùng lặp trong danh sách lớp: dòng của MSSV {mssv}")
        if mssv in seen_mssv:
            raise RosterError(f"MSSV trùng lặp trong danh sách lớp: {mssv}")
        seen_email.add(email)
        seen_mssv.add(mssv)
        entry = RosterEntry(email_digest(email, raw_key), mssv_digest(mssv, raw_key),
                            row["group_id"].strip())
        entries.append(entry)
        mapping.append({"hmac_mssv": entry.hmac_mssv, "mssv": mssv, "name": row["name"],
                        "email": email, "group_id": entry.group_id})
    return Roster(entries), mapping


def write_mapping(path: str | Path, mapping: list[dict]) -> None:
    cols = ["hmac_mssv", "mssv", "name", "email", "group_id"]
    with Path(path).open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        writer.writerows(mapping)
