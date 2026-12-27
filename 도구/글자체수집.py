#!/usr/bin/env python3
"""KIPRIS Plus '디자인 공보' API로 등록 글자체 목록과 도면을 모은다.

인증키는 환경 변수 KIPRIS_KEY에서만 읽고, 화면이나 파일에 남기지 않는다.
  python3 도구/글자체수집.py --out 저장폴더            # 목록만
  python3 도구/글자체수집.py --out 저장폴더 --도면 5   # 앞에서 5건의 도면까지
  python3 도구/글자체수집.py --out 저장폴더 --도면 5 --목록재사용   # 받아 둔 목록.csv 사용
무료 한도는 매월 1,000회라 한 번에 쓸 횟수를 --최대호출로 막는다(도면 내려받기도 1회로 센다).
받은 도면은 내부 비교용이므로 저장소에 올리지 않는다.
"""
import argparse, csv, os, pathlib, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

BASE = "https://plus.kipris.or.kr/kipo-api/kipi/designInfoSearchService/"
STATES = "open rejection destroy cancle notice registration invalid abandonment simi part etc".split()
FIELDS = ("applicationNumber designNumber registrationNumber registrationDate applicationDate "
          "applicationStatus articleName applicantName designMainClassification dsShpClssCd").split()
calls = 0


def fetch(url, limit):
    global calls
    if calls >= limit:
        sys.exit(f"호출 {calls}회로 한도에 닿아 멈춤")
    calls += 1
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            return r.read()
    except Exception as e:  # 오류 문구에 키가 든 주소가 섞이지 않게 종류만 알린다
        sys.exit(f"연결 실패: {type(e).__name__} {getattr(e, 'code', '')}")


def call(op, limit, **q):
    q["ServiceKey"] = os.environ["KIPRIS_KEY"].strip()
    # 키가 이미 %로 인코딩된 형태여도 두 번 인코딩하지 않는다
    root = ET.fromstring(fetch(BASE + op + "?" + urllib.parse.urlencode(q, safe="%"), limit))
    code = (root.findtext(".//resultCode") or "").strip()
    if code not in ("", "00"):
        sys.exit(f"API 오류 {code}: {root.findtext('.//resultMsg')}")
    time.sleep(0.2)
    return root


def fetch_list(o, out):
    rows, page = [], 1
    while True:
        r = call("getAdvancedSearch", o.최대호출, articleName=o.이름, numOfRows=500, pageNo=page,
                 **{s: "true" for s in STATES})
        got = [{f: (i.findtext(f) or "").strip() for f in FIELDS} for i in r.iter("item")]
        rows += got
        total = int(r.findtext(".//totalCount") or 0)
        if not got or len(rows) >= total:
            break
        page += 1
    with open(out / "목록.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"전체 {total}건 중 {len(rows)}건 저장")
    return rows


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out", required=True)
    a.add_argument("--이름", default="글자체")
    a.add_argument("--도면", type=int, default=0)
    a.add_argument("--최대호출", type=int, default=50)
    a.add_argument("--목록재사용", action="store_true")
    o = a.parse_args()
    if not os.environ.get("KIPRIS_KEY"):
        sys.exit("환경 변수 KIPRIS_KEY가 없습니다.")
    out = pathlib.Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    if o.목록재사용:
        with open(out / "목록.csv", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        print(f"받아 둔 목록 {len(rows)}건 사용")
    else:
        rows = fetch_list(o, out)
    live = [r for r in rows if r["applicationStatus"] == "등록"]
    for no in list(dict.fromkeys(r["applicationNumber"] for r in live))[:o.도면]:
        if not re.fullmatch(r"\d{13}", no):
            continue
        d = out / no
        d.mkdir(exist_ok=True)
        # 실제 응답이 같은 도면을 두 번 담는 경우가 있어 디자인 번호와 그림 이름이 같으면 한 번만 받는다
        urls = {}
        for item in call("getSixImageInfoSearch", o.최대호출, applicationNumber=no).iter("item"):
            design = (item.findtext("designNumber") or "").strip()
            for p in item.iter("imagePath"):
                name = (p.findtext("imageName") or p.findtext("number") or "").strip()
                u = (p.findtext("largePath") or "").strip()
                if u.startswith("http://plus.kipris.or.kr/"):
                    u = "https" + u[4:]
                if u.startswith("https://plus.kipris.or.kr/"):
                    urls.setdefault(re.sub(r"[^0-9A-Za-z_-]", "_", f"{design}_{name.rsplit('.', 1)[0]}"), u)
        n = 0
        for name, u in urls.items():
            body = fetch(u, o.최대호출)
            if not body.startswith(b"\xff\xd8"):
                print(no, name, "그림이 아닌 응답이라 건너뜀")
                continue
            (d / f"{name}.jpg").write_bytes(body)
            n += 1
        print(no, f"도면 {n}장")
    print(f"도면 내려받기를 합쳐 {calls}회 호출")


if __name__ == "__main__":
    main()
