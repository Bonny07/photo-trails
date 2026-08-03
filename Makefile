.PHONY: help assets demo build en test check clean distclean

PY ?= python3

help:
	@echo "make assets   download basemap, place names and fonts (run once)"
	@echo "make demo     build out/demo_trajectory.html from synthetic data"
	@echo "make build    build out/trajectory.html from your Photos library"
	@echo "make en       build the English demo"
	@echo "make test     unit tests: EXIF reader and analysis (no assets needed)"
	@echo "make check    unit tests plus an end-to-end build of the demo"
	@echo "make clean    remove generated pages"

assets:
	./fetch-assets.sh

demo: assets
	$(PY) build_trajectory.py --demo

build: assets
	$(PY) build_trajectory.py

en: assets
	$(PY) build_trajectory.py --demo --lang en --out out/demo_en.html

test:
	$(PY) tests/exif_test.py
	$(PY) tests/analyze_test.py

check: test assets
	$(PY) tests/smoke_test.py

clean:
	rm -rf out

distclean: clean
	rm -rf assets/*.geojson assets/*.txt assets/*.zip assets/fonts __pycache__
