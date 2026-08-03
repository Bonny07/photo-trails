#!/usr/bin/env python3
"""Photo Trails — build a self-contained travel-history page from a photo library.

Reads GPS metadata out of the macOS Photos library (read-only), analyses it
locally, and injects the result into template.html to produce a single
self-contained HTML file. Nothing is uploaded; the generated page makes no
network requests at all.

  python3 build_trajectory.py              # real library -> out/trajectory.html
  python3 build_trajectory.py --demo       # synthetic data -> out/demo_trajectory.html
  python3 build_trajectory.py --lang en    # English UI

Requires only the Python standard library (3.8+).
"""
import argparse
import base64
import bisect
import json
import math
import os
import random
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent import futures
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE, "assets")
OUT = os.path.join(BASE, "out")
APPLE_EPOCH = 978307200  # 2001-01-01 00:00:00 UTC
DEFAULT_DB = os.path.expanduser(
    "~/Pictures/Photos Library.photoslibrary/database/Photos.sqlite"
)
ATTRIBUTION = ("Basemap: Natural Earth (public domain) · "
               "Places: GeoNames (CC BY 4.0) · "
               "Type: Fraunces + Space Mono (SIL OFL 1.1)")

CJK_RE = re.compile(r"^[一-鿿぀-ゟ゠-ヿー]+$")
HAN_RE = re.compile(r"[一-鿿]")
# City-level entries only; excludes sections of cities (PPLX) and the like.
CITY_FEATURE_CODES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPL", "PPLG"}


DEG_KM = 111.32  # ground distance of one degree of latitude


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def mean_longitude(lons):
    """Circular mean. Averaging 178 and -172 arithmetically lands in the
    Atlantic; on the circle it correctly lands at 183 -> -177."""
    if not lons:
        return 0.0
    x = sum(math.cos(math.radians(v)) for v in lons)
    y = sum(math.sin(math.radians(v)) for v in lons)
    if abs(x) < 1e-12 and abs(y) < 1e-12:
        return lons[0]
    return math.degrees(math.atan2(y, x))


def lon_extent(lons):
    """Smallest arc of longitude containing every value, as (start, end) with
    end >= start. `end` may exceed 180 so that end - start is the true width:
    a hop from Fiji to Samoa reads as 9 degrees, not 350."""
    if not lons:
        return 0.0, 0.0
    s = sorted(lons)
    if len(s) == 1:
        return s[0], s[0]
    widest, at = -1.0, 0
    for i in range(len(s)):
        gap = (s[i + 1] - s[i]) if i + 1 < len(s) else (s[0] + 360.0 - s[i])
        if gap > widest:
            widest, at = gap, i
    start = s[(at + 1) % len(s)]
    end = s[at]
    if end < start:
        end += 360.0
    return start, end


def cluster_by_distance(points, link_km):
    """Single-link clustering of (lat, lon) by real ground distance.

    A grid is used only to find candidate neighbours; membership is decided by
    haversine, so an identical layout clusters identically at the equator and at
    60 degrees north. Longitude buckets wrap, so places either side of the
    antimeridian can still meet. Returns a list of index lists.
    """
    n = len(points)
    lat_cell = link_km / DEG_KM

    def lon_cell(band):
        lat_c = min(89.9, abs((band + 0.5) * lat_cell))
        span = DEG_KM * max(math.cos(math.radians(lat_c)), 1e-3)
        return min(360.0, link_km / span)

    buckets, home_band = {}, []
    for i, (lat, lon) in enumerate(points):
        b = int(math.floor(lat / lat_cell))
        lc = lon_cell(b)
        cols = max(1, int(math.ceil(360.0 / lc)))
        buckets.setdefault((b, int(math.floor((lon + 180.0) / lc)) % cols),
                           []).append(i)
        home_band.append(b)

    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, (lat, lon) in enumerate(points):
        b0 = home_band[i]
        for b in (b0 - 1, b0, b0 + 1):
            lc = lon_cell(b)
            cols = max(1, int(math.ceil(360.0 / lc)))
            c0 = int(math.floor((lon + 180.0) / lc))
            # +/-2 columns: the band's cosine is taken at its centre, so allow
            # a column of slack rather than trusting that approximation.
            for c in range(c0 - 2, c0 + 3):
                for j in buckets.get((b, c % cols), ()):
                    if j != i and haversine_km(lat, lon, *points[j]) <= link_km:
                        union(i, j)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


# ---------------------------------------------------------------- i18n

I18N = {
    "zh": {
        "title": "足迹星图", "brandCn": "足迹星图", "brandEn": "PHOTO TRAILS",
        "demoBadge": "DEMO 合成数据",
        "statPhotos": "带定位照片", "statDays": "记录天数", "statCities": "城市",
        "statCountries": "国家 · 地区", "statTrips": "旅行", "statKm": "旅行里程 ≈",
        "statFar": "最远足迹",
        "btnPlay": "▶ 放映", "btnPause": "⏸ 暂停", "btnResume": "▶ 继续",
        "btnFit": "全览", "btnExit": "结束", "followOn": "跟随 ●", "followOff": "跟随 ○",
        "legDust": "照片星尘", "legEra": "{name}时期", "legNoise": "疑似噪声",
        "h2Places": "常驻地 · 高频城市", "h2Trips": "旅行足迹",
        "homeTag": "常驻", "unknownArea": "未知区域", "farAway": "远方 {km} km",
        "days": "天", "trips": "次", "photos": "张", "far": "最远",
        "yearHdr": "{n} 次 · {d} 天",
        "tipOnTrip": "旅行中", "tipPhotos": "{n} 张照片", "tipNoPhotos": "无照片",
        "tlAtHome": "在常驻地", "tlAway": "{name}期在途", "tlNoPhoto": "无照片",
        "tlDaysAway": "在途 {n} 天",
        "btnIgnore": "忽略此段 (视为噪声)", "btnRestore": "恢复此段",
        "chipNoise": "疑似噪声",
        "emptyTrips": "没有检测到离开常驻地 {km}km 以上的旅行。<br>可用 --away-km 调低阈值重新生成。",
        "toastFirst": "首访 · <b>{city}</b>",
        "finaleMeta": "{days} 天 · {cities} 城 · {countries} 国 · {trips} 次旅行 · {km} km",
        "finaleSub": "足 迹 星 图 · PHOTO TRAILS",
        "stamp": "扫描 {total} 张照片 · {pct}% 带定位{ignored} · {from}–{to} · 生成于 {gen} · 数据未离开本机",
        "stampIgnored": " · 已忽略 {n} 段",
        "injectFail": "数据注入失败：请通过 build_trajectory.py 生成本页面",
    },
    "en": {
        "title": "Photo Trails", "brandCn": "PHOTO TRAILS", "brandEn": "A MAP OF WHERE YOU'VE BEEN",
        "demoBadge": "DEMO · synthetic data",
        "statPhotos": "Geotagged", "statDays": "Days recorded", "statCities": "Cities",
        "statCountries": "Countries", "statTrips": "Trips", "statKm": "Distance ≈",
        "statFar": "Farthest",
        "btnPlay": "▶ Play", "btnPause": "⏸ Pause", "btnResume": "▶ Resume",
        "btnFit": "Fit all", "btnExit": "Exit", "followOn": "Follow ●", "followOff": "Follow ○",
        "legDust": "Photo dust", "legEra": "{name} era", "legNoise": "Suspected noise",
        "h2Places": "Home bases · Frequent cities", "h2Trips": "Trips",
        "homeTag": "home", "unknownArea": "Unknown area", "farAway": "{km} km out",
        "days": "d", "trips": "trips", "photos": "pics", "far": "max",
        "yearHdr": "{n} trips · {d} d",
        "tipOnTrip": "away", "tipPhotos": "{n} photos", "tipNoPhotos": "no photos",
        "tlAtHome": "At home", "tlAway": "Away · {name}", "tlNoPhoto": "No photos",
        "tlDaysAway": "{n} d away",
        "btnIgnore": "Ignore this trip (treat as noise)", "btnRestore": "Restore this trip",
        "chipNoise": "suspected noise",
        "emptyTrips": "No trips further than {km} km from a home base.<br>Lower the threshold with --away-km and rebuild.",
        "toastFirst": "First visit · <b>{city}</b>",
        "finaleMeta": "{days} days · {cities} cities · {countries} countries · {trips} trips · {km} km",
        "finaleSub": "P H O T O   T R A I L S",
        "stamp": "Scanned {total} photos · {pct}% geotagged{ignored} · {from}–{to} · built {gen} · data never left this machine",
        "stampIgnored": " · {n} ignored",
        "injectFail": "No data injected — generate this page with build_trajectory.py",
    },
}

