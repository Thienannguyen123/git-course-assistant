# Repo Guard

**Repo Guard** là công cụ hỗ trợ kiểm tra tự động việc tuân thủ quy định làm việc với kho mã nguồn GitHub trong học phần lập trình. Dự án cung cấp các chức năng kiểm tra email Git, Conventional Commits, quy tắc đặt tên nhánh, phát hiện file nhạy cảm, xác thực thành viên bằng HMAC, tích hợp GitHub Actions và thống kê hoạt động thông qua Dashboard. Dự án được phát triển theo từng giai đoạn.

## 1. Yêu cầu

### Phần mềm

| Thành phần | Yêu cầu |
|---|---|
| Python | 3.10 trở lên |
| Git | Đã cài đặt và có trong PATH |
| Hệ điều hành | Windows / Linux |
| Trình duyệt | Chrome, Edge hoặc Firefox |
| Node.js | Không bắt buộc |
| Docker | Không bắt buộc |

### Tài khoản và dịch vụ

- Tài khoản GitHub.
- Một repository GitHub để kiểm thử và tích hợp.
- GitHub Personal Access Token có quyền phù hợp khi sử dụng chức năng thu thập dữ liệu.
- GitHub Actions Secrets và Environment khi triển khai quy trình kiểm tra HMAC.

## 2. Cài đặt và chạy

### Bước 1: Clone dự án

```bash
git clone https://github.com/Thienannguyen123/git-course-assistant.git
cd git-course-assistant
```

### Bước 2: Tạo môi trường Python

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Nếu PowerShell không cho phép chạy script:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

**Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Bước 3: Cài đặt thư viện

```bash
pip install -r requirements-dev.txt
```

### Bước 4: Chạy kiểm tra dự án

```bash
python -m pytest
```

### Bước 5: Cài đặt Git Hooks

Chạy trong repository cần áp dụng Repo Guard:

```bash
python -m repo_guard setup
```

Kiểm tra trạng thái:

```bash
python -m repo_guard status
```

Gỡ Git Hooks:

```bash
python -m repo_guard uninstall
```

### Bước 6: Chạy Dashboard

Tạo dữ liệu mẫu:

```bash
python -m repo_guard demo-data
```

Sau đó mở file:

```text
dashboard/index.html
```

Bằng trình duyệt web để xem Dashboard.

## 3. Biến môi trường

Sao chép `.env.example` thành `.env` nếu sử dụng mẫu cấu hình môi trường được cung cấp trong dự án.

```powershell
Copy-Item .env.example .env
```

Điền các giá trị cấu hình tương ứng.

| Biến môi trường | Mục đích |
|---|---|
| `REPO_GUARD_HMAC_KEY` | Khóa bí mật dùng để tạo và xác thực mã HMAC |
| `GITHUB_TOKEN` | Token truy cập GitHub API khi thu thập dữ liệu |

Ví dụ trên PowerShell:

```powershell
$env:REPO_GUARD_HMAC_KEY = "YOUR_SECRET_KEY"
$env:GITHUB_TOKEN = "YOUR_GITHUB_TOKEN"
```

**Lưu ý bảo mật:**

- Không commit file `.env` lên GitHub.
- Không chia sẻ khóa HMAC hoặc GitHub Token.
- Khóa HMAC chỉ được lưu trong GitHub Secrets khi triển khai GitHub Actions.
- `mapping.private.csv` chỉ được lưu trên máy giảng viên.
- `roster.hmac.json` chỉ chứa mã HMAC và Group_ID, không chứa thông tin sinh viên gốc.

## 4. Chạy test

Chạy toàn bộ Unit Test:

```bash
python -m pytest
```

Chạy test và hiển thị chi tiết:

```bash
python -m pytest -v
```

Chạy test kèm báo cáo độ bao phủ mã nguồn:

```bash
python -m pytest --cov=repo_guard --cov-report=term-missing
```

Đo hiệu năng Git Hooks:

```bash
python scripts/bench_hooks.py
```

### Kết quả kiểm thử

- Giai đoạn 2: Hoàn thành Unit Test và kiểm thử cục bộ.
- Giai đoạn 3: Đã kiểm thử Git Hooks trên Linux; chưa xác nhận đầy đủ trên Windows.
- Giai đoạn 4: Đã kiểm thử workflow bằng GitHub giả lập; chưa xác nhận trên GitHub thật.
- Giai đoạn 5: Đã hoàn thành kiểm thử tầng dữ liệu; giao diện Dashboard chưa được xác nhận trên trình duyệt.

### Hiệu năng Git Hooks

Kết quả đo thực tế trên Windows, Python 3.14.7, trung vị 20 lần:

| Hook | Thời gian |
|---|---:|
| pre-commit (10 file) | ~1163 ms |
| commit-msg | ~409 ms |
| pre-push | ~325 ms |

Mục tiêu dưới 0,3 giây chưa đạt được trên cấu hình kiểm thử này. Thời gian thực tế phụ thuộc vào hệ điều hành và cấu hình máy tính.

## 5. Cấu trúc thư mục

