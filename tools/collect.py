#!/usr/bin/env python3
"""단편만화파일 — 새 단편 애니·만화 영상을 모아 data/videos.json 에 넣는다.

  python3 tools/collect.py                  # 후보를 모아 검증하고 data/pending.json 에 쌓는다
  python3 tools/collect.py --limit 15       # 이번에 볼 후보 수(기본 20)
  python3 tools/collect.py --apply FILE     # 임베드 재생 검증까지 통과한 ID 목록을 반영한다
  python3 tools/collect.py --report         # 지금 목록 상태만 본다

검증 규칙(앱 패밀리 공통):
  ① oEmbed 200  — https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v=<ID>
  ② 실제 임베드 재생 — 이 샌드박스는 유튜브가 익명 재생을 봇으로 막으므로 여기서는 확인할 수 없다.
     저장소 gh-pages 에 올린 검증 페이지(ytverify.html)를 원격 Chrome 으로 열어 상태 1/3 을 확인하고,
     통과한 ID 만 --apply 로 넣는다. ID 를 지어내지 않는다.
  ③ 퍼가기 금지(오류 101/150)·재생 불가·19금·잔혹 고어·예고편·쇼츠는 넣지 않는다.
  ④ 설명은 공개 시청 페이지의 원문 설명(attributedDescription)에서 홍보·링크·타임스탬프를 걷어낸 앞 140자만.
     원문이 홍보뿐이면 비워 둔다.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "videos.json")
PENDING = os.path.join(ROOT, "data", "pending.json")

CATS = ["감동·힐링", "개그·일상", "판타지·액션", "공포·미스터리"]

# 분류별 검색어 — 새 영상이 계속 나오는 말로 둔다
QUERIES = {
    "감동·힐링": ["단편 애니메이션 감동", "힐링 애니메이션 단편", "한국 단편 애니메이션 감동", "단편 만화 감동", "감성 단편 애니", "치유 애니 단편", "청강애니 졸업작품", "한국애니고 졸업작품"],
    "개그·일상": ["공감툰 단편", "일상툰 모음", "웃긴 단편 애니", "개그 애니 단편", "일상 애니메이션", "병맛 애니 단편", "공감 애니메이션", "영상툰 사이다툰"],
    "판타지·액션": ["판타지 단편 애니", "액션 단편 애니메이션", "한국 단편 애니메이션", "독립 애니메이션 단편", "학생 애니메이션 작품", "애니메이션 학원 단편", "3D 애니메이션 단편", "검술 애니 단편"],
    "공포·미스터리": ["괴담 애니 단편", "무서운 단편 만화", "공포 단편 애니", "반전 만화", "미스터리 단편 애니", "도시괴담 애니", "무서운 이야기 만화", "공포툰"],
}

KEEP = ("단편", "애니", "애니메이션", "만화", "툰", "공포", "괴담", "힐링", "감동", "판타지", "액션", "개그", "병맛", "스릴러", "미스터리", "추리", "반전", "청강", "졸업작품")
BAD = ("잔혹", "고어", "엽기", "19금", "성인", "야한", "섹스", "노출", "자살", "극단적 선택", "마약",
       "예능", "예고", "티저", "리액션", "인터뷰", "뉴스", "기사", "시상식", "쇼츠", "shorts", "Shorts",
       "다시보기", "풀버전", "무료영화", "메이킹", "비하인드", "OST", "뮤직비디오", "MV", "강의", "수업", "튜토리얼", "브이로그", "vlog", "ASMR")
DESC_STOP = re.compile(r"(구독|좋아요|알림|링크|http|www\.|#\S+|@\S+|\d{1,2}:\d{2})")


def curl(url, data=None, timeout=30):
    cmd = ["curl", "-s", "-m", str(timeout), "-A", UA, "-H", "Accept-Language: ko-KR,ko;q=0.9"]
    if data is not None:
        cmd += ["-H", "Content-Type: application/json", "-X", "POST", "--data-binary", "@-"]
    cmd.append(url)
    r = subprocess.run(cmd, input=data, capture_output=True, text=True)
    return r.stdout


def initial_json(html):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        m = re.search(r'ytInitialData"\]\s*=\s*(\{.*?\});', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def walk(node, key):
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if key in cur:
                yield cur[key]
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for v in cur:
                if isinstance(v, (dict, list)):
                    stack.append(v)


def text_of(obj):
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return obj["simpleText"]
    if "runs" in obj:
        return "".join(r.get("text", "") for r in obj["runs"])
    return ""


def secs(t):
    if not t:
        return 0
    p = [int(x) for x in re.findall(r"\d+", t)]
    if len(p) == 3:
        return p[0] * 3600 + p[1] * 60 + p[2]
    if len(p) == 2:
        return p[0] * 60 + p[1]
    return 0


def search(q):
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q) + "&hl=ko&gl=KR"
    data = initial_json(curl(url))
    out = []
    if not data:
        return out
    for vr in walk(data, "videoRenderer"):
        vid = vr.get("videoId")
        if not vid:
            continue
        out.append(dict(id=vid, title=text_of(vr.get("title", {})),
                        channel=text_of(vr.get("ownerText", {})) or text_of(vr.get("longBylineText", {})),
                        lengthText=text_of(vr.get("lengthText", {})),
                        views=text_of(vr.get("viewCountText", {}))))
    return out


def oembed(vid):
    url = ("https://www.youtube.com/oembed?url="
           + urllib.parse.quote("https://www.youtube.com/watch?v=" + vid) + "&format=json")
    body = curl(url, timeout=20)
    try:
        d = json.loads(body)
    except Exception:
        return None
    if not d.get("title"):
        return None
    return d


def description(vid):
    html = curl(f"https://www.youtube.com/watch?v={vid}&hl=ko&gl=KR")
    m = re.findall(r'"attributedDescription":\{"content":"((?:[^"\\]|\\.)*)"', html)
    if not m:
        return ""
    try:
        d = json.loads('"' + m[0] + '"')
    except Exception:
        d = m[0]
    keep = []
    for line in d.splitlines():
        line = line.strip()
        if not line:
            if keep:
                break
            continue
        if DESC_STOP.search(line):
            continue
        keep.append(line)
        if len(" ".join(keep)) >= 140:
            break
    clean = re.sub(r"\s+", " ", " ".join(keep)).strip()
    clean = re.sub(r"[▶■◆★☆♥♡]+", " ", clean).strip()
    return clean[:140]


def thumb(vid):
    """썸네일을 thumbs/<id>.webp 로 저장하고 종횡비를 돌려준다."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import thumbs  # noqa: E402  (같은 폴더의 썸네일 도구)
    path, ar = thumbs.make(vid)
    return ar


