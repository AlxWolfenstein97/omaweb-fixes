#!/usr/bin/env python3
"""Rebuild the generated fixes from the recipes in sites/.

For each recipe: fetch the site's page, find its stylesheet, read the color
variables, map them onto the theme roles (tools/remap.py) and write
fixes/<recipe>.css. A file only changes when the result does, so the daily
job commits nothing on quiet days. Every fix is checked (tools/check.py)
before it's written.

    python3 tools/regenerate.py            # all recipes
    python3 tools/regenerate.py youtube    # one
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402
import remap  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
# The site turned the script away: not a change in its colors.
BLOCKED = {401, 403, 429}


def get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "en-US"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


def header(recipe_id: str, recipe: dict, counts: dict[str, int]) -> str:
    lines = ["/* ==OmaWebFix==", f"@name {recipe['name']}"]
    lines += [f"@match {m['type']} {m['value']}" for m in recipe["match"]]
    lines += [f"@engine {recipe.get('engine', 'styles')}",
              f"@generated sites/{recipe_id}.json by tools/regenerate.py",
              "@variables " + ", ".join(f"{mode} {n}" for mode, n in counts.items()),
              "==/OmaWebFix== */", ""]
    return "\n".join(lines)


def regenerate(recipe_id: str) -> bool:
    recipe = json.loads((ROOT / "sites" / f"{recipe_id}.json").read_text())
    if recipe["source"].get("stylesheets"):
        # Sites that serve a different build to scripts than to browsers
        # (ChatGPT) name their stylesheets here, as read in a real browser.
        links = recipe["source"]["stylesheets"]
    else:
        page = get(recipe["source"]["page"])
        links = re.findall(recipe["source"]["stylesheet"], page)
    if not links:
        raise RuntimeError(f"{recipe_id}: no stylesheet matched on {recipe['source']['page']}")
    # Read every stylesheet the page links (YouTube splits its palette across
    # builds); when two define the same variable, the later one wins.
    css = ""
    base = re.match(r"https?://[^/]+", recipe["source"]["page"]).group(0)
    for link in dict.fromkeys(links):
        url = link.replace("&amp;", "&").replace("\\u0026", "&")
        css += get(url if url.startswith("http") else base + url) + "\n"
    body, counts = remap.build(css, recipe)
    if not body:
        raise RuntimeError(f"{recipe_id}: no variables found; the site changed its palette")
    text = header(recipe_id, recipe, counts) + body
    problems = check.problems(text)
    if problems:
        raise RuntimeError(f"{recipe_id}: generated fix fails the check: {problems}")
    out = ROOT / "fixes" / f"{recipe_id}.css"
    if out.exists() and out.read_text() == text:
        print(f"{recipe_id}: unchanged ({counts})")
        return False
    out.write_text(text)
    print(f"{recipe_id}: written ({counts})")
    return True


def main(argv: list[str]) -> int:
    # Recipes marked "manual" are rebuilt only when named: their stylesheet
    # addresses come from a real browser and change with each release.
    ids = argv or sorted(p.stem for p in (ROOT / "sites").glob("*.json")
                         if not json.loads(p.read_text()).get("manual"))
    failed = 0
    for recipe_id in ids:
        try:
            regenerate(recipe_id)
        except urllib.error.HTTPError as exc:
            if exc.code not in BLOCKED:
                print(f"{recipe_id}: FAILED {exc}", file=sys.stderr)
                failed += 1
                continue
            # The fix it has stays. A warning, so the run is red only for real trouble.
            note = f"{recipe_id}: skipped, the site refused the request ({exc}); its fix stays as it is"
            print(f"::warning::{note}" if os.environ.get("GITHUB_ACTIONS") else note)
        except Exception as exc:  # noqa: BLE001 - one site's trouble shouldn't stop the rest
            print(f"{recipe_id}: FAILED {exc}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
