# Kịch bản demo (khoảng 15 đến 20 phút)

Demo trên Windows (PowerShell), **không cần mạng và không cần token** ở các phần 1, 2, 4. Phần 3 cần GitHub thật.

## Trước giờ demo (làm ở nhà, đừng làm trước mặt giảng viên)

```powershell
cd C:\duong-dan\repo-guard
python -m pip install -r requirements-dev.txt
python -m pytest -q                       # mất vài phút; chụp màn hình kết quả để đưa vào slide
$proj = (Get-Location).Path
$env:PYTHONPATH = $proj                   # để chạy python -m repo_guard từ thư mục khác
mkdir ..\demo-repo; cd ..\demo-repo
git init -b main
git config user.name "Demo"
git config user.email "2400000000001@student.tdmu.edu.vn"   # MSSV giả
```

**Mức độ đã kiểm chứng của kịch bản này:** tác giả đã chạy bản bash tương đương của phần 1 và 2 (15 bước), kết quả đúng như ghi.
Các lệnh PowerShell cụ thể **chưa được chạy trên PowerShell thật**. Lưu ý khi chạy: `Set-Content` ghi xuống dòng kiểu Windows nên Git có thể in cảnh báo
"LF will be replaced by CRLF" (vô hại); PowerShell 5.1 và 7 đều dùng được, nhưng nếu một lệnh lỗi cú pháp thì sửa ngay tại đây trước khi demo.

Chạy thử **toàn bộ** các lệnh dưới đây ít nhất một lần. Muốn làm lại từ đầu: xóa thư mục `demo-repo`, `remote.git` và tạo lại.

## Phần 1. Git Hooks tại máy sinh viên (5 phút)

Lời dẫn: *"Sinh viên chỉ cần một lệnh cài đặt, từ đó mọi commit và push đều được kiểm tra trước khi lên GitHub."*

```powershell
python -m repo_guard setup                # cài pre-commit, commit-msg, pre-push
python -m repo_guard status

"a" | Set-Content a.txt; git add a.txt
git commit -m "update code"               # BỊ CHẶN: MSG_FORMAT, có nguyên nhân + cách sửa
git commit -m "feat(core): add a"         # QUA

"b" | Set-Content b.txt; git add b.txt
git -c user.email=someone@gmail.com commit -m "feat: add b"    # BỊ CHẶN: ID_EMAIL_FORMAT

"SECRET=1" | Set-Content .env; git add .env
git commit -m "chore: add env"            # BỊ CHẶN: FILE_SECRET
git rm --cached .env -q; Remove-Item .env

Set-Content cfg.py ("T = 'ghp_" + ('a'*36) + "'"); git add cfg.py
git commit -m "feat: add cfg"             # BỊ CHẶN: SECRET_IN_CONTENT (không in giá trị bí mật)
git rm --cached cfg.py -q; Remove-Item cfg.py

git add b.txt; git commit -m "feat: add b"                     # QUA

git init --bare ..\remote.git
git remote add origin ..\remote.git
git push origin main                      # BỊ CHẶN: PUSH_DIRECT_MAIN
git switch -c feature/login
git push -u origin feature/login          # QUA
git push origin HEAD:refs/heads/Login     # BỊ CHẶN: BRANCH_NAME, gợi ý tên đúng
```

Nói thẳng nếu bị hỏi: hook có thể bị bỏ qua bằng `git commit --no-verify`, vì vậy còn lớp thứ hai trên GitHub (phần 3).
Hook **không chứa khóa HMAC**, chỉ kiểm tra cục bộ.

## Phần 2. HMAC: danh sách lớp không lộ email (4 phút)

Lời dẫn: *"Danh sách lớp trong repo chỉ có mã băm. Không ai đọc ngược ra email; khóa chỉ nằm ở GitHub Secrets."*

```powershell
$env:REPO_GUARD_HMAC_KEY = python -m repo_guard roster keygen
python -m repo_guard roster build --csv $proj\sample_data\roster.sample.csv
Get-Content roster.hmac.json | Select-Object -First 12      # chỉ có mã băm và group_id
# mapping.private.csv là bảng tra ngược, chỉ giảng viên giữ, không đưa lên GitHub

"c" | Set-Content c.txt; git add c.txt
git -c user.email=2400000000003@student.tdmu.edu.vn commit -m "feat: add c"   # hook cục bộ cho qua (đúng định dạng)
"d" | Set-Content d.txt; git add d.txt
git -c user.email=2499999999999@student.tdmu.edu.vn commit -m "feat: add d"

$base = git rev-list --max-parents=0 HEAD
python -m repo_guard check-range --base $base --head HEAD --roster roster.hmac.json --group G01
```