# Country names shown in the UI. English comes from GeoNames countryInfo.txt.
CC_MERGE = {"TW": "CN", "HK": "CN", "MO": "CN"}
CC_ZH = {
    "CN": "中国", "TW": "中国台湾", "HK": "中国香港", "MO": "中国澳门",
    "JP": "日本", "KR": "韩国", "KP": "朝鲜", "TH": "泰国", "SG": "新加坡",
    "MY": "马来西亚", "VN": "越南", "ID": "印度尼西亚", "PH": "菲律宾",
    "US": "美国", "GB": "英国", "FR": "法国", "DE": "德国", "IT": "意大利",
    "ES": "西班牙", "PT": "葡萄牙", "NL": "荷兰", "CH": "瑞士", "AT": "奥地利",
    "RU": "俄罗斯", "IN": "印度", "AE": "阿联酋", "AU": "澳大利亚",
    "NZ": "新西兰", "CA": "加拿大", "MX": "墨西哥", "BR": "巴西",
    "KH": "柬埔寨", "LA": "老挝", "MM": "缅甸", "MN": "蒙古", "NP": "尼泊尔",
    "TR": "土耳其", "EG": "埃及", "GR": "希腊", "CZ": "捷克", "PL": "波兰",
    "SE": "瑞典", "NO": "挪威", "FI": "芬兰", "DK": "丹麦", "BE": "比利时",
    "IS": "冰岛", "IE": "爱尔兰", "HU": "匈牙利", "MA": "摩洛哥",
}


# ---------------------------------------------------------------- basemap

def _simplify(ring, tol):
    """Iterative Douglas-Peucker; ring = [(lon, lat), ...]."""
    n = len(ring)
    if n < 5:
        return ring
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 <= i0 + 1:
            continue
        x0, y0 = ring[i0]
        x1, y1 = ring[i1]
        dx, dy = x1 - x0, y1 - y0
        seg2 = dx * dx + dy * dy
        dmax, imax = -1.0, -1
        for i in range(i0 + 1, i1):
            px, py = ring[i]
            if seg2 == 0:
                d2 = (px - x0) ** 2 + (py - y0) ** 2
            else:
                t = ((px - x0) * dx + (py - y0) * dy) / seg2
                t = max(0.0, min(1.0, t))
                d2 = (px - (x0 + t * dx)) ** 2 + (py - (y0 + t * dy)) ** 2
            if d2 > dmax:
                dmax, imax = d2, i
        if dmax > tol * tol:
            keep[imax] = True
            stack.append((i0, imax))
            stack.append((imax, i1))
    return [pt for pt, k in zip(ring, keep) if k]


def load_basemap(tol=0.01):
    """Natural Earth 50m borders -> flat outer rings [[lon,lat,lon,lat,...], ...]."""
    path = os.path.join(ASSETS, "ne_50m_countries.geojson")
    if not os.path.exists(path):
        die("Basemap missing: {}\nRun ./fetch-assets.sh first.".format(path))
    with open(path, "r", encoding="utf-8") as f:
        fc = json.load(f)
    rings = []
    for feat in fc["features"]:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        polys = []
        if gtype == "Polygon":
            polys = [geom["coordinates"]]
        elif gtype == "MultiPolygon":
            polys = geom["coordinates"]
        for poly in polys:
            if not poly:
                continue
            ext = [(float(x), float(y)) for x, y in poly[0]]
            xs = [p[0] for p in ext]
            ys = [p[1] for p in ext]
            if (max(xs) - min(xs)) + (max(ys) - min(ys)) < 0.25:
                continue  # drop specks
            simp = _simplify(ext, tol)
            if len(simp) < 4:
                continue
            flat = []
            for x, y in simp:
                flat.append(round(x, 3))
                flat.append(round(y, 3))
            rings.append(flat)
    return rings


def data_boxes(points, pad=2.0):
    """Rectangles (lon0, lat0, lon1, lat1) covering everywhere the photos are:
    occupied 1-degree cells, padded, then merged while any two overlap."""
    cells = {(math.floor(lon), math.floor(lat)) for _t, _o, lat, lon in points}
    boxes = [[x - pad, y - pad, x + 1 + pad, y + 1 + pad] for x, y in cells]
    merged = True
    while merged:
        merged = False
        out = []
        for b in boxes:
            hit = None
            for o in out:
                if not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]):
                    hit = o
                    break
            if hit:
                hit[0] = min(hit[0], b[0]); hit[1] = min(hit[1], b[1])
                hit[2] = max(hit[2], b[2]); hit[3] = max(hit[3], b[3])
                merged = True
            else:
                out.append(b)
        boxes = out
    return boxes


def _clip_ring_box(ring, x0, y0, x1, y1):
    """Sutherland–Hodgman against an axis-aligned box. The box is convex, so
    the result is a single closed ring (possibly empty)."""
    def pass_(pts, inside, cross):
        out = []
        for i in range(len(pts)):
            a, b = pts[i - 1], pts[i]
            ia, ib = inside(a), inside(b)
            if ib:
                if not ia:
                    out.append(cross(a, b))
                out.append(b)
            elif ia:
                out.append(cross(a, b))
        return out

    def x_at(a, b, x):
        return (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))

    def y_at(a, b, y):
        return (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)

    p = ring
    for inside, cross in (
        (lambda q: q[0] >= x0, lambda a, b: x_at(a, b, x0)),
        (lambda q: q[0] <= x1, lambda a, b: x_at(a, b, x1)),
        (lambda q: q[1] >= y0, lambda a, b: y_at(a, b, y0)),
        (lambda q: q[1] <= y1, lambda a, b: y_at(a, b, y1)),
    ):
        if not p:
            return []
        p = pass_(p, inside, cross)
    return p


def load_basemap_detail(boxes, tol=0.002, verbose=True):
    """1:10m coastlines clipped to the data's neighbourhood.

    Returns {"f": fill rings, "s": stroke polylines} or None. Fills include the
    straight edges the clip introduces (they must, to stay closed for filling);
    strokes are rebuilt from points strictly inside the box so those synthetic
    edges are never drawn as coastline.
    """
    path = os.path.join(ASSETS, "ne_10m_countries.geojson")
    if not os.path.exists(path):
        if verbose:
            print("  ! no 1:10m basemap ({}); zoomed-in coastlines stay coarse.\n"
                  "    Run ./fetch-assets.sh to add it.".format(path),
                  file=sys.stderr)
        return None
    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in boxes)
    for cap, mult in ((30000, 4.0), (12000, 2.0)):
        if area > cap:
            tol *= mult
            if verbose:
                print("      detail region is large ({:.0f} sq deg); "
                      "coarsening detail to {:.4f} deg".format(area, tol))
            break

    with open(path, "r", encoding="utf-8") as f:
        fc = json.load(f)
    eps = 1e-4
    fills, strokes = [], []
    for feat in fc["features"]:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        polys = ([geom["coordinates"]] if gtype == "Polygon"
                 else geom["coordinates"] if gtype == "MultiPolygon" else [])
        for poly in polys:
            if not poly:
                continue
            ext = [(float(x), float(y)) for x, y in poly[0]]
            rx0 = min(p[0] for p in ext); rx1 = max(p[0] for p in ext)
            ry0 = min(p[1] for p in ext); ry1 = max(p[1] for p in ext)
            for bx0, by0, bx1, by1 in boxes:
                if rx1 < bx0 or rx0 > bx1 or ry1 < by0 or ry0 > by1:
                    continue
                clipped = _clip_ring_box(ext, bx0, by0, bx1, by1)
                if len(clipped) < 4:
                    continue
                simp = _simplify(clipped, tol)
                if len(simp) < 4:
                    continue
                xs = [p[0] for p in simp]; ys = [p[1] for p in simp]
                if (max(xs) - min(xs)) + (max(ys) - min(ys)) < 0.015:
                    continue
                flat = []
                for x, y in simp:
                    flat.append(round(x, 3)); flat.append(round(y, 3))
                fills.append(flat)
                run = []
                for x, y in simp + simp[:1]:      # close the loop for strokes
                    if (bx0 + eps < x < bx1 - eps) and (by0 + eps < y < by1 - eps):
                        run.append((x, y))
                    else:
                        if len(run) > 1:
                            strokes.append([round(v, 3) for p in run for v in p])
                        run = []
                if len(run) > 1:
                    strokes.append([round(v, 3) for p in run for v in p])
    if verbose:
        npts = sum(len(r) for r in fills) // 2
        print("      detail basemap: {} rings, {} coast lines, {} pts"
              .format(len(fills), len(strokes), npts))
    return {"f": fills, "s": strokes}


