#!/usr/bin/env python3
"""Has the popular-sites list moved since the survey?

The survey (tools/survey.py) and runs/survey.txt come from Tranco's top 1000.
runs/tranco.txt keeps that list. This fetches today's list and reports:

* new sites: in today's top 1000, not in runs/tranco.txt. Each gets one
  plain fetch (survey.py's check), which says where its colors live
  (variables, fixed, mixed, no-css) and which CSS family it uses, or that it
  has no front page (unreachable) or shows a bot check (blocked).
* dropped sites: tracked in runs/survey.txt or runs/blocked.txt, but no
  longer in today's top 1000. Reported once; they stay tracked unless we
  drop them by hand.

Nothing changes by itself: we decide what to add to runs/survey.txt (or
runs/blocked.txt) and what to drop, then refresh the baseline:

    python3 tools/survey_diff.py            # report; exit 1 when there's news
    python3 tools/survey_diff.py --update   # also rewrite runs/tranco.txt

A new site with no front page is listed but isn't news.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from survey import AGENT, survey  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"


def sites(path: Path) -> list[str]:
    return [line.split()[0] for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def todays_list(top: int) -> tuple[str, list[str]]:
    latest = json.loads(fetch("https://tranco-list.eu/api/lists/date/latest"))
    data = fetch(f"https://tranco-list.eu/download/{latest['list_id']}/{top}").decode()
    ranked = [row[1] for row in csv.reader(io.StringIO(data)) if len(row) > 1]
    if len(ranked) < top * 0.9:  # a short or empty download is a failure, not news
        raise SystemExit(f"Tranco list {latest['list_id']} has only {len(ranked)} sites")
    return latest["list_id"], ranked


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=1000)
    parser.add_argument("--update", action="store_true", help="rewrite runs/tranco.txt")
    args = parser.parse_args()

    baseline = set(sites(RUNS / "tranco.txt"))
    tracked = set(sites(RUNS / "survey.txt")) | set(sites(RUNS / "blocked.txt"))
    list_id, today = todays_list(args.top)
    entered = [s for s in today if s not in baseline]
    dropped = sorted((tracked & baseline) - set(today))  # once: --update forgets them
    with cf.ThreadPoolExecutor(6) as pool:
        checked = list(pool.map(survey, entered))
    news = [r for r in checked if r["kind"] != "unreachable"]
    quiet = [r["site"] for r in checked if r["kind"] == "unreachable"]

    lines = [f"## Popular sites: Tranco list {list_id} against runs/tranco.txt", ""]
    if news:
        lines += [f"**New sites with a front page ({len(news)}):**", "",
                  "| Site | Colors | Family |", "|---|---|---|"]
        lines += [f"| {r['site']} | {r['kind']} | {', '.join(r.get('families', [])) or '-'} |"
                  for r in news]
        lines.append("")
    if dropped:
        lines += [f"**Tracked sites no longer in the top {args.top} ({len(dropped)}):** "
                  + ", ".join(dropped), ""]
    if quiet:
        lines += [f"New sites with no front page ({len(quiet)}): " + ", ".join(quiet), ""]
    if not (news or dropped or quiet):
        lines.append("No change.")
    report = "\n".join(lines) + "\n"
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as out:
            out.write(report)

    if args.update:
        head = [line for line in (RUNS / "tranco.txt").read_text().splitlines()
                if line.startswith("#")]
        head[0] = f"# Tranco top {args.top} (list {list_id}), one per line, in rank"
        (RUNS / "tranco.txt").write_text("\n".join(head + today) + "\n")
        print("runs/tranco.txt updated")
    return 1 if news or dropped else 0


if __name__ == "__main__":
    sys.exit(main())
