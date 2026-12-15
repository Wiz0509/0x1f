#!/usr/bin/env python3
"""Self-check offline cho dlib_tool.py — không gọi mạng, không dùng tài khoản thật.

    python3 selfcheck.py          # hoac: python3 dlib_tool.py selftest
"""
import glob
import json
import os
import random
import stat
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["DLIB_DATA"] = tempfile.mkdtemp(prefix="dlib-selfcheck-")  # ép sang thư mục tạm, không bao giờ đụng data thật

import dlib_tool as T  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):      # Windows: cp1252 không in được 💎/dấu
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

T.MIN_READ = 0          # test không được ngủ 75s
T.PAGE_SLEEP = 0        # ... cũng không ngủ 1,05s/trang


def _reset_learned():
    T.STATE["learned"] = {}


FAILED = []


def check(name, cond, detail=""):
    if cond:
        print("  ok   %s" % name)
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILED.append(name)


def eq(name, got, want):
    check(name, got == want, "got %r want %r" % (got, want))


# ------------------------------------------------------------------ 1. đáp án

def test_build_answers():
    print("build_answers")
    data = {"questions": [
        {"quest_type": 0, "answers": [{"answer_no": 1, "answer_iscorrect": False},
                                      {"answer_no": 3, "answer_iscorrect": True}]},
        {"quest_type": 4, "answers": [{"answer_no": 1, "answer_name": "A", "answer_iscorrect": False},
                                      {"answer_no": 2, "answer_name": "B", "answer_iscorrect": True}]},
        {"quest_type": 7, "answers": [{"answer_no": 1, "answer_name": "sai", "answer_iscorrect": False},
                                      {"answer_no": 2, "answer_name": "đúng", "answer_iscorrect": True}]},
    ]}
    out = T.build_answers(data)
    eq("tra ve chinh dict", out is data, True)
    eq("quest_type 0 -> answer_no", data["questions"][0]["answer_value"], 3)
    eq("quest_type 4 -> [answer_name]", data["questions"][1]["answer_value"], ["B"])
    eq("quest_type 7 -> answer_name", data["questions"][2]["answer_value"], "đúng")


def test_build_answers_all_quest_types():
    print("build_answers: du 9 loai quest_type")
    q = lambda qt, ans: {"quest_type": qt, "answers": ans}
    one = [{"answer_no": 1, "answer_iscorrect": False}, {"answer_no": 4, "answer_iscorrect": True}]
    names = [{"answer_no": 1, "answer_name": "b", "answer_iscorrect": False},
             {"answer_no": 2, "answer_name": "a", "answer_iscorrect": True}]
    cases = {
        0: (T.build_answers({"questions": [q(0, one)]})["questions"][0]["answer_value"], 4),
        3: (T.build_answers({"questions": [q(3, one)]})["questions"][0]["answer_value"], 4),
        4: (T.build_answers({"questions": [q(4, names)]})["questions"][0]["answer_value"], ["a"]),
        5: (T.build_answers({"questions": [q(5, names)]})["questions"][0]["answer_value"], ["a"]),
        6: (T.build_answers({"questions": [q(6, names)]})["questions"][0]["answer_value"], ["a"]),
        8: (T.build_answers({"questions": [q(8, one)]})["questions"][0]["answer_value"], "4"),
    }
    for qt, (got, want) in cases.items():
        eq("quest_type %d" % qt, got, want)
    nine = [{"answer_no": 1, "answer_iscorrect": True}, {"answer_no": 2, "answer_iscorrect": False},
            {"answer_no": 3, "answer_iscorrect": True}]
    nine[0]["answer_name"] = "x"
    eq("quest_type 9 -> [bool] theo answer_iscorrect",
       T.build_answers({"questions": [q(9, nine)]})["questions"][0]["answer_value"],
       [True, False, True])
    seven = [{"answer_no": 1, "answer_name": "  đáp án đúng  ", "answer_iscorrect": True}]
    eq("quest_type 7 -> chuoi",
       T.build_answers({"questions": [q(7, seven)]})["questions"][0]["answer_value"],
       "  đáp án đúng  ")


def test_build_answers_fail():
    print("build_answers thieu dap an")
    eq("không có answer_iscorrect -> None",
       T.build_answers({"questions": [{"quest_type": 0, "answers": [{"answer_no": 1}]}]}), None)
    eq("đề rỗng vẫn trả dict", isinstance(T.build_answers({"questions": []}), dict), True)


# ------------------------------------------------------------------ 2. worker

def test_clamp_workers():
    print("clamp_workers")
    eq("0 -> mac dinh", T.clamp_workers(0), T.DEFAULT_WORKERS)
    eq("None -> mac dinh", T.clamp_workers(None), T.DEFAULT_WORKERS)
    eq("rac -> mac dinh", T.clamp_workers("abc"), T.DEFAULT_WORKERS)
    eq("tran 96", T.clamp_workers(999), 96)
    eq("san 1", T.clamp_workers(-5), 1)
    eq("giu nguyen 7", T.clamp_workers(7), 7)


# ------------------------------------------------------------------ 3. bí mật

def test_mask():
    print("mask (không lộ bí mật)")
    eq("mật khẩu dài", T.mask("MatKhau@2026"), "MatK…")
    eq("chuoi ngan giu nguyen", T.mask("abc"), "abc")
    eq("None", T.mask(None), "")


def test_secrets_never_leak():
    print("không lộ mật khẩu/token ra log và API")
    secret, tok = "MatKhau@2026", "eyJhbGciOiJIUzI1NiJ9.than.body"
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": secret,
                                             "school": "s", "token": tok}}
        T.ACCT["active"] = "8000000001"
    T.LOG.clear()
    T.log("đăng nhập:", T.mask("8000000001"))
    T.PROFILE["t"] = time.time()      # dùng cache: test phải chạy offline
    T.PROFILE["v"] = (0, 0, 0, 0)
    blob = "\n".join(T.LOG) + json.dumps(T.status(), ensure_ascii=False)
    check("mật khẩu không xuất hiện", secret not in blob)
    check("token không xuất hiện", tok not in blob)
    check("mask() cat bot ma", T.mask(secret) != secret)


# ------------------------------------------------------------------ 4. state

def test_state_atomic_and_permission():
    print("state + quyen file")
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x",
                                             "school": "thcs-myan.thuthua", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    T._save_accounts()
    mode = stat.S_IMODE(os.stat(T.ACCOUNTS_FILE).st_mode)
    if os.name == "nt":                 # Windows: chmod chỉ bật/tắt read-only
        check("accounts.json ghi được và không read-only", os.access(T.ACCOUNTS_FILE, os.W_OK))
    else:
        eq("accounts.json là 0600", mode, 0o600)
    with open(T.ACCOUNTS_FILE) as f:
        saved = json.load(f)
    eq("lưu đúng tài khoản", sorted(saved["accounts"]), ["8000000001"])

    T.STATE.update(lanes={}, practice={})
    T.mark_done("docs", "d0c8ff8801c23b47", True, pages=3)
    T.save_state()
    eq("state theo ma hoc sinh", os.path.basename(T.state_file()),
       "state-8000000001.json")
    T.STATE.update(lanes={}, practice={})
    T.load_state()
    eq("đọc lại được state", T.STATE["lanes"]["docs"]["d0c8ff8801c23b47"]["pages"], 3)
    eq("bài đã xong thì không thử lại", T.should_try("docs", "d0c8ff8801c23b47"), False)
    eq("bài chưa làm thì thử", T.should_try("docs", "khong-co"), True)


def test_done_pages():
    print("done_pages (đọc tiến độ từ server)")
    det = {"progressions": [{"page": 1}, {"page": 2}, {"page": "3"}, {"page": None}, "rac"]}
    eq("gộp số trang", T.done_pages(det), {1, 2, 3})
    eq("không có progressions", T.done_pages({}), set())
    eq("không hiểu định dạng -> rỗng", T.done_pages({"progressions": [{"x": 1}]}), set())
    eq("dạng object (client thật gửi vậy)",
       T.done_pages({"progressions": {"resourcePage": 12, "totalPage": 30}}), {12})
    eq("dạng object progress_current",
       T.done_pages({"progressions": {"progress_current": 7, "progress_total": 20}}), {7})


# ------------------------------------------------------------------ 5. http

def test_headers_always_have_referer():
    print("header bắt buộc")
    h = T.headers(body=True, tok="abc")
    check("có Origin", h.get("Origin", "").startswith("https://"))
    check("Referer kết thúc bằng /app/", h.get("Referer", "").endswith("/app/"),
          h.get("Referer"))
    eq("có Authorization", h.get("Authorization"), "Bearer abc")
    eq("co Content-Type", h.get("Content-Type"), "application/json")
    eq("không có Authorization khi không có token", "Authorization" in T.headers(), False)


