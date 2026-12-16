#!/usr/bin/env python3
"""The security baseline every fix must pass. OmaWeb runs the same checks
before it uses a fix, so a fix that slips past this repo is still refused.

A fix is plain CSS that only recolors:

* a header naming the fix, where it applies (@match) and which engine's
  pages it belongs to (@engine styles | remap | reader | any;
  styles fixes also apply on remapped pages), and maybe an engine choice
  for its pages (@remap on | off, @styles off, @reader on | off, @canvas on);
* no way to load anything: no url(), image-set(), @import or @font-face, so a
  fix can't fetch a file or report which pages you visit;
* nothing that runs code: no expression(), behavior, -moz-binding or
  javascript:;
* no backslash escapes, which could hide any of the above;
* at most 256 KiB.

A family (families/*.css, one style for every site on a framework) passes
all of that, and is narrower still: its header names a @detect pattern, a
plain regular expression over the root's variable names, and its rules may
only set CSS variables, on the root, for a light or a dark page.

    python3 tools/check.py              # every file in fixes/ and families/
    python3 tools/check.py FILE...
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

MAX_BYTES = 256 * 1024
ENGINES = {"styles", "remap", "reader", "any"}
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
    if meta.get("remap", "on") not in ("on", "off"):
        found.append(f"bad @remap {meta.get('remap')}")
    if meta.get("styles", "on") not in ("on", "off"):
        found.append(f"bad @styles {meta.get('styles')}")
    if meta.get("reader", "on") not in ("on", "off"):
        found.append(f"bad @reader {meta.get('reader')}")
    if meta.get("canvas", "on") != "on":
        found.append(f"bad @canvas {meta.get('canvas')}")
    for pattern, label in FORBIDDEN:
        if pattern.search(text):
            found.append(f"uses {label}")
    if text.count("{") != text.count("}"):
        found.append("unbalanced braces")
    return found


_FAMILY_HEADER = re.compile(r"^/\* ==OmaWebFamily==\n(.*?)\n==/OmaWebFamily== \*/\n", re.S)
_FAMILY_SELECTOR = re.compile(r'^:root\[data-omaweb-page="(?:light|dark)"\]$')


def family_problems(text: str) -> list[str]:
    found = []
    if len(text.encode("utf-8")) > MAX_BYTES:
        found.append("larger than 256 KiB")
    m = _FAMILY_HEADER.match(text)
    if not m:
        return found + ["missing the ==OmaWebFamily== header"]
    meta = {}
    for line in m.group(1).splitlines():
        key, _, value = line.strip().partition(" ")
        if key.startswith("@"):
            meta[key[1:]] = value.strip()
    if not meta.get("name"):
        found.append("no @name")
    detect = meta.get("detect", "")
    if not detect or len(detect) > 300:
        found.append("no @detect, or one over 300 characters")
    else:
        try:
            re.compile(detect)
        except re.error:
            found.append("@detect is not a regular expression")
    for pattern, label in FORBIDDEN:
        if pattern.search(text[m.end():]):
            found.append(f"uses {label}")
    if text.count("{") != text.count("}"):
        found.append("unbalanced braces")
    body = re.sub(r"/\*.*?\*/", "", text[m.end():], flags=re.S)
    for selector, block in re.findall(r"([^{}]*)\{([^{}]*)\}", body):
        if not _FAMILY_SELECTOR.match(selector.strip()):
            found.append(f"rule outside the root: {selector.strip()[:60]}")
        for decl in filter(None, (d.strip() for d in block.split(";"))):
            if not decl.startswith("--"):
                found.append(f"sets more than variables: {decl[:60]}")
                break
    if re.sub(r"([^{}]*)\{([^{}]*)\}", "", body).strip():
        found.append("text outside rules")
    return found


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    files = [Path(a) for a in argv] or (sorted((root / "fixes").glob("*.css"))
                                         + sorted((root / "families").glob("*.css")))
    bad = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        issues = family_problems(text) if path.parent.name == "families" else problems(text)
        print(f"{'FAIL' if issues else 'ok  '} {path.name}" + (f": {'; '.join(issues)}" if issues else ""))
        bad += bool(issues)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
