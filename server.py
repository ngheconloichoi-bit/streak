"""Server render video streak.

POST /job    : Worker gui yeu cau, server tra loi 202 ngay, render xong TU GUI video len Telegram.
POST /render : (du phong) tra thang file mp4.
"""
import hashlib
import os
import threading
from collections import OrderedDict

import cv2
import numpy as np
import requests
from flask import Flask, Response, abort, jsonify, request

import render as R

app = Flask(__name__)
KEY = os.environ.get("STREAK_KEY", "")
_raw_tokens = [t.strip() for t in os.environ.get("BOT_TOKEN", "").split(",") if t.strip()]
TOKENS = {
    "main": os.environ.get("BOT_TOKEN_MAIN", "") or (_raw_tokens[0] if _raw_tokens else ""),
    "ravi": os.environ.get("BOT_TOKEN_RAVI", "") or (_raw_tokens[1] if len(_raw_tokens) > 1 else ""),
}
SEM = threading.Semaphore(1)          # may yeu nen render lan luot tung video
CACHE = OrderedDict()
CACHE_MAX = 40


@app.get("/")
def health():
    return "streak render ok"


def decode_avatar(raw):
    if not raw:
        return None
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    return cv2.cvtColor(arr, cv2.COLOR_BGR2RGB) if arr is not None else None


def get_video(name, days, raw, bot="main"):
    ck = hashlib.sha1(bot.encode() + b"|" + name.encode() + b"|" + str(days).encode() + b"|" + raw).hexdigest()
    if ck in CACHE:
        CACHE.move_to_end(ck)
        return CACHE[ck]
    with SEM:
        path = R.render(name, days, decode_avatar(raw), bot=bot)
    try:
        data = open(path, "rb").read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    CACHE[ck] = data
    while len(CACHE) > CACHE_MAX:
        CACHE.popitem(last=False)
    return data


def tg(method, token, **kw):
    return requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=90, **kw)


def report_file_id(callback_url, chat_id, user_id, day, file_id):
    """Bao file_id ve worker de lan diem danh sau gui lai video cu, khong render lai."""
    for _ in range(2):
        try:
            r = requests.post(callback_url, headers={"x-key": KEY}, timeout=15,
                              json={"chat_id": chat_id, "user_id": user_id, "day": day, "file_id": file_id})
            if r.ok:
                return
            print("callback HTTP", r.status_code, flush=True)
        except Exception as e:  # noqa: BLE001
            print("callback failed:", repr(e), flush=True)


def run_job(name, days, raw, chat_id, reply_to, caption, user_id=0, day="", callback_url="", bot="main"):
    token = TOKENS.get(bot) or TOKENS.get("main", "")
    common = {"chat_id": chat_id, "parse_mode": "HTML", "allow_sending_without_reply": "true"}
    if reply_to:
        common["reply_to_message_id"] = reply_to
    try:
        data = get_video(name, days, raw, bot)
        r = tg("sendVideo", token, data={**common, "caption": caption, "supports_streaming": "true",
                                  "width": "576", "height": "1024", "duration": "10"},
               files={"video": ("streak.mp4", data, "video/mp4")})
        j = r.json()
        if j.get("ok"):
            fid = (j.get("result") or {}).get("video", {}).get("file_id")
            if fid and callback_url and user_id and day:
                report_file_id(callback_url, chat_id, user_id, day, fid)
            return
        print("sendVideo failed:", r.text[:300], flush=True)
    except Exception as e:  # noqa: BLE001
        print("job failed:", repr(e), flush=True)
    try:  # render/gui video loi -> van gui tin chu
        tg("sendMessage", token, data={**common, "text": caption})
    except Exception as e:  # noqa: BLE001
        print("fallback text failed:", repr(e), flush=True)


@app.post("/job")
def job():
    if not KEY or request.headers.get("x-key") != KEY:
        abort(403)
    bot = (request.form.get("bot") or "main").strip().lower()
    if bot not in TOKENS or not TOKENS[bot]:
        return jsonify(ok=False, error=f"chua cai token cho bot {bot}"), 500
    name = (request.form.get("name") or "user").strip()[:60] or "user"
    try:
        days = max(0, min(int(request.form.get("days", "1")), 99999))
        chat_id = int(request.form["chat_id"])
        reply_to = int(request.form.get("reply_to") or 0)
    except (ValueError, KeyError):
        abort(400)
    caption = (request.form.get("caption") or "")[:1000]
    user_id = int(request.form.get("user_id") or 0)
    day = (request.form.get("day") or "")[:20]
    callback_url = (request.form.get("callback_url") or "")[:300]
    if not callback_url.startswith("https://"):
        callback_url = ""
    f = request.files.get("avatar")
    raw = f.read()[:5_000_000] if f else b""
    threading.Thread(target=run_job, args=(name, days, raw, chat_id, reply_to, caption, user_id, day, callback_url, bot),
                     daemon=True).start()
    return jsonify(ok=True), 202