def test_http_backoff():
    print("http tự giảm tốc khi bị chặn")
    h = T.Http()
    h.slow = 0.0
    h.penalize(1.0)
    eq("tăng độ trễ", h.slow, 1.0)
    h.penalize(0.0)
    eq("không giảm khi tăng tiếp", h.slow, 2.0)
    for _ in range(60):
        h.relax()
    eq("nha dan ve 0", round(h.slow, 3), 0.0)
    h.slow = 0.0
    h.penalize(99)
    eq("tran 5s", h.slow, 5.0)


# ------------------------------------------------------------------ 6. feed

def test_feed_pagination():
    print("feed (gộp trang, bỏ trùng)")
    calls = []

    def fake(path, body=None, method=None):
        calls.append(path)
        page = 1 if "page=1&" in path else 2
        if page == 1:
            return 200, {"data": {"data": [
                {"resources": [{"resource_id": "a"}, {"resource_id": "b"}]},
                {"resources": [{"resource_id": "b"}]}],
                "pagination": {"totalPages": 2}}}
        return 200, {"data": {"data": [{"resources": [{"resource_id": "c"}]}],
                              "pagination": {"totalPages": 2}}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        ids = [r["resource_id"] for r in T.feed("/home/tailieu/get-all")]
    finally:
        T.HTTP.call = real
    eq("gộp đủ 2 trang, bỏ trùng", ids, ["a", "b", "c"])
    eq("đúng 2 lần gọi", len(calls), 2)


def test_feed_stops_on_empty():
    print("feed dừng khi hết dữ liệu")
    def fake(path, body=None, method=None):
        return 200, {"data": {"data": [], "pagination": {"totalPages": 9}}}
    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        eq("không lặp vô tận", list(T.feed("/home/videos/get-all")), [])
    finally:
        T.HTTP.call = real


# ------------------------------------------------------------------ 7. job

def test_start_job_validation():
    print("start_job chặn cấu hình sai")
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    T.JOB["running"] = False
    ok, msg = T.start_job({})
    eq("không chọn làn nào", (ok, msg), (False, "Chọn ít nhất 1 mục"))
    ok, msg = T.start_job({"khong-ton-tai": 5})
    eq("làn là không hợp lệ", ok, False)
    T.JOB["running"] = True
    ok, msg = T.start_job({"docs": 1})
    eq("chặn chạy chồng", (ok, msg), (False, "Đang chạy"))
    T.JOB["running"] = False       # trả lại trạng thái rảnh cho các test sau
    T.JOB["running"] = False


def test_doc_resume_from_server():
    print("đọc tiếp từ trang server báo đã đọc")
    calls = []

    def fake(path, body=None, method=None):
        calls.append((path, body))
        if path == "/resources/done-reading":
            return 422, {"message": "Bạn xem quá nhanh"}
        return 200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    T.STATE["learned"] = {}
    try:
        T.one_doc("docs", 1, {"rid": "dang-do", "pages": 10, "from": 7, "title": "t"})
    finally:
        T.HTTP.call = real
    pages = [b.get("page") for p, b in calls if p == "/resources/progression"]
    eq("chỉ đọc từ trang 8", pages, [8, 9, 10])


def test_doc_404_never_retries():
    print("đọc: 404 -> ghi lại, không thử lại vô ích")
    calls = []

    def fake(path, body=None, method=None):
        calls.append(path)
        if path == "/resources/done-reading":
            return 404, {"message": "Tài nguyên không tồn tại."}
        return 200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    try:
        T.one_doc("docs", 1, {"rid": "chet-1", "pages": 3, "from": 3, "title": "t"})
    finally:
        T.HTTP.call = real
    rec = T.STATE["lanes"]["docs"]["chet-1"]
    eq("ghi lại là thất bại", rec["ok"], False)
    eq("không còn pending", bool(rec.get("pending")), False)
    eq("lần sau bỏ qua", T.should_try("docs", "chet-1"), False)


def test_doc_422_then_success():
    print("đọc: 422 -> chờ lâu hơn rồi thử lại, vẫn tính được điểm")
    calls = []
    state = {"done": 0}

    def fake(path, body=None, method=None):
        calls.append(path)
        if path == "/resources/done-reading":
            state["done"] += 1
            return 422, {"message": "Bạn xem quá nhanh không được tính điểm"}
        if path == "/my/profile":
            return 200, {"data": {"member_numdiamond": 10 if state["done"] >= 2 else 0,
                                  "member_numpoint": 0}}
        return 200, {"success": True}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    _reset_learned()
    try:
        T.one_doc("docs", 1, {"rid": "song-1", "pages": 2, "from": 0, "title": "t", "rtype": 5})
    finally:
        T.HTTP.call = real
    eq("tick đủ 2 trang", calls.count("/resources/progression"), 2)
    rec = T.STATE["lanes"]["docs"]["song-1"]
    eq("cuối cùng vẫn ok", rec["ok"], True)
    check("học được cần chờ lâu hơn", T.learned() > 1.0, T.learned())


def test_doc_pending_after_all_tries():
    print("đọc: hết lượt thử -> đánh dấu pending để lần sau làm tiếp")

    def fake(path, body=None, method=None):
        if path == "/resources/done-reading":
            return 422, {"message": "Bạn xem quá nhanh không được tính điểm"}
        if path == "/my/profile":
            return 200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}}
        return 200, {"success": True}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    T.STATE["learned"] = {}
    try:
        T.one_doc("docs", 1, {"rid": "treo-1", "pages": 1, "from": 1, "title": "t"})
    finally:
        T.HTTP.call = real
    rec = T.STATE["lanes"]["docs"]["treo-1"]
    eq("chưa tính được", rec["ok"], False)
    eq("con pending", bool(rec.get("pending")), True)
    eq("lần sau thử lại", T.should_try("docs", "treo-1"), True)


def test_progression_body_matches_client():
    print("progression: đúng 2 trường như client thật (dò từ bundle)")
    b = T.progression_body("rid1", 3)
    eq("chỉ 2 trường", sorted(b), ["page", "resource_id"])
    eq("page đúng", b["page"], 3)


def test_should_try_force():
    print("FORCE=1 phải cày lại dù bài đã xong")
    real = T.FORCE
    T.mark_done("docs", "xong-roi", True)
    try:
        eq("bình thường: bỏ qua", T.should_try("docs", "xong-roi"), False)
        T.FORCE = True
        eq("FORCE: thử lại hết", T.should_try("docs", "xong-roi"), True)
    finally:
        T.FORCE = real



