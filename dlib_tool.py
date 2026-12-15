#!/usr/bin/env python3
"""DLib K12 tool - cày tự động (QoL) cho thcs-*.dlib.vn/app

    python3 dlib_tool.py                     # web UI: http://127.0.0.1:8770
    HOST=0.0.0.0 python3 dlib_tool.py        # mở từ máy khác trong LAN
    python3 dlib_tool.py login <mã> <mật-khẩu> [school]
    python3 dlib_tool.py run --lanes docs,videos --limit 5 --workers 4
    python3 dlib_tool.py status
    python3 dlib_tool.py assignments
    python3 dlib_tool.py selftest

Chỉ dùng API (không trình duyệt). Trường được server xác định qua header
Origin/Referer -> mọi request đều gửi kèm. Không bao giờ ghi token/mật khẩu
vào log.
"""
import argparse
import glob
import ipaddress
import json
import math
import os
import platform
import random
import re
import socket
import stat
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for _stream in (sys.stdout, sys.stderr):   # console Windows cp1252: đừng chết vì 💎/ký tự hiếm
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass

VERSION = "1.0"
# Dữ liệu nằm cạnh script (portable, copy thư mục là mang theo được);
# DLIB_DATA để đổi chỗ khác. Không còn phụ thuộc thư mục home / cwd.
DATA = os.path.expanduser(os.environ.get("DLIB_DATA")
                          or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
WEB = (os.environ.get("DLIB_WEB") or "https://thcs-myan-myan.tayninh.dlib.vn").rstrip("/")
API_HOST = os.environ.get("DLIB_API") or "api2.tayninh.dlib.vn"
API = "/api/v1"
PORT = int(os.environ.get("PORT") or 8770)
BIND = os.environ.get("HOST") or "127.0.0.1"
DEFAULT_SCHOOL = os.environ.get("DLIB_SCHOOL") or ""
ACCOUNTS_FILE = os.path.join(DATA, "accounts.json")
DEFAULT_WORKERS = int(os.environ.get("DLIB_WORKERS") or 4)
MAX_WORKERS = 96
PAGE_SLEEP = float(os.environ.get("DLIB_PAGE_SLEEP") or 1.05)  # giây giữa 2 trang
MIN_READ = float(os.environ.get("DLIB_MIN_READ") or 75)        # sàn giây đọc mỗi tài liệu
TICKS = int(os.environ.get("DLIB_TICKS") or 40)                 # tick mỗi video
CREDIT_TRIES = 3                                                # số lần thử kết thúc
FORCE = os.environ.get("DLIB_FORCE") == "1"                     # cày lại bài đã xong
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "Chrome/131.0 Mobile Safari/537.36")

LANES = {
    "docs": "Tài liệu",
    "ebooks": "Ebook",
    "videos": "Video",
    "audio": "Luyện nghe",
    "labs": "Lab tương tác",
    "sims": "Thí nghiệm ảo",
    "practice": "Luyện tập ∞ (kim cương)",
    "tests": "Đề trắc nghiệm",
}

LOCK = threading.RLock()
STOP = threading.Event()
LOG = []
JOB = {"running": False, "stopping": False, "lane": "", "done": 0, "total": 0, "t0": 0.0,
       "d0": 0, "p0": 0, "gain": [0, 0], "reason": "", "gen": 0}


def log(*a):
    line = time.strftime("%H:%M:%S") + " " + " ".join(str(x) for x in a)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:        # console cp1252 (Windows không bật UTF-8): ghi thẳng UTF-8
        try:
            sys.stdout.buffer.write((line + "\n").encode("utf-8", "backslashreplace"))
            sys.stdout.buffer.flush()
        except (AttributeError, OSError, ValueError):
            pass
    with LOCK:
        LOG.append(line)
        del LOG[:-400]


def _data(d):
    """`data` của response, luôn là dict — server có endpoint trả list/None."""
    return d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), dict) else {}


def _int(x):
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


def mask(s):
    """Không bao giờ để lộ bí mật ra log/UI."""
    s = str(s or "")
    return s if len(s) <= 4 else s[:4] + "…"