# ---------------------------------------------------------------- geonames

class CityIndex:
    def __init__(self, lang="zh"):
        self.cities = []  # (display_name, lat, lon, pop, cc)
        self.grid = defaultdict(list)
        path = os.path.join(ASSETS, "cities5000.txt")
        if not os.path.exists(path):
            die("City data missing: {}\nRun ./fetch-assets.sh first.".format(path))
        want_cjk = lang == "zh"
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                cols = line.rstrip("\n").split("\t")
                if len(cols) < 15:
                    continue
                name, alts = cols[1], cols[3]
                if cols[7] not in CITY_FEATURE_CODES:
                    continue
                try:
                    lat, lon = float(cols[4]), float(cols[5])
                    pop = int(cols[14] or 0)
                except ValueError:
                    continue
                disp = (self._cjk_name(alts) or name) if want_cjk else name
                idx = len(self.cities)
                self.cities.append((disp, lat, lon, pop, cols[8]))
                self.grid[(int(lat), int(lon))].append(idx)

    @staticmethod
    def _cjk_name(alts):
        """Pick the Han-bearing alias: prefer one that also has an extended form
        (成都 has 成都市, the nickname 天府 does not), then frequency, then length."""
        if not alts:
            return None
        cand, order = {}, []
        for alt in alts.split(","):
            alt = alt.strip()
            if 2 <= len(alt) <= 6 and CJK_RE.match(alt) and HAN_RE.search(alt):
                if alt not in cand:
                    cand[alt] = 0
                    order.append(alt)
                cand[alt] += 1
        if not cand:
            return None

        def has_ext(a):
            return any(b != a and b.startswith(a) for b in cand)

        return min(order,
                   key=lambda a: (-int(has_ext(a)), -cand[a], len(a), order.index(a)))

    def nearest(self, lat, lon, max_km=80.0):
        """Tiered: nearby large city > mid city > any town, so suburbs don't
        resolve to an obscure hamlet and boroughs fold into the parent city."""
        li, lo = int(lat), int(lon)
        cand = []
        for r in (1, 2):
            cand = []
            for i in range(li - r, li + r + 1):
                for j in range(lo - r, lo + r + 1):
                    cand.extend(self.grid.get((i, j), ()))
            if cand:
                break
        scored = []
        for idx in cand:
            _, clat, clon, pop, _ = self.cities[idx]
            d = haversine_km(lat, lon, clat, clon)
            if d <= max_km:
                scored.append((d, pop, idx))
        tier0 = [(pop, d, idx) for d, pop, idx in scored if d <= 25 and pop >= 1000000]
        if tier0:
            pop, d, idx = max(tier0)
            return idx, d
        for d_lim, p_lim in ((30, 200000), (60, 50000), (max_km, 0)):
            tier = [(d, idx) for d, pop, idx in scored if d <= d_lim and pop >= p_lim]
            if tier:
                d, idx = min(tier)
                return idx, d
        return None, None


def load_countries():
    names = {}
    path = os.path.join(ASSETS, "countryInfo.txt")
    if not os.path.exists(path):
        return names
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) > 4:
                names[cols[0]] = cols[4]
    return names


# ---------------------------------------------------------------- extraction

def die(msg, code=1):
    print("\n" + msg + "\n", file=sys.stderr)
    sys.exit(code)


def _clone_library_db(db_path, tmpdir):
    """Copy the library DB (plus its WAL sidecars) so a running Photos.app can't
    hand us a half-checkpointed read. On APFS `cp -c` clones copy-on-write, so
    this is near-instant and costs no extra disk."""
    dst = os.path.join(tmpdir, "Photos.sqlite")
    pairs = [(db_path, dst)]
    for sfx in ("-wal", "-shm"):
        if os.path.exists(db_path + sfx):
            pairs.append((db_path + sfx, dst + sfx))
    for src, out in pairs:
        try:
            subprocess.run(["cp", "-c", src, out], check=True,
                           capture_output=True, timeout=120)
        except Exception:
            shutil.copy2(src, out)
    return dst


def _cols(cur, table):
    try:
        return {r[1] for r in cur.execute(
            'PRAGMA table_info("{}")'.format(table.replace('"', ""))).fetchall()}
    except sqlite3.Error:
        return set()