def test_credit_call_uses_lock():
    print("đo điểm phải khoá thật sự (profile-call-profile không xen thread khác)")
    events = []

    def fake(p, b=None, method=None):
        events.append((threading.current_thread().name, "profile" if p == "/my/profile" else "call"))
        time.sleep(0.01)
        if p == "/my/profile":
            return 200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}}
        return 200, {"data": {"earnt": True}}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    try:
        out = []
        threads = [threading.Thread(target=lambda: out.append(
            T.credit_call("/videos/done-watch", {"video_id": "v"}))) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    finally:
        T.HTTP.call = real
    eq("mọi thread đều đo được", len(out), 4)
    chunks = [events[i:i + 3] for i in range(0, len(events), 3)]
    eq("mỗi lần đo gồm đúng 3 lượt gọi", [len(c) for c in chunks], [3] * 4)
    check("không thread khác xen vào giữa",
          all(len({t for t, _ in c}) == 1 for c in chunks), chunks)
    check("thứ tự profile -> call -> profile",
          all([k for _, k in c] == ["profile", "call", "profile"] for c in chunks), chunks)


def test_prog_done_not_false_positive():
    print("prog_done: không được coi clip xem dở là đã xem (mất điểm)")
    eq("0/1 -> chưa xong", T.prog_done({"progressions": {"progress_current": 0, "progress_total": 1}}), False)
    eq("9/10 -> chưa xong", T.prog_done({"progressions": {"progress_current": 9, "progress_total": 10}}), False)
    eq("10/10 -> xong", T.prog_done({"progressions": {"progress_current": 10, "progress_total": 10}}), True)
    eq("percentage 100 (số) -> xong", T.prog_done({"progressions": {"progress_percentage": 100}}), True)
    eq("percentage 100.0 -> xong", T.prog_done({"progressions": {"progress_percentage": 100.0}}), True)
    eq("percentage '99' -> chưa", T.prog_done({"progressions": {"progress_percentage": "99"}}), False)
    eq("list cũ -> chưa", T.prog_done({"progressions": [{"page": 1}]}), False)
    eq("không có gì -> chưa", T.prog_done({}), False)


def test_feed_khong_cat_thieu_trang():
    print("feed: không được dừng sớm theo limit (làn tự lọc rồi mới break)")
    pages = []

    def fake(path, body=None, method=None):
        pages.append(path)
        n = len(pages)
        return 200, {"data": {"data": [{"resources": [{"resource_id": "p%d-%d" % (n, i)} for i in range(3)]}],
                              "pagination": {"totalPages": 3}}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        out = list(T.feed("/home/tailieu/get-all"))
    finally:
        T.HTTP.call = real
    eq("lấy đủ 3 trang", len(pages), 3)
    eq("đủ 9 resource", len(out), 9)


def test_school_view_is_honest():
    print("school_view: chỉ đọc, trả lời trung thực")
    calls = []

    def fake(path, body=None, method=None):
        calls.append((path, body))
        if "get-stats" in path:
            return 200, {"data": {"count": 13469}}
        return 200, {"data": {"data": []}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        out = T.school_view()
    finally:
        T.HTTP.call = real
    check("có ghi chú nói rõ không có API theo khối", "khối" in out["ghi_chu"])
    eq("đếm tài nguyên", out["tai_nguyen"]["count"], 13469)
    eq("tiết đọc rỗng", out["tiet_doc_thu_vien"]["so_tiet"], 0)
    check("chỉ GET, không gửi body", all(b is None for _, b in calls), calls)


def test_progress_by_grade():
    print("tiến độ theo khối")
    with T.LOCK:
        T.ACCT["accounts"] = {
            "A1": {"code": "A1", "grade": 9, "name": "K9"},
            "A2": {"code": "A2", "grade": 9, "name": "K9b"},
            "A3": {"code": "A3", "name": ""},
        }
        T.ACCT["active"] = "A1"
    for code, ok, dd in (("A1", True, 10), ("A2", False, 5), ("A3", True, 1)):
        with open(os.path.join(T.DATA, "state-%s.json" % code), "w") as f:
            json.dump({"lanes": {"docs": {"r1": {"ok": ok, "diamond": dd}}}}, f)
    out = T.progress()
    eq("gộp theo khối", sorted(out), ["Khối 9", "Khối ?"])
    eq("khối 9 có 2 tài khoản", len(out["Khối 9"]["tai_khoan"]), 2)
    eq("cộng dồn 💎 cả khối", out["Khối 9"]["diamond"], 15)
    eq("cộng dồn số bài xong", out["Khối 9"]["lanes"]["docs"]["xong"], 1)
    eq("tài khoản không rõ khối", out["Khối ?"]["diamond"], 1)


def test_state_of_reads_other_account():
    print("state_of: đọc tiến độ tài khoản khác")
    with open(os.path.join(T.DATA, "state-ZZ.json"), "w") as f:
        json.dump({"lanes": {"videos": {"v1": {"ok": True}}}}, f)
    eq("đọc được", sorted(T.state_of("ZZ")), ["videos"])
    eq("tài khoản chưa có -> rỗng", T.state_of("khong-ton-tai"), {})


def test_assignments_never_submits():
    print("assignments chỉ đọc")
    methods = []

    def fake(path, body=None, method=None):
        methods.append((path, body, method))
        return 200, {"data": {"data": []}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        out = T.assignments()
    finally:
        T.HTTP.call = real
    check("trả về 4 nhóm", len(out) == 4, out.keys())
    check("không gửi body nào (chỉ GET)",
          all(b is None for _, b, _ in methods), methods)
    check("chỉ gọi endpoint read-only",
          all(p.startswith("/lms/course/student/") for p, _, _ in methods), methods)


# ------------------------------------------------------------------ 8. ui

def test_page_placeholder_and_no_secret():
    print("trang web")
    html = (T.PAGE.replace("__LANES__", json.dumps(T.ORDER))
                  .replace("__LABELS__", json.dumps(T.LANES, ensure_ascii=False))
                  .replace("__VER__", T.VERSION))
    check("hết placeholder", "__LANES__" not in html and "__LABELS__" not in html)
    check("có nút bắt đầu", 'id="start"' in html)
    check("co canh bao worker cao", "16 worker" in html)
    check("có ghi chú không tự nộp bài", "không tự nộp" in html)
    check("4 ô số nằm trong card Tài khoản", html.index('class="stats"') > html.index("Tài khoản"))
    check("không còn khối tile riêng", 'class="tiles"' not in html)

    check("đã xoá làn games",
          "games" not in html and "games" not in T.LANES and "games" not in T.ORDER)


def test_status_shape():
    print("status trả đủ trường cho UI")
    def fake(path, body=None, method=None):
        return 200, {"data": {"member_numdiamond": 10, "member_numpoint": 5,
                              "member_code": "8000000001", "member_fullname": "K",
                              "doc_watch": 1, "video_watch": 2,
                              "school_code": "thcs-myan.thuthua"}}
    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    try:
        s = T.status()
    finally:
        T.HTTP.call = real
    for k in ("diamond", "point", "doc_watch", "video_watch", "running", "stopping",
              "lane", "done", "total", "gain", "log", "accounts"):
        check("có trường %s" % k, k in s)
    eq("diamond đọc đúng", s["diamond"], 10)


def test_api_guard():
    print("chặn /api từ máy khác + CSRF")
    import http.client
    from http.server import ThreadingHTTPServer
    eq("máy này GET được", T.api_block_reason("127.0.0.1", None), "")
    check("máy khác bị chặn", T.api_block_reason("192.168.1.5", None) != "")
    eq("POST JSON được", T.api_block_reason("127.0.0.1", "application/json", True), "")
    eq("POST JSON+charset được",
       T.api_block_reason("127.0.0.1", "application/json; charset=utf-8", True), "")
    check("POST text/plain bị chặn",
          T.api_block_reason("127.0.0.1", "text/plain", True) != "")
    check("POST không content-type bị chặn",
          T.api_block_reason("127.0.0.1", None, True) != "")
    os.environ["DLIB_ALLOW_REMOTE"] = "1"
    try:
        eq("mở LAN khi có cờ", T.api_block_reason("192.168.1.5", None), "")
    finally:
        os.environ.pop("DLIB_ALLOW_REMOTE", None)
    # đấu dây thật: server thật trên loopback
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        c.request("POST", "/api/stop", body="x=1",
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
        eq("form POST bị 403", c.getresponse().status, 403)
        c.request("POST", "/api/stop", body="{}",
                  headers={"Content-Type": "application/json"})
        r = c.getresponse()
        T.JOB["running"] = True
        c.request("POST", "/api/stop", body="{}",
                  headers={"Content-Type": "application/json"})
        eq("stop lúc đang chạy -> 200", c.getresponse().status, 200)
        check("đã bật cờ đang dừng", T.JOB.get("stopping") is True)
        T.JOB.update(stopping=False, running=False)
        c.close()
        T.STOP.clear()
    finally:
        srv.shutdown()
        srv.server_close()


def test_bind_server_next_port():
    print("port bận thì nhảy port khác")
    from http.server import ThreadingHTTPServer
    blocker = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=blocker.serve_forever, daemon=True).start()
    check("phát hiện port đang bận", T.port_free("127.0.0.1", blocker.server_port) is False)
    blocker.shutdown()
    try:
        srv = T.bind_server("127.0.0.1", blocker.server_port, tries=3)
        try:
            eq("nhảy sang port kế tiếp", srv.server_port, blocker.server_port + 1)
        finally:
            srv.server_close()
    finally:
        blocker.server_close()
    srv = T.bind_server("127.0.0.1", 0)
    try:
        check("port 0 vẫn chạy", srv.server_port > 0)
    finally:
        srv.server_close()


def test_settle_giam_dan():
    print("settle: hệ số chờ giảm dần sau mỗi lần ăn điểm, không xuống dưới 1")
    with T.LOCK:
        T.STATE.setdefault("learned", {})["doc_mult"] = 8.0
    for _ in range(20):
        T.settle()
    check("từ 8× về gần 1× sau 20 lần", T.learned() < 1.1, T.learned())
    for _ in range(5):
        T.settle()
    eq("không xuống dưới 1", T.learned(), 1.0)
    check("bounce vẫn tăng lại được", (T.bounce(2.0), T.learned())[1] > 1.0, T.learned())


def test_lab_da_earn_khong_ghi_ok():
    print("lab đã earn: không đếm là ok và không thử lại")
    real = (T.detail, T.HTTP.call, T.credit_call)
    T.detail = lambda rid, path="/resources/get/": {"labs": [{"lab_id": 11}, {"lab_id": 12}]}
    T.HTTP.call = lambda path, body=None, method=None: (
        200, {"data": {"is_earn": 1, "lab_id": 11}})
    T.credit_call = lambda path, body=None: (200, {}, 0, 0)
    try:
        T.one_lab("labs", {"rid": "lab-a", "title": "t"})
    finally:
        T.detail, T.HTTP.call, T.credit_call = real
    rec = T.STATE["lanes"]["labs"]["lab-a"]
    eq("không đếm là xong", rec["ok"], False)
    eq("ghi rõ lý do", rec.get("skipped"), "đã-earn")
    eq("không thử lại", T.should_try("labs", "lab-a"), False)


def test_lab_co_diem_thi_ok():
    print("lab ăn được điểm: ghi ok + số 💎")
    real = (T.detail, T.HTTP.call, T.credit_call)
    T.detail = lambda rid, path="/resources/get/": {"labs": [{"lab_id": 21}]}
    T.HTTP.call = lambda path, body=None, method=None: (
        200, {"data": {"is_earn": 0, "time": 0, "lab_id": 21}})
    T.credit_call = lambda path, body=None: (200, {}, 10, 5)
    try:
        T.one_lab("sims", {"rid": "lab-b", "title": "t"})
    finally:
        T.detail, T.HTTP.call, T.credit_call = real
    rec = T.STATE["lanes"]["sims"]["lab-b"]
    eq("ok", rec["ok"], True)
    eq("diamond", rec["diamond"], 10)


def test_diem_de_ngau_nhien():
    print("điểm đề: chọn số câu đúng theo ngưỡng, không bao giờ dưới ngưỡng dưới")
    r = random.Random(7)
    ks = {T.pick_correct(15, 9, 10, r) for _ in range(300)}
    eq("đề 15 câu, 9-10 -> 14 hoặc 15", sorted(ks), [14, 15])
    ks = {T.pick_correct(20, 9, 9.5, r) for _ in range(300)}
    eq("đề 20 câu, 9-9.5 -> 18 hoặc 19", sorted(ks), [18, 19])
    eq("ngưỡng 10-10 -> đúng hết", {T.pick_correct(15, 10, 10, r)}, {15})
    eq("ngưỡng 0-10 không bao giờ 0 câu", {T.pick_correct(10, 0, 10, r) for _ in range(300)} >= {1}, True)
    bad = [(n, k) for n in (3, 10, 15, 40)
           for k in (T.pick_correct(n, 7, 10, r) for _ in range(100))
           if 10.0 * k / n < 7 - 1e-9]
    eq("mọi lần chọn đều >= 7 điểm", bad, [])
    eq("ngưỡng rác -> 9-10", T.parse_score("abc", "x"), (9.0, 10.0))
    eq("đảo ngược tự swap", T.parse_score(10, 9), (9.0, 10.0))
    eq("kẹp về 0-10", T.parse_score(-5, 99), (0.0, 10.0))


def _de_mau():
    def q(qt):
        return {"quest_type": qt, "answers": [
            {"answer_no": i, "answer_name": "n%d" % i, "answer_iscorrect": i == 0}
            for i in range(4)]}
    return {"questions": [q(0), q(2), q(4), q(7), q(8), q(9)]}


def test_nop_de_co_cau_sai():
    print("nộp đề có câu sai: đúng số câu, sai vẫn đúng kiểu dữ liệu")
    ref = T.build_answers(_de_mau(), keep=1.0)
    eq("keep=1.0 giữ nguyên hành vi cũ", [q["answer_value"] for q in ref["questions"]],
       [0, 0, ["n0"], "n0", "n0", [True, False, False, False]])
    out = T.build_answers(_de_mau(), keep=0.5, rng=random.Random(3))
    right = sum(1 for a, b in zip(ref["questions"], out["questions"])
                if a["answer_value"] == b["answer_value"])
    eq("đúng 3/6 câu", right, 3)
    for q in out["questions"]:
        if q["quest_type"] == 9:
            eq("type 9 giữ đúng độ dài mảng", len(q["answer_value"]), 4)
        elif q["quest_type"] in (4, 5, 6):
            check("type 4 vẫn là list tên", isinstance(q["answer_value"], list))
    eq("không có đáp án đúng nào bị bỏ trống", len(out["questions"]), 6)


def test_feed_lazy():
    print("feed: là generator, đủ mục thì không tải trang sau")
    calls = []

    def fake(path, body=None, method=None):
        calls.append(path)
        return 200, {"data": {"data": [{"resources": [{"resource_id": "x%d" % i}
                                                     for i in range(5)]}],
                              "pagination": {"totalPages": 99}}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        first = [next(T.feed("/home/tailieu/get-all"))["resource_id"] for _ in range(1)]
        eq("chỉ 1 request cho 1 mục", len(calls), 1)
        eq("lấy đúng mục đầu", first, ["x0"])
        gen = T.feed("/home/tailieu/get-all")
        next(gen)
    finally:
        T.HTTP.call = real


def test_practice_mot_profile_moi_lan():
    print("practice: mỗi lần nộp chỉ 1 profile (không phải 2)")
    calls = []
    state = {"d": 0}

    def fake(path, body=None, method=None):
        calls.append(path)
        if path == "/practice-test/submit":
            state["d"] += 20
            return 200, {"data": {"earnt": True}}
        if path == "/my/profile":
            return 200, {"data": {"member_numdiamond": state["d"], "member_numpoint": 0}}
        return 200, {"data": {}}

    real = (T.HTTP.call, T.build_answers, T.find_practice, T.STATE)
    T.HTTP.call = fake
    T.build_answers = lambda data, keep=1.0, rng=None: {"questions": [{}]}
    T.find_practice = lambda: ("p1", "r1")
    T.STATE = {"lanes": {}, "practice": {}, "learned": {}, "updated": 0}
    T.PROFILE["t"] = 0.0
    try:
        T.lane_practice(2)
    finally:
        T.HTTP.call, T.build_answers, T.find_practice, T.STATE = real
    eq("2 lần nộp", calls.count("/practice-test/submit"), 2)
    eq("1 lần profile đầu + 1 mỗi lần nộp = 3", calls.count("/my/profile"), 3)


def test_throttle_toan_cuc():
    print("throttle: worker không làm tăng nhịp gửi (gap toàn cục)")
    h = T.Http()
    h.gap, h.slow, h.next_ok = 0.05, 0.0, 0.0
    ts = []
    t0 = time.time()

    def one():
        h.wait()
        ts.append(time.time() - t0)

    th = [threading.Thread(target=one) for _ in range(4)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    ts.sort()
    check("4 request không dồn cục: mốc cuối >= 0,12s", ts[-1] >= 0.12, ts)
    check("request đầu phải chờ đúng gap", ts[0] >= 0.04, ts)


def test_type9_lam_sai_that():
    print("quest_type=9: câu cố ý sai phải thật sự sai")
    def q():
        return {"quest_type": 9, "answers": [
            {"answer_no": i, "answer_iscorrect": i == 0} for i in range(4)]}
    counts = set()
    for i in range(200):
        out = T.build_answers({"questions": [q(), q()]}, keep=0.5, rng=random.Random(i))
        vals = [x["answer_value"] for x in out["questions"]]
        counts.add(sum(1 for v in vals if v != [True, False, False, False]))
    eq("mỗi lần đúng 1/2 câu sai thật", counts, {1})


def test_feed_thieu_totalpages():
    print("feed: thiếu totalPages vẫn tải tới khi hết batch")
    pages = []

    def fake(path, body=None, method=None):
        pages.append(path)
        n = len(pages)
        batch = [{"resources": [{"resource_id": "p%d" % n}]}] if n <= 3 else []
        return 200, {"data": {"data": batch}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        out = list(T.feed("/home/tailieu/get-all"))
    finally:
        T.HTTP.call = real
    eq("lấy đủ 3 trang", [r["resource_id"] for r in out], ["p1", "p2", "p3"])


def test_one_test_that():
    print("one_test: đề 15 câu, ngưỡng 9-10 -> ok và điểm trong ngưỡng")
    def q(i):
        return {"quest_type": 0, "answers": [
            {"answer_no": j, "answer_iscorrect": j == 0} for j in range(4)]}
    diamonds = {"d": 0}

    def fake(path, body=None, method=None):
        if path.startswith("/tests/get/"):
            return 200, {"data": {"test_id": "t1", "questions": [q(i) for i in range(15)]}}
        if path == "/tests/submit":
            diamonds["d"] += 45
            return 200, {"data": {"earnt": True}}
        if path == "/my/profile":
            return 200, {"data": {"member_numdiamond": diamonds["d"], "member_numpoint": 0}}
        return 200, {"data": {}}

    real = (T.HTTP.call, T.CFG)
    T.HTTP.call = fake
    T.CFG = {"score": (9.0, 10.0), "workers": 1, "lanes": {}, "minutes": 0,
             "diamond": 0, "points": 0}
    T.PROFILE["t"] = 0.0
    try:
        T.one_test({"rid": "r1", "title": "t"})
    finally:
        T.HTTP.call, T.CFG = real
    rec = T.STATE["lanes"]["tests"]["r1"]
    eq("ghi ok", rec["ok"], True)
    check("điểm trong ngưỡng 9-10", 9.0 <= rec["score"] <= 10.0, rec["score"])
    eq("💎 nhận đúng", rec["diamond"], 45)


def test_dung_khi_da_bam():
    print("bấm Dừng: worker thoát ngay, không ghi state/gửi request")
    calls = []

    def fake(path, body=None, method=None):
        calls.append(path)
        return 200, {"data": {}}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.STOP.set()
    try:
        T.one_doc("docs", 1, {"rid": "x", "pages": 3, "from": 0, "title": "t"})
        T.one_video({"vid": "v", "rid": "r"})
    finally:
        T.HTTP.call = real
        T.STOP.clear()
    eq("không gửi request nào", calls, [])


def test_earnt_khong_cong_gi():
    print("earnt mà 0 điểm: ghi skipped, không đếm xong; point-only vẫn tính")
    T.mark_result("videos", "v-earn", 200, {"data": {"earnt": True}}, 0, 0, title="t")
    rec = T.STATE["lanes"]["videos"]["v-earn"]
    eq("không đếm là xong", rec["ok"], False)
    eq("ghi lý do", rec.get("skipped"), "đã-earn")
    eq("không thử lại", T.should_try("videos", "v-earn"), False)
    T.mark_result("videos", "v-pt", 200, {"data": {"earnt": True}}, 0, 5, title="t")
    rec = T.STATE["lanes"]["videos"]["v-pt"]
    eq("point-only vẫn ok", rec["ok"], True)
    eq("ghi point", rec["point"], 5)
    T.mark_result("videos", "v-err", 500, {}, 0, 0, title="t")
    eq("lỗi thì còn pending", T.should_try("videos", "v-err"), True)


def test_wipe_va_xoa_state():
    print("xoá tài khoản/xoá hết: không để lại lịch sử trên máy chung")
    import http.client
    from http.server import ThreadingHTTPServer
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    T._save_accounts()
    with open(T.state_file("8000000001"), "w") as f:
        json.dump({"lanes": {"docs": {"a": {"ok": True}}}}, f)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        def post(path, body):
            c.request("POST", path, body=json.dumps(body),
                      headers={"Content-Type": "application/json"})
            return c.getresponse().status
        T.PROFILE.update(t=0.0, v=(0, 0, 0, 0),
                         info={"name": "Nguyen Van A", "code": "8000000001"})
        eq("xoá 1 tài khoản -> 200", post("/api/use", {"code": "8000000001", "remove": True}), 200)
        check("state của tài khoản đã bị xoá", not os.path.exists(T.state_file("8000000001")))
        eq("không còn lộ tên/mã của em trước", T.PROFILE["info"], {})
        check("status không trả tên cũ", "name" not in T.status() or not T.status()["name"])
        with T.LOCK:
            T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
            T.ACCT["active"] = "8000000001"
        T._save_accounts()
        with open(T.state_file("8000000001"), "w") as f:
            json.dump({"lanes": {}}, f)
        with open(T.ACCOUNTS_FILE + ".tmp", "w") as f:
            f.write("{}")
        eq("xoá hết -> 200", post("/api/wipe", {}), 200)
        check("file .tmp cũng bị xoá", not os.path.exists(T.ACCOUNTS_FILE + ".tmp"))
        eq("không còn tài khoản", T.ACCT["accounts"], {})
        check("accounts.json đã xoá", not os.path.exists(T.ACCOUNTS_FILE))
        eq("không còn state", glob.glob(os.path.join(T.DATA, "state-*.json")), [])
        c.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_state_file_chan_traversal():
    print("state_file: mã tài khoản không thoát được thư mục data")
    p = T.state_file("../../etc/passwd")
    check("nằm trong DATA", os.path.dirname(p) == T.DATA, p)
    check("tên file không chứa dấu /", os.sep not in os.path.basename(p), p)


def test_state_of_dung_chung_state_file():
    print("state_of đọc đúng đường dẫn đã lọc (không lệch với state_file)")
    code = "a/b"
    path = T.state_file(code)
    with open(path, "w") as f:
        json.dump({"lanes": {"docs": {"x": {"ok": True}}}}, f)
    try:
        eq("đọc được đúng file", T.state_of(code), {"docs": {"x": {"ok": True}}})
    finally:
        os.remove(path)


def test_profile_khong_co_tai_khoan():
    print("profile: chưa có tài khoản thì không gọi mạng")
    calls = []
    real = T.HTTP.call
    T.HTTP.call = lambda *a, **k: (calls.append(a), (200, {}))[1]
    with T.LOCK:
        acc = T.ACCT
        T.ACCT = {"accounts": {}, "active": ""}
    try:
        T.profile(True)
    finally:
        T.ACCT = acc
        T.HTTP.call = real
    eq("không request nào", calls, [])


def test_reauth_khi_401():
    print("hết phiên 401 -> tự đăng nhập lại rồi thử tiếp")
    seq = []

    def raw(path, body=None, tok=None, method=None, retry=True):
        seq.append(path)
        if path == "/my/profile":
            return (401 if seq.count("/my/profile") == 1 else 200), {"data": {}}, None
        if path == "/auth/login":
            return 200, {"data": {"token": {"value": "tok-moi"}}}, None
        return 200, {}, None

    real_raw, real_acct = T.HTTP.raw, T.ACCT
    T.HTTP.raw = raw
    T.ACCT = {"accounts": {"8000000001": {"code": "8000000001", "password": "x",
                                          "school": "", "token": "cu"}}, "active": "8000000001"}
    try:
        s, _ = T.HTTP.call("/my/profile")
    finally:
        T.HTTP.raw, T.ACCT = real_raw, real_acct
    eq("thử lại thành công 200", s, 200)
    eq("đã gọi login", seq.count("/auth/login"), 1)
    eq("đã thử profile 2 lần", seq.count("/my/profile"), 2)


def test_watch_budget():
    print("watch_budget: hết phút thì dừng job")
    T.STOP.clear()
    T.CFG = {"minutes": 0.02, "diamond": 0, "points": 0}
    with T.LOCK:
        T.JOB.update(running=True, reason="", gain=[0, 0])
        T.JOB["gen"] = T.JOB.get("gen", 0) + 1
        gen = T.JOB["gen"]
    t = threading.Thread(target=T.watch_budget, args=(gen,))
    t.start()
    t.join(3)
    check("STOP đã bật", T.STOP.is_set())
    T.STOP.clear()
    T.JOB["running"] = False


def test_retry_chi_cho_get_va_progression():
    print("retry: GET/5xx có thử lại, POST submit thì không (tránh nộp trùng)")
    def make(resp):
        h = T.Http()
        h.gap, h.slow, h.next_ok = 0.0, 0.0, 0.0
        calls = []
        def raw(path, body=None, tok=None, method=None, retry=True):
            calls.append(path)
            return resp, {}, None
        h.raw = raw
        return h, calls
    h, calls = make(500)
    h.call("/videos/done-watch", {"video_id": "v"})      # POST không nằm whitelist
    eq("POST 5xx chỉ gửi 1 lần", len(calls), 1)
    h, calls = make(500)
    h.call("/home/videos/get-all")                        # GET -> thử lại
    eq("GET 5xx thử 3 lần", len(calls), 3)
    h, calls = make(500)
    h.call("/resources/progression", {"resource_id": 1, "page": 2})
    eq("progression được thử lại", len(calls), 3)
    h, calls = make(500)
    h.call("/tests/submit", {"id": 1})
    eq("nộp đề không gửi lại", len(calls), 1)


def test_start_job_xoa_tin_hieu_dung_cu():
    print("start_job: dừng cũ không làm job mới chết ngay; kết thúc nhả cờ")
    real = (T.profile, T.LANE_FN["docs"])
    T.profile = lambda force=False: (0, 0, 0, 0)
    T.LANE_FN["docs"] = lambda lim: None
    T.JOB["running"] = False
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    T.STOP.set()                       # người dùng bấm Dừng lúc đang rảnh
    try:
        ok, _ = T.start_job({"docs": 1}, workers_n=1)
        eq("start được", ok, True)
        check("đã xoá tín hiệu dừng cũ", not T.STOP.is_set())
        for _ in range(60):
            if not T.JOB["running"]:
                break
            time.sleep(0.05)
        check("job kết thúc", not T.JOB["running"])
        eq("cờ stopping đã nhả", T.JOB["stopping"], False)
    finally:
        T.profile, T.LANE_FN["docs"] = real
        T.STOP.clear()


def test_api_use_ma_khong_ton_tai():
    print("/api/use: mã không tồn tại -> ok False")
    import http.client
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = T.HTTP.call
    T.HTTP.call = lambda *a, **k: (0, {})   # test offline: handler có gọi profile cũng đừng ra mạng
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        c.request("POST", "/api/use", body=json.dumps({"code": "999999"}),
                  headers={"Content-Type": "application/json"})
        body = json.loads(c.getresponse().read())
        eq("ok=False", body["ok"], False)
        c.close()
    finally:
        T.HTTP.call = real
        srv.shutdown()
        srv.server_close()


def test_du_lieu_server_hinh_dang_la():
    print("server trả data là list / phần tử rác: không sập")
    eq("_data(list) -> {}", T._data({"data": [1, 2]}), {})
    eq("_data(None) -> {}", T._data({"data": None}), {})
    eq("_data(thiếu) -> {}", T._data({}), {})
    T.mark_result("videos", "k-la", 200, {"data": [1, 2]}, 0, 0, title="t")
    eq("mark_result không sập", T.STATE["lanes"]["videos"]["k-la"]["ok"], False)
    eq("_int rác -> 0", (T._int("x"), T._int(None), T._int("7")), (0, 0, 7))
    # progress() đọc state từ ĐĨA (state_of), không đọc STATE trong RAM:
    # phải ghi file thật thì mới chạm được _int() trong progress().
    T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t",
                                         "grade": 9}}
    T.ACCT["active"] = "8000000001"
    path = T.state_file("8000000001")
    with open(path, "w") as f:
        json.dump({"lanes": {"docs": {"x": {"ok": True, "diamond": "x", "t": 1}}}}, f)
    try:
        prog = T.progress()
        eq("progress không sập", prog["Khối 9"]["diamond"], 0)
        with open(path, "w") as f:
            json.dump({"lanes": {"docs": {"x": {"ok": True, "diamond": 5}}}}, f)
        eq("progress cộng điểm thật", T.progress()["Khối 9"]["diamond"], 5)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_stop_khi_ranh_khong_khoa_ui():
    print("bấm Dừng lúc rảnh: không bật cờ làm khoá nút Bắt đầu")
    import http.client
    from http.server import ThreadingHTTPServer
    T.JOB["running"] = False
    T.JOB["stopping"] = False
    T.STOP.clear()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        c.request("POST", "/api/stop", body="{}",
                  headers={"Content-Type": "application/json"})
        eq("vẫn 200", c.getresponse().status, 200)
        c.close()
        eq("không bật stopping", T.JOB["stopping"], False)
        check("không bật STOP", not T.STOP.is_set())
    finally:
        srv.shutdown()
        srv.server_close()


def test_phut_am_khong_dung_ngay():
    print("--minutes âm bị kẹp về 0 (không dừng job ngay lập tức)")
    cap = {}
    real = (T.run_job, T.token)
    T.run_job = lambda cfg: cap.update(cfg)   # không chạy job thật; bắt đúng cfg đã kẹp
    T.token = lambda: "tok"
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
        T.JOB["running"] = False
    try:
        ok, _ = T.start_job({"docs": 1}, minutes=-5, workers_n=1)
        eq("start được", ok, True)
        for _ in range(100):
            if cap:
                break
            time.sleep(0.02)
        eq("phút kẹp về 0", cap.get("minutes"), 0.0)
    finally:
        T.run_job, T.token = real
        with T.LOCK:
            T.JOB["running"] = False
        T.STOP.clear()


def test_audit_2_phien():
    print("audit: assignments list, start trùng, score 1 số, ghi accounts lỗi, Host LAN")
    # 1) assign-by-date trả data dạng list -> phải giữ nguyên items
    def fake(path, body=None, method=None):
        if "assign-by-date" in path:
            return 200, {"data": [{"id": 1}, {"id": 2}]}
        return 200, {"data": {"data": []}}

    real = T.HTTP.call
    T.HTTP.call = fake
    try:
        out = T.assignments()
    finally:
        T.HTTP.call = real
    eq("hom_nay giữ list", len(out["hom_nay"]["items"]), 2)

    # 2) 2 lần start đồng thời -> chỉ 1 job
    ev = threading.Event()
    real = (T.run_job, T.token)
    T.run_job = lambda cfg: ev.wait(5)
    T.token = lambda: (time.sleep(0.2), "tok")[1]     # mở rộng khe giữa check và set
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
        T.JOB["running"] = False
    res = []
    try:
        ths = [threading.Thread(target=lambda: res.append(T.start_job({"docs": 1}, workers_n=1)[0]))
               for _ in range(2)]
        for t in ths:
            t.start()
        for t in ths:
            t.join(10)
        eq("chỉ 1 job được bật", sorted(res), [False, True])
    finally:
        T.run_job, T.token = real
        ev.set()
        with T.LOCK:
            T.JOB["running"] = False
        T.STOP.clear()

    # 3) --score 9 (một số) phải được dùng, không rơi về env
    cap = {}
    real = (T.run_job, T.token)
    T.run_job = lambda cfg: cap.update(cfg)
    T.token = lambda: "tok"
    with T.LOCK:
        T.JOB["running"] = False
    try:
        eq("start score", T.start_job({"docs": 1}, workers_n=1, score=[9])[0], True)
        for _ in range(100):
            if cap:
                break
            time.sleep(0.02)
        eq("score 1 số -> cả 2 cận 9", cap.get("score"), (9.0, 9.0))
    finally:
        T.run_job, T.token = real
        with T.LOCK:
            T.JOB["running"] = False
        T.STOP.clear()

    # 4) login thành công nhưng không ghi được accounts.json -> phải báo lỗi
    real = (T.HTTP.raw, T.DATA, T.ACCOUNTS_FILE)
    fake = tempfile.mkdtemp(prefix="dlib-selfcheck-file-")
    blocker = os.path.join(fake, "not-a-dir")
    with open(blocker, "w") as f:
        f.write("x")
    T.HTTP.raw = lambda *a, **k: (200, {"data": {"token": {"value": "tok"}}}, "")
    T.DATA, T.ACCOUNTS_FILE = blocker, os.path.join(blocker, "accounts.json")
    try:
        ok, msg = T.login("777777", "x")
        eq("không ghi được thì báo lỗi", ok, False)
        check("lời lỗi nhắc accounts.json", "accounts.json" in msg, msg)
    finally:
        T.HTTP.raw, T.DATA, T.ACCOUNTS_FILE = real
        with T.LOCK:
            T.ACCT["accounts"].pop("777777", None)
            T.ACCT["active"] = ""

    # 5) Host lạ/kèm port giả bị chặn; mở LAN vẫn chặn tên miền lạ
    check("Host có port giả bị chặn",
          T.api_block_reason("127.0.0.1", None, host="localhost:8787.evil.com") != "")
    os.environ["DLIB_ALLOW_REMOTE"] = "1"
    try:
        eq("LAN: Host IP nội bộ cho qua",
           T.api_block_reason("192.168.1.9", None, host="192.168.1.9:8770"), "")
        check("LAN: Host tên lạ vẫn chặn",
              T.api_block_reason("192.168.1.9", None, host="evil.com") != "")
    finally:
        os.environ.pop("DLIB_ALLOW_REMOTE", None)


# ------------------------------------------------------------------ 9. vá 2026-12-14 (P0/P1)

def _reset_state():
    T.STATE.clear()
    T.STATE.update({"lanes": {}, "practice": {}, "learned": {}, "updated": 0})


def test_stop_giua_done_reading_khong_la_loi():
    print("Dừng giữa done-reading: không tăng hệ số đọc, giữ pending")
    T.STOP.clear()
    _reset_learned()
    real = T.HTTP.call
    T.PROFILE["t"] = 0.0
    T.HTTP.call = lambda p, b=None, method=None: (
        200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}})
    T.CREDIT_LOCK.acquire()             # worker khác đang đo điểm -> credit_call phải chờ khoá
    th = threading.Thread(target=T.one_doc, args=(
        "docs", 1, {"rid": "dung-1", "pages": 1, "from": 1, "title": "t"}), daemon=True)
    th.start()
    time.sleep(0.15)
    T.STOP.set()                        # bấm Dừng ngay lúc đang chờ khoá
    time.sleep(0.3)
    T.CREDIT_LOCK.release()
    th.join(5)
    T.STOP.clear()
    T.HTTP.call = real
    eq("không nhân đôi hệ số đọc", T.learned(), 1.0)
    check("mục vẫn còn pending (không bị bỏ)", T.should_try("docs", "dung-1"), True)


def test_stop_5_lan_khong_bo_video():
    print("Dừng 5 lần cùng 1 video: không bị bỏ vĩnh viễn")
    real = (T.HTTP.call, T.TICKS)
    T.PROFILE["t"] = 0.0
    T.TICKS = 2                         # ít tick để chắc chắn chạm credit_call trước khi Dừng
    T.HTTP.call = lambda p, b=None, method=None: (
        200, {"data": {"member_numdiamond": 0, "member_numpoint": 0}})
    it = {"vid": "v-dung-5", "rid": "r-dung-5", "title": "clip"}
    for _ in range(5):
        T.STOP.clear()
        T.CREDIT_LOCK.acquire()
        th = threading.Thread(target=T.one_video, args=(it,), daemon=True)
        th.start()
        time.sleep(0.05)
        T.STOP.set()
        time.sleep(0.25)
        T.CREDIT_LOCK.release()
        th.join(5)
    T.STOP.clear()
    T.HTTP.call, T.TICKS = real
    rec = T.STATE["lanes"].get("videos", {}).get("v-dung-5")
    eq("vẫn còn thử lại", T.should_try("videos", "v-dung-5"), True)
    check("không bị đánh dấu pending=False", (rec or {}).get("pending") is not False, rec)


def test_watcher_khong_giet_job_moi():
    print("watcher thế hệ cũ không giết job mới (JOB[gen])")
    T.STOP.clear()
    real_prof = T.profile
    T.profile = lambda force=False: (999, 999, 0, 0)
    T.CFG = {"minutes": 0, "diamond": 1, "points": 0}
    with T.LOCK:
        T.JOB.update(running=True, gen=2, reason="", gain=[0, 0], d0=0, p0=0)
    try:
        T._watch(1)                     # watcher của job A (gen cũ) thức dậy khi B đang chạy
        eq("watcher cũ không bật STOP", T.STOP.is_set(), False)
        eq("watcher cũ không ghi lý do", T.JOB["reason"], "")

        T.STOP.clear()                  # watcher B đang ngủ thì bị thay thế -> tự thoát
        T.CFG = {"minutes": 0.02, "diamond": 0, "points": 0}
        with T.LOCK:
            T.JOB.update(gen=10, reason="", gain=[0, 0])
        th = threading.Thread(target=T.watch_budget, args=(10,), daemon=True)
        th.start()
        with T.LOCK:
            T.JOB["gen"] = 11
        th.join(5)
        eq("watcher cũ tự thoát, không bật STOP", T.STOP.is_set(), False)
    finally:
        T.profile = real_prof
        T.STOP.clear()
        with T.LOCK:
            T.JOB.update(running=False, gen=0, reason="", gain=[0, 0])


def test_feed_batch_vo_khong_lap_vo_tan():
    print("feed: trang 'vỏ'/pagination lạ -> dừng, không treo")
    real = T.HTTP.call
    calls = []

    def fake_vo(path, body=None, method=None):
        calls.append(path)
        return 200, {"data": {"data": [{"resources": []}]}}

    T.HTTP.call = fake_vo
    t0 = time.time()
    try:
        out = list(T.feed("/home/tailieu/get-all"))
    finally:
        T.HTTP.call = real
    check("kết thúc nhanh (< 2s)", time.time() - t0 < 2, time.time() - t0)
    check("số request <= 4", len(calls) <= 4, len(calls))
    eq("không có item", out, [])

    def fake_list(path, body=None, method=None):
        return 200, {"data": {"data": [{"resources": [{"resource_id": "a"}]}],
                              "pagination": [1, 2]}}

    T.HTTP.call = fake_list
    try:
        got = [r["resource_id"] for r in T.feed("/home/tailieu/get-all")]
    finally:
        T.HTTP.call = real
    eq("pagination là list: không ném", got, ["a"])

    pages = []

    def fake_str(path, body=None, method=None):
        page = int(path.split("page=")[1].split("&")[0])
        pages.append(page)
        return 200, {"data": {"data": [{"resources": [{"resource_id": "p%d" % page}]}],
                              "pagination": {"totalPages": "2"}}}

    T.HTTP.call = fake_str
    try:
        list(T.feed("/home/tailieu/get-all"))
    finally:
        T.HTTP.call = real
    eq("totalPages dạng chuỗi: dừng đúng trang 2", pages, [1, 2])


def test_profile_status_so_dang_chuoi_khong_chet():
    print("profile/status: trường trả số dạng chuỗi không làm đứt kết nối")
    import http.client
    from http.server import ThreadingHTTPServer
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    real = T.HTTP.call
    T.PROFILE["t"] = 0.0
    T.HTTP.call = lambda p, b=None, method=None: (
        200, {"data": {"member_numdiamond": "1,024", "member_numpoint": "1 234",
                       "doc_watch": "12abc", "video_watch": [1], "member_code": "x"}})
    try:
        v = T.profile(True)
    finally:
        T.HTTP.call = real
    eq("số rác -> 0, không ném", v, (0, 0, 0, 0))

    real_prof = T.profile
    T.profile = lambda force=False: (_ for _ in ()).throw(RuntimeError("bum"))
    try:
        st = T.status()
    finally:
        T.profile = real_prof
    check("lỗi bất ngờ -> dict có error", isinstance(st, dict) and "error" in st, st)

    T.PROFILE["t"] = 0.0
    T.HTTP.call = lambda p, b=None, method=None: (200, {"data": {"member_numdiamond": "1,024"}})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        conn.request("GET", "/api/status")
        r = conn.getresponse()
        eq("GET /api/status vẫn 200", r.status, 200)
        body = json.loads(r.read())
        check("trả JSON hợp lệ", isinstance(body, dict), body)
        eq("diamond kẹp về 0", body.get("diamond"), 0)
        conn.close()
    finally:
        T.HTTP.call = real
        srv.shutdown()
        srv.server_close()


def test_handler_body_sai_kieu_khong_dut_ket_noi():
    print("/api/start body sai kiểu: vẫn trả JSON, ok=False")
    import http.client
    from http.server import ThreadingHTTPServer
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x", "token": "t"}}
        T.ACCT["active"] = "8000000001"
    T.JOB["running"] = False
    T.STOP.clear()
    real = T.HTTP.call
    T.HTTP.call = lambda p, b=None, method=None: (200, {"data": {}})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(raw):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        try:
            conn.request("POST", "/api/start", body=raw,
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            return r.status, r.read()
        except Exception as e:                                  # noqa: BLE001
            return 0, ("%s: %s" % (type(e).__name__, e)).encode()
        finally:
            conn.close()

    try:
        for name, raw in (("body=[1,2]", "[1,2]"),
                          ("lanes docs=abc", '{"lanes":{"docs":"abc"}}'),
                          ("minutes=abc", '{"minutes":"abc"}')):
            code, data = post(raw)
            check("%s -> response JSON" % name, code == 200 and data.startswith(b"{"), (code, data))
            check("%s -> ok=False" % name, b'"ok": false' in data, data)
    finally:
        T.HTTP.call = real
        T.JOB["running"] = False
        T.STOP.clear()
        srv.shutdown()
        srv.server_close()


def test_state_sai_hinh_dang_khong_dut():
    print("state sai hình dạng: không ném; JSON hỏng -> file .bad")
    import http.client
    from http.server import ThreadingHTTPServer
    with T.LOCK:
        T.ACCT["accounts"] = {"8000000001": {"code": "8000000001", "password": "x",
                                             "token": "t", "grade": 9}}
        T.ACCT["active"] = "8000000001"
    path = T.state_file("8000000001")

    with open(path, "w") as f:
        f.write("[1,2,3]")
    T.load_state()
    eq("state gốc list -> lanes rỗng", T.STATE["lanes"], {})
    eq("state_of(list) -> {}", T.state_of("8000000001"), {})
    check("progress() với state list không ném", isinstance(T.progress(), dict))

    _reset_state()
    T.STATE["lanes"] = {"docs": []}
    try:
        ok1 = T.should_try("docs", "r1")
        T.mark_attempt("docs", "r1", False)
        check("should_try/mark_attempt với docs=[] không ném", True)
        eq("should_try -> thử lại", ok1, True)
    except Exception as e:                                      # noqa: BLE001
        check("should_try/mark_attempt với docs=[] không ném", False,
              "%s: %s" % (type(e).__name__, e))

    try:
        os.remove(path + ".bad")
    except OSError:
        pass
    with open(path, "w") as f:
        f.write("{hong cua phap")
    T.load_state()
    check("JSON hỏng -> có file .bad", os.path.exists(path + ".bad"))

    with open(path, "w") as f:
        f.write("[1,2,3]")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        conn.request("GET", "/api/progress")
        r = conn.getresponse()
        eq("GET /api/progress -> 200", r.status, 200)
        check("body là JSON", r.read().startswith(b"{"))
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
        for f in (path, path + ".bad"):
            try:
                os.remove(f)
            except OSError:
                pass
        _reset_state()


def test_detail_thieu_items_van_thu_lai():
    print("detail 200 thiếu items: còn thử lại, không bỏ vĩnh viễn")
    _reset_state()

    def fake(path, body=None, method=None):
        if "get-all" in path:
            return 200, {"data": {"data": [{"resources": [{"resource_id": "r-noitems",
                                                            "resource_title": "T"}]}],
                                  "pagination": {"totalPages": 1}}}
        if path.startswith("/resources/get/"):
            return 200, {"data": {"resource_title": "T", "resource_type": 1}}
        return 200, {"data": {}}

    real = T.HTTP.call
    T.HTTP.call = fake
    T.PROFILE["t"] = 0.0
    try:
        T.lane_docs(0)
    finally:
        T.HTTP.call = real
    rec = T.STATE["lanes"].get("docs", {}).get("r-noitems")
    check("đã ghi rec", rec is not None, rec)
    eq("còn thử lại", T.should_try("docs", "r-noitems"), True)


def test_stop_khong_ghi_that_bai_o_tests():
    print("Dừng khi nộp đề: không ghi thất bại, không bỏ đề")
    real = (T.credit_call, T.HTTP.call, T.build_answers, T.pick_correct, T.CFG)
    T.HTTP.call = lambda path, body=None, method=None: (200, {"data": {"questions": [{"id": 1}]}})
    T.build_answers = lambda *a, **k: {"questions": [{"id": 1}]}
    T.pick_correct = lambda n, lo, hi: 0
    T.credit_call = lambda *a, **k: (-1, {}, 0, 0)   # -1 = người dùng bấm Dừng
    T.CFG = {"score": (9.0, 10.0), "workers": 1, "lanes": {"tests": 1}}
    with T.LOCK:
        T.STATE["lanes"]["tests"] = {}
    try:
        T.one_test({"rid": 7, "title": "t"})
        rec = T.STATE["lanes"]["tests"].get("7") or {}
        check("không ghi lần thử", "tries" not in rec, rec)
        eq("đề vẫn còn để làm lại", T.should_try("tests", 7), True)
    finally:
        T.credit_call, T.HTTP.call, T.build_answers, T.pick_correct, T.CFG = real
        with T.LOCK:
            T.STATE["lanes"]["tests"] = {}
        T.STOP.clear()


def test_start_job_lanes_sai_kieu_khong_dut():
    print("POST /api/start: lanes sai kiểu -> JSON ok=False, không đứt kết nối")
    import http.client
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), T.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = T.token
    T.token = lambda: "tok"
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        for body in ([1, 2], {"lanes": [1, 2]}, {"lanes": {"docs": "abc"}}):
            try:
                c.request("POST", "/api/start", body=json.dumps(body),
                          headers={"Content-Type": "application/json"})
                raw = c.getresponse().read()
            except Exception as e:                    # noqa: BLE001 - đứt kết nối = không có JSON
                raw = b"<" + str(e).encode()[:60] + b">"
            try:
                ok = json.loads(raw).get("ok") is False
            except ValueError:
                ok = False
            check("body %r -> JSON ok=False" % (body,), ok, raw[:80])
        c.close()
    finally:
        T.token = real
        with T.LOCK:
            T.JOB["running"] = False
        srv.shutdown()
        srv.server_close()


def test_state_ky_tu_la_va_broken_pipe():
    print("ký tự lạ trong tên bài + client đóng giữa chừng")
    la = "b\u00e0i \u0ef9 \U0001F4A1"
    with T.LOCK:
        T.STATE["lanes"]["docs"] = {"r1": {"ok": True, "title": la, "diamond": 3}}
    T.save_state(force=True)
    with T.LOCK:
        T.STATE["lanes"] = {}
    T.load_state()
    eq("state giữ nguyên ký tự lạ", T.STATE["lanes"]["docs"]["r1"]["title"], la)

    before = len(T.LOG)
    try:
        raise BrokenPipeError(32, "Broken pipe")
    except BrokenPipeError:
        T.Server.handle_error(None, None, ("127.0.0.1", 1))   # server tự in traceback? không được
    eq("broken pipe không ghi log rác", len(T.LOG), before)

    with T.LOCK:
        T.STATE["lanes"] = {}


def test_log_khong_chet_vi_console_cp1252():
    print("log() trên console không encode được: không ném, vẫn ghi vào LOG")
    import io, sys as _sys

    class BadOut:
        def __init__(self):
            self.buffer = io.BytesIO()

        def write(self, s):
            raise UnicodeEncodeError("charmap", s, 0, max(1, len(s)), "character maps to <undefined>")

        def flush(self):
            pass

    real = _sys.stdout
    bad = BadOut()
    _sys.stdout = bad
    try:
        T.log("bài \u0ef9 thử")
    finally:
        _sys.stdout = real
    check("có ghi vào LOG", "\u0ef9" in T.LOG[-1])
    check("có ghi bytes utf-8 dự phòng", b"\xe0\xbb\xb9" in bad.buffer.getvalue(), bad.buffer.getvalue()[:40])


def main():
    print("selfcheck dlib_tool v%s — du lieu tam: %s" % (T.VERSION, T.DATA))
    for fn in (test_build_answers, test_build_answers_fail, test_clamp_workers, test_mask,
               test_secrets_never_leak, test_state_atomic_and_permission, test_done_pages,
               test_headers_always_have_referer, test_http_backoff, test_feed_pagination,
               test_feed_stops_on_empty, test_start_job_validation,
               test_build_answers_all_quest_types,
               test_doc_resume_from_server,
               test_should_try_force, test_credit_call_uses_lock,
               test_doc_404_never_retries, test_doc_422_then_success,
               test_doc_pending_after_all_tries, test_progression_body_matches_client,
               test_prog_done_not_false_positive,
               test_feed_khong_cat_thieu_trang,
               test_school_view_is_honest,
               test_progress_by_grade, test_state_of_reads_other_account,
               test_assignments_never_submits, test_page_placeholder_and_no_secret,
               test_status_shape, test_api_guard, test_bind_server_next_port,
               test_settle_giam_dan, test_lab_da_earn_khong_ghi_ok,
               test_lab_co_diem_thi_ok, test_diem_de_ngau_nhien,
               test_nop_de_co_cau_sai, test_feed_lazy,
               test_practice_mot_profile_moi_lan, test_throttle_toan_cuc,
               test_type9_lam_sai_that, test_feed_thieu_totalpages,
               test_one_test_that, test_dung_khi_da_bam, test_earnt_khong_cong_gi,
               test_wipe_va_xoa_state, test_state_file_chan_traversal,
               test_state_of_dung_chung_state_file,
               test_retry_chi_cho_get_va_progression,
               test_start_job_xoa_tin_hieu_dung_cu, test_api_use_ma_khong_ton_tai,
               test_du_lieu_server_hinh_dang_la, test_stop_khi_ranh_khong_khoa_ui,
               test_phut_am_khong_dung_ngay,
               test_profile_khong_co_tai_khoan, test_reauth_khi_401,
               test_watch_budget, test_audit_2_phien,
               test_stop_giua_done_reading_khong_la_loi,
               test_stop_5_lan_khong_bo_video,
               test_watcher_khong_giet_job_moi,
               test_feed_batch_vo_khong_lap_vo_tan,
               test_profile_status_so_dang_chuoi_khong_chet,
               test_handler_body_sai_kieu_khong_dut_ket_noi,
               test_state_sai_hinh_dang_khong_dut,
               test_detail_thieu_items_van_thu_lai,
               test_stop_khong_ghi_that_bai_o_tests,
               test_start_job_lanes_sai_kieu_khong_dut,
               test_state_ky_tu_la_va_broken_pipe,
               test_log_khong_chet_vi_console_cp1252):
        fn()
    print()
    if FAILED:
        print("THẤT BẠI %d: %s" % (len(FAILED), ", ".join(FAILED)))
        return 1
    print("TẤT CẢ ĐỀU ĐẠT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