def load():
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


def save(rows):
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)


def collect(limit):
    rows = load()
    known = {r["id"] for r in rows}
    pend = []
    if os.path.exists(PENDING):
        with open(PENDING, encoding="utf-8") as f:
            pend = json.load(f)
    pend_ids = {r["id"] for r in pend}
    picked = 0
    for tag in CATS:
        for q in QUERIES[tag]:
            for c in search(q):
                vid = c["id"]
                if vid in known or vid in pend_ids:
                    continue
                t = (c["title"] or "").lower()
                if not any(k in t for k in KEEP):
                    continue
                if any(b in t for b in BAD):
                    continue
                L = secs(c["lengthText"])
                if L < 60 or L > 2400:
                    continue
                oe = oembed(vid)
                if not oe:
                    print("oEmbed 실패 — 건너뜀", vid, file=sys.stderr)
                    continue
                try:
                    ar = thumb(vid)
                except Exception as e:
                    print("썸네일 실패 — 건너뜀", vid, e, file=sys.stderr)
                    continue
                rec = dict(id=vid, title=re.sub(r"\s+", " ", oe.get("title") or c["title"]).strip(),
                           channel=oe.get("author_name") or c["channel"], tag=tag, ar=ar, len=L,
                           desc=description(vid), views=c.get("views", ""))
                pend.append(rec)
                pend_ids.add(vid)
                picked += 1
                print(f"+ [{tag}] {vid} {rec['len']}s | {rec['title'][:60]}")
                if picked >= limit:
                    break
            if picked >= limit:
                break
        if picked >= limit:
            break
    os.makedirs(os.path.dirname(PENDING), exist_ok=True)
    with open(PENDING, "w", encoding="utf-8") as f:
        json.dump(pend, f, ensure_ascii=False, indent=1)
    print(f"\n후보 {len(pend)}편을 {PENDING} 에 모았습니다.", file=sys.stderr)
    ids = [r["id"] for r in pend if r["id"] not in known]
    print("임베드 재생 검증용 ID:", ",".join(ids), file=sys.stderr)


def apply(path):
    rows = load()
    with open(PENDING, encoding="utf-8") as f:
        pend = {r["id"]: r for r in json.load(f)}
    ok = []
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    # "ID" 또는 "ID<TAB>tag" 한 줄씩, 또는 검증 페이지 결과("ID ok") 모두 받는다
    for line in raw.replace(",", "\n").splitlines():
        parts = [x for x in re.split(r"[\t ]+", line.strip()) if x]
        if not parts:
            continue
        vid = parts[0]
        if vid not in pend:
            continue
        if len(parts) > 1 and parts[1] not in ("ok",) and parts[1] in CATS:
            pend[vid]["tag"] = parts[1]
        ok.append(pend[vid])
    if not ok:
        print("반영할 ID 가 없습니다.", file=sys.stderr)
        return
    rows = ok + [r for r in rows if r["id"] not in {x["id"] for x in ok}]
    save(rows)
    left = [r for r in pend.values() if r["id"] not in {x["id"] for x in ok}]
    with open(PENDING, "w", encoding="utf-8") as f:
        json.dump(left, f, ensure_ascii=False, indent=1)
    print(f"{len(ok)}편을 목록 맨 앞에 넣었습니다. 모두 {len(rows)}편.")


def report():
    rows = load()
    from collections import Counter
    print(f"{len(rows)}편 —", dict(Counter(r["tag"] for r in rows)))
    print("설명 있음", sum(1 for r in rows if r.get("desc")), "편")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--apply", metavar="FILE")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        report()
    elif a.apply:
        apply(a.apply)
    else:
        collect(a.limit)
