#!/usr/bin/env python3
"""Assert that docs/index.html carries exactly the committed demo-seen.json.

The demo artifact is a build product: build_demo.py bakes demo-seen.json into the
dashboard template. The template lives in the private production repo, so CI cannot
rebuild the page — but it can check the part that matters for a reviewer's trust:
the data the published demo shows is the data this repository commits, and that data
is what make_demo_data.py writes (checked in the step before this one).

Compares the embedded window.__DOOR_DEMO__ payload and window.__DEMO_MARKS__ against
demo-seen.json, and the frozen clock against its snapshot day.

Usage:
    python3 scripts/check_demo_payload.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARTIFACT = ROOT / "docs" / "index.html"
DATA = ROOT / "demo-seen.json"


def _embedded(html: str, pattern: str) -> object:
    m = re.search(pattern, html, re.S)
    if not m:
        raise SystemExit("check_demo_payload: %s not found in %s" % (pattern, ARTIFACT.name))
    # build_demo.py escapes "<" so the JSON can live inside a <script> block
    return json.loads(m.group(1).replace("\\u003c", "<"))


def main() -> int:
    html = ARTIFACT.read_text(encoding="utf-8")
    data = json.loads(DATA.read_text(encoding="utf-8"))
    demo = data.pop("_demo")

    payload = _embedded(html, r"window\.__DOOR_DEMO__ = (\{.*?\});\n")
    marks = _embedded(html, r"window\.__DEMO_MARKS__ = (\{.*?\});")
    clock = re.search(r'var R = Date, F = new R\("([^"]+)"\)', html)

    problems = []
    if payload["data"]["data"] != data:
        problems.append("the embedded posting database differs from demo-seen.json")
    if payload["data"]["applog"] != demo.get("applog"):
        problems.append("the embedded application log differs from demo-seen.json")
    if payload["data"]["allowlist"] != (demo.get("allowlist") or []):
        problems.append("the embedded allowlist differs from demo-seen.json")
    if payload["data"]["neverlist"] != (demo.get("neverlist") or []):
        problems.append("the embedded never list differs from demo-seen.json")
    if payload["state"] != demo.get("door"):
        problems.append("the embedded door state differs from demo-seen.json")
    if marks != (demo.get("marks") or {}):
        problems.append("the embedded seed marks differ from demo-seen.json")
    if not clock or clock.group(1) != demo.get("now"):
        problems.append("the frozen clock is not the snapshot day from demo-seen.json")

    if problems:
        print("check_demo_payload: FAIL — " + "; ".join(problems))
        return 1
    print("check_demo_payload: docs/index.html carries exactly demo-seen.json "
          "(%d postings, %d door jobs)"
          % (len(data.get("seen", [])), len((demo.get("door") or {}).get("jobs", {}))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
