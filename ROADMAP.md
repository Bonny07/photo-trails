# Roadmap

Candidates, not commitments. Ordered by what would change the project most,
with the reasoning kept alongside so it survives.

## The framing

Every open-source tool in this exact niche is utilitarian — [osxphotos](https://github.com/RhetTbull/osxphotos)
extracts metadata, [photo-mapper](https://github.com/AndrewFreemantle/photo-mapper)
emits KML, PhotoLocator writes tags. None of them try to make something worth
looking at. The projects that did break out are all adjacent — GPS-track based,
not photo based — and they share a pattern: they turned the data into **a game,
an object you can own, or a ritual you share.** Photo Trails is currently a
viewer, which is none of those. That gap is the opportunity.

## Fix first — these are wrong, not missing

Do these before anything else; every idea below builds on this code.

1. ~~**`analyze()` has no tests.**~~ Done — `tests/analyze_test.py` covers
   clustering, time-dependent home, segmentation, gap merging, despiking, noise
   flagging, `--exclude`, stats and the timeline. It also pins the two defects
   below, so fixing them is now a matter of flipping a `known()` to a `check()`.
2. ~~**Home clustering uses a fixed 0.05° grid.**~~ Done — clustering is now
   single-link on real ground distance (`--place-km`, default 8), with a grid
   used only to find candidate neighbours. An identical layout now yields the
   same answer at the equator and at 60°N, and the same real library still
   resolves to the same three home bases as before.
3. ~~**The antimeridian breaks framing.**~~ Done, on both sides. Trip bounding
   boxes now take the smallest arc containing every longitude, so an Auckland →
   Fiji → Samoa trip reads as 9° rather than 350°; cluster centroids use a
   circular mean, so averaging 178 and −172 no longer lands in the Atlantic;
   and the map itself tiles horizontally, with polylines unwrapped against the
   previous vertex so nothing tears at the seam.
4. ~~**`--dir` does not carry timezone forward.**~~ Done — both sources now use
   the same rule: a photo that recorded no zone borrows one from the nearest
   photo *in time* that did, provided it is within two days (same trip,
   plausibly the same zone), and only then falls back to a longitude estimate.
   This also fixed the Photos path, which used to inherit the previous photo's
   zone no matter how many months ago that photo was taken.

## The three bets

These interlock: fog gives the hook, share mode lets it travel, the poster makes
it last.

### Fog of war + exploration percentage

The world starts dark and photos burn holes in it. [Fog of World](https://fogofworld.app/en/)
built an entire product on this mechanic and was Apple's App of the Day in 137
countries; [Dawarich](https://dawarich.app/interactive-map/) added it too. It
suits a dark canvas — the fog *is* the art — and it is roughly a
`destination-out` composite pass over the existing dust. It also yields one
inherently quotable number: *you have explored 0.0004% of Earth's land.*

Cheap companions: a scratch-map layer lighting up visited countries (the country
codes are already computed), and the inverse framing nobody seems to do — the
nearest country you have never been to, the longitude you have never crossed.

### A share mode that is actually safe

The page currently contains every coordinate, so it cannot be shared — and a
thing that cannot be shared cannot spread. The literature on geomasking,
spatial cloaking and geohash coarsening is mature; see
[a Geohash-based location privacy model](https://easychair.org/publications/preprint/h1M6).

A `--share` build would snap coordinates to a coarse grid, replace home bases
with city centroids, and drop exact dates, keeping shape and statistics. Nobody
in this space does privacy-preserving sharing properly, and for a project whose
entire selling point is privacy, this is the feature that should be ours.

### Poster export

Not a screenshot of the UI — a separately laid out, print-resolution artifact
with its own typography, title, year and statistics. This is a real market:
[Glowmap](https://glowmap.art/products), [Cadence Prints](https://cadenceprints.com/),
Mappology and Maprides all sell prints of GPS data, and Strava runs a
[Prints app directory](https://www.strava.com/apps/prints) for them. Glowmap's
flow is exactly: connect data, choose framing and text, get a high-resolution
file.

Related: replace the uniform amber dust with a real kernel-density heatmap and
glow. That is what actually looks good printed.

## Also worth doing

- **A Wrapped-style year in review.** A sequence of narrated scenes, each
  exportable as its own image. The format works when it helps someone understand
  themselves or gives them something about their identity worth passing on.
  Note that [Strava put theirs behind a subscription and was criticised for it](https://medium.com/@airbrush.ar/paywalling-emotion-how-strava-turned-a-shared-sports-celebration-into-a-premium-product-bcd11161219d);
  a free one is a differentiator. Its scene images would also give the README the
  motion it currently lacks.
- **Trail fade during playback.** [kepler.gl's trip layer](https://docs.kepler.gl/docs/user-guides/c-types-of-layers/k-trip)
  has a trail-length parameter so paths comet-tail away. Ours accumulate and the
  map gets muddy as it plays. Supporting their `[lon, lat, alt, timestamp]`
  format on export would also let people drop our output straight into kepler.gl.
- **Import GPX and Google Timeline** to fill the days photos cannot. This is the
  direct answer to the biggest limitation in the README — discrete sampling
  rather than a track. Dawarich imports Timeline, OwnTracks, GPX and GeoJSON.
- **Detect returns, not just visits.** A place appearing across years is
  biography rather than geography; recurrence is more interesting than presence.
- **Accessibility.** The canvas has no text alternative, trip rows are `<li>`
  with click handlers and cannot be reached by keyboard, and there is no table
  view of the underlying data. Good first contribution.
- **Touch.** `touch-action` is unset so pinch-zoom is hijacked by the browser,
  and the playback overlays are sized for a desktop viewport.
- **Incremental cache** keyed on path, mtime and size, plus a pre-simplified
  basemap, so re-runs are instant rather than re-parsing everything.
- ~~**Clip the basemap to the data.**~~ Done, inverted: the world-level 1:50m
  layer still ships whole (context when zoomed out costs little), and a 1:10m
  layer clipped to where the photos actually are fades in past city zoom, so
  coastlines stop being polygonal exactly where you look at them closely.
- **Imperial units** and localised date formats.
- **A `--report` diagnostic mode** printing intermediate decisions, so users can
  debug their own data before opening an issue.

## Explicitly parked

In-page threshold sliders would need `analyze()` ported to JavaScript and then
maintained in two languages. If front-end effort is going anywhere, it should go
to the poster and the year-in-review instead.
