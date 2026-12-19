#!/usr/bin/env python3
"""Side-by-side sheets: each site in its own colors and under every engine.

For each site, one PNG with a labelled panel per variant:

    site light    the site untouched, the browser asking for light
    site dark     the same, asking for dark (differs where the site has a dark mode)
    styles        the Catppuccin style alone, no fixes
    styles+fixes  the style with this repo's fixes
    reader        OmaWeb's Dark Reader engine alone
    reader+fixes  the reader with this repo's fixes
    remap+fixes   the variables remap with this repo's fixes
    omaweb        what OmaWeb does with the user's settings

Each variant is one run of tools/audit.mjs with the real extension and host
(AUDIT_WEB), under its own copy of the OmaWeb config with the engines set;
the user's own config and data are only read. The sheets are the reference
for picking colors: what the site looked like, and what each engine made of
it.

    python3 tools/compare.py bing.com voice.google.com
    python3 tools/compare.py --fixed              # every site a fix names
    python3 tools/compare.py --styles             # every Catppuccin style's page
    python3 tools/compare.py --survey reports/<date>/web.json   # a whole audit
    python3 tools/compare.py --variants site-light,reader,omaweb example.com

Where no Catppuccin style claims a site, the style and reader variants are
skipped: they'd repeat the site untouched and what OmaWeb does (--all runs
them anyway).

Options: --out DIR (default reports/compare/<date>), --index FILE (an OmaWeb
index.json for another theme, e.g. a light one), --host PATH (an
omaweb-host working copy).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()

# name: (engines, browser color scheme or None for the theme's)
VARIANTS = {
    "site-light": ({"styles": False, "reader": False, "remap": False, "fixes": False}, "light"),
    "site-dark": ({"styles": False, "reader": False, "remap": False, "fixes": False}, "dark"),
    "styles": ({"styles": True, "reader": False, "remap": False, "fixes": False}, None),
    "styles+fixes": ({"styles": True, "reader": False, "remap": False, "fixes": True}, None),
    "reader": ({"styles": False, "reader": True, "remap": False, "fixes": False}, None),
    "reader+fixes": ({"styles": False, "reader": True, "remap": False, "fixes": True}, None),
    "remap+fixes": ({"styles": False, "reader": False, "remap": True, "fixes": True}, None),
    "omaweb": (None, None),
}


# Variants that only differ from the others where a Catppuccin style claims
# the site, a fix names it, or OmaWeb gives it the remap: elsewhere "styles"
# is the site untouched and "reader+fixes" and "reader" are what OmaWeb does.
# --all keeps them anyway.
STYLE_ONLY = {"styles", "styles+fixes", "reader+fixes", "reader"}


def file_of(site: str) -> str:
    """A site's file name, as tools/audit.mjs writes it: a whole address (a
    local app, http://127.0.0.1:8384/) without its scheme."""
    return re.sub(r"^https?://", "", site).rstrip("/").replace("/", "_")


def styled(sites: list[str], landed: dict[str, str] | None = None) -> set[str]:
    """The sites a Catppuccin style (not an add-on overlay) claims, by the
    installed OmaWeb's own index: at the bare and www. address, or, given
    landed (site: the URL a run ended up at), where the site redirected."""
    lib = HOME / "Work" / "omaweb" / "lib"
    if not lib.exists():
        lib = HOME / ".config/omarchy/plugins/io.github.alxwolfenstein97.omaweb/lib"
    sys.path.insert(0, str(lib))
    try:
        from omaweb import fixes
        from omaweb.host import Index
    except ImportError:
        return set(sites)
    index = Index()
    index.load()
    real = [b["matches"] for b in index.blocks if not b.get("fix") and not b.get("overlay")]
    # Most bare domains answer from www., and many styles only name that.
    landed = landed or {}
    def urls(s):
        if s.startswith("http://"):
            return [s]
        return [f"https://{s}/", f"https://www.{s}/", *([landed[s]] if landed.get(s) else [])]
    return {s for s in sites if any(fixes.matches(u, m) for m in real for u in urls(s))}