def extract_photos(db_path, verbose=True):
    """-> (points, total, gps_rows); points = [(ts_utc, tz_offset, lat, lon)] sorted."""
    if not os.path.exists(db_path):
        die("Photos library not found:\n  {}\n\n"
            "Pass a different path with --db, e.g.\n"
            "  python3 build_trajectory.py --db "
            "'~/Pictures/My Library.photoslibrary/database/Photos.sqlite'"
            .format(db_path))

    tmpdir, con = None, None
    try:
        try:
            tmpdir = tempfile.mkdtemp(prefix="phototrails-")
            copy = _clone_library_db(db_path, tmpdir)
            con = sqlite3.connect(copy)          # our throwaway copy: safe to open rw
        except Exception as e:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
                tmpdir = None
            if verbose:
                print("  ! could not copy the library ({}); reading in place. "
                      "Quit Photos.app if results look stale.".format(e),
                      file=sys.stderr)
            uri = Path(db_path).as_uri() + "?mode=ro&immutable=1"
            con = sqlite3.connect(uri, uri=True)

        cur = con.cursor()
        asset = None
        for cand in ("ZASSET", "ZGENERICASSET"):
            if _cols(cur, cand):
                asset = cand
                break
        if asset is None:
            die("This does not look like a Photos library database\n  {}\n"
                "(no ZASSET / ZGENERICASSET table).\n\n"
                "If macOS denied access, grant your terminal Full Disk Access in\n"
                "System Settings > Privacy & Security > Full Disk Access."
                .format(db_path))

        ac = _cols(cur, asset)
        missing = {"ZLATITUDE", "ZLONGITUDE"} - ac
        if missing:
            die("Unsupported Photos schema: {} lacks {}.\n"
                "Please open an issue with your macOS version."
                .format(asset, ", ".join(sorted(missing))))

        trashed = "ZTRASHEDSTATE" if "ZTRASHEDSTATE" in ac else None
        where_live = "WHERE a.{} = 0".format(trashed) if trashed else ""
        date_expr = ("COALESCE(a.ZDATECREATED, a.ZADDEDDATE)"
                     if "ZADDEDDATE" in ac else "a.ZDATECREATED")
        if "ZDATECREATED" not in ac:
            die("Unsupported Photos schema: {} lacks ZDATECREATED.".format(asset))

        attr_cols = _cols(cur, "ZADDITIONALASSETATTRIBUTES")
        use_tz = "ZTIMEZONEOFFSET" in attr_cols and "ZADDITIONALATTRIBUTES" in ac
        tz_sel = "attr.ZTIMEZONEOFFSET" if use_tz else "NULL"
        tz_join = ("LEFT JOIN ZADDITIONALASSETATTRIBUTES attr "
                   "ON attr.Z_PK = a.ZADDITIONALATTRIBUTES") if use_tz else ""

        total = cur.execute(
            "SELECT count(*) FROM {} a {}".format(asset, where_live)).fetchone()[0]
        rows = cur.execute(
            """
            SELECT a.ZLATITUDE, a.ZLONGITUDE, {date}, {tz}
            FROM {asset} a {join}
            {where} {and_} a.ZLATITUDE IS NOT NULL AND a.ZLONGITUDE IS NOT NULL
              AND a.ZLATITUDE BETWEEN -85 AND 85
              AND a.ZLONGITUDE BETWEEN -180 AND 180
              AND NOT (a.ZLATITUDE = 0 AND a.ZLONGITUDE = 0)
            """.format(date=date_expr, tz=tz_sel, asset=asset, join=tz_join,
                       where=where_live or "WHERE 1=1",
                       and_="AND")
        ).fetchall()
    except sqlite3.DatabaseError as e:
        die("Could not read the Photos database:\n  {}\n\n{}\n\n"
            "Most often this means macOS denied access. Grant your terminal\n"
            "Full Disk Access in System Settings > Privacy & Security."
            .format(db_path, e))
    finally:
        if con is not None:
            con.close()
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)

    now_ts = datetime.now(timezone.utc).timestamp() + 86400 * 2
    pts = []
    for lat, lon, ts, off in rows:
        if ts is None:
            continue
        t = APPLE_EPOCH + float(ts)
        if t < 946684800 or t > now_ts:  # pre-2000 timestamps are dirty EXIF
            continue
        if off is not None and not (-50400 <= off <= 50400):
            off = None
        pts.append((t, off, float(lat), float(lon)))
    pts.sort(key=lambda p: p[0])
    # Assets without a recorded zone borrow one from the nearest asset in time
    # that has it, rather than inheriting whatever the previous photo said no
    # matter how long ago that was.
    known = sorted((t, o) for t, o, _la, _lo in pts if o is not None)
    out = []
    for t, off, lat, lon in pts:
        if off is None:
            off = borrow_zone(t, known)
            if off is None:
                off = zone_from_longitude(lon)
        out.append((t, off, lat, lon))
    return out, total, len(rows)


# ---------------------------------------------------------------- exif

# A deliberately small EXIF reader. Enough to answer "where and when", nothing
# more, so the project keeps its no-dependencies promise on every platform.

IMAGE_EXTS = {".jpg", ".jpeg", ".jpe", ".heic", ".heif", ".tif", ".tiff",
              ".dng", ".png", ".webp", ".avif"}
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8,
              11: 4, 12: 8}
GPS_IFD_TAG = 0x8825
EXIF_IFD_TAG = 0x8769


