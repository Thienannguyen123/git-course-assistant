# Dữ liệu Dashboard, cảnh báo bất thường và báo cáo

Tầng dữ liệu của Dashboard. Giao diện web đọc đúng các file này; **Dashboard không có logic kiểm tra riêng**:
một commit "hợp lệ/vi phạm" là kết quả của chính các hàm mà Git Hooks và GitHub Actions dùng.

## Luồng

```
GitHub API (hoặc bản sao Git cục bộ)
   -> python -m repo_guard collect     chạy lại các bộ kiểm tra của lõi trên từng commit, giả danh hóa thành viên
   -> dashboard/data/data.json + data.js   (không chứa email, tên, nội dung commit)
   -> Dashboard (giao diện)  |  python -m repo_guard report -> Excel / CSV
```

## Chạy trên máy giảng viên

```powershell
$env:REPO_GUARD_HMAC_KEY = "<khóa HMAC của lớp>"      # cần để giả danh hóa; không đưa vào file hay chat
$env:GITHUB_TOKEN = "<token chỉ đọc>"                  # chỉ khi dùng GitHub API
copy dashboard.config.example.json dashboard.config.json   # rồi sửa danh sách repo, nhóm, hạn nộp
python -m repo_guard collect
python -m repo_guard report --out bao-cao.xlsx --group G02 --since 2026-10-01
```

Token chỉ cần quyền **đọc** nội dung và Pull Request của các repo nhóm. Trình diễn không cần mạng/token:
`python -m repo_guard demo-data` (dữ liệu **giả lập**) hoặc đặt `"path"` trong cấu hình để đọc bản sao Git cục bộ.
Một repo lỗi (sai quyền, không tồn tại...) không làm hỏng cả lớp: lỗi được ghi vào `collect_errors` và lệnh thoát với mã 1.

## Cấu trúc `data.json` (schema 1)

| Trường | Nội dung |
|---|---|
| `repos[]` | `repo`, `group_id`, `deadline` (UTC), `members[]` (mã giả danh của cả nhóm theo danh sách lớp) |
| `commits[]` | `repo`, `sha` (7 ký tự), `member`, `date` (UTC), `week` (thứ Hai, giờ địa phương), `valid`, `errors`, `warnings`, `codes[]`, `in_pr` |
| `violations[]` | mỗi lỗi/cảnh báo: `repo`, `sha`, `member`, `date`, `code`, `severity`, `message` (nhãn chung, không có dữ liệu cá nhân) |
| `pull_requests[]` | `repo`, `number`, `state` (open/closed/merged), `created`, `merged` |
| `anomalies[]` | `repo`, `group_id`, `rule`, `rule_label`, `member`, `message`, `detail`, `severity` = `warning` |
| `collect_errors[]`, `notes[]` | lỗi theo repo, ghi chú (ví dụ commit bị bỏ vì ngày không hợp lệ) |
| `anomaly_config`, `anomaly_note` | ngưỡng đã dùng và câu lưu ý bắt buộc hiển thị cùng cảnh báo |

`member` là `SV-<8 ký tự đầu của HMAC(MSSV)>`, hoặc `unlisted` nếu email commit không có trong danh sách lớp.
Tra ngược ra tên thật bằng `mapping.private.csv` (chỉ giảng viên giữ): mã là `"SV-" + hmac_mssv[:8]`.
Commit merge và commit của giảng viên (`exempt_author_emails`) không được tính.

## Bốn quy tắc cảnh báo bất thường (chỉ để giảng viên xem xét)

| Quy tắc | Điều kiện mặc định |
|---|---|
| Một thành viên chiếm tỷ lệ quá cao | > 60% commit của nhóm (nhóm 2 người: tối thiểu 1/n + 20% = 70%), nhóm có >= 10 commit |
| Không có hoạt động trong thời gian dài | >= 14 ngày không commit (thành viên 0 commit chỉ bị báo khi dự án đã chạy >= 14 ngày) |
| Dồn commit sát hạn nộp | >= 8 commit và >= 40% tổng số rơi vào 24 giờ cuối trước hạn (cần cấu hình `deadline`) |
| Chênh lệch lớn giữa các thành viên | thành viên nhiều nhất gấp >= 4 lần thành viên ít nhất (>= 1 commit) |

Mọi ngưỡng cấu hình được trong mục `anomaly` của `dashboard.config.json`. Sau hạn nộp, các quy tắc chỉ xét commit đến hết hạn.

## Giới hạn cần nêu trong báo cáo

- **Số commit không đo lường chính xác đóng góp** (commit lớn/nhỏ, gộp commit, làm chung một máy...). Cảnh báo không phải kết luận gian lận.
- **Ngày là ngày của tác giả commit**, có thể bị chỉnh sửa; GitHub API không cho biết thời điểm push thật.
- GitHub API chỉ liệt kê commit của **nhánh mặc định**; commit của PR được lấy qua từng PR. Commit trên nhánh chưa mở PR **không được tính**
  (dùng nguồn `path` trên bản sao cục bộ để lấy mọi nhánh).
- Thu thập vượt 50 trang (5000 mục) sẽ báo lỗi thay vì cắt bớt im lặng; thu hẹp bằng `since`.
- File Excel dùng công thức; Excel tự tính lại khi mở. Báo cáo dùng `--mapping` chứa **thông tin cá nhân**: không đưa lên GitHub.
