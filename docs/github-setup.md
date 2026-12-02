# Hướng dẫn cấu hình GitHub

Tài liệu này dành cho **giảng viên/người quản trị** (người có quyền Admin trên repository).
Sinh viên chỉ cần đọc mục 6.

> **Tình trạng kiểm chứng (đọc trước).**
> - Logic của `python -m repo_guard ci`, bot PR và workflow đã được kiểm thử bằng repo Git thật và
>   một **máy chủ GitHub giả lập** (xem `tests/fake_github.py`), kèm bộ lint tĩnh cho workflow và
>   `actionlint`. Đó **không phải GitHub thật**.
> - Các giới hạn gói và hành vi của GitHub trong tài liệu này được đối chiếu với tài liệu chính thức
>   của GitHub (mục 2). Tên các mục trong giao diện web **có thể khác** vì GitHub đổi giao diện; hãy
>   theo ý nghĩa, không theo từng chữ.
> - **Chưa có kết quả chạy trên GitHub thật.** Mục 7 là danh sách kiểm thử cần thực hiện; chỉ sau khi
>   làm xong và ghi kết quả mới được nói hệ thống "đã hoạt động trên GitHub".

## 1. Mô hình bảo mật (vì sao workflow có hai job)

Yêu cầu của đề cương: khóa HMAC **không được phân phối cho sinh viên**. Nhưng trên GitHub:

- Secret lưu ở cấp **repository** có thể bị **bất kỳ ai có quyền ghi** đọc được: chỉ cần sửa workflow
  trên nhánh của mình để in secret ra (ví dụ mã hóa base64 để qua mặt việc che secret trong log).
- Secret lưu ở cấp **environment** chỉ đến được các job khai báo environment đó, và environment có thể
  giới hạn *chỉ nhánh `main`* được dùng. Một workflow chạy trên nhánh `feature/...` của sinh viên bị
  GitHub từ chối khi xin environment này.

Vì vậy hệ thống chia hai mức tin cậy:

| Job | Khi nào chạy | Workflow và mã lấy từ đâu | Dùng khóa HMAC? | Kiểm tra gì |
|---|---|---|---|---|
| `check-push` | sinh viên push | **nhánh được push** (sinh viên sửa được) | **Không** | định dạng email, Conventional Commits, tên nhánh |
| `check-pr` | mở/cập nhật Pull Request | **nhánh đích `main`** (sinh viên không sửa được) | **Có** (environment secret) | thêm: đối chiếu HMAC với danh sách lớp, chéo nhóm |

`check-pr` dùng sự kiện `pull_request_target`. Mã của PR **không bao giờ** được checkout hay chạy;
lịch sử commit của PR chỉ được `git fetch` về để đọc. **Đừng sửa workflow theo hướng checkout mã của PR**
(đây là lỗi "pwn request" kinh điển); bộ test `tests/test_workflow.py` sẽ báo đỏ nếu bạn làm vậy.

**Điều chỉnh so với đề cương:** việc đối chiếu HMAC trên GitHub Actions diễn ra ở **Pull Request**, không
ở mỗi lần push, vì job chạy khi push không đáng tin để giữ khóa.

Thiết kế này dựa vào việc, với `pull_request_target`, `GITHUB_REF` là **nhánh đích** (tài liệu GitHub nói quy tắc
Deployment branches được so với `GITHUB_REF`). Kiểm thử #3 và #10 ở mục 7 sẽ xác nhận điều đó trên GitHub thật.

Hệ quả cần biết: workflow `pull_request_target` lấy từ `main`, nên **sửa `.github/workflows/` trong một
PR không có hiệu lực cho đến khi PR đó được merge**. Hãy dùng CODEOWNERS (mục 5) để chỉ giảng viên
được duyệt các thay đổi vào `.github/`, `repo_guard/`, `roster.hmac.json`, `.repo-guard.json`.

## 2. Yêu cầu gói GitHub (đã đối chiếu tài liệu chính thức của GitHub)

| Tính năng | Repo **public** (gói Free) | Repo **private** gói Free | Repo private gói Pro/Team |
|---|---|---|---|
| Rulesets (chặn push thẳng vào `main`, bắt buộc PR) | Có | **Không** | Có |
| Environments và environment secrets | Có | **Không** | Có |
| Deployment branches (giới hạn nhánh được dùng environment) | Có | **Không** | Có |
| GitHub Actions, GITHUB_TOKEN | Có | Có (có hạn mức phút) | Có |

Nếu chuyển repo từ public sang private, các rule và environment secret **bị bỏ qua**.

**Lựa chọn khi dùng repo private gói Free** (không có Environment): khóa HMAC chỉ có thể lưu ở repository
secret, tức là **mọi người có quyền ghi đều có thể đọc nó**. Khi đó HMAC chỉ còn tác dụng chống gõ nhầm/
dùng nhầm email, **không còn chống được sinh viên cố tình**. Hãy ghi rõ giới hạn này trong báo cáo.
Cách khắc phục: dùng repo public, hoặc một tổ chức có gói Team (một số trường được cấp qua chương trình
giáo dục của GitHub; hãy hỏi nhà trường).