class _Tiff:
    """Minimal TIFF/EXIF directory reader over an in-memory buffer."""

    def __init__(self, buf):
        self.b = buf
        if len(buf) < 8:
            raise ValueError("short TIFF header")
        bo = buf[:2]
        if bo == b"II":
            self.e = "<"
        elif bo == b"MM":
            self.e = ">"
        else:
            raise ValueError("bad byte order")
        if struct.unpack(self.e + "H", buf[2:4])[0] != 42:
            raise ValueError("bad magic")
        self.ifd0 = struct.unpack(self.e + "I", buf[4:8])[0]

    def entries(self, off):
        """{tag: (type, count, value_offset_or_inline)} for one IFD."""
        b, e = self.b, self.e
        if off <= 0 or off + 2 > len(b):
            return {}
        n = struct.unpack(e + "H", b[off:off + 2])[0]
        if n > 4096:                       # implausible; treat as corrupt
            return {}
        out = {}
        for i in range(n):
            p = off + 2 + i * 12
            if p + 12 > len(b):
                break
            tag, typ, cnt = struct.unpack(e + "HHI", b[p:p + 8])
            out[tag] = (typ, cnt, p + 8)
        return out

    def value(self, ent):
        typ, cnt, vp = ent
        b, e = self.b, self.e
        size = _TYPE_SIZE.get(typ, 0) * cnt
        if size == 0 or cnt > 100000:
            return None
        if size > 4:
            off = struct.unpack(e + "I", b[vp:vp + 4])[0]
            if off + size > len(b):
                return None
            raw = b[off:off + size]
        else:
            raw = b[vp:vp + size]
        if typ == 2:                                   # ASCII
            return raw.split(b"\0", 1)[0].decode("ascii", "replace")
        if typ in (1, 6, 7):
            return list(raw)
        fmt = {3: "H", 4: "I", 8: "h", 9: "i", 11: "f", 12: "d"}.get(typ)
        if fmt:
            return list(struct.unpack(e + fmt * cnt, raw))
        if typ in (5, 10):                             # (S)RATIONAL
            f = "II" if typ == 5 else "ii"
            nums = struct.unpack(e + f * cnt, raw)
            return [(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
        return None

    def get(self, ifd_off, tag):
        ents = self.entries(ifd_off)
        return self.value(ents[tag]) if tag in ents else None

    def sub_ifd(self, tag):
        v = self.get(self.ifd0, tag)
        return v[0] if isinstance(v, list) and v else None


def _dms(vals, ref):
    """[(d,d),(m,m),(s,s)] + 'N'/'S'/'E'/'W' -> signed degrees."""
    if not vals or len(vals) < 3:
        return None
    parts = []
    for num, den in vals[:3]:
        if den == 0:
            return None
        parts.append(num / den)
    deg = parts[0] + parts[1] / 60.0 + parts[2] / 3600.0
    if ref and ref.upper().startswith(("S", "W")):
        deg = -deg
    return deg


def _parse_exif_tiff(buf):
    """-> (lat, lon, ts_utc, tz_offset) or None."""
    t = _Tiff(buf)
    gps_off = t.sub_ifd(GPS_IFD_TAG)
    if not gps_off:
        return None
    g = t.entries(gps_off)

    def gv(tag):
        return t.value(g[tag]) if tag in g else None

    lat = _dms(gv(0x0002), gv(0x0001) or "")
    lon = _dms(gv(0x0004), gv(0x0003) or "")
    if lat is None or lon is None:
        return None
    if not (-85 <= lat <= 85) or not (-180 <= lon <= 180):
        return None
    if lat == 0 and lon == 0:
        return None

    # Local wall-clock time, preferred over anything else for day bucketing.
    exif_off = t.sub_ifd(EXIF_IFD_TAG)
    local_str = None
    tz_str = None
    if exif_off:
        ex = t.entries(exif_off)
        for tag in (0x9003, 0x9004):                   # DateTimeOriginal, Digitized
            if tag in ex:
                local_str = t.value(ex[tag])
                if local_str:
                    break
        for tag in (0x9011, 0x9010):                   # OffsetTimeOriginal, OffsetTime
            if tag in ex:
                tz_str = t.value(ex[tag])
                if tz_str:
                    break
    if not local_str:
        local_str = t.get(t.ifd0, 0x0132)              # DateTime

    local_dt = None
    if local_str:
        s = local_str.strip().replace("-", ":", 2)
        try:
            local_dt = datetime.strptime(s[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            local_dt = None

    # GPS timestamps are UTC, which lets us derive the true offset.
    gps_utc = None
    ds, ts = gv(0x001D), gv(0x0007)
    if ds and ts and len(ts) >= 3:
        try:
            hh, mm, ss = (v[0] / v[1] if v[1] else 0 for v in ts[:3])
            d = datetime.strptime(ds.strip()[:10], "%Y:%m:%d")
            gps_utc = d.replace(tzinfo=timezone.utc).timestamp() + \
                hh * 3600 + mm * 60 + ss
        except (ValueError, ZeroDivisionError):
            gps_utc = None

    off = None
    if tz_str and len(tz_str) >= 6 and tz_str[0] in "+-":
        try:
            sign = -1 if tz_str[0] == "-" else 1
            off = sign * (int(tz_str[1:3]) * 3600 + int(tz_str[4:6]) * 60)
        except ValueError:
            off = None
    if off is None and local_dt is not None and gps_utc is not None:
        naive = local_dt.replace(tzinfo=timezone.utc).timestamp()
        off = int(round((naive - gps_utc) / 900.0)) * 900
        if abs(off) > 50400:
            off = None
    local_ts = (local_dt.replace(tzinfo=timezone.utc).timestamp()
                if local_dt is not None else None)
    if local_ts is None and gps_utc is None:
        return None                                    # undateable; skip it
    # `off` stays None when the file said nothing about its zone, so the caller
    # can look at neighbouring photos before falling back to a guess.
    return lat, lon, local_ts, gps_utc, off


def zone_from_longitude(lon):
    return int(round(lon / 15.0)) * 3600


def resolve_time(lat, lon, local_ts, gps_utc, off):
    """-> (utc timestamp, zone offset), guessing the zone only as a last resort."""
    if off is None:
        off = zone_from_longitude(lon)
    if local_ts is not None:
        return local_ts - off, off
    return gps_utc, off


def borrow_zone(want_ts, known, max_gap_s=172800):
    """The zone from the nearest photo in time that recorded one, if it is close
    enough to plausibly be the same trip. `known` is sorted [(ts, offset)]."""
    if not known:
        return None
    i = bisect.bisect_left(known, (want_ts, -(1 << 62)))
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(known):
            gap = abs(known[j][0] - want_ts)
            if gap <= max_gap_s and (best is None or gap < best[0]):
                best = (gap, known[j][1])
    return best[1] if best else None


def _exif_from_jpeg(f):
    f.seek(2)
    for _ in range(64):
        if f.read(1) != b"\xff":
            return None                                # desynchronised
        m = f.read(1)
        while m == b"\xff":                            # 0xFF fill bytes are legal
            m = f.read(1)
        if not m:
            return None
        marker = m[0]
        if marker in (0xD8, 0xD9, 0xDA):               # SOI / EOI / start of scan
            return None
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:   # standalone, no length
            continue
        raw = f.read(2)
        if len(raw) < 2:
            return None
        size = struct.unpack(">H", raw)[0]
        if size < 2:
            return None
        payload = f.read(size - 2)
        if marker == 0xE1 and payload[:6] == b"Exif\0\0":
            return payload[6:]
        if len(payload) < size - 2:
            return None
    return None


def _exif_from_png(f):
    f.seek(8)
    for _ in range(64):
        head = f.read(8)
        if len(head) < 8:
            return None
        size = struct.unpack(">I", head[:4])[0]
        ctype = head[4:8]
        if ctype == b"eXIf":
            return f.read(size)
        if ctype == b"IDAT":
            return None
        f.seek(size + 4, 1)                            # payload + CRC
    return None


def _exif_from_webp(f):
    f.seek(12)
    for _ in range(64):
        head = f.read(8)
        if len(head) < 8:
            return None
        ctype, size = head[:4], struct.unpack("<I", head[4:8])[0]
        if ctype == b"EXIF":
            blob = f.read(size)
            return blob[6:] if blob[:6] == b"Exif\0\0" else blob
        f.seek(size + (size & 1), 1)
    return None


def _iso_boxes(f, end, depth=0):
    """Yield (type, payload_start, payload_end) for ISO-BMFF boxes."""
    while f.tell() + 8 <= end and depth < 6:
        start = f.tell()
        head = f.read(8)
        if len(head) < 8:
            return
        size = struct.unpack(">I", head[:4])[0]
        btype = head[4:8]
        body = start + 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack(">Q", ext)[0]
            body = start + 16
        elif size == 0:
            size = end - start
        if size < 8:
            return
        stop = min(start + size, end)
        yield btype, body, stop
        f.seek(stop)


def _exif_from_heic(f, fsize):
    """Locate the 'Exif' item through meta/iinf + iloc, then read it."""
    f.seek(0)
    meta = None
    for btype, body, stop in _iso_boxes(f, fsize):
        if btype == b"meta":
            meta = (body + 4, stop)                    # skip version/flags
            break
    if not meta:
        return None
    exif_item, iloc = None, None
    f.seek(meta[0])
    for btype, body, stop in _iso_boxes(f, meta[1], depth=1):
        if btype == b"iinf":
            exif_item = _heic_exif_item(f, body, stop)
        elif btype == b"iloc":
            iloc = (body, stop)
    if exif_item is None or iloc is None:
        return None
    loc = _heic_iloc(f, iloc[0], iloc[1], exif_item)
    if not loc:
        return None
    off, length = loc
    if off + length > fsize or length <= 4:
        return None
    f.seek(off)
    skip = struct.unpack(">I", f.read(4))[0]
    f.seek(off + 4 + skip)
    blob = f.read(max(0, length - 4 - skip))
    return blob[6:] if blob[:6] == b"Exif\0\0" else blob


def _heic_exif_item(f, body, stop):
    f.seek(body)
    ver = f.read(4)
    if len(ver) < 4:
        return None
    version = ver[0]
    cnt_size = 4 if version >= 1 else 2
    raw = f.read(cnt_size)
    if len(raw) < cnt_size:
        return None
    for btype, ibody, istop in _iso_boxes(f, stop, depth=2):
        if btype != b"infe":
            continue
        f.seek(ibody)
        head = f.read(4)
        if len(head) < 4:
            continue
        iver = head[0]
        if iver < 2:
            continue
        idw = 2 if iver == 2 else 4
        raw = f.read(idw + 2 + 4)
        if len(raw) < idw + 6:
            continue
        item_id = int.from_bytes(raw[:idw], "big")
        if raw[idw + 2:idw + 6] == b"Exif":
            return item_id
    return None


def _heic_iloc(f, body, stop, want_id):
    f.seek(body)
    head = f.read(4)
    if len(head) < 4:
        return None
    version = head[0]
    b = f.read(max(0, stop - f.tell()))
    if len(b) < 2:
        return None
    offset_size, length_size = b[0] >> 4, b[0] & 15
    base_size, index_size = b[1] >> 4, (b[1] & 15) if version in (1, 2) else 0
    p = 2
    if version < 2:
        if p + 2 > len(b):
            return None
        count = int.from_bytes(b[p:p + 2], "big"); p += 2
        id_size = 2
    else:
        if p + 4 > len(b):
            return None
        count = int.from_bytes(b[p:p + 4], "big"); p += 4
        id_size = 4
    for _ in range(min(count, 4096)):
        if p + id_size > len(b):
            return None
        item_id = int.from_bytes(b[p:p + id_size], "big"); p += id_size
        if version in (1, 2):
            p += 2                                     # construction method
        p += 2                                         # data reference index
        if p + base_size + 2 > len(b):
            return None
        base = int.from_bytes(b[p:p + base_size], "big") if base_size else 0
        p += base_size
        ext_count = int.from_bytes(b[p:p + 2], "big"); p += 2
        for _e in range(min(ext_count, 256)):
            p += index_size
            if p + offset_size + length_size > len(b):
                return None
            off = int.from_bytes(b[p:p + offset_size], "big") if offset_size else 0
            p += offset_size
            ln = int.from_bytes(b[p:p + length_size], "big") if length_size else 0
            p += length_size
            if item_id == want_id:
                return base + off, ln
    return None


def read_photo_raw(path):
    """-> (lat, lon, local_ts, gps_utc, offset_or_None) or None. Never raises."""
    try:
        with open(path, "rb") as f:
            sig = f.read(12)
            f.seek(0)
            blob = None
            if sig[:2] == b"\xff\xd8":
                blob = _exif_from_jpeg(f)
            elif sig[:8] == b"\x89PNG\r\n\x1a\n":
                blob = _exif_from_png(f)
            elif sig[:4] == b"RIFF" and sig[8:12] == b"WEBP":
                blob = _exif_from_webp(f)
            elif sig[4:8] == b"ftyp":
                blob = _exif_from_heic(f, os.path.getsize(path))
            elif sig[:2] in (b"II", b"MM"):
                f.seek(0)
                blob = f.read(min(os.path.getsize(path), 8 << 20))
            if not blob:
                return None
            return _parse_exif_tiff(blob)
    except (OSError, ValueError, struct.error, IndexError, KeyError,
            OverflowError, ZeroDivisionError):
        return None


def read_photo_location(path):
    """-> (ts_utc, tz_offset, lat, lon) for one file on its own, or None."""
    got = read_photo_raw(path)
    if not got:
        return None
    lat, lon, local_ts, gps_utc, off = got
    ts, off = resolve_time(lat, lon, local_ts, gps_utc, off)
    return (ts, off, lat, lon)


def extract_dir(root, verbose=True):
    """Walk a directory of photos and read GPS out of their EXIF."""
    root = os.path.expanduser(root)
    if not os.path.isdir(root):
        die("Not a directory:\n  {}".format(root))
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if os.path.splitext(name)[1].lower() in IMAGE_EXTS:
                files.append(os.path.join(dirpath, name))
    if not files:
        die("No images found under\n  {}\n\nLooked for: {}"
            .format(root, " ".join(sorted(IMAGE_EXTS))))
    if verbose:
        print("      {} image files; reading EXIF ...".format(len(files)),
              flush=True)

    raw, done = [], 0
    with futures.ThreadPoolExecutor(max_workers=8) as pool:
        for got in pool.map(read_photo_raw, files, chunksize=32):
            done += 1
            if got:
                raw.append(got)
            if verbose and done % 2000 == 0:
                print("      {}/{} ...".format(done, len(files)), flush=True)

    # Cameras write the zone inconsistently, and a photo that has to fall back
    # to a longitude guess can land on the wrong local day near a boundary.
    # Sort provisionally, then let each guesser borrow from the nearest photo
    # in the same batch that actually recorded a zone.
    raw.sort(key=lambda r: resolve_time(*r)[0])
    known = sorted((resolve_time(*r)[0], r[4]) for r in raw if r[4] is not None)
    pts = []
    for lat, lon, local_ts, gps_utc, off in raw:
        if off is None:
            off = borrow_zone(resolve_time(lat, lon, local_ts, gps_utc, None)[0],
                              known)
        ts, off = resolve_time(lat, lon, local_ts, gps_utc, off)
        pts.append((ts, off, lat, lon))
    pts.sort(key=lambda p: p[0])
    return pts, len(files), len(pts)


def extract_takeout(root, verbose=True):
    """Google Photos Takeout: each photo ships a .json sidecar that already
    carries the coordinates and capture time, so no image parsing is needed."""
    root = os.path.expanduser(root)
    if not os.path.isdir(root):
        die("Not a directory:\n  {}".format(root))
    sidecars = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.endswith(".json"):
                sidecars.append(os.path.join(dirpath, name))
    if not sidecars:
        die("No Takeout .json sidecars found under\n  {}\n\n"
            "Point --takeout at the folder Google Photos exported, the one\n"
            "containing 'Takeout/Google Photos/...'.".format(root))
    if verbose:
        print("      {} sidecar files ...".format(len(sidecars)), flush=True)

    pts, total = [], 0
    for path in sidecars:
        try:
            with open(path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        taken = meta.get("photoTakenTime") or meta.get("creationTime") or {}
        if not isinstance(taken, dict):
            continue
        total += 1
        geo = meta.get("geoData") or meta.get("geoDataExif") or {}
        try:
            ts = float(taken.get("timestamp"))
            lat = float(geo.get("latitude"))
            lon = float(geo.get("longitude"))
        except (TypeError, ValueError):
            continue
        if (lat == 0 and lon == 0) or not (-85 <= lat <= 85) or not (-180 <= lon <= 180):
            continue
        pts.append((ts, int(round(lon / 15.0)) * 3600, lat, lon))
    pts.sort(key=lambda p: p[0])
    return pts, total, len(pts)


# ---------------------------------------------------------------- demo data

def demo_points():
    """A wholly fictional traveller: Lisbon, then Berlin, wandering Europe with
    one trip further afield. Used for screenshots, CI and UI work."""
    rng = random.Random(7)

    def spray(lat, lon, d0, ndays, p_day, jitter, tz, nmin=1, nmax=7):
        res = []
        for k in range(ndays):
            if rng.random() > p_day:
                continue
            day = d0 + timedelta(days=k)
            for _ in range(rng.randint(nmin, nmax)):
                ts = datetime(day.year, day.month, day.day, rng.randint(8, 21),
                              rng.randint(0, 59), tzinfo=timezone.utc).timestamp() - tz
                res.append((ts, tz, lat + rng.gauss(0, jitter),
                            lon + rng.gauss(0, jitter)))
        return res

    pts = []
    pts += spray(38.72, -9.14, date(2019, 2, 4), 1230, 0.36, 0.03, 0)      # Lisbon
    pts += spray(52.52, 13.40, date(2022, 7, 11), 1450, 0.41, 0.025, 3600)  # Berlin
    trips = [
        (41.15, -8.61, date(2019, 6, 14), 4, 0),       # Porto
        (37.02, -7.93, date(2019, 9, 6), 5, 0),        # Faro
        (40.42, -3.70, date(2020, 2, 20), 5, 3600),    # Madrid
        (41.39, 2.17, date(2020, 2, 25), 4, 3600),     # Barcelona (leg two)
        (48.86, 2.35, date(2021, 5, 12), 6, 3600),     # Paris
        (52.37, 4.90, date(2021, 10, 1), 4, 3600),     # Amsterdam
        (64.15, -21.94, date(2022, 3, 18), 6, 0),      # Reykjavik
        (50.08, 14.44, date(2023, 4, 21), 4, 3600),    # Prague
        (48.21, 16.37, date(2023, 4, 25), 3, 3600),    # Vienna (leg two)
        (55.68, 12.57, date(2023, 9, 8), 4, 3600),     # Copenhagen
        (45.44, 12.32, date(2024, 5, 16), 5, 3600),    # Venice
        (35.68, 139.77, date(2024, 10, 3), 6, 32400),  # Tokyo
        (35.01, 135.77, date(2024, 10, 9), 4, 32400),  # Kyoto (leg two)
        (41.01, 28.98, date(2025, 4, 11), 5, 10800),   # Istanbul
        (31.63, -7.99, date(2025, 11, 7), 6, 3600),    # Marrakesh
        (40.71, -74.01, date(2026, 3, 5), 7, -18000),  # New York
        (59.33, 18.07, date(2026, 6, 18), 4, 7200),    # Stockholm
    ]
    for lat, lon, d0, nd, tz in trips:
        pts += spray(lat, lon, d0, nd, 1.0, 0.02, tz, 4, 18)
    pts.sort(key=lambda p: p[0])
    return pts, len(pts) + 400, len(pts)


# ---------------------------------------------------------------- analysis

def analyze(points, city_index, country_names, lang="zh",
            resident_min_days=45, away_km=60.0, gap_days=3, seg_km=8.0,
            place_km=8.0, exclude=None):
    # --- GPS despiking: a point implying >1100 km/h that immediately doubles
    #     back is dirty EXIF, not travel ---
    if len(points) >= 3:
        clean = [points[0]]
        for i in range(1, len(points) - 1):
            t0, _, la0, lo0 = clean[-1]
            t1, _, la1, lo1 = points[i]
            _, _, la2, lo2 = points[i + 1]
            dt_h = max(t1 - t0, 60.0) / 3600.0
            d01 = haversine_km(la0, lo0, la1, lo1)
            d02 = haversine_km(la0, lo0, la2, lo2)
            if d01 / dt_h > 1100 and d02 < d01 * 0.25:
                continue
            clean.append(points[i])
        clean.append(points[-1])
        points = clean

    by_day = defaultdict(list)
    for t, off, lat, lon in points:
        d = datetime.fromtimestamp(t + off, tz=timezone.utc).date()
        by_day[d].append((t, lat, lon))
    if not by_day:
        die("No geotagged photos found. Nothing to map.\n"
            "If your library is large, check that location data is enabled "
            "for the camera that took them.")

    day_list = sorted(by_day.keys())
    day_idx = {d: i for i, d in enumerate(day_list)}
    # Dust cell: [count, first-seen day index] — playback lights cells by first sighting.
    dust = {}
    for d, pl in by_day.items():
        di = day_idx[d]
        for _, lat, lon in pl:
            key = (round(lon, 3), round(lat, 3))
            cur = dust.get(key)
            if cur is None:
                dust[key] = [1, di]
            else:
                cur[0] += 1
                if di < cur[1]:
                    cur[1] = di

    # --- Within-day stay segments: a photo more than seg_km from the running
    #     centroid opens a new segment; the busiest segment represents the day ---
    days = []
    for d in day_list:
        pl = sorted(by_day[d])
        segs = []
        for t, lat, lon in pl:
            s = segs[-1] if segs else None
            if s is not None and haversine_km(s["lat"], s["lon"], lat, lon) <= seg_km:
                k = s["n"]
                s["lat"] = (s["lat"] * k + lat) / (k + 1)
                s["lon"] = (s["lon"] * k + lon) / (k + 1)
                s["n"] += 1
                s["t1"] = t
            else:
                segs.append({"lat": lat, "lon": lon, "n": 1, "t0": t, "t1": t})
        main = max(segs, key=lambda s: s["n"])
        days.append({"d": d, "lat": main["lat"], "lon": main["lon"],
                     "n": len(pl), "segs": segs})

    # --- Home clustering: days within place_km of each other are one place ---
    clusters = []
    for idxs in cluster_by_distance([(d["lat"], d["lon"]) for d in days], place_km):
        ndays = len(idxs)
        dts = [days[i]["d"] for i in idxs]
        clusters.append({
            "lat": sum(days[i]["lat"] for i in idxs) / ndays,
            "lon": mean_longitude([days[i]["lon"] for i in idxs]),
            "days": ndays, "photos": sum(days[i]["n"] for i in idxs),
            "first": min(dts), "last": max(dts), "idxs": idxs,
        })
    clusters.sort(key=lambda c: -c["days"])
    residents = [c for c in clusters if c["days"] >= resident_min_days]
    if not residents and clusters:
        residents = [clusters[0]]

    # Home is time-dependent: after a move, distances are measured from the new one.
    res_dates = [sorted(days[i]["d"] for i in r["idxs"]) for r in residents]

    def home_at(day_date):
        if not residents:
            return None
        best_i, best_key = 0, None
        for ri, r in enumerate(residents):
            ds = res_dates[ri]
            lo = bisect.bisect_left(ds, day_date - timedelta(days=120))
            hi = bisect.bisect_right(ds, day_date + timedelta(days=120))
            if r["first"] <= day_date <= r["last"]:
                gap = 0
            else:
                gap = min(abs((day_date - r["first"]).days),
                          abs((day_date - r["last"]).days))
            key = (-(hi - lo), gap)
            if best_key is None or key < best_key:
                best_i, best_key = ri, key
        return residents[best_i]

    city_ids = {}  # global city index -> local index

    def cid(lat, lon, max_km=80.0):
        gi, _ = city_index.nearest(lat, lon, max_km)
        if gi is None:
            return -1
        if gi not in city_ids:
            city_ids[gi] = len(city_ids)
        return city_ids[gi]

    for c in clusters[:60]:
        c["city"] = cid(c["lat"], c["lon"])
    for day in days:
        day["city"] = cid(day["lat"], day["lon"])

    # --- Away days, judged per stay segment (a real stay = 2+ photos or 30+ min) ---
    for i, day in enumerate(days):
        day["awaysegs"] = []
        for s in day["segs"]:
            if s["n"] < 2 and (s["t1"] - s["t0"]) <= 1800:
                continue
            dmin = min((haversine_km(s["lat"], s["lon"], r["lat"], r["lon"])
                        for r in residents), default=1e9)
            if dmin > away_km:
                day["awaysegs"].append(s)
        day["away"] = 1 if day["awaysegs"] else 0
    trips = []
    cur = None
    prev_d = None
    for i, day in enumerate(days):
        if day["away"]:
            if cur is not None and (day["d"] - prev_d).days > gap_days + 1:
                trips.append(cur)
                cur = None
            if cur is None:
                cur = []
            cur.append(i)
            prev_d = day["d"]
        else:
            if cur is not None:
                trips.append(cur)
                cur = None
    if cur is not None:
        trips.append(cur)
    trips = [t for t in trips if sum(days[i]["n"] for i in t) >= 3]

    # Eras = home bases ordered by first appearance; drives the colour scheme.
    eras = sorted(residents, key=lambda r: r["first"])

    def era_of(r):
        for ei, e in enumerate(eras):
            if e is r:
                return ei
        return 0

    exclude = exclude or set()
    trip_objs = []
    for t in trips:
        pl = [days[i] for i in t]
        segs = [(i, s) for i in t for s in days[i]["awaysegs"]]
        if not segs:
            continue
        s_iso = pl[0]["d"].isoformat()
        if s_iso in exclude:
            for i in t:
                days[i]["away"] = 0
            continue
        cities_seq = []
        for _, s in segs:
            c = cid(s["lat"], s["lon"])
            if c >= 0 and (not cities_seq or cities_seq[-1] != c):
                cities_seq.append(c)
        lats = [s["lat"] for _, s in segs]
        lon0, lon1 = lon_extent([s["lon"] for _, s in segs])
        h = home_at(pl[0]["d"])
        far = max(
            (haversine_km(s["lat"], s["lon"], h["lat"], h["lon"]) for _, s in segs),
            default=0,
        ) if h else 0
        km = 0.0
        if h:
            km += haversine_km(h["lat"], h["lon"], segs[0][1]["lat"], segs[0][1]["lon"])
            km += haversine_km(segs[-1][1]["lat"], segs[-1][1]["lon"], h["lat"], h["lon"])
        for (_, a), (_, b) in zip(segs, segs[1:]):
            km += haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        np_t = sum(d["n"] for d in pl)
        # Suspected location noise: a lone day, few photos, implausibly far.
        sus = 1 if ((len(pl) == 1 and np_t <= 4) or (far > 2000 and np_t <= 5)) else 0
        trip_objs.append({
            "s": s_iso, "e": pl[-1]["d"].isoformat(),
            "nd": len(pl), "np": np_t,
            "cities": cities_seq,
            "path": [[round(s["lat"], 4), round(s["lon"], 4), i] for i, s in segs],
            "far": round(far), "km": round(km),
            "h": [round(h["lat"], 4), round(h["lon"], 4)] if h else None,
            "era": era_of(h) if h else 0, "sus": sus,
            # lon1 may exceed 180 so that lon1 - lon0 is the true width even
            # when the trip straddles the antimeridian.
            "bbox": [lon0, min(lats), lon1, max(lats)],
        })
    trip_objs.sort(key=lambda t: t["s"], reverse=True)
    day_trip = {}
    for ti, t in enumerate(trip_objs):
        for _la, _lo, di in t["path"]:
            day_trip[di] = ti

    # --- Timeline; away blocks carry an era colour code (2 + era) ---
    years = {}
    for i, day in enumerate(days):
        y = day["d"].year
        if y not in years:
            years[y] = [0] * 366
        if day["away"]:
            code = 2 + min(era_of(home_at(day["d"])), 5)
        else:
            code = 1
        years[y][day["d"].timetuple().tm_yday - 1] = code
    timeline = [{"y": y, "v": "".join(map(str, v))} for y, v in sorted(years.items())]

    places = []
    for c in clusters[:12]:
        is_home = any(c is r for r in residents)
        places.append({
            "city": c.get("city", -1), "lat": round(c["lat"], 4), "lon": round(c["lon"], 4),
            "days": c["days"], "np": c["photos"],
            "s": c["first"].isoformat(), "e": c["last"].isoformat(),
            "home": 1 if is_home else 0,
            "era": era_of(c) if is_home else -1,
        })

    ccs = set()
    city_days = defaultdict(int)
    for day in days:
        if day["city"] >= 0:
            city_days[day["city"]] += 1
    raw_ccs = set()
    local_cities = [None] * len(city_ids)
    for gi, li in city_ids.items():
        name, lat, lon, pop, cc = city_index.cities[gi]
        local_cities[li] = [name, round(lat, 4), round(lon, 4), pop, cc,
                            city_days.get(li, 0)]
        raw_ccs.add(cc)
        ccs.add(CC_MERGE.get(cc, cc))
    far_km, far_city = 0, -1
    for day in days:
        h = home_at(day["d"])
        if h is None:
            break
        d = haversine_km(day["lat"], day["lon"], h["lat"], h["lon"])
        if d > far_km:
            far_km, far_city = d, day["city"]
    total_km = sum(t["km"] for t in trip_objs)

    stats = {
        "gps": sum(d["n"] for d in days),
        "ndays": len(days),
        "cities": len(city_days),
        "countries": len(ccs),
        "trips": len(trip_objs),
        "far": round(far_km), "farCity": far_city,
        "km": round(total_km),
        "first": days[0]["d"].isoformat() if days else "",
        "last": days[-1]["d"].isoformat() if days else "",
    }
    days_out = [
        [d["d"].isoformat(), round(d["lat"], 4), round(d["lon"], 4), d["n"],
         d["city"], d["away"], day_trip.get(i, -1)]
        for i, d in enumerate(days)
    ]
    # Sorted by longitude so the renderer can binary-search the visible span.
    dust_out = sorted(([x, y, c, b] for (x, y), (c, b) in dust.items()),
                      key=lambda r: r[0])
    if lang == "zh":
        country_name_map = {cc: CC_ZH.get(cc) or country_names.get(cc, cc)
                            for cc in raw_ccs}
    else:
        country_name_map = {cc: country_names.get(cc, cc) for cc in raw_ccs}
    return {
        "stats": stats, "days": days_out, "dust": dust_out,
        "places": places, "trips": trip_objs, "timeline": timeline,
        "cities": local_cities, "countries": country_name_map,
        "awayKm": away_km,
    }


# ---------------------------------------------------------------- build

FONT_FILES = [
    ("Fraunces", 600, "fraunces-600.woff2"),
    ("Space Mono", 400, "spacemono-400.woff2"),
    ("Space Mono", 700, "spacemono-700.woff2"),
]


def build_font_css():
    """Inline the OFL fonts as data URIs at build time so the page needs no network."""
    css = []
    for fam, weight, fname in FONT_FILES:
        path = os.path.join(ASSETS, "fonts", fname)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        css.append(
            "@font-face{{font-family:'{}';font-style:normal;font-weight:{};"
            "src:url(data:font/woff2;base64,{}) format('woff2');"
            "font-display:swap}}".format(fam, weight, b64)
        )
    return "\n".join(css)


def json_for_script(obj):
    """JSON that is safe to paste inside a <script> block: no literal `</script>`,
    no raw HTML delimiters, no U+2028/2029 (illegal in JS string literals)."""
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (s.replace("<", "\\u003c").replace(">", "\\u003e")
             .replace("&", "\\u0026")
             .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def main():
    ap = argparse.ArgumentParser(
        description="Build a self-contained travel-history page from your photo library.")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--demo", action="store_true",
                     help="use built-in synthetic data instead of real photos")
    src.add_argument("--dir", metavar="PATH",
                     help="read EXIF from a folder of photos (any platform)")
    src.add_argument("--takeout", metavar="PATH",
                     help="read a Google Photos Takeout export (any platform)")
    ap.add_argument("--db", default=DEFAULT_DB,
                    help="path to macOS Photos.sqlite (the default source)")
    ap.add_argument("--out", default="", help="output HTML path")
    ap.add_argument("--lang", choices=sorted(I18N), default="zh", help="UI language")
    ap.add_argument("--resident-days", type=int, default=45,
                    help="days at a place before it counts as a home base")
    ap.add_argument("--away-km", type=float, default=60,
                    help="distance from home that counts as travelling")
    ap.add_argument("--seg-km", type=float, default=8,
                    help="jump within a day that starts a new stay segment")
    ap.add_argument("--place-km", type=float, default=8,
                    help="how close two days must be to count as the same place")
    ap.add_argument("--exclude", default="",
                    help="comma-separated trip start dates (YYYY-MM-DD) to drop as noise")
    args = ap.parse_args()

    tpl_path = os.path.join(BASE, "template.html")
    if not os.path.exists(tpl_path):
        die("template.html not found next to build_trajectory.py")

    print("[1/4] basemap ...", flush=True)
    basemap = load_basemap()
    print("[2/4] place names ...", flush=True)
    ci = CityIndex(lang=args.lang)
    cn = load_countries()

    suffix, default_name = "", "trajectory.html"
    if args.demo:
        print("[3/4] synthesising demo data ...", flush=True)
        points, total, gps = demo_points()
        default_name, suffix = "demo_trajectory.html", " · DEMO"
    elif args.dir:
        print("[3/4] scanning {} ...".format(args.dir), flush=True)
        points, total, gps = extract_dir(args.dir)
    elif args.takeout:
        print("[3/4] reading Takeout export ...", flush=True)
        points, total, gps = extract_takeout(args.takeout)
    else:
        if sys.platform != "darwin":
            die("Reading the Photos library only works on macOS.\n\n"
                "On this platform, point the tool at your photos directly:\n"
                "  python3 build_trajectory.py --dir ~/Pictures\n"
                "  python3 build_trajectory.py --takeout ~/Downloads/Takeout")
        print("[3/4] reading photo metadata ...", flush=True)
        points, total, gps = extract_photos(os.path.expanduser(args.db))

    if not points:
        die("No geotagged photos found — nothing to map.")

    data = analyze(points, ci, cn, lang=args.lang,
                   resident_min_days=args.resident_days, away_km=args.away_km,
                   seg_km=args.seg_km, place_km=args.place_km,
                   exclude={s.strip() for s in args.exclude.split(",") if s.strip()})
    data["stats"]["total"] = total
    data["basemap"] = basemap
    detail = load_basemap_detail(data_boxes(points))
    if detail:
        data["bmDetail"] = detail
    data["demo"] = 1 if args.demo else 0
    data["i18n"] = I18N[args.lang]
    data["lang"] = args.lang
    data["attribution"] = ATTRIBUTION

    with open(tpl_path, "r", encoding="utf-8") as f:
        tpl = f.read()
    html = (tpl.replace("__TITLE__", I18N[args.lang]["title"] + suffix)
               .replace("__LANG__", "zh" if args.lang == "zh" else "en")
               .replace("__GENERATED__", datetime.now().strftime("%Y-%m-%d %H:%M"))
               .replace("__ATTRIBUTION__", ATTRIBUTION)
               .replace("/*__FONTS__*/", build_font_css())
               .replace("/*__DATA__*/null", json_for_script(data)))

    out_path = os.path.expanduser(args.out) if args.out else os.path.join(OUT, default_name)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    s = data["stats"]
    print("[4/4] wrote {} ({:.1f} MB)".format(out_path, os.path.getsize(out_path) / 1e6))
    print("  {} photos · {} geotagged · {} days · {} home base(s) · "
          "{} trips · {} cities · {} countries".format(
              s["total"], s["gps"], s["ndays"],
              sum(1 for p in data["places"] if p["home"]),
              s["trips"], s["cities"], s["countries"]))


if __name__ == "__main__":
    main()
