# Photo Trails

Turn the GPS metadata already sitting in your photo library into a single
self-contained HTML page: every place you've been, every trip you took, and a
cinematic replay of the whole thing from your first geotagged photo to your last.

**Nothing is uploaded. The generated page makes no network requests at all** —
a Content-Security-Policy of `default-src 'none'` is baked in, so the browser
refuses to connect anywhere even if something tried.

![Photo Trails](docs/screenshot.png)

*(The screenshot uses the built-in synthetic demo — a fictional traveller living
in Lisbon, then Berlin.)*

## Quick start

```bash
git clone https://github.com/Bonny07/photo-trails.git
cd photo-trails
./fetch-assets.sh                   # basemaps, place names, fonts (~35 MB, once)

python3 build_trajectory.py --demo  # try it on synthetic data first
open out/demo_trajectory.html
```

Then point it at your own photos. Pick whichever source you have:

```bash
python3 build_trajectory.py                          # macOS Photos library
python3 build_trajectory.py --dir ~/Pictures         # any folder of photos
python3 build_trajectory.py --takeout ~/Downloads/Takeout   # Google Photos export
```

**Python 3.8+, no third-party packages, any OS.** `--dir` and `--takeout` work
everywhere; reading the Photos library needs macOS. If macOS denies access to
the library, grant your terminal Full Disk Access in System Settings →
Privacy & Security.

### Reading photos directly

`--dir` walks a folder recursively and reads GPS straight out of the files with
a small EXIF reader built into this project — no Pillow, no exiftool. It handles
**JPEG, HEIC/HEIF, TIFF/DNG, PNG and WebP**.

Capture time matters as much as position, since everything is bucketed by *local*
day. The reader resolves the timezone in three steps, in order of trustworthiness:

1. `OffsetTimeOriginal`, if the camera wrote one;
2. otherwise the difference between the local timestamp and the GPS clock, which
   is always UTC, rounded to the nearest 15 minutes;
3. otherwise an estimate from the longitude.

`--takeout` skips all of that: Google's `.json` sidecars already carry
coordinates and a UTC timestamp.

## What it shows

- **Photo dust** — one amber point per ~110 m cell, brightness by photo count.
- **Home bases** — clustered automatically; a move to a new city is detected and
  everything downstream (distances, "farthest point") is measured from whichever
  home you had *at the time*.
- **Trips** — contiguous days spent more than `--away-km` from every home base,
  with the great-circle arc out and back.
- **Eras** — each home base gets its own colour, carried consistently across the
  map, the trip list and the timeline, so you can see at a glance which trips
  belong to which chapter of your life.
- **Timeline** — a year-per-row calendar; click any day to jump to it.
- **Coastlines that sharpen** — the world ships at 1:50m, and a 1:10m layer,
  clipped at build time to the neighbourhood of your photos, fades in as you
  zoom past city level. The map also tiles horizontally, so a life lived across
  the antimeridian frames properly instead of spanning the planet.

### Playback

Hit **Play** for a directed replay rather than a flat scrub:

| Behaviour | Detail |
|---|---|
| Variable pace | Travel days linger, first visits linger longer, a move to a new city is a long beat, ordinary days at home compress the longer the run lasts, and gaps with no photos are skipped. One pass is ~165 s at ×1. |
| Scripted camera | Fixed framing per home base and per trip, never chasing the data frame-by-frame. Moves between shots fly a [van Wijk–Nuij](https://www.win.tue.nl/~vanwijk/zoompan.pdf) arc — rise, cross, dive — rather than dragging sideways at full zoom, and a brief trip gets a wide framing instead of a street-level plunge. |
| Steady clock | While a long flight is in the air the story clock pauses, so nothing plays to an empty seat. Consecutive trips hold the camera rather than bouncing home and back. |
| Event cues | A ring blooms the first time you ever reach a city, once per city for the whole run. |

Space toggles play/pause, `Esc` exits, the timeline seeks, ×1 / ×2 / ×4 / ×½
change speed, and **Follow** releases the camera so you can pan while it plays.

## Noise handling

Photo GPS is messy, so the analysis pushes back rather than drawing whatever it's given:

- Points implying **> 1100 km/h** that immediately double back are dropped as bad EXIF.
- A day is split into **stay segments** whenever a photo lands more than
  `--seg-km` from the running centroid, so "morning in one city, evening in
  another" is not averaged into a point in the sea.
- A segment only counts as a real stay with **2+ photos or 30+ minutes**.
- Trips that are a lone day with a handful of photos yet implausibly far are
  flagged **suspected noise**: drawn faintly with a dashed line and skipped
  during playback.
- Anything else you disagree with can be dismissed with the **×** on a trip row
  (remembered in `localStorage`), or removed from the build entirely with
  `--exclude 2024-11-02`.

## Options

| Flag | Default | Meaning |
|---|---|---|
| `--demo` | off | Use built-in synthetic data instead of real photos |
| `--dir` | — | Read EXIF from a folder of photos (any platform) |
| `--takeout` | — | Read a Google Photos Takeout export (any platform) |
| `--lang` | `zh` | UI language: `zh` or `en` (also picks the place-name script) |
| `--db` | Photos default | Path to `Photos.sqlite` (the default source, macOS) |
| `--out` | `out/…` | Output path |
| `--resident-days` | `45` | Days at a place before it counts as a home base |
| `--away-km` | `60` | Distance from home that counts as travelling |
| `--seg-km` | `8` | Jump within a day that starts a new stay segment |
| `--place-km` | `8` | How close two days must be to count as the same place |
| `--exclude` | — | Comma-separated trip start dates to drop as noise |

## Privacy

This is the whole point of the project, so it is worth being precise:

- **Nothing you point it at is modified.** The Photos library is copied first —
  on APFS via a copy-on-write clone, which is instant and costs no extra disk —
  and the copy is read, then deleted, so a running Photos.app can't hand you a
  half-written result. `--dir` opens files read-only and reads only their headers.
- Only metadata is read: latitude, longitude, timestamp, timezone. No pixels,
  no filenames, no faces, no albums.
- The output page is **entirely offline**. Fonts and basemap are inlined as
  data URIs; the CSP blocks `fetch`, XHR, WebSocket, and remote images. Verified
  in the test suite.
- **`out/` is gitignored, and you should keep it that way.** A generated page
  contains every coordinate in your library. Treat sharing one exactly like
  sharing your location history — because it is.

## Limitations

- **Discrete sampling, not a track.** Days you didn't photograph are blank. The
  density of the map reflects your camera habits as much as your movements.
- Only photos with location data appear. Screenshots, downloads and anything
  re-saved by a messaging app have usually had their EXIF stripped; they are
  counted in the total but cannot be placed. In one real 54k-photo library, 69%
  of photos were locatable — nearly all of them camera-shot HEIC.
- **Video is not read.** Only still images.
- Reading the Photos library is macOS-only; `--dir` and `--takeout` are not.
  Photos schema differences across macOS releases are handled by probing for
  columns, but a very old library may still need a fix — please open an issue
  with your macOS version if the build refuses.

## Development

```bash
make demo      # build the synthetic page
make en        # build the English demo
make test      # unit tests: EXIF reader and analysis (no downloads needed)
make check     # the above, plus placeholders, CSP, no remote URLs, injection safety
make clean     # remove generated pages
```

`build_trajectory.py` does extraction and analysis; `template.html` is the entire
front end and is injected with a single JSON payload at build time. There is no
bundler and no dependency to install.

The EXIF tests synthesise their sample files byte by byte rather than committing
binaries, so the expected coordinates are readable in the test source. The
analysis tests build synthetic itineraries whose right answer is obvious by
construction — a move mid-history, two cities in one day, a GPS spike — and also
pin two known defects listed in [ROADMAP.md](ROADMAP.md), reporting them without
failing the build. CI runs everything on Linux across Python 3.8 and 3.12.

## Credits and licence

Photo Trails is MIT-licensed. It stands on:

- [Natural Earth](https://www.naturalearthdata.com/) — 1:50m borders, public domain
- [GeoNames](https://www.geonames.org/) — place names, CC BY 4.0
- [Fraunces](https://github.com/googlefonts/fraunces) and
  [Space Mono](https://github.com/googlefonts/spacemono) — SIL OFL 1.1

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Generated pages carry the
attribution in their footer; please keep it if you share one.

---

中文说明见 [README.zh-CN.md](README.zh-CN.md)。
