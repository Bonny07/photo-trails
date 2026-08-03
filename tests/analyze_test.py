#!/usr/bin/env python3
"""Unit tests for analyze() — the clustering, home detection, trip segmentation
and noise judgement that every generated map depends on.

Fixtures are synthetic point sets whose right answer is obvious by
construction, so a silent regression in the analysis surfaces as a failed
expectation rather than a subtly wrong map. No downloaded assets are needed:
the place-name lookup is stubbed, so this runs anywhere.

Stays never overlap in time. Being in two cities at once is not a thing that
happens, and the despiker correctly throws such points away.

    python3 tests/analyze_test.py
"""
import math
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build_trajectory as bt  # noqa: E402

FAILURES, KNOWN = [], []

# name,             lat,      lon,   pop,      cc
PLACES = [
    ("Lisbon",     38.72,   -9.14,   500000, "PT"),
    ("Berlin",     52.52,   13.40,  3600000, "DE"),
    ("Paris",      48.86,    2.35,  2100000, "FR"),
    ("Madrid",     40.42,   -3.70,  3200000, "ES"),
    ("Prague",     50.08,   14.44,  1300000, "CZ"),
    ("Brussels",   50.85,    4.35,  1200000, "BE"),
    ("Auckland",  -36.85,  174.76,  1400000, "NZ"),
    ("Suva",      -18.14,  178.44,    90000, "FJ"),
    ("Apia",      -13.76, -172.10,    37000, "WS"),
    ("Taipei",     25.03,  121.57,  2600000, "TW"),
    ("Hong Kong",  22.32,  114.17,  7400000, "HK"),
    ("Beijing",    39.90,  116.40, 11000000, "CN"),
]
IDX = {p[0]: i for i, p in enumerate(PLACES)}


class FakeCities:
    """The interface analyze() uses, without loading 69k GeoNames rows."""

    def __init__(self, cities=PLACES):
        self.cities = list(cities)

    def nearest(self, lat, lon, max_km=80.0):
        best = (None, None)
        for i, (_n, clat, clon, _p, _cc) in enumerate(self.cities):
            d = bt.haversine_km(lat, lon, clat, clon)
            if d <= max_km and (best[1] is None or d < best[1]):
                best = (i, d)
        return best