Phiên bản action: theo các nguồn tôi tìm được (bài viết cộng đồng, **chưa xác minh trên blog chính thức của
GitHub**), Node 20 đã bị gỡ khỏi runner từ 23/09/2026, nên `actions/checkout@v4` không còn chạy; Node 24 bắt đầu từ
v5, và v6 đã phát hành từ cuối 2025. Workflow dùng `actions/checkout@v6`. Tôi chưa ghim theo mã SHA đầy đủ vì không xác minh được SHA
từ nguồn chính thức; bạn có thể bật Dependabot cho `github-actions` để nhận cập nhật.

## 3. Thiết lập (giảng viên)

### 3.1. Tạo repository mẫu

1. Tạo repo chứa mã dự án này (public nếu dùng gói Free, xem mục 2).
2. Settings, tích **Template repository**. Mỗi nhóm sinh viên được tạo một repo từ mẫu này.

### 3.2. Sinh khóa HMAC và danh sách lớp

Trên máy của bạn (không phải trên GitHub):

```powershell
python -m repo_guard roster keygen            # in ra khóa 256-bit; CẤT vào trình quản lý mật khẩu
$env:REPO_GUARD_HMAC_KEY = "<khóa vừa sinh>"
python -m repo_guard roster build --csv roster.csv
```

`roster.csv` có các cột `mssv,name,email,group_id` (xem `sample_data/roster.sample.csv`, dữ liệu giả).
Lệnh tạo hai file:

- `roster.hmac.json`: chỉ có mã HMAC và `group_id`, **được phép commit** vào repo mẫu.
- `mapping.private.csv`: bảng ánh xạ HMAC(MSSV) ra thông tin thật, **chỉ giữ trên máy giảng viên**
  (đã nằm trong `.gitignore`). `roster.csv` và khóa cũng **tuyệt đối không commit**.

Dùng **cùng một khóa và một `roster.hmac.json` cho cả lớp**: để phát hiện "email thuộc nhóm khác" repo
cần biết cả các nhóm khác (dưới dạng mã băm).

### 3.3. Environment và secret (quan trọng nhất)

Làm **trước khi** workflow chạy lần đầu, cho **mỗi repo nhóm**:

1. Settings, **Environments**, **New environment**, đặt tên đúng `repo-guard`.
2. Trong environment: **Deployment branches and tags**, chọn **Selected branches and tags**,
   thêm rule cho nhánh **`main`** (nếu nhánh mặc định tên khác thì dùng tên đó).
3. **Environment secrets**, **Add secret**: tên `REPO_GUARD_HMAC_KEY`, giá trị là khóa ở bước 3.2.
4. **Không** tạo secret trùng tên ở cấp repository hay tổ chức (nếu có, sinh viên đọc được qua workflow
   trên nhánh của họ và toàn bộ mục 1 mất tác dụng).

### 3.4. Biến mã nhóm

Settings, **Secrets and variables**, **Actions**, tab **Variables**: tạo `ASSIGNED_GROUP_ID` với giá trị
đúng `group_id` của nhóm (ví dụ `G01`). Đây không phải bí mật. Thiếu biến này thì `check-pr` **thất bại**
(không âm thầm bỏ qua kiểm tra chéo nhóm).

### 3.5. Quyền của Actions

Settings, **Actions**, **General**: để quyền mặc định của `GITHUB_TOKEN` ở mức chỉ đọc. Workflow tự xin
thêm đúng quyền cần thiết cho từng job (`pull-requests: write`, `statuses: write` chỉ cho `check-pr`).
Nếu có tùy chọn bắt buộc phê duyệt cho người đóng góp từ bên ngoài, hãy bật.

## 4. Branch Ruleset (chặn push thẳng vào `main`)

Settings, **Rules**, **Rulesets**, **New ruleset**, **New branch ruleset**:

- **Enforcement status:** Active. **Target branches:** Default branch.
- Bật: **Restrict deletions**, **Block force pushes**, **Require a pull request before merging**.
- Bật **Require status checks to pass**, thêm check có tên **`repo-guard`**.
  Đây là *commit status* mà lệnh `ci` đặt lên commit đầu của PR (`success`/`failure`/`error`). Nó chỉ
  xuất hiện trong danh sách chọn sau khi đã có ít nhất một PR chạy `check-pr`: hãy chạy thử một PR trước.
  `error` nghĩa là công cụ chưa kiểm tra được (thiếu khóa, thiếu roster...) và cũng chặn merge (fail-closed).
- Tùy chọn: **Require review from Code Owners** (xem mục 5).

Tôi **không** khuyên đặt chính job `check-pr` làm check bắt buộc: với `pull_request_target`, check của
workflow gắn với commit của nhánh đích chứ không phải commit đầu PR, và tôi chưa kiểm chứng được cách
GitHub xử lý trường hợp này. Dùng commit status `repo-guard` thì chắc chắn gắn đúng commit của PR.

## 5. CODEOWNERS (tùy chọn nhưng nên có)