def style_sites() -> list[str]:
    """One page per Catppuccin style in OmaWeb's index, picked as
    tools/audit.mjs picks it: audit/pages.json first, then the main address
    a regexp leads with, the shortest public domain, a prefix rule. Add-on
    styles (no site of their own) and self-hosted ones are left out."""
    index = json.loads((Path(os.environ.get("OMAWEB_INDEX") or HOME / ".local/share/omaweb/index.json")).read_text())
    pages = json.loads((ROOT / "audit" / "pages.json").read_text())
    out = []
    for style in index.get("styles") or []:
        entry = pages.get(style["id"]) or {}
        if entry.get("skip") or style["id"] in ("shinigami-eyes", "indie-wiki-buddy"):
            continue
        url = entry.get("url")
        rules = [m for b in style.get("blocks") or [] for m in b.get("matches") or []]
        if not url:
            for m in rules:
                lead = m["type"] == "regexp" and re.match(r"^\^?https?(?:\??|\[s\]\?)?://((?:[a-z0-9-]|\\?\.)+)", m["value"], re.I)
                # Only a whole host: "homepage\\." leads to nowhere.
                if lead and not re.search(r"[*+?(\[]", lead[1]) and not lead[1].replace("\\.", ".").endswith("."):
                    url = "https://" + lead[1].replace("\\.", ".") + "/"
                    break
        if not url:
            domains = sorted((m["value"].removeprefix("*.") for m in rules if m["type"] == "domain"
                              and not re.search(r"example\.|localhost|\.local$|^\d", m["value"])), key=len)
            url = f"https://{domains[0]}/" if domains else next(
                (m["value"] for m in rules if m["type"] == "prefix" and m["value"].startswith("https://")), None)
        if url:
            # Local apps keep their http:// address; the rest is a host.
            site = url if url.startswith("http://") else re.sub(r"^https?://", "", url).rstrip("/")
            if site not in out:
                out.append(site)
    return out


def fixed_sites() -> list[str]:
    """One site per domain a fix in fixes/ matches."""
    sites = []
    for path in sorted((ROOT / "fixes").glob("*.css")):
        head = path.read_text(encoding="utf-8").split("==/OmaWebFix==")[0]
        for kind, value in re.findall(r"@match\s+(domain|url|prefix)\s+(\S+)", head):
            if kind == "domain":
                site = value
            elif value.startswith("http://"):
                # A local app (InvokeAI on 127.0.0.1:9090) speaks only http:
                # a bare address would be tried over https and fail. Its
                # localhost twin is the same app.
                site = re.sub(r"^http://localhost\b", "http://127.0.0.1", value).rstrip("/") + "/"
            else:
                site = re.sub(r"^https://", "", value).rstrip("/")
            if site not in sites:
                sites.append(site)
    return sites


def config_dir(out: Path, name: str, engines: dict | None) -> Path:
    """An XDG_CONFIG_HOME with the user's OmaWeb config, engines replaced, and
    Omarchy's config linked so the theme resolves the same."""
    home = out / ".cfg" / name
    (home / "omaweb").mkdir(parents=True, exist_ok=True)
    src = HOME / ".config" / "omaweb" / "config.json"
    cfg = json.loads(src.read_text()) if src.exists() else {"version": 1}
    if engines is not None:
        cfg["engines"] = engines
    (home / "omaweb" / "config.json").write_text(json.dumps(cfg, indent=2))
    link = home / "omarchy"
    if not link.exists():
        link.symlink_to(HOME / ".config" / "omarchy")
    return home


# Every browser of every variant takes a slot: --jobs is the most headless
# Chromes alive at once, whatever the split (8 variants each starting their own
# ran a 16 GB box out of memory).
BROWSERS = threading.BoundedSemaphore(4)
CHUNK = 25  # sites per browser run


MIN_FREE_GB = 3.0  # don't start a browser below this much available RAM


def wait_for_memory() -> None:
    """Hold a browser's start until the box has room for it: a heavy page can
    take a browser past 2 GB, and running out takes the whole session down."""
    import time
    while True:
        try:
            info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            free = int(info["MemAvailable"].split()[0]) / 1024 / 1024
        except (OSError, KeyError, ValueError):
            return
        if free >= MIN_FREE_GB:
            return
        time.sleep(5)


