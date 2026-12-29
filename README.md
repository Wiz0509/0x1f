# DLib K12 tool

Tool tự động hoá thư viện số **DLib K12** (`thcs-*.dlib.vn/app`) để cày tối đa 💎/point:
đề trắc nghiệm, luyện tập ∞, video, audio, tài liệu, ebook, lab, thí nghiệm ảo.
Chạy bằng API, có web UI tiếng Việt cho điện thoại.

## 3 cách chạy

| Cách | Dùng khi | Cần gì |
|---|---|---|
| **Portable Windows** | máy phòng tin, PC không cài Python | tải `dlib-tool-win64.zip` (~11 MB) ở **Releases**, giải nén, double-click `chay.bat` |
| **Điện thoại (Termux)** | cày khi rảnh, máy luôn bật | Termux + `pkg install python` |
| **Laptop / PC** | dev, chạy nhanh, nhiều worker | Python 3.8+ (không cài thư viện ngoài) |

### 1. Máy phòng tin — không cần cài Python

Bản zip đã kèm Python nhúng (`python\python.exe`), không cài gì, không đụng registry/PATH.

1. Tải **một lần** `dlib-tool-win64.zip` ở mục **Releases** (hoặc copy từ USB).
2. Giải nén ra ví dụ `D:\dlib-tool\` — phải thấy `chay.bat`, `dlib_tool.py`, `selfcheck.py`, thư mục `python\`.
3. Double-click `chay.bat` → mở `http://127.0.0.1:8770`.
4. Windows chặn file lạ: chuột phải file zip → Properties → **Unblock** trước khi giải nén (hoặc More info → Run anyway).

**40 máy / 2 router:** đừng để 40 máy cùng tải từ GitHub. Tải 1 lần trên 1 máy rồi copy thư mục đã giải nén qua USB/ổ mạng. Khi copy sang máy khác **bỏ thư mục `data\`** — nó chứa tài khoản (mật khẩu) của máy nguồn; mỗi máy tự đăng nhập tài khoản của mình.
Vẫn nên để `workers` thấp (2–4) khi 40 máy dùng chung đường mạng: nghẽn là ở router, không phải ở tool.

### 2. Điện thoại — Termux

```bash
pkg update && pkg install python
termux-wake-lock                      # giữ CPU chạy khi tắt màn hình
cd dlib-tool
python dlib_tool.py login <mã> <mật khẩu>
python dlib_tool.py                   # UI: http://127.0.0.1:8770
```

Mở `http://127.0.0.1:8770` bằng trình duyệt trên chính điện thoại. Android có thể kill Termux khi khoá máy: bật pin "Unrestricted" cho Termux.

### 3. Laptop / PC có Python

```bash
python3 dlib_tool.py                                  # UI http://127.0.0.1:8770
python3 dlib_tool.py login <mã> <mật-khẩu>
python3 dlib_tool.py run --lanes practice,tests --limit 5 --workers 4
python3 dlib_tool.py status | progress | school | assignments
python3 dlib_tool.py selftest                         # kiểm tra offline, không cần mạng
```

Windows có Python hệ thống: `chay.bat` tự dùng `python\python.exe` nếu có, không thì `py`/`python`.

## Điểm thực nhận (đo trên tài khoản thật)

| Làn | Một mục được | Ghi chú |
|---|---|---|
| `tests` (đề trắc nghiệm) | **+45💎 +15pt** / đề 15 câu | 79 đề trong feed; điểm nộp nằm trong ngưỡng bạn đặt, **không bao giờ dưới ngưỡng dưới** |
| `practice` (luyện tập ∞) | **+20💎 +10pt** mỗi lần | lặp lại **không giới hạn**; đo được 20/20 lần liên tiếp đều cộng (~5s/lần ở 1 worker) |
| `videos` | **+10…+60💎 +5pt** / clip | thưởng tăng theo **số báo cáo `progression`** (1→10, 20→20, 40→30, 80→50); các clip khác nhau có mức khác nhau nên tự đo với `DLIB_TICKS` |
| `audio` | **+10…+16💎** / mục | |
| `docs`, `ebooks` | **+14…+15💎 +5pt** / tài liệu | cần đọc hết trang rồi mới kết thúc |
| `sims`, `labs` | **+10💎 +5pt** (mục thử được 0💎) | phải chờ `time` giây trong `/resources/lab/get` rồi mới `lab/done` |

## Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `HOST` / `PORT` | `127.0.0.1` / `8770` | địa chỉ UI; port bận thì tự nhảy port kế tiếp (log in ra port thật) |
| `DLIB_ALLOW_REMOTE` | (trống) | đặt `1` mới cho máy khác trong LAN gọi `/api` |
| `DLIB_DATA` | `<thư mục script>/data` | tài khoản + tiến độ (mặc định nằm cạnh script) |
| `DLIB_WEB` | `https://thcs-myan-myan.tayninh.dlib.vn` | site trường (quyết định trường nào) |
| `DLIB_API` | `api2.tayninh.dlib.vn` | host API |
| `DLIB_SCHOOL` | (trống) | mã trường gửi kèm khi đăng nhập (`member_school`); trống = mặc định của tenant |
| `DLIB_SCAN_MAX` | `400` | trần số mục quét mỗi làn trong một lần chạy (chạm trần thì chạy lại để đi tiếp) |
| `DLIB_WORKERS` | `4` | việc song song (1–96) |
| `DLIB_TICKS` | `40` | số báo cáo `progression` mỗi clip/audio (tăng = nhiều 💎 hơn, tới ~60💎) |
| `DLIB_PAGE_SLEEP` | `1.05` | giây giữa 2 trang tài liệu |
| `DLIB_MIN_READ` | `75` | sàn thời gian đọc mỗi tài liệu trước khi kết thúc |
| `DLIB_GAP` | `0.15` | giây giữa 2 request |
| `DLIB_FORCE` | – | `1` = cày lại cả bài đã xong |
| `DLIB_TEST_SCORE` | `9-10` | ngưỡng điểm đề (hệ 10), tool chọn số câu đúng ngẫu nhiên trong ngưỡng; `9-10` ≈ sai 0–1 câu |

## An toàn

- Không tự nộp bài tập/bài kiểm tra của lớp — chỉ liệt kê để bạn tự làm.
- Máy dùng chung: nút **Xoá hết** xoá `accounts.json` + toàn bộ `state-*.json` trên máy này; nút **Xoá** của một tài khoản xoá luôn tiến độ của tài khoản đó.
- Đề ở làn `tests` là đề trắc nghiệm công khai; điểm nộp do ngưỡng quyết định (mặc định 9–10), không phải 100% mọi đề. Mỗi câu đúng = `10/n` điểm nên chỉ các mốc `k/n` là đạt được (đề 15 câu ⇒ 9.33 hoặc 10, không có 9.25).
- Mật khẩu lưu ở `accounts.json` quyền `0600` (chỉ đúng trên Linux/macOS/Termux; trên Windows `chmod` không tạo ACL — xem `HƯỚNG DẪN SỬ DỤNG.txt` §2); token/mật khẩu không bao giờ vào log.
- 429/5xx ⇒ tool tự giảm tốc; quá 16 worker UI cảnh báo.
- Điểm được đo bằng chênh lệch 💎 (có khoá, không gán lẫn giữa các worker).
- Việc chưa xong được đánh dấu `pending` để lần chạy sau làm tiếp, tối đa 5 lần thử.

## Tiến độ trường / theo khối

Đã kiểm chứng: **không có API nào cho học sinh xem tiến độ đọc theo khối hoặc toàn
trường** trên tenant này (không có phong trào, `/thtv` rỗng, không có khoá học LMS;
`/home/resources/get-stats` chỉ đếm số tài nguyên). Lệnh `school` in ra đúng những gì
lấy được; lệnh `progress` gộp tiến độ **các tài khoản bạn đã thêm vào máy**, nhóm theo
khối. Muốn số liệu toàn trường cần tài khoản giáo viên/thủ thư.

## Cảnh báo

Dùng cho tài khoản của chính bạn. Việc tự động hoá này đi ngược thiết kế của các bài
luyện tập; nhà trường có thể gắn cờ nếu để ý log.

## Giấy phép

MIT — xem [`LICENSE`](LICENSE).
