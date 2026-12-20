#!/usr/bin/env python3
"""썸네일을 '실제 영상 영역'만 잘라 로컬 WebP로 저장한다 (레터박스 제거).
   사용:  python3 tools/thumbs.py            # data/videos.json 의 모든 영상
          python3 tools/thumbs.py VIDEOID... # 지정한 영상만
"""
import io, json, os, sys, urllib.request
from PIL import Image

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "thumbs")
DATA = os.path.join(ROOT, "data", "videos.json")
MAXW, MAXH, Q = 1080, 1920, 82


def fetch(vid):
    # 가장 선명한 썸네일부터 시도 (maxres 1280x720 → sd 640x480 → hq 480x360)
    for name in ("maxresdefault", "sddefault", "hqdefault"):
        url = f"https://i.ytimg.com/vi/{vid}/{name}.jpg"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                im = Image.open(io.BytesIO(r.read())).convert("RGB")
            # 유튜브는 없는 해상도를 120x90 회색 이미지로 주기도 한다
            if im.size[0] >= 480:
                return im
        except Exception:
            continue
    raise RuntimeError("no thumbnail")


def content_box(im, thresh=14):
    w, h = im.size
    g = im.convert("L")
    px = g.load()
    xs = range(0, w, 4)
    ys = range(0, h, 4)
    row = [sum(px[x, y] for x in xs) / len(xs) for y in range(h)]
    col = [sum(px[x, y] for y in ys) / len(ys) for x in range(w)]
    top = 0
    while top < h // 3 and row[top] < thresh:
        top += 1
    bot = h - 1
    while bot > 2 * h // 3 and row[bot] < thresh:
        bot -= 1
    left = 0
    while left < w // 3 and col[left] < thresh:
        left += 1
    right = w - 1
    while right > 2 * w // 3 and col[right] < thresh:
        right -= 1
    return left, top, right + 1, bot + 1


def make(vid):
    im = fetch(vid)
    box = content_box(im)
    cw, ch = box[2] - box[0], box[3] - box[1]
    ar = cw / ch
    if not (0.4 <= ar <= 2.6):          # 측정 실패 → 원본 그대로
        box = (0, 0, im.width, im.height)
        cw, ch = im.size
    im = im.crop(box)
    scale = min(MAXW / im.width, MAXH / im.height, 1.0)
    if scale < 1.0:
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, vid + ".webp")
    im.save(path, "WEBP", quality=Q, method=6)
    return path, round(im.width / im.height, 4)


if __name__ == "__main__":
    ids = sys.argv[1:]
    if not ids:
        ids = [v["id"] for v in json.load(open(DATA))]
    total = 0
    for i, vid in enumerate(ids):
        try:
            p, ar = make(vid)
            total += os.path.getsize(p)
            print(f"{vid}\t{ar}\t{os.path.getsize(p)//1024}KB")
        except Exception as e:
            print("ERR", vid, e, file=sys.stderr)
    print(f"{len(ids)} thumbs, {total/1024/1024:.1f}MB", file=sys.stderr)