def run(out: Path, name: str, sites: list[str], args: argparse.Namespace, parts: int = 1) -> dict[str, dict]:
    """One variant over its sites, split across `parts` browsers at once; each
    part writes to its own folder and the parts are merged into out/name."""
    engines, scheme = VARIANTS[name]
    env = dict(os.environ, AUDIT_WEB="1", AUDIT_SHOTS="1",
               AUDIT_DELAY=str(args.delay), XDG_CONFIG_HOME=str(config_dir(out, name, engines)))
    if args.host:
        env["AUDIT_HOST"] = args.host
    if args.index:
        env["OMAWEB_INDEX"] = args.index
    if scheme:
        env["AUDIT_SCHEME"] = scheme
    parts = max(1, min(parts, len(sites)))
    chunks = [sites[k::parts] for k in range(parts)]
    dest = out / name
    print(f"compare: {name} ({len(sites)} sites, {parts} run(s))", flush=True)

    def part(k: int) -> list[dict]:
        pdir = dest / f"part-{k}" if parts > 1 else dest
        try:
            with BROWSERS:
                wait_for_memory()
                subprocess.run(["node", str(ROOT / "tools" / "audit.mjs"), *chunks[k]],
                               env=env | {"AUDIT_OUT": str(pdir)}, cwd=ROOT, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=120 * len(chunks[k]) + 60)
        except subprocess.TimeoutExpired:
            print(f"compare: {name} part {k} timed out", flush=True)
        try:
            return json.loads((pdir / "web.json").read_text())["results"]
        except (OSError, ValueError, KeyError):
            return []

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=parts) as pool:
        lists = list(pool.map(part, range(parts)))
    results = [r for rs in lists for r in rs]
    if parts > 1:
        (dest / "web").mkdir(parents=True, exist_ok=True)
        for k in range(parts):
            pdir = dest / f"part-{k}"
            for shot in (pdir / "web").glob("*.png"):
                shot.replace(dest / "web" / shot.name)
            shutil.rmtree(pdir, ignore_errors=True)
        (dest / "web.json").write_text(json.dumps({"results": results}, indent=1) + "\n")
    missing = len(sites) - len(results)
    if missing:
        print(f"compare: {name}: {missing} of {len(sites)} site(s) have no result", flush=True)
    return {r["site"]: r for r in results}


