# Third-party notices

Photo Trails itself is MIT-licensed (see `LICENSE`). It builds on the following
works, none of which are redistributed in this repository — `fetch-assets.sh`
downloads them at build time. **Pages you generate do embed the fonts**, so the
SIL OFL notices below travel with any page you share.

## Natural Earth — 1:50m Admin 0 countries

Public domain. No permission or attribution is required, though it is
appreciated and this project provides it in the page footer.

- Source: <https://www.naturalearthdata.com/>
- Vector distribution: <https://github.com/nvkelso/natural-earth-vector>
- Terms: <https://www.naturalearthdata.com/about/terms-of-use/>

## GeoNames — cities5000, countryInfo

Licensed under **Creative Commons Attribution 4.0** (CC BY 4.0). Attribution is
required, and is rendered in the footer of every generated page.

- Source: <https://www.geonames.org/>
- Licence: <https://creativecommons.org/licenses/by/4.0/>

## Fraunces

Copyright the Fraunces Project Authors. Licensed under the
**SIL Open Font License, Version 1.1**.

- Copyright 2018 The Fraunces Project Authors
- Source: <https://github.com/undercasetype/Fraunces>
- Licence text: [`licenses/OFL-1.1.txt`](licenses/OFL-1.1.txt)

## Space Mono

Copyright the Space Mono Project Authors. Licensed under the
**SIL Open Font License, Version 1.1**.

- Copyright 2016 The Space Mono Project Authors
- Source: <https://github.com/googlefonts/spacemono>
- Licence text: [`licenses/OFL-1.1.txt`](licenses/OFL-1.1.txt)

### A note on embedding

Both fonts are inlined into generated HTML as base64 `data:` URIs so pages work
with no network access. The OFL permits this. If you redistribute a generated
page publicly, keep the attribution line in the footer — it names both fonts and
their licence, which satisfies the OFL's notice requirement, and credits
GeoNames as CC BY requires.
