#!/usr/bin/env python3
"""Smoke test: build the demo page and assert the important invariants hold.

Covers the properties that would be embarrassing to break — the page must be
self-contained, must not reach the network, must have every build placeholder
substituted, and must not let injected data escape its <script> block.

    python3 tests/smoke_test.py
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILURES = []


def check(name, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + name + (" — " + detail if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def build(outfile, *extra):
    cmd = [sys.executable, os.path.join(ROOT, "build_trajectory.py"),
           "--demo", "--out", outfile] + list(extra)
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        print(r.stdout + "\n" + r.stderr)
        raise SystemExit("build failed: " + " ".join(cmd))
    return open(outfile, encoding="utf-8").read()


def main():
    tmp = tempfile.mkdtemp(prefix="phototrails-test-")
    for lang in ("zh", "en"):
        print("[{}]".format(lang))
        html = build(os.path.join(tmp, "demo_%s.html" % lang), "--lang", lang)

        check("page is non-trivial", len(html) > 200_000, "%d bytes" % len(html))

        leftovers = [p for p in ("__TITLE__", "__LANG__", "__GENERATED__",
                                 "__ATTRIBUTION__", "/*__FONTS__*/",
                                 "/*__DATA__*/null") if p in html]
        check("all build placeholders substituted", not leftovers, str(leftovers))

        check("Content-Security-Policy present",
              'http-equiv="Content-Security-Policy"' in html)
        check("CSP denies by default", "default-src 'none'" in html)

        # No remote subresources. The only permitted http(s) strings are XML
        # namespace declarations, which are identifiers rather than fetches.
        remote = [m for m in re.findall(r'https?://[^\s"\')<>]+', html)
                  if "www.w3.org" not in m]
        check("no remote URLs in the page", not remote, str(remote[:3]))

        check("fonts are inlined", "data:font/woff2;base64," in html)

        # The payload must not be able to close the script element early.
        body = html.split("const DATA = ", 1)[1].split("\n", 1)[0]
        check("injected data has no raw '</script>'", "</script>" not in body)
        check("injected data has no raw '<'", "<" not in body)

        check("data actually injected", '"stats"' in body and '"dust"' in body)
        check("language applied", ('lang="%s"' % lang) in html)

    # The synthetic demo must stay synthetic: no real-library artefacts.
    print("[privacy]")
    html = build(os.path.join(tmp, "demo_zh.html"))
    check("demo is flagged as demo", '"demo":1' in html)

    print()
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