def sheet(out: Path, site: str, names: list[str], found: dict[str, dict[str, dict]]) -> Path | None:
    from PIL import Image, ImageDraw, ImageFont
    cols, w, h, bar = 2, 640, 400, 28
    # Scroll shots (AUDIT_SCROLL) stack under each panel's top.
    screens = 1 + max((len(list((out / n / "web").glob(f"{file_of(site)}.s*.png"))) for n in names
                       if (out / n / "web").exists()), default=0)
    ph = h * screens
    rows = (len(names) + cols - 1) // cols
    img = Image.new("RGB", (cols * w, rows * (ph + bar)), "#202020")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 16)
    except OSError:
        font = ImageFont.load_default()
    any_shot = False
    for i, name in enumerate(names):
        x, y = (i % cols) * w, (i // cols) * (ph + bar)
        r = found.get(name, {}).get(site, {})
        m = r.get("measure") or r
        # The engine as measured only for "omaweb": the page-side guess
        # mistakes a site's own constructed sheets for a style.
        label = name if name != "omaweb" else f"omaweb: {r.get('engine') or 'none'}"
        if not r:
            label += " (no result)"
        if isinstance(m.get("onPalette"), (int, float)):
            label += f", palette {round(100 * m['onPalette'])}%"
        draw.text((x + 8, y + 5), label, fill="#ffffff", font=font)
        shot = out / name / "web" / f"{file_of(site)}.png"
        if shot.exists():
            any_shot = True
            img.paste(Image.open(shot).convert("RGB").crop((0, 0, 1280, 800)).resize((w, h)), (x, y + bar))
            for k in range(1, screens):
                more = out / name / "web" / f"{file_of(site)}.s{k}.png"
                if more.exists():
                    img.paste(Image.open(more).convert("RGB").crop((0, 0, 1280, 800)).resize((w, h)), (x, y + bar + k * h))
    if not any_shot:
        return None
    path = out / f"{file_of(site)}.png"
    img.save(path)
    return path


def own_scope() -> None:
    """Run in a systemd scope of our own with a memory cap, unless already in
    one. The browsers otherwise share the caller's cgroup (a terminal, an
    agent's shell), and when they eat the memory, systemd-oomd kills that whole
    group, caller included; at the cap only a browser goes (its sites come
    back with no result). The cap is 60% of RAM; OMAWEB_COMPARE_SCOPE=off
    skips this, a number sets the cap in GB."""
    want = os.environ.get("OMAWEB_COMPARE_SCOPE", "")
    if want in ("off", "in") or not shutil.which("systemd-run"):
        return
    try:
        total = int(dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
                    ["MemTotal"].split()[0]) / 1024 / 1024
    except (OSError, KeyError, ValueError):
        return
    cap = float(want) if want else round(total * 0.6, 1)
    os.environ["OMAWEB_COMPARE_SCOPE"] = "in"
    os.execvp("systemd-run", ["systemd-run", "--user", "--scope", "--quiet", "--collect",
                              "-p", f"MemoryMax={cap}G", "-p", "MemorySwapMax=0",
                              sys.executable, *sys.argv])


def headed_rule() -> None:
    """AUDIT_HEADED windows (class omaweb-audit) open on workspace 9 without
    taking the screen, and keep drawing while it isn't shown: Hyprland stops
    asking a hidden window for frames, and a screenshot then stalls. A
    runtime rule, gone on the next reload: audit.mjs puts it in again before
    every window."""
    if not os.environ.get("AUDIT_HEADED") or not shutil.which("hyprctl"):
        return
    subprocess.run(["hyprctl", "eval", 'hl.window_rule({ name = "omaweb-audit", match = { class = "^omaweb-audit$" }, '
                    'workspace = "9 silent", render_unfocused = true })'], capture_output=True)


def main() -> int:
    own_scope()
    headed_rule()
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("sites", nargs="*")
    p.add_argument("--fixed", action="store_true", help="every site a fix names")
    p.add_argument("--styles", action="store_true", help="the page each Catppuccin style is for")
    p.add_argument("--survey", metavar="WEB_JSON", help="every reachable site in an audit web.json")
    p.add_argument("--all", action="store_true", help="run every variant on every site")
    p.add_argument("--variants", default=",".join(VARIANTS))
    p.add_argument("--out")
    p.add_argument("--index")
    p.add_argument("--host", default=str(HOME / "Work" / "omaweb" / "bin" / "omaweb-host")
                   if (HOME / "Work" / "omaweb" / "bin" / "omaweb-host").exists() else None)
    p.add_argument("--delay", type=int, default=4000)
    p.add_argument("--jobs", type=int, default=4, help="browsers at once, across all variants (default 4)")
    args = p.parse_args()
    global BROWSERS
    BROWSERS = threading.BoundedSemaphore(max(1, args.jobs))
    sites = args.sites + (fixed_sites() if args.fixed else [])
    if args.styles:
        sites += [s for s in style_sites() if s not in sites]
    if args.survey:
        sites += [r["site"] for r in json.loads(Path(args.survey).read_text())["results"]
                  if r.get("status") != "blocked" and r["site"] not in sites]
    names = [n for n in args.variants.split(",") if n in VARIANTS]
    if not sites or not names:
        p.error("no sites or variants")
    # Absolute: the configs under it reach OmaWeb's host through the browser,
    # which starts the host in another folder, where a relative path leads
    # nowhere and the host falls back to the default engines.
    out = (Path(args.out) if args.out else ROOT / "reports" / "compare" / datetime.date.today().isoformat()).resolve()
    out.mkdir(parents=True, exist_ok=True)
    # A fixed site's "reader" shot (no fixes) is the one that shows whether
    # its fix is still needed.
    fixed = {f.split("/")[0] for f in fixed_sites()}
    keep = set(sites) if args.all else styled(sites) | {
        s for s in sites if any(s == f or s.endswith("." + f) or f.endswith("." + s) for f in fixed)}
    # Views run side by side (--jobs browsers at once; most of a page's time is
    # waiting for it to settle). Each starts at a different point of the list,
    # so one site isn't loaded by every browser at the same moment.
    from concurrent.futures import ThreadPoolExecutor
    def one(i_name):
        i, name = i_name
        todo = sites if name not in STYLE_ONLY or args.all else [s for s in sites if s in keep]
        shift = (i * len(todo)) // max(1, len(names))
        todo = todo[shift:] + todo[:shift]
        # Each variant is cut into short runs that queue for the --jobs
        # browser slots, so a slot that frees up takes the next run of any
        # variant and the long variants don't finish one browser at a time.
        parts = max(1, -(-len(todo) // CHUNK))
        return name, (run(out, name, todo, args, parts) if todo else {})
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        found = dict(pool.map(one, enumerate(names)))
    # The skip rests on a guess from the address. Check it against what the
    # run saw: a site that redirected to a styled page, or that OmaWeb painted
    # with a style, gets the skipped variants after all, in this run. (The
    # page-side engine guess can mistake a site's own constructed sheets for a
    # style: those cost a few extra shots, not a missed bug.)
    doubt: list[str] = []
    if not args.all and STYLE_ONLY & set(names):
        landed = {s: r.get("url") for n in ("omaweb", "site-dark", "site-light", "remap+fixes")
                  for s, r in (found.get(n) or {}).items() if r.get("url")}
        rest = [s for s in sites if s not in keep]
        # A remapped site's "reader" shot shows whether the remap still wins.
        # Any view counts: msn.com's plain shots showed a style claiming the
        # page while OmaWeb's own view had picked the reader.
        doubt = sorted(styled(rest, landed) | {s for s in rest for n in found if ((found.get(n) or {}).get(s) or {}).get("engine") in ("styles", "remap")})
        if doubt:
            print(f"compare: {len(doubt)} site(s) redirect to a styled page or were painted by a style or the remap; "
                  f"shooting the style variants for them too: {' '.join(doubt)}", flush=True)
            def extra(name):
                got = run(out / ".extra", name, doubt, args, max(1, -(-len(doubt) // CHUNK)))
                src = out / ".extra" / name / "web"
                if src.exists():
                    (out / name / "web").mkdir(parents=True, exist_ok=True)
                    for shot in src.glob("*.png"):
                        shot.replace(out / name / "web" / shot.name)
                found[name] = (found.get(name) or {}) | got
                (out / name / "web.json").write_text(json.dumps({"results": list(found[name].values())}, indent=1) + "\n")
            with ThreadPoolExecutor(max_workers=len(STYLE_ONLY)) as pool:
                list(pool.map(extra, [n for n in names if n in STYLE_ONLY]))
            shutil.rmtree(out / ".extra", ignore_errors=True)
    # The page measure reads styles, not pixels: a white canvas or a big light
    # picture passes it. The top shot of what OmaWeb did says what it looks
    # like: the share of pixels far off the theme's side (bright on a dark
    # theme, dark on a light one).
    index_path = Path(args.index) if args.index else Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "omaweb" / "index.json"
    try:
        light = json.loads(index_path.read_text())["theme"]["mode"] == "light"
    except (OSError, ValueError, KeyError):
        light = False
    looks = {}
    if "omaweb" in names:
        from PIL import Image
        for site in sites:
            shot = out / "omaweb" / "web" / f"{file_of(site)}.png"
            if shot.exists():
                im = Image.open(shot).convert("L").resize((256, 180))
                px = list(im.getdata())
                off = sum(1 for v in px if (v < 60 if light else v > 200)) / len(px)
                looks[site] = round(off, 3)
    summary = {}
    for site in sites:
        path = sheet(out, site, names, found)
        summary[site] = {n: {k: (found[n].get(site) or {}).get(k) for k in ("status", "engine")}
                         | {"palette": ((found[n].get(site) or {}).get("measure") or found[n].get(site) or {}).get("onPalette")}
                         for n in names}
        if site in looks:
            summary[site]["shotOff"] = looks[site]
        print(f"  {site}: {path.name if path else 'no shots'}")
    # Trust nothing: with every engine off, nothing of OmaWeb's may paint. If
    # it did, the variant configs didn't reach the host and the run is void.
    for name in ("site-light", "site-dark"):
        painted = [s for s, r in (found.get(name) or {}).items() if r.get("engine") in ("reader", "remap")]
        if painted:
            print(f"compare: WARNING: {name} has OmaWeb painting on {len(painted)} site(s) "
                  f"(e.g. {' '.join(painted[:3])}); the engine settings didn't take. Don't trust this run.")
    seen = [s for s in sites if looks.get(s, 0) > 0.25
            and ((found.get("omaweb") or {}).get(s) or {}).get("status") == "themed"]
    if seen:
        print(f"compare: {len(seen)} site(s) measure as themed but over a quarter of the shot is "
              f"{'dark' if light else 'bright'} (a canvas, a big picture?): {' '.join(seen)}")
    for s in doubt:
        summary[s]["redirected"] = "the address guess skipped the style variants; shot after the run"
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