@app.post("/render")
def render_video():
    if not KEY or request.headers.get("x-key") != KEY:
        abort(403)
    name = (request.form.get("name") or "user").strip()[:60] or "user"
    try:
        days = max(0, min(int(request.form.get("days", "1")), 99999))
    except ValueError:
        abort(400)
    f = request.files.get("avatar")
    raw = f.read()[:5_000_000] if f else b""
    return Response(get_video(name, days, raw, (request.form.get("bot") or "main").strip().lower()), mimetype="video/mp4")


@app.post("/fetch")
def fetch_media():
    """Worker nho tai ho: uu tien link CDN TikWM Worker da lay duoc, yt-dlp cuoi cung."""
    if not KEY or request.headers.get("x-key") != KEY:
        abort(403)
    import json, re, subprocess, sys, tempfile
    from urllib.parse import urlparse
    urls = []
    raw_urls = (request.form.get("urls") or "").strip()
    if raw_urls:
        try:
            urls = [u for u in json.loads(raw_urls) if isinstance(u, str)]
        except Exception:
            urls = []
    url = (request.form.get("url") or "").strip()
    if url:
        urls.append(url)
    # hdplay<->play proxy chi la du phong cuoi trong danh sach CDN
    extra = []
    for u in urls:
        if "/video/media/hdplay/" in u:
            extra.append(u.replace("/video/media/hdplay/", "/video/media/play/"))
        elif "/video/media/play/" in u:
            extra.append(u.replace("/video/media/play/", "/video/media/hdplay/"))
    # TikWM API tu Render (Worker IP bi 429): original_url -> CDN play/hdplay/wmplay
    errors = []
    original0 = (request.form.get("original_url") or "").strip()
    if re.match(r"https://([a-z0-9-]+\.)?tiktok\.com/", original0):
        for hd in ("1", "0"):
            try:
                r = requests.post("https://www.tikwm.com/api/", data={"url": original0, "hd": hd},
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
                             "Referer": "https://www.tikwm.com/", "Accept": "application/json"}, timeout=30)
                j = r.json() if r.ok else {}
                d = j.get("data") or {}
                cdn = [d.get(k) for k in ("play", "hdplay", "wmplay") if d.get(k)]
                if j.get("code") == 0 and cdn:
                    urls = cdn + urls
                    break
                errors.append(f"tikwm-api hd={hd} HTTP {r.status_code} code={j.get('code')}")
            except Exception as e:  # noqa: BLE001
                errors.append(f"tikwm-api {repr(e)[:80]}")
    candidates = []
    for u in urls + extra:
        host = (urlparse(u).hostname or "").lower()
        if u.startswith("https://") and any(h in host for h in ("tikwm.com", "tiktokcdn", "tiktokv", "tiktok.com")) and u not in candidates:
            candidates.append(u)
    uas = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    ]
    for cand in candidates:
        chost = (urlparse(cand).hostname or "").lower()
        label = "tikwm-proxy" if "/video/media/" in cand else chost.split(".")[0]
        for ua in uas:
            headers = {
                "User-Agent": ua,
                "Referer": "https://www.tikwm.com/" if "tikwm" in chost else "https://www.tiktok.com/",
                "Accept": "video/mp4,video/*;q=0.9,*/*;q=0.8",
            }
            try:
                r = requests.get(cand, headers=headers, timeout=40, stream=True)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{label} {repr(e)[:80]}")
                continue
            if not r.ok:
                errors.append(f"{label} HTTP {r.status_code}")
                r.close()
                continue
            data = r.content[:60_000_000]
            ctype = r.headers.get("Content-Type") or "video/mp4"
            if len(data) < 1024 or "text/html" in ctype:
                errors.append(f"{label} bad body {len(data)} {ctype}")
                continue
            return Response(data, mimetype=ctype)
    # Last fallback: yt-dlp from original TikTok URL / video id.
    original = (request.form.get("original_url") or "").strip()
    vid = re.sub(r"\D", "", request.form.get("video_id") or "")
    if not vid:
        m = re.search(r"/video/(\d+)", original) or re.search(r"/video/media/(?:hdplay|play)/(\d+)", url)
        vid = m.group(1) if m else ""
    target = original if re.match(r"https://([a-z0-9-]+\.)?tiktok\.com/", original) else (f"https://www.tiktok.com/@_/video/{vid}" if vid else "")
    if target:
        try:
            with tempfile.TemporaryDirectory() as td:
                cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--max-filesize", "60M",
                       "-f", "best[ext=mp4]/best", "--impersonate", "chrome",
                       "-o", td + "/v.%(ext)s", target]
                pr = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
                files = [os.path.join(td, f) for f in os.listdir(td) if os.path.getsize(os.path.join(td, f)) > 1024]
                if files:
                    data = open(files[0], "rb").read()[:60_000_000]
                    return Response(data, mimetype="video/mp4")
                tail = (pr.stderr or pr.stdout or "").strip().splitlines()
                errors.append("yt-dlp " + (tail[-1][:120] if tail else f"exit {pr.returncode}"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"yt-dlp {repr(e)[:100]}")
    return jsonify(ok=False, error="; ".join(errors)[:300]), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