Kết quả kỳ vọng: `FAILED`, 2 lỗi: `ID_CROSS_GROUP` (email của nhóm G02) và `ID_UNLISTED` (email không có trong lớp).
Điểm cần nói: **đây là việc hook cục bộ không làm được, chỉ bước có khóa (GitHub Actions) mới làm được.**

## Phần 3. GitHub Actions và bot PR (3 phút)

- **Chỉ demo trực tiếp nếu bạn đã làm xong `docs/github-setup.md` và đạt các kịch bản 1 đến 6 ở mục 7.** Dự án chưa được chạy trên GitHub thật.
- Nếu đã làm: mở một PR có commit sai, cho xem trạng thái `repo-guard`, bình luận của bot, push thêm một commit (bình luận được sửa tại chỗ, không thêm mới).
- Nếu chưa: mở `.github/workflows/guard.yml`, giải thích hai job và vì sao khóa HMAC chỉ dùng ở job PR (xem mục 1 của `docs/github-setup.md`),
  rồi chạy `python -m pytest tests/test_ci.py tests/test_pr_bot.py -q` và nói rõ đây là **GitHub giả lập**.

## Phần 4. Dashboard, cảnh báo, báo cáo (5 phút)

```powershell
cd $proj
python -m repo_guard demo-data
start dashboard\index.html
python -m repo_guard report --out bao-cao.xlsx --group G02
start bao-cao.xlsx
```

Trên Dashboard (có banner **DỮ LIỆU MẪU**, tất cả là giả lập):

1. Tổng quan: các thẻ chỉ số, biểu đồ theo thành viên và theo tuần.
2. Lọc nhóm **G02**: một người chiếm khoảng 71% commit, hoạt động của một thành viên dừng từ tháng 11.
3. Trang **Cảnh báo bất thường**: G01 không có cảnh báo; G02 có 3 loại; G03 có 2 loại (dồn commit sát hạn, thành viên chưa có commit nào).
   Đọc to dòng lưu ý: cảnh báo **chỉ để giảng viên xem xét, không kết luận gian lận**.
4. Trang **Vi phạm**: bấm Xuất CSV.
5. Trang **Dữ liệu**: nạp `sample_data\demo\mapping.demo.csv`, các mã `SV-...` đổi thành "Sinh viên G02-1". File chỉ đọc trong trình duyệt.
6. Mở `dashboard\data\data.json` bằng Notepad: **không có email, tên hay nội dung commit**.
7. Excel: bấm vào ô tổng commit, cho thấy là **công thức** chứ không phải số gõ tay.

## Câu hỏi giảng viên hay hỏi

| Câu hỏi | Trả lời thật |
|---|---|
| Sinh viên bỏ qua hook thì sao? | `--no-verify` bỏ qua được; GitHub Actions và Ruleset chặn ở lớp sau |
| Khóa HMAC có lộ cho sinh viên không? | Chỉ giấu được nếu dùng GitHub Environment, mà Environment chỉ có trên repo public (gói Free) hoặc gói Pro/Team (xem mục 2 của `docs/github-setup.md`) |
| Đếm commit có công bằng không? | Không đo chính xác đóng góp; đây là cảnh báo để xem xét, không phải điểm số |
| Hook chậm không? | Trên máy Windows đã đo: khoảng 0,3 đến 1,2 giây; chưa đạt mục tiêu 0,3 giây của đề cương cho `pre-commit` (sh + Python + git đã mất khoảng 264 ms) |
| Đã chạy trên GitHub thật chưa? | Chỉ ghi "đã chạy" sau khi hoàn thành 12 kịch bản kiểm thử ở `docs/github-setup.md` mục 7 |

## Tình trạng kiểm chứng để nói thật trên slide

- Đã kiểm thử: lõi Python, Git Hooks (chạy `git commit`/`git push` thật, cả trên Windows), thu thập và thống kê, báo cáo Excel (tính lại bằng LibreOffice, khớp số liệu).
- Kiểm thử bằng GitHub **giả lập**: workflow, bot PR, thu thập qua GitHub API.
- **Chưa kiểm thử**: chạy trên GitHub thật; giao diện Dashboard trong trình duyệt (chưa đối chiếu phép tính JavaScript với Python).
