#!/usr/bin/env python3
"""KIPRIS Plus '디자인 공보' API로 등록 글자체 목록과 도면을 모은다.

인증키는 환경 변수 KIPRIS_KEY에서만 읽고, 화면이나 파일에 남기지 않는다.
  python3 도구/글자체수집.py --out 저장폴더            # 목록만
  python3 도구/글자체수집.py --out 저장폴더 --도면 5   # 앞에서 5건의 도면까지
  python3 도구/글자체수집.py --out 저장폴더 --도면 5 --목록재사용   # 받아 둔 목록.csv 사용
  python3 도구/글자체수집.py --out 저장폴더 --도면 400 --한글만 --첫장만 --최대호출 900   # 한 건에 2회만 써서 많이 받기
이미 받은 도면은 건너뛰므로 다음 달에 같은 명령으로 이어서 받을 수 있다.
무료 한도는 매월 1,000회라 한 번에 쓸 횟수를 --최대호출로 막는다(도면 내려받기도 1회로 센다).
받은 도면은 내부 비교용이므로 저장소에 올리지 않는다.
"""
import argparse, csv, os, pathlib, re, struct, sys, time, urllib.parse, urllib.request, zlib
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


def tiff_to_png(b):
    """일부 도면은 이름만 jpg이고 압축 없는 흑백 TIFF라 브라우저가 못 읽는다. PNG로 바꾸고, 다른 형식이면 None."""
    try:
        if b[:4] != b"II*\0":
            return None
        at, = struct.unpack_from("<I", b, 4)
        tag = {}
        for i in range(struct.unpack_from("<H", b, at)[0]):
            t, kind, n = struct.unpack_from("<HHI", b, at + 2 + i * 12)
            tag[t] = (n, struct.unpack_from("<H" if kind == 3 else "<I", b, at + 10 + i * 12)[0])
        w, h, bits, comp, photo = (tag[t][1] for t in (256, 257, 258, 259, 262))
        start, size = tag[273], (w + 7) // 8
        if bits != 1 or comp != 1 or photo not in (0, 1) or start[0] != 1 or tag.get(266, (1, 1))[1] != 1:
            return None
        data = b[start[1]:start[1] + size * h]
        if len(data) != size * h:
            return None
        if photo == 0:  # 0이 흰색인 그림은 뒤집는다
            data = bytes(255 - v for v in data)
        raw = b"".join(b"\0" + data[y * size:(y + 1) * size] for y in range(h))
        chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 1, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    except (struct.error, KeyError):
        return None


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
    a.add_argument("--한글만", action="store_true", help="이름에 '한글'이 든 것만")
    a.add_argument("--첫장만", action="store_true", help="글자표 첫 장(108자)만 받기")
    a.add_argument("--상태", default="등록", help="등록, 소멸 등 목록의 상태 이름")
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
    pick = [r for r in rows if r["applicationStatus"] == o.상태 and (not o.한글만 or "한글" in r["articleName"])]
    todo = [no for no in dict.fromkeys(r["applicationNumber"] for r in pick)
            if re.fullmatch(r"\d{13}", no) and not any(p.suffix in (".jpg", ".png") for p in (out / no).glob("*"))]
    print(f"{o.상태} 상태 {len(pick)}건 중 아직 받지 않은 것 {len(todo)}건")
    for no in todo[:o.도면]:
        d = out / no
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
        if o.첫장만:
            # 디자인마다 글자표 첫 장을 고른다. 옛 도면은 400이 대표 글자, 401이 첫 장이고 요즘 도면은 000이 첫 장이다
            first = {}
            for name in sorted(urls):
                k, _, no_ = name.rpartition("_")
                if k not in first or no_ == "401":
                    first[k] = name
            urls = {name: urls[name] for name in first.values()}
        got = {}
        for name, u in urls.items():
            body = fetch(u, o.최대호출)
            kind = "jpg"
            if not body.startswith(b"\xff\xd8"):
                body, kind = tiff_to_png(body), "png"
            if not body:
                print(no, name, "읽을 수 있는 그림이 아니라 건너뜀")
                continue
            got[f"{name}.{kind}"] = body
        # 한도에 걸려 멈춰도 반쪽짜리 폴더가 남지 않게 다 받은 뒤 저장한다
        if got:
            d.mkdir(exist_ok=True)
        for name, body in got.items():
            (d / name).write_bytes(body)
        print(no, f"도면 {len(got)}장")
    print(f"도면 내려받기를 합쳐 {calls}회 호출")


if __name__ == "__main__":
    main()