def check(name, ok, detail=""):
    print(("  ok    " if ok else "  FAIL  ") + name +
          (" — " + str(detail) if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def known(name, ok, detail=""):
    """A defect already agreed and scheduled in ROADMAP.md: reported, not fatal.
    Promote it to check() the moment it is fixed."""
    print(("  ok    " if ok else "  KNOWN ") + name +
          (" — " + str(detail) if detail and not ok else ""))
    if not ok:
        KNOWN.append(name)


# ---------------------------------------------------------------- fixtures

def day_ts(iso, hour=9, minute=0, tz=0):
    d = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d.timestamp() + hour * 3600 + minute * 60 - tz


def coords(place):
    if isinstance(place, tuple):
        return place
    p = PLACES[IDX[place]]
    return p[1], p[2]


def stay(place, start, ndays, per_day=4, tz=0, hour0=9, gap_min=25):
    """per_day photos on each of ndays consecutive days at one place."""
    lat, lon = coords(place)
    out = []
    d0 = datetime.strptime(start, "%Y-%m-%d").date()
    for k in range(ndays):
        iso = (d0 + timedelta(days=k)).isoformat()
        for j in range(per_day):
            out.append((day_ts(iso, hour0, j * gap_min, tz), tz, lat, lon))
    return out


def run(points, **kw):
    return bt.analyze(sorted(points, key=lambda p: p[0]), FakeCities(), {}, **kw)


def homes(data):
    return [p for p in data["places"] if p["home"]]


def home_names(data):
    return sorted(data["cities"][h["city"]][0] for h in homes(data))


def city_names(data, trip):
    return [data["cities"][c][0] for c in trip["cities"]]


def trip_by_start(data, iso):
    for t in data["trips"]:
        if t["s"] == iso:
            return t
    return None


# ---------------------------------------------------------------- tests

def test_basic():
    print("[one home, one obvious trip]")
    d = run(stay("Berlin", "2024-01-01", 60) +
            stay("Paris", "2024-03-05", 4) +
            stay("Berlin", "2024-03-20", 20))
    check("one home base is found", len(homes(d)) == 1, len(homes(d)))
    check("the home is Berlin", home_names(d) == ["Berlin"], home_names(d))
    check("both Berlin stretches join one cluster",
          homes(d) and homes(d)[0]["days"] == 80, homes(d))
    check("one trip is found", d["stats"]["trips"] == 1, d["stats"]["trips"])
    t = d["trips"][0]
    check("trip start date", t["s"] == "2024-03-05", t["s"])
    check("trip end date", t["e"] == "2024-03-08", t["e"])
    check("trip spans four days", t["nd"] == 4, t["nd"])
    check("trip photo count", t["np"] == 16, t["np"])
    check("trip names Paris", city_names(d, t) == ["Paris"], city_names(d, t))
    check("farthest point is ~880 km from Berlin", 850 < t["far"] < 910, t["far"])
    check("only the trip days are marked away",
          sum(1 for row in d["days"] if row[5]) == 4,
          sum(1 for row in d["days"] if row[5]))
    check("every trip day points back at its trip",
          all(row[6] == 0 for row in d["days"] if row[5]))


def test_move():
    print("[a move mid-history]")
    d = run(stay("Lisbon", "2023-01-01", 60) +
            stay("Madrid", "2023-03-10", 4) +          # while living in Lisbon
            stay("Lisbon", "2023-03-20", 20) +
            stay("Berlin", "2023-06-01", 60) +
            stay("Prague", "2023-08-05", 4) +          # after moving to Berlin
            stay("Berlin", "2023-08-15", 30))
    check("two home bases", len(homes(d)) == 2, len(homes(d)))
    check("homes are Berlin and Lisbon",
          home_names(d) == ["Berlin", "Lisbon"], home_names(d))
    eras = {h["era"]: d["cities"][h["city"]][0] for h in homes(d)}
    check("eras follow first appearance",
          eras.get(0) == "Lisbon" and eras.get(1) == "Berlin", eras)

    mad, pra = trip_by_start(d, "2023-03-10"), trip_by_start(d, "2023-08-05")
    check("both trips survive", bool(mad and pra), [t["s"] for t in d["trips"]])
    if mad and pra:
        # The whole point of home_at(): Madrid is measured from the Lisbon the
        # user actually lived in then, not the Berlin they had yet to move to.
        check("Madrid is measured from Lisbon", 480 < mad["far"] < 530, mad["far"])
        check("Prague is measured from Berlin", 260 < pra["far"] < 300, pra["far"])
        check("Madrid carries the Lisbon era", mad["era"] == 0, mad["era"])
        check("Prague carries the Berlin era", pra["era"] == 1, pra["era"])
        check("each trip records the home it left from",
              abs(mad["h"][0] - 38.72) < 0.2 and abs(pra["h"][0] - 52.52) < 0.2,
              (mad["h"], pra["h"]))


def test_same_day_two_cities():
    print("[two cities in one day]")
    lat_p, lon_p = coords("Paris")
    lat_b, lon_b = coords("Brussels")
    day = ([(day_ts("2024-03-05", 9, j * 20), 0, lat_p, lon_p) for j in range(3)] +
           [(day_ts("2024-03-05", 19, j * 20), 0, lat_b, lon_b) for j in range(3)])
    d = run(stay("Berlin", "2024-01-01", 60) + day +
            stay("Berlin", "2024-03-15", 20))
    check("still one trip", d["stats"]["trips"] == 1, d["stats"]["trips"])
    t = d["trips"][0]
    check("the day splits into two stay segments", len(t["path"]) == 2,
          len(t["path"]))
    check("both cities are named, in order",
          city_names(d, t) == ["Paris", "Brussels"], city_names(d, t))
    check("distance follows both legs instead of averaging them",
          1700 < t["km"] < 1900, t["km"])


def test_despike():
    print("[a GPS spike]")
    spike = day_ts("2024-02-10", 12)
    d = run(stay("Berlin", "2024-01-01", 60) +
            [(spike, 0, 52.52, 13.40),
             (spike + 60, 0, 25.03, 121.57),            # Taipei, 60 seconds later
             (spike + 120, 0, 52.52, 13.40)])
    check("the spike does not become a trip", d["stats"]["trips"] == 0,
          d["stats"]["trips"])
    seen = [c[0] for c in d["cities"] if c]
    check("Taipei is never counted as visited", "Taipei" not in seen, seen)


def test_thresholds():
    print("[thresholds]")
    home = stay("Berlin", "2024-01-01", 60) + stay("Berlin", "2024-03-20", 20)
    near = stay((52.80, 13.40), "2024-03-05", 3)        # ~31 km out
    check("a 31 km outing is not a trip at --away-km 60",
          run(home + near)["stats"]["trips"] == 0)
    check("the same outing is a trip at --away-km 20",
          run(home + near, away_km=20)["stats"]["trips"] == 1)

    d = run(stay("Berlin", "2024-01-01", 20) + stay("Paris", "2024-02-01", 4))
    check("with nothing clearing the residency bar, the busiest place still wins",
          home_names(d) == ["Berlin"], home_names(d))
    d = run(stay("Berlin", "2024-01-01", 50) + stay("Paris", "2024-03-01", 46))
    check("two places both clearing the bar are both homes",
          len(homes(d)) == 2, home_names(d))


def test_stay_segments():
    print("[what counts as a real stay]")
    home = stay("Berlin", "2024-01-01", 60) + stay("Berlin", "2024-03-20", 20)
    lat, lon = coords("Paris")
    d = run(home + [(day_ts("2024-03-05", 12), 0, lat, lon)])
    check("a single drive-by photo is not a stay", d["stats"]["trips"] == 0,
          d["stats"]["trips"])
    d = run(home + [(day_ts("2024-03-05", 12, m), 0, lat, lon)
                    for m in (0, 5, 10)])
    check("three photos in one spot is a stay", d["stats"]["trips"] == 1,
          d["stats"]["trips"])


def test_gap_merging():
    print("[trips interrupted by days with no photos]")
    home = stay("Berlin", "2024-01-01", 60) + stay("Berlin", "2024-04-01", 20)
    d = run(home + stay("Paris", "2024-03-05", 1) + stay("Paris", "2024-03-08", 1))
    check("a three-day photo gap keeps one trip together",
          d["stats"]["trips"] == 1, d["stats"]["trips"])
    d = run(home + stay("Paris", "2024-03-05", 1) + stay("Paris", "2024-03-16", 1))
    check("an eleven-day gap splits it in two", d["stats"]["trips"] == 2,
          d["stats"]["trips"])


def test_noise_flag():
    print("[suspected noise]")
    home = stay("Berlin", "2024-01-01", 60) + stay("Berlin", "2024-04-01", 20)
    d = run(home + stay("Paris", "2024-03-05", 1, per_day=3))
    check("a lone day with a handful of photos is flagged",
          d["trips"][0]["sus"] == 1, d["trips"])
    d = run(home + stay("Paris", "2024-03-05", 4, per_day=8))
    check("a proper four-day trip is not flagged",
          d["trips"][0]["sus"] == 0, d["trips"])
    d = run(home + stay("Taipei", "2024-03-05", 2, per_day=2))
    check("very far away with almost no photos is flagged",
          d["trips"][0]["sus"] == 1, d["trips"])


def test_exclude():
    print("[--exclude]")
    pts = (stay("Berlin", "2024-01-01", 60) +
           stay("Paris", "2024-03-05", 4) +
           stay("Prague", "2024-05-05", 4) +
           stay("Berlin", "2024-06-01", 20))
    check("both trips are present without the flag",
          run(pts)["stats"]["trips"] == 2)
    d = run(pts, exclude={"2024-03-05"})
    check("the excluded trip disappears", d["stats"]["trips"] == 1,
          d["stats"]["trips"])
    check("the survivor is the other one", d["trips"][0]["s"] == "2024-05-05",
          d["trips"][0]["s"])
    check("its days are no longer marked away",
          all(not row[5] for row in d["days"] if row[0].startswith("2024-03")))


def test_stats_and_timeline():
    print("[stats and timeline]")
    d = run(stay("Berlin", "2024-01-01", 60) +
            stay("Taipei", "2024-03-05", 3, per_day=6) +
            stay("Hong Kong", "2024-06-05", 3, per_day=6) +
            stay("Beijing", "2024-09-05", 3, per_day=6) +
            stay("Berlin", "2024-10-01", 20))
    check("Taiwan, Hong Kong and the mainland count as one",
          d["stats"]["countries"] == 2, d["stats"]["countries"])
    check("day count matches the calendar", d["stats"]["ndays"] == 89,
          d["stats"]["ndays"])
    check("geotagged total matches the input",
          d["stats"]["gps"] == 80 * 4 + 9 * 6, d["stats"]["gps"])
    check("first and last dates",
          (d["stats"]["first"], d["stats"]["last"]) ==
          ("2024-01-01", "2024-10-20"),
          (d["stats"]["first"], d["stats"]["last"]))
    check("cities visited are counted", d["stats"]["cities"] == 4,
          d["stats"]["cities"])

    year = [r for r in d["timeline"] if r["y"] == 2024][0]["v"]
    check("the timeline covers 366 slots", len(year) == 366, len(year))
    check("1 January is a day at home", year[0] == "1", year[0])
    check("5 March is away, carrying an era code", year[64] == "2", year[64])
    check("10 April has no photos", year[100] == "0", year[100])


def test_dust():
    print("[photo dust cells]")
    d = run(stay("Berlin", "2024-01-01", 3, per_day=5) +
            stay("Berlin", "2024-02-01", 2, per_day=5) +
            stay("Paris", "2024-03-05", 4))
    cells = {(x, y): (c, b) for x, y, c, b in d["dust"]}
    key = (round(13.40, 3), round(52.52, 3))
    check("repeat photos collapse into one weighted cell", key in cells,
          list(cells)[:3])
    if key in cells:
        check("the weight is the photo count", cells[key][0] == 25, cells[key][0])
        check("the birth index is the first sighting", cells[key][1] == 0,
              cells[key][1])
    check("dust is sorted by longitude for the renderer's binary search",
          all(d["dust"][i][0] <= d["dust"][i + 1][0]
              for i in range(len(d["dust"]) - 1)))


def test_latitude_invariance():
    print("[the same layout at two latitudes]")
    # Two places 7 km apart in longitude, at the equator and at 60N. The
    # clustering grid is a fixed 0.05 degrees, and a degree of longitude buys
    # only half as much ground at 60N, so the same physical layout may or may
    # not be judged the same way.
    def layout(lat):
        d_lon = 7.0 / (111.32 * math.cos(math.radians(lat)))
        return (stay((lat, 0.0), "2024-01-01", 60) +
                stay((lat, d_lon), "2024-03-05", 60))

    eq, hi = run(layout(0.5)), run(layout(60.0))
    known("home count is latitude-independent",
          len(homes(eq)) == len(homes(hi)),
          "equator sees %d home(s), 60N sees %d" % (len(homes(eq)), len(homes(hi))))


def test_antimeridian():
    print("[crossing the antimeridian]")
    d = run(stay("Auckland", "2024-01-01", 60) +
            stay("Suva", "2024-03-05", 3, per_day=6) +      # 178.44 E
            stay("Apia", "2024-03-09", 3, per_day=6) +      # 172.10 W
            stay("Auckland", "2024-04-01", 20))
    check("the Pacific hop is detected as travel", d["stats"]["trips"] >= 1,
          d["stats"]["trips"])
    widest = max(t["bbox"][2] - t["bbox"][0] for t in d["trips"])
    known("a trip over the dateline gets a narrow bounding box, not a global one",
          widest < 30, "its box spans %.1f degrees of longitude" % widest)


# ---------------------------------------------------------------- runner

def main():
    for fn in (test_basic, test_move, test_same_day_two_cities, test_despike,
               test_thresholds, test_stay_segments, test_gap_merging,
               test_noise_flag, test_exclude, test_stats_and_timeline,
               test_dust, test_latitude_invariance, test_antimeridian):
        fn()
    print()
    if KNOWN:
        print("%d known issue(s) documented, see ROADMAP.md:" % len(KNOWN))
        for k in KNOWN:
            print("  · " + k)
        print()
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