```text
repo-guard/
│
├── repo_guard/              # Mã nguồn chính của ứng dụng
│   ├── hooks/               # Các chức năng Git Hooks
│   ├── ...                  # Các module kiểm tra và xử lý
│
├── tests/                   # Unit Test và kiểm thử
│
├── scripts/                 # Script hỗ trợ và đo hiệu năng
│
├── .github/
│   └── workflows/
│       └── guard.yml        # GitHub Actions Workflow
│
├── dashboard/
│   ├── index.html           # Giao diện Dashboard
│   └── data/                # Dữ liệu phục vụ Dashboard
│
├── sample_data/             # Dữ liệu mẫu
│   └── demo/
│
├── docs/
│   ├── github-setup.md      # Hướng dẫn cấu hình GitHub
│   ├── dashboard-data.md    # Tài liệu dữ liệu Dashboard
│   └── demo.md              # Kịch bản trình diễn
│
├── requirements-dev.txt     # Danh sách thư viện phát triển
├── .env.example             # Mẫu biến môi trường (nếu được cung cấp)
└── README.md                # Tài liệu dự án
```

## 6. Thành viên và phần việc

| Thành viên | Giai đoạn phụ trách | Phần việc |
|---|---|---|
| Lê Anh Đức | Giai đoạn 1 – 3 | Tham gia phân tích yêu cầu, thiết kế ban đầu, xây dựng Python Core, Git Hooks, chức năng Setup/Uninstall và kiểm tra file nhạy cảm. |
| Nguyễn Hoàng Thiên Ân | Giai đoạn 3 – 5 | Phát triển và tích hợp Python Core, GitHub Actions, xác thực HMAC, Branch Protection, PR Bot, Dashboard, thống kê, cảnh báo và xuất báo cáo. |

**Phân công:** Hai thành viên có phần việc phối hợp tại giai đoạn 2 – 3. Nguyễn Hoàng Thiên Ân tiếp tục phụ trách các giai đoạn phát triển tiếp theo.

## 7. GitHub Actions – Lịch sử chạy

Repository: [Thienannguyen123/git-course-assistant](https://github.com/Thienannguyen123/git-course-assistant)

Workflow: [guard.yml](https://github.com/Thienannguyen123/git-course-assistant/blob/main/.github/workflows/guard.yml)

Lịch sử chạy GitHub Actions: [Xem các lượt chạy](https://github.com/Thienannguyen123/git-course-assistant/actions/workflows/guard.yml)

**Lưu ý:** Workflow đã được xây dựng và kiểm thử bằng môi trường GitHub giả lập. Chưa xác nhận lượt chạy thành công trên GitHub thật. Khi hoàn thành kiểm thử thực tế, bổ sung link trực tiếp đến từng lượt chạy tại đây.

## 8. Trạng thái phát triển

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| Giai đoạn 2 | Python Core và Unit Test | Hoàn thành |
| Giai đoạn 3 | Git Hooks, Setup/Uninstall, kiểm tra file nhạy cảm | Hoàn thành, kiểm thử Linux |
| Giai đoạn 4 | GitHub Actions, HMAC, Branch Protection, PR Bot | Đã viết mã, kiểm thử giả lập |
| Giai đoạn 5 | Dashboard, thống kê, cảnh báo và báo cáo | Hoàn thành tầng dữ liệu, giao diện chưa kiểm thử |
| Giai đoạn 6 | Kiểm thử GitHub thật và hoàn thiện tài liệu, demo | Chưa thực hiện |

**Repo Guard đang được phát triển theo từng giai đoạn. Các chức năng chưa được kiểm thử trên môi trường thực tế sẽ được ghi nhận rõ ràng, không xem kết quả giả lập là kết quả triển khai thực tế.**

## Kết quả chạy trên GitHub thật

Kho: https://github.com/Thienannguyen123/git-course-assistant

| Sự kiện / commit | Kết quả | Ghi chú | Lượt chạy |
|---|---|---|---|
| push `main`, 12d55f8 | Đỏ | check-push: ID_EMAIL_FORMAT (commit 07b6c80 dùng email cá nhân) | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/46877818601 |
| push nhánh feature/update-giai-doan-5, 1f7b1d7 | Đỏ | check-push: ID_EMAIL_FORMAT | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308633481 |
| Pull Request, 1f7b1d7 | Startup failure | check-pr: GitHub chặn pull_request_target trên kho public (chưa có Actions policy) | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308708699 |
| push `main`, 3f6a863 | Đỏ | check-push: ID_EMAIL_FORMAT | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48308772747 |
| push nhánh, e04676d | Xanh | 1 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48469237462 |
| push nhánh, bd73863 | Xanh | 1 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470423383 |
| Pull Request, bd73863 | Startup failure | check-pr: cùng lỗi chính sách pull_request_target | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470515404 |
| push `main`, 257deb8 | Xanh | 2 commit, 0 lỗi | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48470564962 |
| push main #13, f875f47 | Xanh | Merge pull request #5 from Thienannguyen123/docs/ket-qua-github | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48487683014 |
| push bugfix/ep-xuong-dong-lf #14, ece8476 | Xanh | fix(config): ép xuống dòng LF cho file workflow trên Windows | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48489019234 |
| pull_request_target bugfix/ep-xuong-dong-lf #15, ece8476 | Startup failure | repo-guard | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48489254501 |
| push main #16, 8072f95 | Xanh | Merge pull request #6 from Thienannguyen123/bugfix/ep-xuong-dong-lf | https://github.com/Thienannguyen123/git-course-assistant/actions/runs/48489278034 |

Nhận xét: `check-push` đã chạy thật trên GitHub và phát hiện đúng lỗi email, rồi chuyển xanh sau khi
sửa email. `check-pr` (đối chiếu HMAC, bình luận PR) **chưa được kiểm chứng**, vì GitHub chặn sự kiện
`pull_request_target` trên kho public khi chưa có Actions policy cho phép. Các mục kiểm thử còn lại
trong `docs/github-setup.md` (mục 7) chưa thực hiện.
