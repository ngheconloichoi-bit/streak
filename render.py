"""Render video "streak" cho /diemdanh.

Lay video mau (template.mp4), thay:
  - avatar trai  = assets/right.png (anh co dinh)
  - avatar phai  = avatar nguoi diem danh (hoac chu cai dau neu khong co anh)
  - @ten         = @username
  - so ngay      = so ngay diem danh lien tuc
Am thanh giu nguyen tu video mau.
"""
import base64
import json
import os
import subprocess
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
A = os.path.join(HERE, "assets")
W, H = 576, 1024

TRACK = json.load(open(os.path.join(A, "track.json")))
RIGHT_IMG = cv2.cvtColor(cv2.imread(os.path.join(A, "right.png")), cv2.COLOR_BGR2RGB)
try:
    _ravi_raw = base64.b64decode(open(os.path.join(A, "ravi.b64")).read())
    RAVI_IMG = cv2.cvtColor(cv2.imdecode(np.frombuffer(_ravi_raw, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
except Exception:
    RAVI_IMG = RIGHT_IMG
RAVI_AUDIO = None
try:
    _ravi_audio_raw = base64.b64decode(open(os.path.join(A, "ravi-audio.b64")).read())
    RAVI_AUDIO = os.path.join(tempfile.gettempdir(), "ravi-audio.mp3")
    with open(RAVI_AUDIO, "wb") as _f:
        _f.write(_ravi_audio_raw)
except Exception:
    RAVI_AUDIO = None

BG_NAME = (246, 238, 211)      # nen be (RGB) o vung ten
CLOUD = (239, 235, 221)        # mau may (RGB) o vung so
YELLOW = (255, 208, 56)        # mau chu so (RGB)
INNER_R = 48.4                 # ban kinh trong cua vong den quanh avatar

# vung ten @Shinn trong video mau (x0, y0, x1, y1)
NAME_BOX = (28, 186, 560, 252)
NAME_X, NAME_CAP_TOP = 37, 194   # goc trai-tren cua chu "@Shinn"
NAME_MAX_W = 520
# vung so "3" va tam nhan "tuc" can giu lai
NUM_BOX = (200, 676, 372, 880)
LABEL_KEEP = (176, 686, 244, 730)
NUM_CX, NUM_CY, NUM_H = 306, 806, 138


def square_crop(img):
    h, w = img.shape[:2]
    s = min(h, w)
    y0 = max(0, int((h - s) * 0.3))
    x0 = (w - s) // 2
    return img[y0:y0 + s, x0:x0 + s]


def letter_avatar(name, size=256):
    """Avatar du phong khi nguoi dung khong co anh dai dien."""
    palette = [(239, 108, 108), (242, 153, 74), (86, 180, 120), (86, 156, 214), (155, 114, 207), (230, 110, 170)]
    seed = sum(ord(c) for c in (name or "?"))
    img = Image.new("RGB", (size, size), palette[seed % len(palette)])
    ch = (name or "?").strip().lstrip("@")[:1].upper() or "?"
    f = ImageFont.truetype(os.path.join(A, "Inter-Bold.otf"), int(size * 0.5))
    d = ImageDraw.Draw(img)
    d.text((size / 2, size / 2), ch, font=f, fill=(255, 255, 255), anchor="mm")
    return np.array(img)


def prep_avatar(img_rgb):
    d = int(round(INNER_R * 2)) + 8
    return cv2.resize(square_crop(img_rgb), (d, d), interpolation=cv2.INTER_AREA)


def paste_disk(frame, av, cx, cy):
    """Dan avatar hinh tron (khu rang cua) vao frame tai tam (cx, cy) co phan thap phan."""
    d = av.shape[0]
    half = d / 2.0
    x0 = int(np.floor(cx - half)) - 1
    y0 = int(np.floor(cy - half)) - 1
    size = d + 3
    # dich avatar theo phan thap phan bang warpAffine
    M = np.float32([[1, 0, (cx - half) - x0], [0, 1, (cy - half) - y0]])
    canvas = cv2.warpAffine(av, M, (size, size), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    yy, xx = np.mgrid[0:size, 0:size]
    dist = np.hypot(xx + x0 - cx, yy + y0 - cy)
    alpha = np.clip(INNER_R - dist + 0.5, 0, 1)[..., None]
    roi = frame[y0:y0 + size, x0:x0 + size]
    if roi.shape[:2] != (size, size):
        return
    roi[:] = (canvas * alpha + roi * (1 - alpha)).astype(np.uint8)


def build_static_layers(username, days):
    """Ve chu @ten va so ngay len mot lop trong suot, dung chung cho moi frame."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # ---- @ten ----
    text = username.strip()
    if not text.startswith("@"):
        text = "@" + text
    size = 54
    while size > 22:
        f = ImageFont.truetype(os.path.join(A, "Inter-Bold.otf"), size)
        if d.textlength(text, font=f) <= NAME_MAX_W:
            break
        size -= 2
    # can theo dinh chu: chu @ Shinn cao ~47px, dat baseline cho thang hang voi video mau
    d.text((NAME_X, NAME_CAP_TOP + 46), text, font=f, fill=(0, 0, 0, 255), anchor="ls")

    # ---- so ngay ----
    s = str(int(days))
    nf = ImageFont.truetype(os.path.join(A, "Inter-Black.otf"), 220)
    bbox = d.textbbox((0, 0), s, font=nf, stroke_width=0)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    scale = NUM_H / th
    max_w = 240
    if tw * scale > max_w:
        scale = max_w / tw
    fs = max(40, int(220 * scale))
    nf = ImageFont.truetype(os.path.join(A, "Inter-Black.otf"), fs)
    stroke = max(5, int(fs * 0.04))
    cy = NUM_CY
    d.text((NUM_CX, cy), s, font=nf, fill=YELLOW + (255,), anchor="mm",
           stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    layer = np.array(layer)
    return layer[..., :3], layer[..., 3:4].astype(np.float32) / 255.0


def _bbox(mask2d):
    ys, xs = np.where(mask2d)
    if not len(ys):
        return None
    return int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1


def _make_blender(txt_rgb, txt_a, region):
    """Chi tron chu trong vung nho (bbox cua chu), dung so nguyen cho nhanh."""
    x0, y0, x1, y1 = region
    a = txt_a[y0:y1, x0:x1, 0]
    bb = _bbox(a > 0)
    if bb is None:
        return None
    ya, yb, xa, xb = bb
    ys, ye, xs, xe = y0 + ya, y0 + yb, x0 + xa, x0 + xb
    a8 = (txt_a[ys:ye, xs:xe] * 255 + 0.5).astype(np.uint16)
    pre = txt_rgb[ys:ye, xs:xe].astype(np.uint16) * a8
    inv = 255 - a8

    def blend(fr):
        roi = fr[ys:ye, xs:xe]
        roi[:] = ((pre + roi.astype(np.uint16) * inv + 127) // 255).astype(np.uint8)

    return blend


def render(username, days, avatar_rgb=None, out_path=None, bot="main"):
    """Tra ve duong dan file mp4 da render."""
    left = prep_avatar(RAVI_IMG if bot == "ravi" else RIGHT_IMG)
    right = prep_avatar(avatar_rgb if avatar_rgb is not None else letter_avatar(username))
    txt_rgb, txt_a = build_static_layers(username, days)

    out_path = out_path or tempfile.mktemp(suffix=".mp4")
    tpl = os.path.join(A, "template.mp4")

    dec = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", tpl, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, bufsize=0)
    # 1 lan chay duy nhat: video moi tu pipe + am thanh goc tu template
    audio_src = RAVI_AUDIO if (bot == "ravi" and RAVI_AUDIO) else tpl
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
         "-i", audio_src, "-map", "0:v", "-map", "1:a?",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", out_path],
        stdin=subprocess.PIPE)

    fsz = W * H * 3
    nx0, ny0, nx1, ny1 = NAME_BOX
    ux0, uy0, ux1, uy1 = NUM_BOX
    n = 0
    buf = bytearray(fsz)
    view = memoryview(buf)
    try:
        while True:
            got = 0
            while got < fsz:  # doc du 1 frame (pipe co the tra thieu)
                k = dec.stdout.readinto(view[got:])
                if not k:
                    break
                got += k
            if got < fsz:
                break
            fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
            if n == 0:
                hsv = cv2.cvtColor(fr, cv2.COLOR_RGB2HSV)
                yel = ((hsv[..., 0] > 15) & (hsv[..., 0] < 32) & (hsv[..., 1] > 130) & (hsv[..., 2] > 190)).astype(np.uint8)
                yel[:uy0, :] = 0
                yel[uy1:, :] = 0
                kk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
                k2 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                m = cv2.dilate(yel, kk)
                lx0, ly0, lx1, ly1 = LABEL_KEEP
                m[ly0:ly1, lx0:lx1] = cv2.dilate(yel, k2)[ly0:ly1, lx0:lx1]
                mb = _bbox(m > 0)
                num_mask = None
                if mb:
                    my0, my1, mx0, mx1 = mb
                    num_mask = (my0, my1, mx0, mx1, m[my0:my1, mx0:mx1].astype(bool))
                name_bg = np.array(np.median(fr[190:250, 560:572].reshape(-1, 3), axis=0), np.uint8)
                cloud_bg = np.array(np.median(fr[760:780, 130:150].reshape(-1, 3), axis=0), np.uint8)
                blend_name = _make_blender(txt_rgb, txt_a, NAME_BOX)
                blend_num = _make_blender(txt_rgb, txt_a, (0, uy0, W, uy1))
            # vung ten la hinh chu nhat -> tô phang
            fr[ny0:ny1, nx0:nx1] = name_bg
            if num_mask:
                my0, my1, mx0, mx1, mm = num_mask
                fr[my0:my1, mx0:mx1][mm] = cloud_bg
            if blend_name:
                blend_name(fr)
            if blend_num:
                blend_num(fr)
            tr = TRACK[min(n, len(TRACK) - 1)]
            paste_disk(fr, left, tr["L"][0], tr["L"][1])
            paste_disk(fr, right, tr["R"][0], tr["R"][1])
            enc.stdin.write(fr.data)
            n += 1
    finally:
        try:
            enc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        enc.wait()
        dec.stdout.close()
        dec.wait()
    if enc.returncode != 0:
        raise RuntimeError(f"ffmpeg encode failed ({enc.returncode})")
    return out_path


if __name__ == "__main__":
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "huycoi"
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    print(render(name, days, out_path=os.path.join(HERE, "sample.mp4")))