Tạo `.github/CODEOWNERS` (thay bằng tài khoản giảng viên thật, **không** dùng dòng mẫu nguyên văn):

```
# Chỉ giảng viên duyệt thay đổi vào các file điều khiển việc kiểm tra
/.github/          @TEN-TAI-KHOAN-GIANG-VIEN
/repo_guard/       @TEN-TAI-KHOAN-GIANG-VIEN
/roster.hmac.json  @TEN-TAI-KHOAN-GIANG-VIEN
/.repo-guard.json  @TEN-TAI-KHOAN-GIANG-VIEN
```

## 6. Sinh viên

1. Nhận lời mời vào repo nhóm, clone về.
2. Đặt email sinh viên **cho riêng repo** (không dùng `--global`):
   `git config user.email "MSSV@student.tdmu.edu.vn"`
3. Cài hook: `python -m repo_guard setup`.
4. Làm việc trên nhánh `feature/ten-chuc-nang`, commit dạng `feat(scope): mô tả`, rồi mở Pull Request.
5. Đọc bình luận của bot trên PR nếu bị báo lỗi; bình luận tự cập nhật sau mỗi lần push.

Lưu ý: `git commit --no-verify` bỏ qua hook trên máy, nhưng không bỏ qua được GitHub Actions và Ruleset.
Nếu commit trên giao diện web hoặc bật "Keep my email private", email sẽ dạng `...@users.noreply.github.com`
và bị báo `ID_NOREPLY`; hãy đặt lại email như bước 2 rồi tạo lại commit.

## 7. Kiểm thử trên GitHub thật (checklist, chưa thực hiện)

Làm trên một repo thử. Ghi kết quả thật (đạt/không đạt, ảnh chụp) vào báo cáo.

| # | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Push nhánh `feature/a` với commit hợp lệ | `check-push` xanh |
| 2 | Push commit có thông điệp `update` | `check-push` đỏ, log nêu `MSG_FORMAT` kèm cách sửa |
| 3 | Mở PR hợp lệ | status `repo-guard` = success, **không** có bình luận |
| 4 | Mở PR có commit sai thông điệp và email nhóm khác | status failure; **đúng 1** bình luận của bot có `MSG_FORMAT`, `ID_CROSS_GROUP` |
| 5 | Push thêm một commit sai vào PR đó | vẫn **1** bình luận (được sửa tại chỗ), không thêm bình luận |
| 6 | Sửa hết lỗi rồi push | bình luận chuyển sang Passed, status success |
| 7 | Commit bằng email lạ đúng định dạng trường | `ID_UNLISTED` |
| 8 | Push thẳng vào `main` | bị Ruleset từ chối |
| 9 | Merge PR bị failure | bị chặn do thiếu status `repo-guard` |
| 10 | **Kiểm tra bảo mật:** trên nhánh thử, sửa workflow để thêm `environment: repo-guard` và in secret | job **bị từ chối** (nhánh không được phép dùng environment), không in được khóa |
| 11 | Xóa biến `ASSIGNED_GROUP_ID` rồi mở PR | status `error`, PR không merge được |
| 12 | PR từ fork (nếu dùng) | `check-pr` vẫn chạy và bình luận được (do `pull_request_target`) |

Mục 10 là kiểm thử quan trọng nhất: nếu không đạt, khóa HMAC đang lộ cho người có quyền ghi.

## 8. Xử lý sự cố

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| `Thiếu biến môi trường REPO_GUARD_HMAC_KEY` | secret chưa tạo, tạo ở sai chỗ, hoặc job không gắn environment | tạo environment secret đúng tên (3.3) |
| Job treo/bị từ chối ở bước environment | nhánh chạy không nằm trong Deployment branches | thêm rule cho `main`; không cho nhánh sinh viên |
| `không thể bình luận ... 403` | token chỉ có quyền đọc (PR từ fork chạy bằng `pull_request` hoặc thiếu `pull-requests: write`) | kiểm tra workflow đúng là `pull_request_target` |
| `Không tìm thấy commit đầu PR/push` | thiếu `fetch-depth: 0` hoặc bước `git fetch` PR | không xóa hai bước này khỏi workflow |
| Mọi email đều `ID_UNLISTED` | sai khóa, hoặc `roster.hmac.json` build bằng khóa khác | build lại roster bằng đúng khóa đang dùng |
| `ID_NOREPLY` | email riêng tư của GitHub hoặc commit trên web | đặt lại `user.email` (mục 6) |
| Action báo lỗi Node 20 | dùng `actions/checkout@v4` trở xuống | dùng v5 trở lên (hiện là v6) |

## 9. Đổi khóa khi nghi ngờ bị lộ

1. `python -m repo_guard roster keygen`, lưu khóa mới.
2. Build lại `roster.hmac.json` bằng khóa mới, commit qua PR được duyệt.
3. Cập nhật environment secret `REPO_GUARD_HMAC_KEY` ở mọi repo nhóm.

Khóa cũ lập tức vô dụng vì mã băm trong roster cũ không còn khớp.