def clamp_workers(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return DEFAULT_WORKERS
    return max(1, min(MAX_WORKERS, n or DEFAULT_WORKERS))


# ------------------------------------------------------------------ tài khoản

ACCT = {"accounts": {}, "active": ""}


def _load_accounts():
    global ACCT
    try:
        with open(ACCOUNTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("accounts"), dict):
            ACCT = {"accounts": data["accounts"], "active": data.get("active") or ""}
    except (OSError, ValueError):
        pass


def _save_accounts():
    with LOCK:
        try:
            os.makedirs(DATA, exist_ok=True)
            tmp = ACCOUNTS_FILE + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                         stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(ACCT, f, ensure_ascii=False)
            try:
                os.replace(tmp, ACCOUNTS_FILE)
            except OSError:               # AV Windows/OneDrive giữ file
                with open(ACCOUNTS_FILE, "w", encoding="utf-8") as f:
                    json.dump(ACCT, f, ensure_ascii=False)
            try:
                os.chmod(ACCOUNTS_FILE, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        except OSError as e:
            log("không ghi được accounts.json:", str(e)[:80])
            return False
    return True


def current():
    return ACCT["accounts"].get(ACCT.get("active")) or {}


def token():
    return current().get("token") or ""


# ------------------------------------------------------------------ http

def headers(body=False, tok=None):
    h = {"Accept": "application/json", "Origin": WEB, "Referer": WEB + "/app/",
         "User-Agent": UA}
    if body:
        h["Content-Type"] = "application/json"
    if tok:
        h["Authorization"] = "Bearer " + tok
    return h


class Http:
    """Giữ 1 kết nối mỗi thread, tự giảm tốc khi server kẹp."""

    def __init__(self):
        self.local = threading.local()
        self.lock = threading.RLock()
        self.gap = float(os.environ.get("DLIB_GAP") or 0.15)
        self.slow = 0.0
        self.next_ok = 0.0  # mốc được phép gửi request kế tiếp (toàn cục)
        self.n = 0          # số request đã gửi
        self.nbytes = 0     # byte response đã nhận

    def _conn(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = HTTPSConnection(API_HOST, timeout=30)
            self.local.c = c
        return c

    def reset(self):
        try:
            if getattr(self.local, "c", None):
                self.local.c.close()
        except OSError:
            pass
        self.local.c = None

    def wait(self):
        """Giãn nhịp TOÀN CỤC: N worker không làm tăng số request/giây."""
        with self.lock:
            d = self.gap + self.slow
            now = time.time()
            if now < self.next_ok:
                delay = self.next_ok - now
                self.next_ok += d
            else:
                delay = d
                self.next_ok = now + d
        while delay > 0 and not STOP.is_set():
            step = min(delay, 0.2)
            STOP.wait(step)
            delay -= step

    def penalize(self, secs=0.0):
        with self.lock:
            self.slow = min(5.0, max(self.slow * 2, secs or 0.5))

    def relax(self):
        with self.lock:
            self.slow = max(0.0, self.slow * 0.9 - 0.01)

    def raw(self, path, body=None, tok=None, method=None, retry=True):
        data = json.dumps(body).encode() if body is not None else None
        m = method or ("POST" if data is not None else "GET")
        for attempt in (0, 1):
            try:
                c = self._conn()
                c.request(m, API + path, body=data, headers=headers(data is not None, tok))
                r = c.getresponse()
                raw = r.read().decode("utf-8", "ignore")
                with self.lock:
                    self.n += 1
                    self.nbytes += len(raw)
                ra = r.getheader("Retry-After")
                try:
                    payload = json.loads(raw) if raw else {}
                except ValueError:
                    payload = {"raw": raw[:300]}
                return r.status, payload, ra
            except Exception as e:                                  # noqa: BLE001
                self.reset()
                if attempt or not retry:
                    return 0, {"error": str(e)}, None
                time.sleep(0.4)
        return 0, {}, None

    def call(self, path, body=None, method=None, retry=None):
        """retry=None: GET luôn thử lại; POST chỉ thử lại với endpoint gửi lại vô hại.

        POST như /tests/submit, /audios/done-watch, /resources/lab/done mà thử lại
        sau 5xx/timeout có thể nộp trùng -> để lần sau làm tiếp (pending) an toàn hơn.
        """
        if retry is None:
            retry = body is None or path in POST_RETRY
        for attempt in (0, 1, 2):
            self.wait()
            s, d, ra = self.raw(path, body, tok=token(), method=method, retry=retry)
            if s in (401, 403) and attempt == 0 and current().get("password"):
                if reauth():
                    continue
            if s == 429 or s >= 500:
                self.penalize(float(ra) if (ra or "").isdigit() else 0.0)
                if retry and attempt < 2:
                    continue
            else:
                self.relax()
            return s, d
        return s, d


POST_RETRY = ("/resources/progression",)   # gửi lại báo tiến độ là vô hại

HTTP = Http()


def login(code, password, school=None):
    """Đăng nhập và lưu token vào accounts.json (0600)."""
    code, password = str(code or "").strip(), str(password or "")
    if not code or not password:
        return False, "Thiếu mã học sinh hoặc mật khẩu"
    school = DEFAULT_SCHOOL if school is None else str(school).strip()
    body = {"member_code": code, "member_password": password,
            "member_school": school, "type": 0}
    s, d, _ = HTTP.raw("/auth/login", body)
    tok = (_data(d).get("token") or {}).get("value") if isinstance(d, dict) else None
    if not (s in (200, 201) and tok):
        msg = d.get("message") if isinstance(d, dict) else None
        return False, msg or "Đăng nhập thất bại (HTTP %s)" % s
    with LOCK:
        rec = ACCT["accounts"].setdefault(code, {})
        rec.update(code=code, password=password, school=school,
                   token=tok, token_at=time.time())
        ACCT["active"] = code
        saved = _save_accounts()
    log("đăng nhập:", mask(code))
    if not saved:
        return False, "Đăng nhập được nhưng không ghi được accounts.json (đĩa đầy/quyền file?)"
    return True, "ok"


REAUTH_FAIL_AT = [0.0]


def reauth():
    if time.time() - REAUTH_FAIL_AT[0] < 60:   # vừa fail: đừng bắn login tiếp
        return False
    cur = current()
    ok, msg = login(cur.get("code"), cur.get("password"), cur.get("school"))
    if not ok:
        REAUTH_FAIL_AT[0] = time.time()
        log("hết phiên và đăng nhập lại thất bại:", msg)
    return ok


def profile(force=False):
    """(diamond, point, doc_watch, video_watch, info). Cache 5s cho nhẹ server."""
    if not current():
        return PROFILE["v"]          # chưa đăng nhập: đừng bắn request vô ích lên trường
    with LOCK:
        if not force and time.time() - PROFILE["t"] < 5:
            return PROFILE["v"]
    s, d = HTTP.call("/my/profile")
    x = _data(d) if s == 200 else {}
    if x:
        v = (_int(x.get("member_numdiamond")), _int(x.get("member_numpoint")),
             _int(x.get("doc_watch")), _int(x.get("video_watch")))
        info = {"name": str(x.get("member_fullname") or "").strip(),
                "code": str(x.get("member_code") or ""),
                "school": str(x.get("school_code") or ""),
                "grade": x.get("member_grade")}
        with LOCK:
            PROFILE.update(t=time.time(), v=v, info=info)
            rec = ACCT["accounts"].get(ACCT.get("active"))
            if rec is not None and (rec.get("grade") != info["grade"]
                                    or rec.get("name") != info["name"]):
                rec["grade"], rec["name"] = info["grade"], info["name"]
                _save_accounts()
        return v
    return PROFILE["v"]


PROFILE = {"t": 0.0, "v": (0, 0, 0, 0), "info": {}}


# ------------------------------------------------------------------ tiến độ

STATE = {"lanes": {}, "practice": {}, "updated": 0}


def state_file(code=None):
    code = code or current().get("code") or "default"
    code = re.sub(r"[^0-9A-Za-z_.-]", "_", str(code))   # chặn ../ trong mã tài khoản
    return os.path.join(DATA, "state-%s.json" % code)


def load_state():
    global STATE
    STATE = {"lanes": {}, "practice": {}, "learned": {}, "updated": 0}
    try:
        with open(state_file(), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            lanes = data.get("lanes")
            if isinstance(lanes, dict):
                STATE["lanes"] = {k: v for k, v in lanes.items() if isinstance(v, dict)}
            if isinstance(data.get("practice"), dict):
                STATE["practice"] = data["practice"]
            if isinstance(data.get("learned"), dict):
                STATE["learned"] = data["learned"]
    except ValueError:                   # JSON hỏng cú pháp: giữ bản cũ thành .bad, không xoá im lặng
        try:
            os.replace(state_file(), state_file() + ".bad")
        except OSError:
            pass
    except OSError:
        pass


_LAST_SAVE = [0.0]


def save_state(force=False):
    with LOCK:
        STATE["updated"] = int(time.time())
        now = time.time()
        # Trong lúc job chạy: gộp ghi (mỗi mục gọi 1-3 lần, STATE ngày càng lớn).
        if not force and JOB["running"] and now - _LAST_SAVE[0] < 0.5:
            return
        _LAST_SAVE[0] = now
        path = state_file()
        try:
            os.makedirs(DATA, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(STATE, f, ensure_ascii=False)
            try:
                os.replace(tmp, path)
            except OSError:             # Termux /sdcard (FUSE) / AV Windows giữ file
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(STATE, f, ensure_ascii=False)
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        except OSError as e:            # thư mục read-only / đĩa đầy
            log("không ghi được state:", str(e)[:80])


def should_try(lane, key):
    """Chưa làm, hoặc lần trước lỗi tạm thời -> thử lại. FORCE=1 thì cày lại hết."""
    if FORCE:
        return True
    items = STATE["lanes"].get(lane)
    rec = items.get(str(key)) if isinstance(items, dict) else None
    if not isinstance(rec, dict):
        return True
    return bool(rec.get("pending"))


def mark(lane, key, rec):
    with LOCK:
        lanes = STATE["lanes"]
        if not isinstance(lanes.get(lane), dict):   # state hỏng/hình dạng lạ: dựng lại
            lanes[lane] = {}
        lanes[lane][str(key)] = rec


MAX_TRIES = 5
SCAN_MAX = int(os.environ.get("DLIB_SCAN_MAX") or 400)   # trần mục/lần quét mỗi làn


def mark_attempt(lane, key, ok, max_tries=MAX_TRIES, **extra):
    """Ghi kết quả 1 lần thử; chưa xong thì còn `pending` cho tới khi hết lượt."""
    items = STATE["lanes"].get(lane)
    old = items.get(str(key)) if isinstance(items, dict) else None
    rec = dict(old) if isinstance(old, dict) else {}
    n = int(rec.get("tries") or 0) + 1
    rec.update(ok=bool(ok), tries=n, t=int(time.time()),
               pending=(not ok and n < max_tries))
    rec.update(extra)
    mark(lane, key, rec)
    if not ok and n >= max_tries:
        log("bỏ qua sau %d lượt: %s %s" % (n, lane, mask(key)), "(DLIB_FORCE=1 để thử lại)")


def prog_done(rec):
    """Server báo đã xem hết chưa (progressions có thể là object JSON)."""
    pr = (rec or {}).get("progressions")
    if isinstance(pr, str):
        try:
            pr = json.loads(pr)
        except ValueError:
            return False
    if not isinstance(pr, dict):
        return False
    try:                                      # 100 hay 100.0 đều tính
        if float(pr.get("progress_percentage") or 0) >= 100:
            return True
    except (TypeError, ValueError):
        pass
    try:
        cur = float(pr.get("progress_current") or 0)
        tot = float(pr.get("progress_total") or 0)
    except (TypeError, ValueError):
        return False
    return tot > 0 and cur >= tot


def mark_done(lane, key, ok, **extra):
    rec = {"ok": bool(ok), "t": int(time.time())}
    rec.update(extra)
    mark(lane, key, rec)


# ------------------------------------------------------------------ thu thập

def learned():
    """Hệ số thời gian đọc tối thiểu, tự học khi server báo 'xem quá nhanh'."""
    return float((STATE.get("learned") or {}).get("doc_mult") or 1.0)


def bounce(x=2.0):
    with LOCK:
        lr = STATE.setdefault("learned", {})
        lr["doc_mult"] = min(8.0, float(lr.get("doc_mult") or 1.0) * x)
    save_state()


def settle():
    """Thành công thì hạ dần hệ số chờ; bounce() chỉ tăng nên không có bước này là kẹt 8× mãi."""
    with LOCK:
        lr = STATE.setdefault("learned", {})
        lr["doc_mult"] = max(1.0, round(float(lr.get("doc_mult") or 1.0) * 0.9, 3))
    save_state()


def progression_body(rid, page):
    """Client thật chỉ gửi 2 trường này (dò từ bundle: {resource_id, page})."""
    return {"resource_id": rid, "page": page}


def feed(path, size=100):
    """Sinh mọi resource trong feed phân trang /home/.../get-all.

    Là generator: làn break sớm thì không tải nốt các trang còn lại (tiết kiệm
    hàng trăm request mỗi lần chạy khi chỉ cần 3 mục).
    """
    seen, page = set(), 1
    while not STOP.is_set():
        s, d = HTTP.call("%s?page=%d&pageSize=%d" % (path, page, size))
        pay = _data(d) if isinstance(d, dict) else {}
        batch = pay.get("data") or []
        yielded = 0
        for cate in batch:
            if not isinstance(cate, dict):
                continue
            for r in cate.get("resources") or []:
                if not isinstance(r, dict):
                    continue
                rid = r.get("resource_id")
                if rid and rid not in seen:
                    seen.add(rid)
                    yielded += 1
                    yield r
        pg = pay.get("pagination")
        total = _int(pg.get("totalPages")) if isinstance(pg, dict) else 0
        if not batch or (total and page >= total):
            return
        if page > 1 and not yielded:      # trang "vỏ": không có gì mới -> dừng, tránh lặp vô hạn
            return
        page += 1


def detail(rid, path="/resources/get/"):
    s, d = HTTP.call(path + str(rid))
    return _data(d) if s == 200 else {}


def done_pages(det):
    """Số trang đã đọc theo server (progressions có thể là list hoặc object)."""
    pr = det.get("progressions")
    items = pr if isinstance(pr, list) else ([pr] if isinstance(pr, dict) else [])
    nums = set()
    for p in items:
        if not isinstance(p, dict):
            continue
        for k in ("page", "progression_page", "progressions_page", "pro_page",
                  "resourcePage", "progress_current"):
            v = p.get(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, int):
                nums.add(v)
            elif isinstance(v, str) and v.isdigit():
                nums.add(int(v))
    return nums


# ------------------------------------------------------------------ các làn

def run_pool(todo, fn, workers):
    if not todo or STOP.is_set():
        return
    with LOCK:
        JOB["total"] += len(todo)
    with ThreadPoolExecutor(max_workers=clamp_workers(workers)) as ex:
        futs = [ex.submit(fn, it) for it in todo]
        for f in futs:
            try:
                f.result()
            except Exception as e:                                   # noqa: BLE001
                log("ERR", str(e)[:140])


def step():
    with LOCK:
        JOB["done"] += 1


CREDIT_LOCK = threading.Lock()


def credit_call(path, body=None):
    """Đo điểm của ĐÚNG request này.

    Phải khoá lại: 💎 là chỉ số toàn tài khoản, chạy nhiều worker song song mà đo
    không khoá thì điểm của worker khác bị gán nhầm vào bài này.
    """
    while not CREDIT_LOCK.acquire(timeout=0.2):
        if STOP.is_set():
            return -1, {}, 0, 0      # s=-1: "đã Dừng", khác hẳn server từ chối
    try:
        before = profile(True)
        s, d = HTTP.call(path, body)
        after = profile(True)
    finally:
        CREDIT_LOCK.release()
    return s, d, after[0] - before[0], after[1] - before[1]


def mark_result(lane, key, s, d, dd, dp, **extra):
    """Ghi kết quả 1 lần kết thúc.

    `earnt` mà không cộng gì = server bảo đã nhận trước đó -> ghi skipped, KHÔNG
    đếm là "xong" và không thử lại vô ích.
    """
    earnt = isinstance(d, dict) and bool(_data(d).get("earnt"))
    if dd or dp:
        mark_attempt(lane, key, True, status=s, diamond=dd, point=dp, **extra)
    elif earnt and s in (200, 201):
        mark_done(lane, key, False, skipped="đã-earn", status=s, diamond=0, point=0, **extra)
    else:
        mark_attempt(lane, key, False, status=s, diamond=dd, point=dp, **extra)



def lane_docs(limit, rtype=1):
    lane = "ebooks" if rtype == 2 else "docs"
    src = "/home/ebooks/get-all" if rtype == 2 else "/home/tailieu/get-all"
    todo, scanned, skipped_since_save = [], 0, 0
    for r in feed(src):
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if not rid or not should_try(lane, rid):
            continue
        if scanned >= SCAN_MAX:
            log("%s: quét tới trần %d mục — chạy lại để đi tiếp" % (LANES[lane], SCAN_MAX))
            break
        scanned += 1
        det = detail(rid)
        if not det:                      # lỗi tạm thời (mạng/5xx) -> để lần sau làm tiếp
            mark_attempt(lane, rid, False, title=r.get("resource_title", ""),
                         error="không lấy được chi tiết tài nguyên")
            continue
        items = det.get("items")
        pages = len(items) if isinstance(items, list) else 0
        if not pages:
            if isinstance(items, list) and det.get("resource_type") is not None:
                mark_done(lane, rid, False, skipped="không-có-trang",
                          title=r.get("resource_title", ""))
            else:            # 200 thiếu `items`: lỗi tạm, đừng bỏ vĩnh viễn
                mark_attempt(lane, rid, False, title=r.get("resource_title", ""),
                             error="không lấy được danh sách trang")
            continue
        read = done_pages(det)
        if len(read) >= pages and not FORCE:
            mark_done(lane, rid, True, skipped="đã-đọc", pages=pages,
                      title=r.get("resource_title", ""))
            skipped_since_save += 1
            if skipped_since_save >= 20:      # giữ tiến độ: lần sau khỏi quét lại
                save_state()
                skipped_since_save = 0
            continue
        # Server đòi đúng resource_type của chính resource; sai loại -> 404
        # "Tài nguyên không tồn tại." (đây là lý do script cũ phải hardcode id).
        todo.append({"rid": rid, "pages": pages, "from": (max(read) if read else 0),
                     "rtype": det.get("resource_type") or rtype,
                     "title": det.get("resource_title") or r.get("resource_title", "")})
        if limit and len(todo) >= limit:
            break
    save_state()
    log("%s: %d mục" % (LANES[lane], len(todo)))
    run_pool(todo, lambda it: one_doc(lane, rtype, it), workers())


def one_doc(lane, default_rtype, it):
    """Đọc hết trang rồi gọi kết thúc; không bỏ qua — 422 thì chờ lâu hơn và thử lại."""
    if STOP.is_set():                 # đã bấm Dừng: đừng ghi state/gửi request
        return
    rid, pages = it["rid"], it["pages"]
    rtype = it.get("rtype") or default_rtype
    t0 = time.time()
    mark_done(lane, rid, False, pages=pages, pending=True, rtype=rtype,
              title=it["title"], error="đang chạy")
    start = it["from"] + 1 if it["from"] else 1
    for page in range(start, pages + 1):
        if STOP.is_set():
            return
        s, _ = HTTP.call("/resources/progression",
                         progression_body(rid, page))
        if s not in (200, 201):
            mark_attempt(lane, rid, False, pages=pages, status=s, rtype=rtype,
                         title=it["title"], error="progression %s" % s)
            save_state()
            step()
            log(lane, mask(rid), "lỗi trang", page, s)
            return
        time.sleep(PAGE_SLEEP)
    for attempt in range(CREDIT_TRIES):
        if STOP.is_set():
            return
        need = max(MIN_READ, pages * PAGE_SLEEP) * learned()
        left = need - (time.time() - t0)
        if left > 0:
            STOP.wait(left)
        s, d, dd, dp = credit_call("/resources/done-reading",
                                   {"resource_id": rid, "resource_type": rtype})
        if s == -1 or STOP.is_set():      # đã bấm Dừng: không tính là thất bại
            return
        msg = str((d or {}).get("message") or "") if isinstance(d, dict) else ""
        if dd > 0 or dp > 0:
            settle()
            mark_done(lane, rid, True, pages=pages, status=s, diamond=dd, point=dp,
                      rtype=rtype, title=it["title"])
            save_state()
            step()
            log(lane, mask(rid), "%d trang" % pages, "OK", "+%d💎" % dd, it["title"][:30])
            return
        if (dd == 0 and dp == 0 and s in (200, 201)
                and _data(d).get("earnt")):
            mark_done(lane, rid, False, pages=pages, status=s, skipped="đã-earn",
                      rtype=rtype, title=it["title"])
            save_state()
            step()
            log(lane, mask(rid), "đã nhận trước đó", it["title"][:30])
            return
        if s == 404:
            mark_done(lane, rid, False, pages=pages, status=s, rtype=rtype,
                      title=it["title"], error=msg[:120] or "404")
            save_state()
            step()
            log(lane, mask(rid), "404 với resource_type=%s" % rtype, it["title"][:30])
            return
        bounce(2.0)
        log(lane, mask(rid), "thử lại %d/%d — %s" % (attempt + 1, CREDIT_TRIES, msg[:44]))
    mark_attempt(lane, rid, False, pages=pages, status=s, diamond=dd, point=dp,
                 rtype=rtype, title=it["title"], error=msg[:120] or ("HTTP %s" % s))
    save_state()
    step()
    log(lane, mask(rid), "chưa tính được, để lần sau", it["title"][:30])


def lane_videos(limit):
    todo = []
    for r in feed("/home/videos/get-all"):
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if not rid:
            continue
        for v in detail(rid, "/videos/get/").get("videos") or []:
            vid = v.get("video_id")
            if not vid or not should_try("videos", vid):
                continue
            if prog_done(v) and not FORCE:
                mark_done("videos", vid, True, skipped="đã-xem",
                          title=v.get("video_name", ""))
                continue
            todo.append({"vid": vid, "rid": rid,
                         "title": v.get("video_name") or r.get("resource_title", "")})
            if limit and len(todo) >= limit:
                break
        if limit and len(todo) >= limit:
            break
    save_state()
    log("%s: %d clip" % (LANES["videos"], len(todo)))
    run_pool(todo, one_video, workers())


def one_video(it):
    if STOP.is_set():                 # đã bấm Dừng: đừng ghi state/gửi request
        return
    vid, rid = it["vid"], it["rid"]
    ticks = max(1, min(100, int(TICKS)))
    for i in range(1, ticks + 1):
        if STOP.is_set():
            return
        HTTP.call("/resources/progression", {"video_id": vid, "resource_id": rid,
                                             "duration": int(1200 * i / ticks),
                                             "progress": int(100 * i / ticks)})
    s, d, dd, dp = credit_call("/videos/done-watch", {"video_id": vid})
    if s == -1 or STOP.is_set():      # đã bấm Dừng: không tính là thất bại
        return
    ok = bool(dd or dp)
    mark_result("videos", vid, s, d, dd, dp, title=it["title"])
    save_state()
    step()
    log("video", mask(vid), "OK" if ok else "FAIL", "+%d💎" % dd, it["title"][:34])


def lane_audio(limit):
    todo = []
    for r in feed("/home/podcasts/get-all"):
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if not rid:
            continue
        for a in detail(rid).get("items") or []:
            aid = a.get("audio_id")
            if not aid or not should_try("audio", aid):
                continue
            if prog_done(a) and not FORCE:
                mark_done("audio", aid, True, skipped="đã-nghe", title=a.get("audio_name", ""))
                continue
            secs = float(a.get("audio_time") or 0)
            if secs < 20:                     # quá ngắn, server không tính
                mark_done("audio", aid, True, skipped="quá-ngắn", title=a.get("audio_name", ""))
                continue
            todo.append({"aid": aid, "rid": rid, "secs": secs,
                         "title": a.get("audio_name", "")})
            if limit and len(todo) >= limit:
                break
        if limit and len(todo) >= limit:
            break
    save_state()
    log("%s: %d mục" % (LANES["audio"], len(todo)))
    run_pool(todo, one_audio, workers())


def one_audio(it):
    if STOP.is_set():                 # đã bấm Dừng: đừng ghi state/gửi request
        return
    aid, rid, secs = it["aid"], it["rid"], it["secs"]
    ticks = max(1, min(int(secs) // 30, TICKS))
    for i in range(1, ticks + 1):
        if STOP.is_set():
            return
        HTTP.call("/resources/progression", {"audio_id": aid, "resource_id": rid,
                                            "duration": int(secs * i / ticks),
                                            "progress": "%.6f" % (100.0 * i / ticks)})
    s, d, dd, dp = credit_call("/audios/done-watch",
                               {"audio_id": aid, "duration": int(round(secs))})
    if s == -1 or STOP.is_set():      # đã bấm Dừng: không tính là thất bại
        return
    ok = bool(dd or dp)
    mark_result("audio", aid, s, d, dd, dp, duration=int(secs), title=it["title"])
    save_state()
    step()
    log("audio", mask(aid), "OK" if ok else "FAIL", "+%d💎" % dd, it["title"][:34])


def lane_labs(limit):
    todo = []
    for r in _data(HTTP.call("/home/resources")[1]).get("lab") or []:
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if rid and should_try("labs", rid):
            todo.append({"rid": rid, "title": r.get("resource_title", "")})
        if limit and len(todo) >= limit:
            break
    log("%s: %d mục" % (LANES["labs"], len(todo)))
    run_pool(todo, lambda it: one_lab("labs", it), workers())


def lane_sims(limit):
    todo = []
    for r in feed("/home/thi-nghiem-ao/get-all"):
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if rid and should_try("sims", rid):
            todo.append({"rid": rid, "title": r.get("resource_title", "")})
        if limit and len(todo) >= limit:
            break
    log("%s: %d mục" % (LANES["sims"], len(todo)))
    run_pool(todo, lambda it: one_lab("sims", it), workers())


def one_lab(lane, it):
    """Client thật: GET lab/get/{lab_id} -> đợi 'time' giây -> POST lab/done.

    Bỏ qua bước chờ này là mất thưởng (diamond_earn/point_earn), đúng như lần đầu.
    """
    if STOP.is_set():                 # đã bấm Dừng: đừng ghi state/gửi request
        return
    rid = it["rid"]
    labs = detail(rid).get("labs") or []
    gain, pt, bad, earned = 0, 0, False, 0
    for lab in labs:
        lid = lab.get("lab_id") if isinstance(lab, dict) else lab
        if not lid or STOP.is_set():
            continue
        s, d = HTTP.call("/resources/lab/get/" + str(lid))
        info = _data(d) if s == 200 else {}
        if int(info.get("is_earn") or 0) == 1:
            earned += 1
            continue
        wait = min(180.0, float(info.get("time") or 0))
        if wait > 0:
            STOP.wait(wait)
        s2, _, dd, dp = credit_call("/resources/lab/done",
                                    {"resource_id": info.get("resource_id") or rid,
                                     "lab_id": info.get("lab_id") or lid})
        if s2 == -1 or STOP.is_set():      # đã bấm Dừng: không tính là thất bại
            return
        gain += dd
        pt += dp
        bad = bad or s2 not in (200, 201)
    if STOP.is_set():                      # đã bấm Dừng: đừng ghi state
        return
    if gain > 0 or pt > 0:
        mark_attempt(lane, rid, True, labs=len(labs), diamond=gain, point=pt,
                     title=it["title"])
    elif bad:
        mark_attempt(lane, rid, False, labs=len(labs), diamond=gain, point=pt,
                     title=it["title"])
    else:                       # không còn gì để ăn: đóng lại, đừng đếm là "ok"
        mark_done(lane, rid, False, labs=len(labs), diamond=0, point=0,
                  skipped="đã-earn" if earned else "không-có-lab", title=it["title"])
    save_state()
    step()
    log(lane, mask(rid), "%d lab" % len(labs), "+%d💎 +%dpt" % (gain, pt), it["title"][:34])


# ------------------------------------------------------------------ luyện tập

def find_practice():
    """Tìm cặp (practice_id, resource_id) để cày kim cương; nhớ lại trong state.

    Ưu tiên podcast/audio: đây là nguồn luyện tập vô hạn mà người dùng xác nhận.
    """
    cached = STATE["practice"].get("target")
    if isinstance(cached, list) and len(cached) == 2:
        return cached[0], cached[1]
    for src, kind in (("/home/podcasts/get-all", "audio"), ("/home/videos/get-all", "video")):
        for r in feed(src, 30):
            if STOP.is_set():
                return None, None
            rid = r.get("resource_id")
            det = detail(rid)
            clips = (det.get("videos") if kind == "video" else det.get("items")) or []
            for c in clips:
                if STOP.is_set():
                    return None, None
                if c.get("practice_id"):
                    STATE["practice"]["target"] = [c["practice_id"], rid]
                    STATE["practice"]["from"] = kind
                    save_state()
                    log("luyện tập: dùng đề của", kind, mask(rid))
                    return c["practice_id"], rid
    return None, None


def parse_score(lo, hi):
    """Ngưỡng điểm hệ 10; rác/đảo ngược vẫn ra cặp hợp lệ."""
    try:
        lo, hi = float(lo), float(hi)
    except (TypeError, ValueError):
        return 9.0, 10.0
    lo, hi = max(0.0, min(10.0, lo)), max(0.0, min(10.0, hi))
    return (hi, lo) if lo > hi else (lo, hi)


def pick_correct(n, lo, hi, rng=random):
    """Số câu đúng cho ra điểm ngẫu nhiên trong [lo, hi] (hệ 10).

    Không phải mọi mức điểm đều đạt được: mỗi câu đúng = 10/n điểm, nên chỉ chọn
    trong các mốc k/n thật. Luôn >= lo (không bao giờ thấp hơn ngưỡng dưới).
    """
    lo, hi = parse_score(lo, hi)
    kmin = max(1, int(math.ceil(n * lo / 10.0 - 1e-9)))
    kmax = int(math.floor(n * hi / 10.0 + 1e-9))
    return rng.randint(kmin, max(kmin, min(n, kmax)))


def build_answers(data, keep=1.0, rng=random):
    """Đọc đáp án đúng từ đề bài -> payload nộp bài.

    Mapping quest_type (dò từ bundle SPA):
      0,1,2,3 -> answer_no (so) | 4,5,6 -> [answer_name] (xếp từ) | 7 -> chuỗi
      8 -> chuỗi số | 9 -> [bool] theo answer_iscorrect (checkbox nhiều đáp án)
    keep < 1: cố ý làm sai ngẫu nhiên (1 - keep) số câu, đáp án sai vẫn đúng kiểu
    dữ liệu để server không trả 422/500.
    """
    qs = data.get("questions") or []
    correct = []
    for q in qs:
        ok = [a for a in (q.get("answers") or []) if a.get("answer_iscorrect")]
        if not ok:
            return None
        correct.append(ok)
    n = len(qs)
    k = n if keep >= 1 else max(1, min(n, int(round(n * keep))))
    wrong = set(rng.sample(range(n), n - k)) if k < n else set()
    for i, (q, ok) in enumerate(zip(qs, correct)):
        qt = q.get("quest_type")
        ans = q.get("answers") or []
        if i in wrong:
            bad = [a for a in ans if not a.get("answer_iscorrect")]
            if qt in (4, 5, 6):
                pool = [a.get("answer_name") for a in bad] or [""]
                q["answer_value"] = [pool[j % len(pool)] for j in range(len(ok))]
            elif qt == 7:
                q["answer_value"] = bad[0].get("answer_name") if bad else ""
            elif qt == 8:
                a = bad[0] if bad else {}
                q["answer_value"] = str(a.get("answer_name") or a.get("answer_no") or "")
            elif qt == 9:
                vals = [bool(a.get("answer_iscorrect")) for a in ans]
                if vals:                       # lật đúng 1 vị trí => chắc chắn sai
                    j = rng.randrange(len(vals))
                    vals[j] = not vals[j]
                q["answer_value"] = vals
            else:
                q["answer_value"] = bad[0].get("answer_no") if bad else 0
        elif qt in (4, 5, 6):
            q["answer_value"] = [a.get("answer_name") for a in ok]
        elif qt == 7:
            q["answer_value"] = ok[0].get("answer_name")
        elif qt == 8:
            q["answer_value"] = str(ok[0].get("answer_name")
                                    or ok[0].get("answer_no") or "")
        elif qt == 9:
            q["answer_value"] = [bool(a.get("answer_iscorrect")) for a in ans]
        else:
            q["answer_value"] = ok[0].get("answer_no")
    return data


def lane_tests(limit):
    """Đề trắc nghiệm công khai: /tests/get/{id}?dev=1 -> /tests/submit."""
    todo = []
    for r in feed("/home/tests/get-all"):
        if STOP.is_set():
            break
        rid = r.get("resource_id")
        if rid and should_try("tests", rid):
            todo.append({"rid": rid, "title": r.get("resource_title", "")})
        if limit and len(todo) >= limit:
            break
    log("%s: %d đề" % (LANES["tests"], len(todo)))
    run_pool(todo, one_test, workers())


def one_test(it):
    if STOP.is_set():                 # đã bấm Dừng: đừng ghi state/gửi request
        return
    rid = it["rid"]
    s, d = HTTP.call("/tests/get/%s" % rid)
    data = dict(_data(d) if s == 200 else {})
    payload, score = None, 0.0
    if data.get("questions"):
        n = len(data["questions"])
        k = pick_correct(n, *(CFG.get("score") or (9.0, 10.0)))
        payload = build_answers(data, keep=k / float(n))
        score = 10.0 * k / n
    if not payload:
        mark_done("tests", rid, False, status=s, pending=True, title=it["title"],
                  error="không lấy được đề/đáp án")
        save_state()
        step()
        log("test", mask(rid), "chưa lấy được đề (HTTP %s)" % s)
        return
    n = len(payload.get("questions") or [])
    body = {"id": payload.get("test_id") or rid,
            "duration": max(30, n * 10),          # số giây "làm bài" hợp lý
            "questions": payload["questions"],
            "is_re_exam": False}
    s2, d2, dd, dp = credit_call("/tests/submit", body)
    if s2 == -1 or STOP.is_set():     # đã bấm Dừng: không tính là thất bại
        return
    res = _data(d2) if isinstance(d2, dict) else {}
    ok = dd > 0 or dp > 0 or bool(res.get("earnt"))
    mark_attempt("tests", rid, ok, status=s2, diamond=dd, point=dp, questions=n,
                 score=round(score, 2), title=it["title"],
                 error="" if ok else str((d2 or {}).get("message") or "")[:120])
    save_state()
    step()
    log("test", mask(rid), "%d câu · %.2fđ" % (n, score), "OK" if ok else "chưa tính",
        "+%d💎" % dd, it["title"][:30])


def lane_practice(limit):
    pid, rid = find_practice()
    if not pid:
        log("luyện tập: không tìm được đề, bỏ qua")
        return
    payload = build_answers(_data(HTTP.call("/practice-test/get/" + pid)[1]))
    if not payload:
        log("luyện tập: đề không có đáp án đúng, bỏ qua")
        return
    n, miss = 0, 0
    bal = profile(True)          # mốc đầu; mỗi lần nộp chỉ cần đo lại 1 lần
    with LOCK:
        JOB["total"] = limit or 0
        JOB["done"] = 0
    while not STOP.is_set() and (not limit or n < limit):
        if n and n % 20 == 0:
            fresh = build_answers(_data(HTTP.call("/practice-test/get/" + pid)[1]))
            payload = fresh or payload
        n += 1
        s, d = HTTP.call("/practice-test/submit",
                         {**payload, "practice_id": pid, "resource_id": rid})
        after = profile(True)
        dd, dp = after[0] - bal[0], after[1] - bal[1]
        bal = after
        ok = dd > 0 or dp > 0 or bool(_data(d).get("earnt"))
        miss = 0 if ok else miss + 1
        with LOCK:
            STATE["practice"]["last"] = {"ok": ok, "diamond": dd, "point": dp,
                                         "status": s, "t": int(time.time())}
            STATE["practice"]["total"] = STATE["practice"].get("total", 0) + 1
        save_state()
        step()
        log("luyện tập #%d" % n, "OK" if ok else "0", "+%d💎 +%dpt" % (dd, dp))
        if s in (401, 403):
            log("luyện tập: hết phiên, dừng")
            break
        if miss >= 3:
            log("luyện tập: 3 lần liên tiếp không được tính, dừng")
            break
        STOP.wait(1.0 if ok else 15)


LANE_FN = {
    "docs": lambda lim: lane_docs(lim, 1),
    "ebooks": lambda lim: lane_docs(lim, 2),
    "videos": lane_videos,
    "audio": lane_audio,
    "labs": lane_labs,
    "sims": lane_sims,
    "practice": lane_practice,
    "tests": lane_tests,
}
ORDER = ["tests", "labs", "sims", "audio", "videos", "docs", "ebooks", "practice"]


def workers():
    return clamp_workers(CFG.get("workers") or DEFAULT_WORKERS)


# ------------------------------------------------------------------ job

CFG = {"lanes": {}, "minutes": 0, "diamond": 0, "points": 0, "workers": DEFAULT_WORKERS,
       "score": (9.0, 10.0)}


def env_score():
    """DLIB_TEST_SCORE="9-10" (hệ 10)."""
    a = (os.environ.get("DLIB_TEST_SCORE") or "9-10").replace(",", "-").split("-")
    return parse_score(a[0], a[1] if len(a) > 1 else a[0])


def watch_budget(gen):
    """Canh ngưỡng cho ĐÚNG thế hệ `gen`: job cũ không được giết job mới."""
    _watch(gen)


def _watch(gen):
    deadline = time.time() + CFG["minutes"] * 60 if CFG["minutes"] else None
    if not (deadline or CFG["diamond"] or CFG["points"]):
        return                       # không có ngưỡng thì khỏi poll profile
    while JOB.get("gen") == gen and JOB["running"] and not STOP.is_set():
        left = 10 if not deadline else max(0.05, min(10, deadline - time.time()))
        STOP.wait(left)
        if JOB.get("gen") != gen:    # job mới đã thay thế: đừng giết nó
            return
        if deadline and time.time() >= deadline:
            JOB["reason"] = "hết thời gian"
            STOP.set()
            break
        d, p, _, _ = profile(True)
        if JOB.get("gen") != gen:
            return
        JOB["gain"] = [d - JOB["d0"], p - JOB["p0"]]
        if CFG["diamond"] and d - JOB["d0"] >= CFG["diamond"]:
            JOB["reason"] = "đủ %d kim cương" % CFG["diamond"]
            STOP.set()
        elif CFG["points"] and p - JOB["p0"] >= CFG["points"]:
            JOB["reason"] = "đủ %d point" % CFG["points"]
            STOP.set()


def run_job(cfg):
    global CFG
    CFG = cfg
    d0 = p0 = d1 = p1 = 0
    with LOCK:
        JOB.update(running=True, stopping=False, lane="", done=0, total=0, t0=time.time(),
                   reason="", gain=[0, 0])
    try:
        d0, p0, _, _ = profile(True)
        JOB["d0"], JOB["p0"] = d0, p0
        log("BẮT ĐẦU 💎%d point %d | làn: %s | %d worker"
            % (d0, p0, ", ".join(LANES[k] for k in cfg["lanes"]), workers()))
        with LOCK:
            gen = JOB.get("gen", 0)
        threading.Thread(target=watch_budget, args=(gen,), daemon=True).start()
        for name in ORDER:
            if STOP.is_set() or name not in cfg["lanes"]:
                continue
            with LOCK:
                JOB.update(lane=LANES[name], done=0, total=0)
            log("=== %s ===" % LANES[name])
            try:
                LANE_FN[name](cfg["lanes"][name])
            except Exception as e:                                    # noqa: BLE001
                log("làn", name, "lỗi:", str(e)[:160])
        d1, p1, _, _ = profile(True)
    except Exception as e:                                            # noqa: BLE001
        log("job lỗi:", str(e)[:160])
    finally:                          # luôn nhả cờ, kể cả khi profile()/lane ném lỗi
        with LOCK:
            JOB.update(running=False, stopping=False, lane="", gain=[d1 - d0, p1 - p0],
                       reason=JOB["reason"] or ("đã dừng" if STOP.is_set() else "xong"))
        save_state(force=True)
        log("XONG +%d💎 +%dpt | tổng %d💎 %dpt | %d request, %.1f KB"
            % (d1 - d0, p1 - p0, d1, p1, HTTP.n, HTTP.nbytes / 1024.0))

def start_job(lanes, minutes=0, diamond=0, points=0, workers_n=DEFAULT_WORKERS,
              score=None):
    if not token() and not current().get("password"):
        return False, "Chưa có tài khoản"
    try:
        if not isinstance(lanes, dict):
            return False, "tham số sai"
        lanes = {k: max(0, int(v or 0)) for k, v in lanes.items() if k in LANES}
        if not lanes:
            return False, "Chọn ít nhất 1 mục"
        sc = (parse_score(score[0], score[1] if len(score) > 1 else score[0])
              if isinstance(score, (list, tuple)) and len(score) in (1, 2) else env_score())
        cfg = {"lanes": lanes, "minutes": float(minutes or 0), "diamond": int(diamond or 0),
               "points": int(points or 0), "workers": clamp_workers(workers_n), "score": sc}
        cfg["minutes"] = max(0.0, cfg["minutes"])
    except (TypeError, ValueError):
        return False, "tham số sai"
    with LOCK:                     # kiểm + đặt trong CÙNG khoá: 2 request đồng thời không lọt
        if JOB["running"]:
            return False, "Đang chạy"
        STOP.clear()               # xoá tín hiệu dừng CŨ trước khi job mới chạy
        JOB["running"] = True      # đặt trước khi start: không để lộ khe đổi tài khoản
        JOB["gen"] = JOB.get("gen", 0) + 1   # thế hệ mới: watcher job cũ tự thoát
    try:
        threading.Thread(target=run_job, args=(cfg,), daemon=True).start()
    except Exception as e:                                        # noqa: BLE001
        with LOCK:
            JOB["running"] = False
        return False, "không tạo được luồng: %s" % e
    return True, "ok"


# ------------------------------------------------------------------ bài tập

def assignments():
    """Chỉ đọc: bài tập / kiểm tra được giao. Tool KHÔNG tự nộp."""
    out = {}
    for key, path in (("khoa_hoc", "/lms/course/student/get-all"),
                      ("bai_kiem_tra", "/lms/course/student/tests/get-all-histories"),
                      ("thong_bao", "/lms/course/student/announcements/get-all")):
        s, d = HTTP.call(path)
        pay = _data(d) if isinstance(d, dict) else {}
        out[key] = {"status": s, "items": pay.get("data") or []}
    today = time.strftime("%Y-%m-%d")
    s, d = HTTP.call("/lms/course/student/date/assign-by-date?date=" + today)
    pay = d.get("data") if isinstance(d, dict) else None
    out["hom_nay"] = {"status": s, "date": today, "items": pay if isinstance(pay, list) else []}
    return out


# ------------------------------------------------------------------ web ui

PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DLib K12</title><style>
:root{--bg:#0e1013;--fg:#e6e8ea;--mut:#8b929c;--line:#23272e;--card:#14171c;--ok:#5eae7a;--bad:#c96b6b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 ui-sans-serif,system-ui,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:820px;margin:0 auto;padding:14px 12px 48px}
h1{font-size:17px;margin:0;font-weight:600;letter-spacing:.01em}
h2{font-size:12px;color:var(--mut);margin:0 0 10px;text-transform:uppercase;letter-spacing:.08em;font-weight:600}
header{display:flex;gap:10px;align-items:baseline;margin-bottom:14px;flex-wrap:wrap}
header .sub{color:var(--mut);font-size:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:10px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);border:1px solid var(--line);border-radius:8px;background:#101317;margin:0 0 10px}
.stats>div{padding:7px 9px;border-right:1px solid var(--line);min-width:0}
.stats>div:last-child{border-right:0}
.stats b{display:block;font-size:17px;font-variant-numeric:tabular-nums;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stats span{font-size:10px;color:var(--mut);text-transform:uppercase;letter-spacing:.06em}
input,select{background:#0b0d10;border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:8px;font-size:14px;width:100%}
button{border:1px solid var(--line);background:#1b1f26;color:var(--fg);border-radius:8px;padding:9px 14px;font-size:14px;cursor:pointer}
button.primary{background:#2f3a4a;border-color:#3c4a5e}
button:disabled{opacity:.4;cursor:default}
.row{display:flex;gap:8px;flex-wrap:wrap}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.lane{display:flex;align-items:center;gap:8px;border:1px solid var(--line);border-radius:8px;padding:7px 9px;background:#101317}
.lane .nm{flex:1;font-size:14px}
.lane input[type=checkbox]{width:17px;height:17px;flex:none;accent-color:#6b7c95}
.lane input[type=number]{width:70px;flex:none;text-align:right;padding:6px}
.lanes{display:grid;grid-template-columns:1fr;gap:6px}
@media(min-width:640px){.lanes{grid-template-columns:1fr 1fr}}
.mut{color:var(--mut);font-size:12px}
pre{background:#0b0d10;border:1px solid var(--line);border-radius:8px;padding:8px;height:210px;overflow:auto;margin:0;font:12px/1.5 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;color:#c2c8d0}
.bar{height:4px;background:#0b0d10;border:1px solid var(--line);border-radius:3px;overflow:hidden;flex:1;min-width:70px}
.bar i{display:block;height:100%;background:#6b7c95;width:0;transition:width .3s}
.msg{font-size:12px;color:var(--bad);min-height:15px;margin-top:6px}
.ok{color:var(--ok)} .bad{color:var(--bad)}
table{width:100%;border-collapse:collapse;font-size:13px}
td,th{border-bottom:1px solid var(--line);padding:6px 4px;text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:500;font-size:11px;text-transform:uppercase}
</style></head><body><div class="wrap">
<header><h1>DLib K12</h1><span class="sub" id="who">chưa có tài khoản</span>
<span class="sub" style="margin-left:auto">v__VER__</span></header>

<div class="card"><h2>Tài khoản</h2>
 <div class="stats">
  <div><span>Kim cương</span><b id="d">–</b></div>
  <div><span>Point</span><b id="p">–</b></div>
  <div><span>Đã đọc</span><b id="w">–</b></div>
  <div><span>Đã xem</span><b id="vw">–</b></div>
 </div>
 <div class="row"><select id="acct" aria-label="Tài khoản đã lưu" style="flex:1"></select>
  <button id="use">Dùng</button><button id="del">Xoá</button>
   <button id="wipe" title="Xoá tài khoản + toàn bộ tiến độ trên máy này">Xoá hết</button></div>
 <div class="grid" style="margin-top:8px">
  <input aria-label="Mã học sinh" id="code" placeholder="Mã học sinh" autocomplete="username">
  <input aria-label="Mật khẩu" id="pw" type="password" placeholder="Mật khẩu" autocomplete="current-password">
 </div>
 <div class="row" style="margin-top:8px"><input aria-label="Mã trường" id="school_code" placeholder="school_code (để trống nếu không rõ)" style="flex:1">
  <button id="login" class="primary">Thêm / đăng nhập</button></div>
 <div class="msg" id="lmsg"></div>
</div>

<div class="card"><h2>Chọn việc</h2>
 <div class="lanes" id="lanes"></div>
 <div class="grid" style="margin-top:10px">
  <div><label class="mut">Worker (1–96)</label><input aria-label="Số worker" id="workers" type="number" min="1" max="96" value="4"></div>
  <div><label class="mut">Số mục mỗi làn (0 = hết)</label><input aria-label="Số mục mỗi làn" id="limit" type="number" min="0" value="0"></div>
  <div><label class="mut">Phút tối đa (0 = không)</label><input aria-label="Số phút tối đa" id="minutes" type="number" min="0" value="0"></div>
  <div><label class="mut">Dừng khi +💎</label><input aria-label="Dừng khi đủ kim cương" id="diamond" type="number" min="0" value="0"></div>
  <div><label class="mut">Dừng khi +point</label><input aria-label="Dừng khi đủ point" id="points" type="number" min="0" value="0"></div>
  <div><label class="mut">Điểm đề (hệ 10): từ–đến</label>
   <div class="row"><input aria-label="Điểm đề thấp nhất" id="slo" type="number" min="0" max="10" step="0.25" value="9" style="flex:1;width:auto;min-width:0">
   <input aria-label="Điểm đề cao nhất" id="shi" type="number" min="0" max="10" step="0.25" value="10" style="flex:1;width:auto;min-width:0"></div></div>
 </div>
 <div class="row" style="margin-top:10px"><button id="start" class="primary">Bắt đầu</button>
  <button id="stop">Dừng</button></div>
 <div class="msg" id="msg"></div>
 <div class="mut" id="warn"></div>
</div>

<div class="card"><h2>Tiến độ</h2>
 <div class="row" style="align-items:center;margin-bottom:8px"><span class="mut" id="stat">idle</span>
  <span class="bar"><i id="bar"></i></span><span class="mut" id="gain"></span></div>
 <pre id="log">chưa có log…</pre>
</div>

<div class="card"><h2>Tiến độ theo khối</h2>
 <div class="row"><button id="prog">Xem tiến độ</button>
  <button id="school">Tiến độ trường</button>
  <span class="mut">Tiến độ khối = gộp các tài khoản đã thêm vào máy này.</span></div>
 <div id="progbox" style="margin-top:8px"></div>
</div>

<div class="card"><h2>Bài tập / kiểm tra (chỉ để xem — tự làm tay)</h2>
 <div class="row"><button id="asg">Tải danh sách</button>
  <span class="mut">Tool không tự nộp bài tập hay bài kiểm tra.</span></div>
 <div id="asgbox" style="margin-top:8px"></div>
</div>
</div><script>
const $=id=>document.getElementById(id);
const LANES=__LANES__;
const LB=__LABELS__;
Object.entries(LB).forEach(([k,v])=>{
 const d=document.createElement('div');d.className='lane';
 d.innerHTML='<input type="checkbox" aria-label="'+esc(v)+'" id="u_'+k+'"'+((k!=='practice')?' checked':'')+
  '><span class="nm">'+v+'</span><input type="number" aria-label="Số mục làn '+esc(v)+'" id="l_'+k+'" min="0" value="0" title="0 = hết">';
 $('lanes').append(d);
});
let last='';
async function j(u,b){const r=await fetch(u,{method:b?'POST':'GET',headers:{'Content-Type':'application/json'},body:b?JSON.stringify(b):undefined});
 if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}
addEventListener('unhandledrejection',e=>{const m=document.getElementById('msg')||document.getElementById('lmsg');if(m){m.textContent='Lỗi: '+((e.reason&&e.reason.message)||'không rõ');m.className='msg'}});
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function tick(){
 try{const s=await j('/api/status');
  if(s.error)$('msg').textContent='Lỗi: '+s.error;
  $('d').textContent=s.diamond;$('p').textContent=s.point;$('w').textContent=s.doc_watch;$('vw').textContent=s.video_watch;
  $('who').textContent=s.code?(s.name+' · '+s.code+(s.school?' · '+s.school:'')):'chưa có tài khoản';
  $('start').disabled=s.running||s.stopping||!s.logged_in;$('stop').disabled=!s.running||s.stopping;
  let st=s.stopping?'đang dừng…':(s.running?('đang chạy · '+(s.lane||'…')+' · '+s.elapsed+'s'):(s.reason?('xong · '+s.reason):'idle'));
  if(s.running&&s.total)st+=' · '+s.done+'/'+s.total;
  $('stat').textContent=st;
  $('bar').style.width=(s.total?Math.min(100,100*s.done/s.total):0)+'%';
  $('gain').textContent=(s.gain&&(s.gain[0]||s.gain[1]))?('+'+s.gain[0]+'💎 +'+s.gain[1]+'pt'):'';
  const sel=$('acct'),cur=sel.value;
  const opts=(s.accounts||[]).map(a=>'<option value="'+esc(a)+'"'+(a===s.code?' selected':'')+'>'+esc(a)+'</option>').join('');
  if(sel.dataset.k!==opts){sel.dataset.k=opts;sel.innerHTML=opts||'<option value="">—</option>';}
  if(s.log&&s.log!==last){last=s.log;const el=$('log');const bot=el.scrollTop+el.clientHeight>=el.scrollHeight-40;el.textContent=s.log;if(bot)el.scrollTop=el.scrollHeight}
 }catch(e){}
}
$('workers').oninput=()=>{$('warn').textContent=(+$('workers').value>16)?'Trên 16 worker dễ bị server chặn (429) và dễ bị gắn cờ.':'';
 $('warn').className='mut '+(+$('workers').value>16?'bad':'')};
setInterval(()=>{if(!document.hidden)tick()},1500);
$('login').onclick=async()=>{$('lmsg').textContent='đang đăng nhập…';
 const r=await j('/api/login',{code:$('code').value,password:$('pw').value,school:$('school_code').value});
 $('lmsg').textContent=r.ok?'Đã thêm tài khoản':'Lỗi: '+(r.error||'không rõ');
 $('lmsg').className='msg '+(r.ok?'ok':'');if(r.ok)$('pw').value='';tick()};
$('use').onclick=async()=>{await j('/api/use',{code:$('acct').value});tick()};
$('del').onclick=async()=>{if(!confirm('Xoá tài khoản '+$('acct').value+' và tiến độ của nó khỏi máy này?'))return;
 await j('/api/use',{code:$('acct').value,remove:true});tick()};
$('wipe').onclick=async()=>{if(!confirm('Xoá TẤT CẢ tài khoản và tiến độ trên máy này?'))return;
 await j('/api/wipe',{});tick()};
$('start').onclick=async()=>{
 const lanes={},lim=+$('limit').value||0;
 LANES.forEach(k=>{if($('u_'+k).checked)lanes[k]=$('l_'+k).value?+$('l_'+k).value:lim});
 if(!Object.keys(lanes).length){$('msg').textContent='Chọn ít nhất 1 mục';return}
 $('msg').textContent='';
 const r=await j('/api/start',{lanes,workers:+$('workers').value||4,minutes:+$('minutes').value||0,
  diamond:+$('diamond').value||0,points:+$('points').value||0,
  score:[+$('slo').value||0,+$('shi').value||0]});
 if(!r.ok)$('msg').textContent='Lỗi: '+(r.error||'không rõ');tick()};
$('stop').onclick=()=>j('/api/stop',{});
$('school').onclick=async()=>{$('progbox').innerHTML='<div class="mut">đang kiểm tra…</div>';
 const r=await j('/api/school');
 let h='<table><tr><th>Hạng mục</th><th>Trường trả về</th></tr>';
 h+='<tr><td>Tài nguyên (loại 1)</td><td>'+esc(r.tai_nguyen&&r.tai_nguyen.count)+'</td></tr>';
 h+='<tr><td>Tiết đọc thư viện hôm nay</td><td>'+esc(r.tiet_doc_thu_vien&&r.tiet_doc_thu_vien.so_tiet)+'</td></tr>';
 h+='<tr><td>Khoá học của bạn</td><td>'+esc(r.khoa_hoc&&r.khoa_hoc.so_khoa)+'</td></tr></table>';
 h+='<div class="mut" style="margin-top:6px">'+esc(r.ghi_chu)+'</div>';
 $('progbox').innerHTML=h};
$('prog').onclick=async()=>{$('progbox').innerHTML='<div class="mut">đang tính…</div>';
 const r=await j('/api/progress');let h='';
 const ks=Object.keys(r).sort();
 if(!ks.length)h='<div class="mut">chưa có tài khoản nào</div>';
 for(const k of ks){const g=r[k];
  h+='<table><tr><th>'+esc(k)+'</th><th>đã xong</th><th>đã ghi nhận</th><th>💎</th></tr>';
  for(const [ln,v] of Object.entries(g.lanes))
   h+='<tr><td>'+esc(LB[ln]||ln)+'</td><td>'+v.xong+'</td><td>'+v.da_ghi_nhan+'</td><td>'+v.diamond+'</td></tr>';
  h+='<tr><td><b>'+esc(g.tai_khoan.map(t=>t.code).join(', '))+'</b></td><td colspan="3"><b>+'+g.diamond+'💎</b></td></tr></table>'}
 $('progbox').innerHTML=h};
$('asg').onclick=async()=>{$('asgbox').innerHTML='<div class="mut">đang tải…</div>';
 const r=await j('/api/assignments');let h='';
 for(const [k,g] of Object.entries(r)){
  const items=g.items||[];
  h+='<h2 style="margin-top:10px">'+k.replace(/_/g,' ')+' ('+items.length+')</h2>';
  if(!items.length){h+='<div class="mut">không có</div>';continue}
  h+='<table><tr><th>Tên</th><th>Hạn</th><th>Trạng thái</th></tr>';
  for(const it of items)h+='<tr><td>'+esc(it.test_name||it.course_title||it.title||JSON.stringify(it).slice(0,60))+
   '</td><td>'+esc(it.assign_deadline||it.deadline||'')+'</td><td>'+esc(it.status||it.score||'')+'</td></tr>';
  h+='</table>'}
 $('asgbox').innerHTML=h};
tick();
</script></body></html>"""


def status():
    try:
        d, p, w, vw = profile()
        with LOCK:
            return {"logged_in": bool(token()), "diamond": d, "point": p, "doc_watch": w,
                    "video_watch": vw, "running": JOB["running"],
                    "stopping": JOB.get("stopping", False), "lane": JOB["lane"],
                    "done": JOB["done"], "total": JOB["total"], "gain": JOB["gain"],
                    "reason": JOB["reason"],
                    "elapsed": int(time.time() - JOB["t0"]) if JOB["running"] else 0,
                    "log": "\n".join(LOG[-300:]),
                    "accounts": sorted(ACCT["accounts"]),
                    **PROFILE["info"]}
    except Exception as e:                                        # noqa: BLE001
        return {"error": str(e)[:200]}    # lỗi bất ngờ: UI vẫn nhận JSON thay vì đứt kết nối


def state_of(code):
    """Tiến độ đã ghi của 1 tài khoản (không đổi tài khoản đang dùng)."""
    try:
        with open(state_file(code), encoding="utf-8") as f:
            data = json.load(f)
        lanes = data.get("lanes") if isinstance(data, dict) else None
        if not isinstance(lanes, dict):
            return {}
        return {k: v for k, v in lanes.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def school_view():
    """Tenant này thật sự có gì cho học sinh (không cần quyền giáo viên).

    Đã dò: không tồn tại API tiến độ đọc theo khối/trường cho học sinh. Các đường
    báo cáo theo lớp đều cần id của khoá học/tiết đọc mà trường này không có.
    """
    out = {"ghi_chu": "Không có API tiến độ theo khối cho học sinh trên tenant này. "
                      "Báo cáo theo lớp chỉ có ở phía giáo viên (cần lession_id/khoá học)."}
    s, d = HTTP.call("/home/resources/get-stats?resource_type=1")
    out["tai_nguyen"] = {"status": s,
                         "count": _data(d).get("count") if isinstance(d, dict) else None}
    today = time.strftime("%Y-%m-%d")
    s, d = HTTP.call("/thtv/student/get-all?date[0]=%s&date[1]=%s" % (today, today))
    pay = _data(d) if isinstance(d, dict) else {}
    out["tiet_doc_thu_vien"] = {"status": s,
                                "so_tiet": sum(len(pay.get(k) or []) for k in
                                               ("data", "data_soon", "data_happen", "data_expired"))}
    s, d = HTTP.call("/lms/course/student/get-all")
    pay = _data(d) if isinstance(d, dict) else {}
    out["khoa_hoc"] = {"status": s, "so_khoa": len(pay.get("data") or [])}
    return out


def progress():
    """Tiến độ từng khối, gộp từ các tài khoản đã thêm vào máy này."""
    out = {}
    with LOCK:                            # snapshot: thread khác có thể xoá tài khoản
        accounts = sorted(ACCT["accounts"].items())
    for code, rec in accounts:
        lanes = {}
        diamonds = 0
        for lane, items in state_of(code).items():
            dd = sum(_int(v.get("diamond")) for v in items.values())
            lanes[lane] = {"xong": sum(1 for v in items.values() if v.get("ok")),
                           "da_ghi_nhan": len(items), "diamond": dd}
            diamonds += dd
        khoi = rec.get("grade") or "?"
        g = out.setdefault("Khối %s" % khoi, {"tai_khoan": [], "lanes": {}, "diamond": 0})
        g["tai_khoan"].append({"code": code, "ten": rec.get("name") or "", "lanes": lanes})
        g["diamond"] += diamonds
        for lane, v in lanes.items():
            acc = g["lanes"].setdefault(lane, {"xong": 0, "da_ghi_nhan": 0, "diamond": 0})
            for k in acc:
                acc[k] += v[k]
    return out


LOCAL_IPS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def _host_name(host):
    """Tên trong Host header; cổng phải là số, không thì coi cả chuỗi là tên."""
    h = str(host or "").strip()
    if h.startswith("["):                       # [::1]:8787
        return h[1:].split("]", 1)[0].lower()
    name, sep, port = h.rpartition(":")
    return (name if sep and port.isdigit() else h).lower()


def api_block_reason(ip, ctype, post=False, host=""):
    """/api điều khiển tài khoản: chỉ máy này, Host phải là localhost, POST phải JSON."""
    remote = os.environ.get("DLIB_ALLOW_REMOTE") == "1"
    if ip not in LOCAL_IPS and not remote:
        return "chỉ nhận từ máy này (đặt DLIB_ALLOW_REMOTE=1 để mở LAN)"
    if host:
        name = _host_name(host)
        ok = name in ("127.0.0.1", "localhost", "::1")
        if not ok and remote:       # mở LAN: Host là IP nội bộ mới cho qua (chặn DNS rebinding)
            try:
                ok = ipaddress.ip_address(name).is_private or ipaddress.ip_address(name).is_loopback
            except ValueError:
                ok = False
        if not ok:
            return "Host không phải localhost"
    if post and (ctype or "").split(";")[0].strip().lower() != "application/json":
        return "POST /api phải có Content-Type: application/json"
    return ""


def port_free(host, port):
    """Windows cho 2 socket cùng bind 1 port (SO_REUSEADDR), nên phải thử nối trước."""
    s = socket.socket()
    s.settimeout(0.2)
    try:
        return s.connect_ex((host, port)) != 0
    finally:
        s.close()


def bind_server(host, port, tries=20):
    """Port đang bị chiếm (dev server cũ chưa tắt) thì tự nhảy sang port kế tiếp."""
    for p in range(port, port + tries):
        if not port_free(host, p):
            log("port %d đang bận, thử %d" % (p, p + 1))
            continue
        try:
            return Server((host, p), Handler)
        except OSError:
            log("port %d đang bận, thử %d" % (p, p + 1))
    raise OSError("không còn port trống trong %d..%d" % (port, port + tries - 1))


class Server(ThreadingHTTPServer):
    """Tab đóng giữa chừng là chuyện thường: đừng in traceback BrokenPipe."""

    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _deny(self, post=False):
        """Chặn /api từ máy khác và POST không phải JSON (form lạ từ web khác = CSRF)."""
        if not self.path.startswith("/api/"):
            return False
        why = api_block_reason(self.client_address[0],
                               self.headers.get("Content-Type"), post,
                               self.headers.get("Host"))
        if why:
            self._send(403, {"error": why})
            return True
        return False

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):   # client đóng tab: không có gì để làm
            pass

    timeout = 10            # kết nối treo không giữ thread mãi

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return {}
        if n < 0 or n > 1 << 20:          # > 1 MB là vô lý với UI này
            return {}
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def do_GET(self):
        if self._deny():
            return
        if self.path in ("/", "/index.html"):
            html = (PAGE.replace("__LANES__", json.dumps(ORDER))
                        .replace("__LABELS__", json.dumps(LANES, ensure_ascii=False))
                        .replace("__VER__", VERSION))
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self._send(200, status())
        if self.path == "/api/assignments":
            return self._send(200, assignments())
        if self.path == "/api/progress":
            return self._send(200, progress())
        if self.path == "/api/school":
            return self._send(200, school_view())
        self._send(404, {"error": "không có"})

    def do_POST(self):
        if self._deny(post=True):
            return
        b = self._body()
        if self.path == "/api/login":
            if JOB["running"]:
                return self._send(200, {"ok": False, "error": "Đang chạy, dừng trước đã"})
            ok, msg = login(b.get("code"), b.get("password"), b.get("school"))
            if ok:
                load_state()
                profile(True)
            return self._send(200, {"ok": ok, "error": "" if ok else msg})
        if self.path == "/api/use":
            if JOB["running"]:
                return self._send(200, {"ok": False, "error": "Đang chạy, dừng trước đã"})
            code = str(b.get("code") or "")
            ok = True
            with LOCK:
                if b.get("remove") and code not in ACCT["accounts"]:
                    ok, msg = False, "không có tài khoản này"
                    _save_accounts()
                    return self._send(200, {"ok": ok, "error": msg})
                if b.get("remove"):
                    ACCT["accounts"].pop(code, None)
                    if ACCT["active"] == code:
                        ACCT["active"] = next(iter(ACCT["accounts"]), "")
                    if not ACCT["accounts"]:
                        PROFILE.update(t=0.0, v=(0, 0, 0, 0), info={})   # máy chung: không lộ tên cũ
                    try:                      # ... và lịch sử đọc của em trước
                        os.remove(state_file(code))
                    except OSError:
                        pass
                    msg = "đã xoá"
                elif code in ACCT["accounts"]:
                    ACCT["active"] = code
                    msg = "ok"
                else:
                    ok, msg = False, "không có tài khoản này"
                _save_accounts()
            load_state()
            profile(True)
            return self._send(200, {"ok": ok, "message": msg})
        if self.path == "/api/wipe":
            if JOB["running"]:
                return self._send(200, {"ok": False, "error": "Đang chạy, dừng trước đã"})
            with LOCK:
                ACCT["accounts"], ACCT["active"] = {}, ""
                for f in ([ACCOUNTS_FILE] + glob.glob(os.path.join(DATA, "state-*.json"))
                          + glob.glob(os.path.join(DATA, "*.tmp"))):
                    try:
                        os.remove(f)
                    except OSError:
                        pass
                STATE.clear()
                STATE.update({"lanes": {}, "practice": {}, "learned": {}, "updated": 0})
            PROFILE.update(t=0.0, v=(0, 0, 0, 0), info={})
            return self._send(200, {"ok": True})
        if self.path == "/api/start":
            ok, msg = start_job(b.get("lanes"), b.get("minutes"), b.get("diamond"),
                                b.get("points"), b.get("workers"), b.get("score"))
            return self._send(200, {"ok": ok, "error": "" if ok else msg})
        if self.path == "/api/stop":
            if JOB["running"]:          # rảnh thì đừng bật cờ (không có finally để nhả)
                STOP.set()
                JOB["stopping"] = True
            return self._send(200, {"ok": True})
        self._send(404, {"error": "không có"})


# ------------------------------------------------------------------ cli

def cli():
    ap = argparse.ArgumentParser(description="DLib K12 tool")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("serve", help="chạy web UI (mặc định)")
    p.add_argument("--host", default=BIND)
    p.add_argument("--port", type=int, default=PORT)
    p = sub.add_parser("login")
    p.add_argument("code")
    p.add_argument("password")
    p.add_argument("school", nargs="?", default=None)
    p = sub.add_parser("run")
    p.add_argument("--lanes", default="docs,videos")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--minutes", type=float, default=0)
    p.add_argument("--diamond", type=int, default=0)
    p.add_argument("--points", type=int, default=0)
    p.add_argument("--score", default=None, help="ngưỡng điểm đề hệ 10, vd 9-10")
    sub.add_parser("status")
    sub.add_parser("assignments")
    sub.add_parser("progress")
    sub.add_parser("school")
    sub.add_parser("selftest")
    a = ap.parse_args()

    os.makedirs(DATA, exist_ok=True)
    _load_accounts()

    if a.cmd == "selftest":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import selfcheck
        return selfcheck.main()
    if a.cmd == "login":
        load_state()
        ok, msg = login(a.code, a.password, a.school)
        print("OK" if ok else "LỖI: " + msg)
        return 0 if ok else 1
    if a.cmd in ("run", "status", "assignments", "progress", "school") and not token():
        print("Chưa có tài khoản. Chạy: python3 dlib_tool.py login <mã> <mật khẩu>")
        return 1

    load_state()
    if a.cmd == "status":
        s = status()
        print(json.dumps({k: v for k, v in s.items() if k != "log"},
                         ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "assignments":
        print(json.dumps(assignments(), ensure_ascii=False, indent=2)[:4000])
        return 0
    if a.cmd == "progress":
        print(json.dumps(progress(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "school":
        print(json.dumps(school_view(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "run":
        lanes = {k: a.limit for k in a.lanes.split(",") if k in LANES}
        sc = a.score.replace(",", "-").split("-") if a.score else None
        ok, msg = start_job(lanes, a.minutes, a.diamond, a.points, a.workers, sc)
        if not ok:
            print("LỖI:", msg)
            return 1
        while JOB["running"]:
            time.sleep(1)
        return 0

    host = getattr(a, "host", BIND)
    port = getattr(a, "port", PORT)
    if host not in ("127.0.0.1", "localhost") and os.environ.get("DLIB_ALLOW_REMOTE") != "1":
        log("CẢNH BÁO: UI mở ra LAN nhưng /api chặn IP ngoài —"
            " đặt DLIB_ALLOW_REMOTE=1 nếu thật sự cần (ai trong LAN cũng điều khiển được tài khoản)")
    srv = bind_server(host, port)
    log("UI: http://%s:%d  (Ctrl+C để dừng)" % (host, srv.server_port))
    log("Python %s · console %s" % (platform.python_version(),
                                    getattr(sys.stdout, "encoding", "?") or "?"))
    log("dữ liệu:", DATA)
    try:                               # kill/system shutdown: ghi nốt state
        import signal
        def _bye(*_):
            STOP.set()
            save_state(force=True)
            os._exit(0)
        signal.signal(signal.SIGTERM, _bye)
    except (ImportError, AttributeError, ValueError, OSError):
        pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        STOP.set()
        save_state(force=True)          # không để mất mục vừa xong
    return 0


if __name__ == "__main__":
    sys.exit(cli())
