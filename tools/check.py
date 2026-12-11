#!/usr/bin/env python3
"""The security baseline every fix must pass. OmaWeb runs the same checks
before it uses a fix, so a fix that slips past this repo is still refused.

A fix is plain CSS that only recolors:

* a header naming the fix, where it applies (@match) and which engine's
  pages it belongs to (@engine styles | reader | any);
* no way to load anything: no url(), image-set(), @import or @font-face, so a
  fix can't fetch a file or report which pages you visit;
* nothing that runs code: no expression(), behavior, -moz-binding or
  javascript:;
* no backslash escapes, which could hide any of the above;
* at most 256 KiB.

    python3 tools/check.py              # every file in fixes/
    python3 tools/check.py FILE...
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

MAX_BYTES = 256 * 1024
ENGINES = {"styles", "reader", "any"}
MATCH_TYPES = {"domain", "prefix", "url", "regexp"}

FORBIDDEN = [
    (re.compile(r"url\s*\(", re.I), "url()"),
    (re.compile(r"image-set\s*\(", re.I), "image-set()"),
    (re.compile(r"@import", re.I), "@import"),
    (re.compile(r"@font-face", re.I), "@font-face"),
    (re.compile(r"expression\s*\(", re.I), "expression()"),
    (re.compile(r"behavior\s*:", re.I), "behavior"),
    (re.compile(r"-moz-binding", re.I), "-moz-binding"),
    (re.compile(r"javascript:", re.I), "javascript:"),
    (re.compile(r"\\"), "backslash escape"),
]

_HEADER = re.compile(r"^/\* ==OmaWebFix==\n(.*?)\n==/OmaWebFix== \*/\n", re.S)


def parse_header(text: str) -> dict | None:
    m = _HEADER.match(text)
    if not m:
        return None
    meta: dict = {"match": []}
    for line in m.group(1).splitlines():
        key, _, value = line.strip().partition(" ")
        if key == "@match":
            kind, _, pattern = value.strip().partition(" ")
            meta["match"].append({"type": kind, "value": pattern.strip()})
        elif key.startswith("@"):
            meta[key[1:]] = value.strip()
    return meta


def problems(text: str) -> list[str]:
    found = []
    if len(text.encode("utf-8")) > MAX_BYTES:
        found.append("larger than 256 KiB")
    meta = parse_header(text)
    if meta is None:
        return found + ["missing the ==OmaWebFix== header"]
    if not meta.get("name"):
        found.append("no @name")
    if not meta["match"]:
        found.append("no @match")
    for match in meta["match"]:
        if match["type"] not in MATCH_TYPES or not match["value"]:
            found.append(f"bad @match {match}")
    if meta.get("engine", "styles") not in ENGINES:
        found.append(f"bad @engine {meta.get('engine')}")
    for pattern, label in FORBIDDEN:
        if pattern.search(text):
            found.append(f"uses {label}")
    if text.count("{") != text.count("}"):
        found.append("unbalanced braces")
    return found


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    files = [Path(a) for a in argv] or sorted((root / "fixes").glob("*.css"))
    bad = 0
    for path in files:
        issues = problems(path.read_text(encoding="utf-8"))
        print(f"{'FAIL' if issues else 'ok  '} {path.name}" + (f": {'; '.join(issues)}" if issues else ""))
        bad += bool(issues)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
