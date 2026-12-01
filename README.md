# repo-guard

Công cụ hỗ trợ kiểm tra tự động việc tuân thủ quy định làm việc với kho mã nguồn GitHub
trong học phần lập trình. **Đang xây dựng theo từng giai đoạn.**

## Trạng thái

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 2 | Python Core (email/HMAC, Conventional Commits, tên nhánh, đọc git log) + unit test | Đã hoàn thành, đã kiểm thử cục bộ |
| 3 | Git Hooks, `setup`/`uninstall`, kiểm tra file nhạy cảm | Đã hoàn thành, kiểm thử cục bộ trên Linux; **chưa xác nhận trên Windows** |
| 4 | GitHub Actions, Secrets, Branch Protection, PR Bot | Chưa làm |
| 5 | Dashboard, thống kê, cảnh báo bất thường, xuất báo cáo | Chưa làm |
| 6 | Kiểm thử tích hợp trên GitHub thật, tài liệu, kịch bản demo | Chưa làm |

Lưu ý: chưa có thành phần nào được chạy trên GitHub thật.

## Chạy thử trên Windows (PowerShell)

Yêu cầu: Python 3.10+ và Git đã có trong PATH.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest
```

## Git Hooks (máy sinh viên)

```powershell
python -m repo_guard setup        # cài pre-commit, commit-msg, pre-push vào kho Git hiện tại
python -m repo_guard status       # xem trạng thái
python -m repo_guard uninstall    # gỡ (chỉ gỡ hook của repo-guard, khôi phục hook cũ nếu có)
```

| Hook | Kiểm tra |
|---|---|
| `pre-commit` | email Author/Committer (định dạng, noreply, lệch nhau); file không hợp lệ (`.exe`, `node_modules/`...); file bí mật (`.env`, `*.pem`, `roster.csv`...); file quá lớn (> 5 MB); bí mật nằm trong nội dung dòng mới thêm |
| `commit-msg` | Conventional Commits, dòng đầu <= 72 ký tự |
| `pre-push` | tên nhánh đúng quy ước; cấm push thẳng vào `main`/`master` (xóa nhánh và push tag không bị chặn) |

- Hook **không chứa khóa HMAC**; việc kiểm tra "có thuộc nhóm không" chỉ diễn ra trên GitHub Actions.
- Hook có thể bị bỏ qua bằng `git commit --no-verify`; vì vậy GitHub Actions và Branch Protection mới là lớp bảo đảm cuối cùng.
- Nếu công cụ gặp sự cố (mất Python, mất thư mục `repo_guard`, lỗi nội bộ) hook **cho phép** thao tác và in cảnh báo, để không khóa cứng sinh viên. Riêng `.repo-guard.json` hỏng thì bị chặn.
- Nếu di chuyển thư mục dự án hoặc đổi Python, chạy lại `python -m repo_guard setup`.
- Mọi thông báo của hook và CLI được ép xuất UTF-8 (Windows mặc định dùng bảng mã ANSI khi luồng bị chuyển hướng, làm tiếng Việt sai và tên nhánh có dấu đọc lỗi).
- Quét bí mật là kiểm tra theo mẫu (không phải đảm bảo tuyệt đối). Giá trị bí mật không bao giờ được in ra. Dòng báo nhầm có thể thêm chú thích `repo-guard: allow-secret`.

### Hiệu năng

Mục tiêu của đề cương là mỗi hook < 0,3 giây. Chạy `python scripts/bench_hooks.py` để đo trên máy của bạn;
script tách riêng **chi phí nền** (khởi động `sh`, khởi động Python, tạo tiến trình `git`) khỏi mã của repo-guard.

Đo thực tế trên máy Windows (Python 3.14.7), **trước khi tối ưu**: pre-commit 834 ms, commit-msg 386 ms, pre-push 430 ms
(chưa đạt mục tiêu). Sau đó hook được tối ưu: nạp lười các module, `commit-msg`/`pre-push` không gọi git khi không cần,
`pre-commit` gom các lệnh git độc lập chạy song song (3 đợt thay vì 7 lần nối tiếp). Số liệu sau tối ưu trên Windows:
*chưa đo* (cập nhật tại đây sau khi chạy `bench_hooks.py`).

Hook đã cài bằng bản cũ vẫn chạy đúng, nhưng cần chạy lại `python -m repo_guard setup` để nhận script hook mới (nhanh hơn).

## Các lệnh hiện có

```powershell
python -m repo_guard check-branch "feature/login"
python -m repo_guard check-message msg.txt
python -m repo_guard check-range --base <BASE_SHA> --head <HEAD_SHA>

# Luồng HMAC (giảng viên)
python -m repo_guard roster keygen                    # sinh khóa 256-bit -> lưu vào GitHub Secrets
$env:REPO_GUARD_HMAC_KEY = "<khóa vừa sinh>"
python -m repo_guard roster build --csv sample_data/roster.sample.csv
python -m repo_guard check-range --roster roster.hmac.json --group G01
```

Mã thoát: `0` đạt, `1` có vi phạm, `2` lỗi sử dụng/cấu hình.

## Quy tắc bảo mật

- `roster.hmac.json` (chỉ chứa mã HMAC và Group_ID) được commit vào repo.
- Khóa HMAC chỉ nằm trong GitHub Secrets, không bao giờ trong repo hay máy sinh viên.
- `mapping.private.csv` (HMAC(MSSV) -> thông tin thật) chỉ giữ trên máy giảng viên.
- Dữ liệu trong `sample_data/` và test là dữ liệu giả.
