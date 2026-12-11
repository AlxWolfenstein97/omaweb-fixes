#!/usr/bin/env python3
"""How does the wider web keep its colors? A survey to size the work.

For each site in a top-sites list (Tranco, a research ranking) this fetches
the front page once, plus its stylesheets, and sorts the site by where its
colors live:

* variables: the palette sits in CSS custom properties and most color rules
  read them (Tailwind 4, Material 3, Primer, StyleX, Bootstrap 5, shadcn...).
  These can get generated styles, the YouTube way.
* fixed: colors are written straight into the rules. These need the capture
  route (Dark Reader as a compiler) or selector fixes.
* mixed: some of each.
* no-css: the page ships no stylesheet a plain fetch can see (built in the
  browser, or a bot wall).

One visit per site, a few at a time, each to a different site. Nothing is
stored but counts.

    python3 tools/survey.py LIST.csv [--top 500] [--workers 6]
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
ROOT = Path(__file__).resolve().parents[1]
MAX = 3 * 1024 * 1024

COLOR = r"(?:#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)|oklch\([^)]*\)|oklab\([^)]*\)|lab\([^)]*\)|lch\([^)]*\))"
VAR_DEF = re.compile(r"(--[\w-]+)\s*:\s*" + COLOR)
PROPS = r"(?:color|background(?:-color)?|border(?:-[a-z]+)*-color|border|fill|stroke|outline-color)"
LITERAL_USE = re.compile(r"(?<![\w-])" + PROPS + r"\s*:\s*[^;{}]*?" + COLOR)
VAR_USE = re.compile(r"(?<![\w-])" + PROPS + r"\s*:\s*[^;{}]*?var\(--")
FAMILIES = {
    "tailwind": re.compile(r"--tw-|--color-[a-z]+-(?:50|100|500|950)\s*:"),
    "material": re.compile(r"--(?:md|mat|mdc)-sys-color|--gm3-sys-color"),
    "primer": re.compile(r"--(?:fgColor|bgColor|borderColor)-|--color-canvas-"),
    "stylex": re.compile(r"--x[a-z0-9]{6,8}\s*:"),
    "bootstrap": re.compile(r"--bs-(?:body-bg|primary|secondary)"),
    "shadcn": re.compile(r"--(?:background|foreground|card|popover|muted)\s*:\s*(?:hsl|oklch|\d)"),
    "radix": re.compile(r"--(?:gray|slate|mauve)-a?\d{1,2}\s*:"),
    "hashed": re.compile(r"--t[0-9a-f]{16}\s*:"),
}


def get(url: str, timeout: float = 15) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "en-US"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.geturl(), response.read(MAX).decode("utf-8", "replace")


def survey(domain: str) -> dict:
    try:
        final, html = get(f"https://{domain}/")
    except Exception as exc:  # noqa: BLE001
        return {"site": domain, "kind": "unreachable", "why": type(exc).__name__}
    if re.search(r"just a moment|attention required|captcha|access denied", html[:5000], re.I):
        return {"site": domain, "kind": "blocked"}
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I))
    links = re.findall(r"<link[^>]+rel=[\"']?stylesheet[^>]*>", html, re.I)
    hrefs = []
    for tag in links:
        m = re.search(r"href=[\"']([^\"']+)", tag)
        if m:
            hrefs.append(urllib.parse.urljoin(final, m.group(1).replace("&amp;", "&")))
    fetched = 0
    for href in hrefs[:6]:
        if not href.startswith("https://"):
            continue
        try:
            css += "\n" + get(href)[1]
            fetched += 1
        except Exception:  # noqa: BLE001
            pass
    if len(css) < 500:
        return {"site": domain, "kind": "no-css", "sheets": fetched}
    defs = {m.group(1) for m in VAR_DEF.finditer(css)}
    literal = len(LITERAL_USE.findall(css))
    via_var = len(VAR_USE.findall(css))
    share = via_var / max(1, via_var + literal)
    if len(defs) >= 15 and share >= 0.5:
        kind = "variables"
    elif len(defs) >= 15 and share >= 0.2:
        kind = "mixed"
    else:
        kind = "fixed"
    families = [name for name, rx in FAMILIES.items() if rx.search(css)]
    return {"site": domain, "kind": kind, "colorVars": len(defs), "viaVar": round(share, 2),
            "families": families, "sheets": fetched, "bytes": len(css)}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("list")
    parser.add_argument("--top", type=int, default=500)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args(argv)
    sites = []
    for line in Path(args.list).read_text().splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 2:
            sites.append(parts[1])
    sites = sites[: args.top]
    results = []
    with cf.ThreadPoolExecutor(args.workers) as pool:
        for i, result in enumerate(pool.map(survey, sites), 1):
            results.append(result)
            if i % 50 == 0:
                print(f"{i}/{len(sites)}", file=sys.stderr)
    counts = Counter(r["kind"] for r in results)
    fams = Counter(f for r in results for f in r.get("families", []))
    out = ROOT / "reports" / date.today().isoformat() / "survey.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"list": Path(args.list).name, "top": len(sites),
                               "counts": counts, "families": fams, "results": results}, indent=1) + "\n")
    print(json.dumps({"counts": counts, "families": fams}))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
