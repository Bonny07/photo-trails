#!/usr/bin/env python3
"""Unit tests for the built-in EXIF reader.

Sample files are synthesised byte by byte here rather than committed as
binaries, so the expected coordinates are visible in the source and the suite
stays dependency-free. Run with:

    python3 tests/exif_test.py
"""
import json
import os
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build_trajectory as bt  # noqa: E402

FAILURES = []

# Eiffel Tower, to 4 decimal places.
LAT_DMS = [(48, 1), (51, 1), (3024, 100)]     # 48° 51' 30.24"  -> 48.8584
LON_DMS = [(2, 1), (17, 1), (402, 10)]        #  2° 17' 40.2"   ->  2.2945
LAT_EXPECT, LON_EXPECT = 48.8584, 2.2945


def check(name, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + name +
          (" — " + str(detail) if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def near(a, b, tol=1e-4):
    return a is not None and abs(a - b) < tol


# ---------------------------------------------------------------- builders

def _entry_payload(typ, values):
    """-> raw bytes for one entry's value block, and its element count."""
    if typ == 2:                                   # ASCII
        raw = values.encode("ascii") + b"\0"
        return raw, len(raw)
    if typ == 4:                                   # LONG
        return struct.pack("<" + "I" * len(values), *values), len(values)
    if typ == 5:                                   # RATIONAL
        flat = [n for pair in values for n in pair]
        return struct.pack("<" + "I" * len(flat), *flat), len(values)
    raise ValueError("unsupported type %d" % typ)


def build_tiff(exif_tags, gps_tags):
    """Little-endian TIFF with an Exif IFD and a GPS IFD hanging off IFD0."""
    def ifd_size(n):
        return 2 + 12 * n + 4

    ifd0_n = 2
    ifd0_off = 8
    exif_off = ifd0_off + ifd_size(ifd0_n)
    gps_off = exif_off + ifd_size(len(exif_tags))
    data_off = gps_off + ifd_size(len(gps_tags))

    data = bytearray()

    def emit(tags):
        out = bytearray(struct.pack("<H", len(tags)))
        for tag, typ, values in sorted(tags, key=lambda t: t[0]):
            raw, count = _entry_payload(typ, values)
            out += struct.pack("<HHI", tag, typ, count)
            if len(raw) <= 4:
                out += raw.ljust(4, b"\0")
            else:
                out += struct.pack("<I", data_off + len(data))
                data.extend(raw)
                if len(data) % 2:
                    data.append(0)
        out += struct.pack("<I", 0)
        return out

    body_exif = emit(exif_tags)
    body_gps = emit(gps_tags)
    body_ifd0 = emit([(bt.EXIF_IFD_TAG, 4, [exif_off]),
                      (bt.GPS_IFD_TAG, 4, [gps_off])])
    header = b"II" + struct.pack("<HI", 42, ifd0_off)
    return bytes(header + body_ifd0 + body_exif + body_gps + data)


def gps_tags(with_utc=False):
    tags = [(0x0001, 2, "N"), (0x0002, 5, LAT_DMS),
            (0x0003, 2, "E"), (0x0004, 5, LON_DMS)]
    if with_utc:
        # 12:30:00 UTC against a 14:30 local wall clock implies +02:00.
        tags += [(0x0007, 5, [(12, 1), (30, 1), (0, 1)]),
                 (0x001D, 2, "2024:06:15")]
    return tags


def exif_tags(offset_str=None, when="2024:06:15 14:30:00"):
    tags = [(0x9003, 2, when)]
    if offset_str:
        tags.append((0x9011, 2, offset_str))
    return tags


def wrap_jpeg(tiff):
    app1 = b"Exif\0\0" + tiff
    return (b"\xff\xd8" +
            b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 +
            b"\xff\xd9")


def _png_chunk(ctype, payload):
    return (struct.pack(">I", len(payload)) + ctype + payload +
            struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def wrap_png(tiff):
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) +
            _png_chunk(b"eXIf", tiff) + _png_chunk(b"IEND", b""))


def wrap_webp(tiff):
    payload = b"Exif\0\0" + tiff
    chunk = b"EXIF" + struct.pack("<I", len(payload)) + payload
    if len(payload) % 2:
        chunk += b"\0"
    body = b"WEBP" + chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body


def write(tmp, name, blob):
    path = os.path.join(tmp, name)
    with open(path, "wb") as f:
        f.write(blob)
    return path


# ---------------------------------------------------------------- tests

def main():
    tmp = tempfile.mkdtemp(prefix="phototrails-exif-")

    print("[container formats]")
    tiff = build_tiff(exif_tags("+02:00"), gps_tags())
    for name, blob in (("a.jpg", wrap_jpeg(tiff)),
                       ("b.png", wrap_png(tiff)),
                       ("c.webp", wrap_webp(tiff)),
                       ("d.tif", tiff)):
        got = bt.read_photo_location(write(tmp, name, blob))
        ok = got and near(got[2], LAT_EXPECT) and near(got[3], LON_EXPECT)
        check("%-6s coordinates" % name, ok, got)

    print("[timezone resolution]")
    got = bt.read_photo_location(write(tmp, "tz1.jpg", wrap_jpeg(tiff)))
    check("OffsetTimeOriginal is honoured", got and got[1] == 7200, got)
    # 14:30 local, no explicit offset, but the file says 12:30 UTC.
    t2 = build_tiff(exif_tags(), gps_tags(with_utc=True))
    got = bt.read_photo_location(write(tmp, "tz2.jpg", wrap_jpeg(t2)))
    check("offset derived from GPS UTC", got and got[1] == 7200, got)
    # Nothing to go on: fall back to a longitude estimate (2.29E -> UTC+0).
    t3 = build_tiff(exif_tags(), gps_tags())
    got = bt.read_photo_location(write(tmp, "tz3.jpg", wrap_jpeg(t3)))
    check("offset estimated from longitude", got and got[1] == 0, got)

    print("[timestamps]")
    got = bt.read_photo_location(write(tmp, "ts.jpg", wrap_jpeg(tiff)))
    # 2024-06-15 14:30:00 +02:00 == 12:30:00 UTC
    check("UTC timestamp is correct", got and int(got[0]) == 1718454600, got)

    print("[rejection]")
    no_gps = build_tiff(exif_tags("+02:00"), [])
    check("no GPS IFD -> None",
          bt.read_photo_location(write(tmp, "n1.jpg", wrap_jpeg(no_gps))) is None)
    zero = build_tiff(exif_tags("+02:00"),
                      [(0x0001, 2, "N"), (0x0002, 5, [(0, 1), (0, 1), (0, 1)]),
                       (0x0003, 2, "E"), (0x0004, 5, [(0, 1), (0, 1), (0, 1)])])
    check("null island -> None",
          bt.read_photo_location(write(tmp, "n2.jpg", wrap_jpeg(zero))) is None)
    check("truncated file -> None (no exception)",
          bt.read_photo_location(write(tmp, "n3.jpg", wrap_jpeg(tiff)[:40])) is None)
    check("garbage -> None (no exception)",
          bt.read_photo_location(write(tmp, "n4.jpg", os.urandom(4096))) is None)
    check("empty file -> None",
          bt.read_photo_location(write(tmp, "n5.jpg", b"")) is None)

    print("[malformed but legal]")
    jpg = wrap_jpeg(tiff)
    padded = jpg[:2] + b"\xff\xff\xff" + jpg[2:]      # fill bytes before a marker
    got = bt.read_photo_location(write(tmp, "fill.jpg", padded))
    check("0xFF fill bytes before a marker", got and near(got[2], LAT_EXPECT), got)
    huge = b"II" + struct.pack("<HI", 42, 8) + struct.pack("<H", 60000) + b"\0" * 40
    check("absurd IFD entry count -> None",
          bt.read_photo_location(write(tmp, "huge.jpg", wrap_jpeg(huge))) is None)
    zero_den = build_tiff(exif_tags("+02:00"),
                          [(0x0001, 2, "N"),
                           (0x0002, 5, [(48, 0), (51, 1), (3024, 100)]),
                           (0x0003, 2, "E"), (0x0004, 5, LON_DMS)])
    check("zero denominator -> None (no exception)",
          bt.read_photo_location(write(tmp, "zd.jpg", wrap_jpeg(zero_den))) is None)

    print("[hemispheres]")
    south = build_tiff(exif_tags("+00:00"),
                       [(0x0001, 2, "S"), (0x0002, 5, LAT_DMS),
                        (0x0003, 2, "W"), (0x0004, 5, LON_DMS)])
    got = bt.read_photo_location(write(tmp, "s.jpg", wrap_jpeg(south)))
    check("S/W are negated",
          got and near(got[2], -LAT_EXPECT) and near(got[3], -LON_EXPECT), got)

    print("[directory scan]")
    d = os.path.join(tmp, "album", "2024")
    os.makedirs(d)
    write(d, "one.jpg", wrap_jpeg(tiff))
    write(d, "two.heic", b"not really a heic")
    write(d, "notes.txt", b"ignored")
    pts, total, gps = bt.extract_dir(d, verbose=False)
    check("walks subdirectories, counts images only", total == 2, total)
    check("returns only locatable photos", gps == 1 and len(pts) == 1, (gps, pts))

    print("[borrowing a timezone from neighbouring photos]")
    # Tokyo coordinates: a longitude guess gives +09:00 by luck, so put the
    # camera somewhere the guess is plainly wrong instead. Kathmandu runs
    # +05:45, which no longitude estimate would ever produce.
    npl = [(27, 1), (43, 1), (0, 1)], [(85, 1), (19, 1), (0, 1)]
    def nepal(offset_str, when):
        return build_tiff(exif_tags(offset_str, when),
                          [(0x0001, 2, "N"), (0x0002, 5, npl[0]),
                           (0x0003, 2, "E"), (0x0004, 5, npl[1])])

    d = os.path.join(tmp, "nepal")
    os.makedirs(d)
    write(d, "with_zone.jpg", wrap_jpeg(nepal("+05:45", "2024:06:15 09:00:00")))
    write(d, "no_zone.jpg", wrap_jpeg(nepal(None, "2024:06:15 15:00:00")))
    pts, _t, _g = bt.extract_dir(d, verbose=False)
    offs = sorted(p[1] for p in pts)
    check("a photo missing its zone borrows one from the same trip",
          offs == [20700, 20700], offs)

    far = os.path.join(tmp, "nepal_far")
    os.makedirs(far)
    write(far, "with_zone.jpg", wrap_jpeg(nepal("+05:45", "2024:06:15 09:00:00")))
    write(far, "years_later.jpg", wrap_jpeg(nepal(None, "2019:01:02 15:00:00")))
    pts, _t, _g = bt.extract_dir(far, verbose=False)
    offs = sorted(p[1] for p in pts)
    check("but not from one years away — the longitude estimate stands",
          offs == [20700, 21600], offs)   # +05:45 recorded, +06:00 estimated

    print("[google takeout]")
    tk = os.path.join(tmp, "Takeout", "Google Photos", "2024")
    os.makedirs(tk)
    with open(os.path.join(tk, "IMG_1.jpg.json"), "w") as f:
        json.dump({"title": "IMG_1.jpg",
                   "photoTakenTime": {"timestamp": "1718454600"},
                   "geoData": {"latitude": LAT_EXPECT, "longitude": LON_EXPECT}}, f)
    with open(os.path.join(tk, "IMG_2.jpg.json"), "w") as f:
        json.dump({"title": "IMG_2.jpg",
                   "photoTakenTime": {"timestamp": "1718454700"},
                   "geoData": {"latitude": 0.0, "longitude": 0.0}}, f)
    pts, total, gps = bt.extract_takeout(tk, verbose=False)
    check("counts every sidecar", total == 2, total)
    check("drops null-island entries", gps == 1, gps)
    check("takeout coordinates round-trip",
          pts and near(pts[0][2], LAT_EXPECT) and near(pts[0][3], LON_EXPECT), pts)

    print()
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
