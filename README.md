# repo-guard

Công cụ hỗ trợ kiểm tra tự động việc tuân thủ quy định làm việc với kho mã nguồn GitHub
trong học phần lập trình. **Đang xây dựng theo từng giai đoạn.**

## Trạng thái

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 2 | Python Core (email/HMAC, Conventional Commits, tên nhánh, đọc git log) + unit test | Đã hoàn thành, đã kiểm thử cục bộ |
| 3 | Git Hooks, `setup`/`uninstall`, kiểm tra file nhạy cảm | Đã hoàn thành, kiểm thử cục bộ trên Linux; **chưa xác nhận trên Windows** |
| 4 | GitHub Actions, Secrets, Branch Protection, PR Bot | Mã và workflow đã viết, kiểm thử bằng GitHub **giả lập**; **chưa chạy trên GitHub thật** (xem `docs/github-setup.md`) |
| 5 | Dashboard, thống kê, cảnh báo bất thường, xuất báo cáo | **Tầng dữ liệu đã xong** (thu thập, thống kê, 4 quy tắc cảnh báo, xuất Excel/CSV, dữ liệu mẫu); giao diện web `dashboard/index.html` đã viết, **chưa được mở thử trong trình duyệt** |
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

Đo thực tế trên máy Windows (Python 3.14.7), sau khi tối ưu (trung vị, 20 lần):

| Hook | Thời gian | Ghi chú |
|---|---|---|
| pre-commit (10 file) | ~1163 ms | 3 đợt gọi git |
| commit-msg | ~409 ms | không gọi git |
| pre-push | ~325 ms | không gọi git |

Chi phí nền trên máy đó: khởi động `sh` 92 ms, khởi động Python 79 ms, nạp `repo_guard.hooks` thêm ~98 ms, mỗi lần tạo
tiến trình `git` ~93 ms. Chỉ riêng `sh` + Python + 1 lần gọi git đã là ~264 ms, nên **mục tiêu < 0,3 giây của đề cương
không đạt được cho `pre-commit` trên máy này** (và sát giới hạn với hai hook còn lại). Chạy 4 lệnh git song song
(343 ms) nhanh hơn nối tiếp (502 ms) nên được giữ. Số đo dao động mạnh giữa các lần chạy trên máy Windows này.

Hook đã cài bằng bản cũ vẫn chạy đúng, nhưng cần chạy lại `python -m repo_guard setup` để nhận script hook mới (nhanh hơn).

## GitHub Actions và PR Bot

Xem **`docs/github-setup.md`** (cấu hình Environment, secret, Ruleset, kịch bản kiểm thử trên GitHub thật).
Lệnh chạy trong workflow: `python -m repo_guard ci --mode local|hmac` (đọc sự kiện từ biến môi trường của Actions).
Bot chỉ giữ **một** bình luận trên mỗi PR (sửa tại chỗ, không spam) và đặt commit status `repo-guard`.

## Dashboard: dữ liệu, cảnh báo, báo cáo

Xem **`docs/dashboard-data.md`**. Tóm tắt:

```powershell
python -m repo_guard demo-data                    # dữ liệu MẪU giả lập (sample_data/demo đã có sẵn một bản)
python -m repo_guard collect                      # thu thập thật từ GitHub (cần REPO_GUARD_HMAC_KEY, GITHUB_TOKEN)
python -m repo_guard report --out bao-cao.xlsx    # Excel (công thức) và/hoặc --csv-dir
```

Mở `dashboard/index.html` bằng trình duyệt (double-click); trang tự đọc `dashboard/data/data.js`, nếu chưa có thì dùng dữ liệu mẫu ở `sample_data/demo/`.

Kịch bản demo trước giảng viên: **`docs/demo.md`**.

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
## Kết quả chạy trên GitHub thật

Kho: https://github.com/Thienannguyen123/git-course-assistant

| Ngày | Sự kiện / commit | Kết quả | Ghi chú | Lượt chạy |
|---|---|---|---|---|
| [dd/mm] | push `main`, 12d55f8 | Đỏ | check-push: ID_EMAIL_FORMAT (commit 07b6c80 dùng email cá nhân) | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/46877818601 |
| [dd/mm] | push nhánh feature/update-giai-doan-5, 1f7b1d7 | Đỏ | check-push: ID_EMAIL_FORMAT | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308633481 |
| [dd/mm] | Pull Request, 1f7b1d7 | Startup failure | check-pr: GitHub chặn pull_request_target trên kho public (chưa có Actions policy) | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308708699 |
| [dd/mm] | push `main`, 3f6a863 | Đỏ | check-push: ID_EMAIL_FORMAT | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308772747 |
| [dd/mm] | push nhánh, e04676d | Xanh | 1 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48469237462 |
| [dd/mm] | push nhánh, bd73863 | Xanh | 1 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470423383 |
| [dd/mm] | Pull Request, bd73863 | Startup failure | check-pr: cùng lỗi chính sách pull_request_target | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470515404 |
| [dd/mm] | push `main`, 257deb8 | Xanh | 2 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470564962 |

Nhận xét: `check-push` đã chạy thật trên GitHub và phát hiện đúng lỗi email, rồi chuyển xanh sau khi
sửa email. `check-pr` (đối chiếu HMAC, bình luận PR) **chưa được kiểm chứng**, vì GitHub chặn sự kiện
`pull_request_target` trên kho public khi chưa có Actions policy cho phép. Các mục kiểm thử còn lại
trong `docs/github-setup.md` (mục 7) chưa thực hiện.
