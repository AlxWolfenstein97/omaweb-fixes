#!/bin/bash
# The full compare run: every list, every view, the active theme and Catppuccin
# Latte, with scroll shots. About ten hours on four browsers.
#
#   tools/final-run.sh            # reports/compare/<date>-dark and -latte
#   tools/final-run.sh mytag      # reports/compare/mytag-dark and -latte
#   tools/final-run.sh mytag latte  # only one half: dark or latte
#
# Sites: the page each Catppuccin style is for, every site a fix names, and
# runs/*.txt (survey, distros, and mine.txt when present). The active theme
# runs against the installed OmaWeb; Latte against a copy built from it in
# reports/compare/latte-data. Syncthing and the InvokeAI test copy are
# started for their local pages when they're installed, and stopped after
# if this script started them. On a new box run tools/local-apps.sh first.
set -u
cd "$(dirname "$0")/.." || exit 1
TAG=${1:-$(date +%F)}
ONLY=${2:-}
R=reports/compare
L=$PWD/$R/latte-data
DATA=${XDG_DATA_HOME:-$HOME/.local/share}/omaweb
export AUDIT_HEADED=${AUDIT_HEADED:-1} AUDIT_SCROLL=${AUDIT_SCROLL:-2}
step() { echo "$(date +%H:%M) $1"; }
list() { for f in "$@"; do [ -f "$f" ] && grep -v '^\s*\(#\|$\)' "$f"; done; }
mkdir -p "$R"

SITES=$(list runs/survey.txt runs/distros.txt runs/mine.txt | awk '!seen[$0]++')

# Local apps with a Catppuccin style: their pages are only there while they run.
# Whatever this run starts it stops on the way out, stopped early or not.
started=""
cleanup() {
  case $started in *syncthing*) systemctl --user stop syncthing ;; esac
  case $started in *invokeai*) pkill -f "omaweb-invokeai/.venv/bin/invokeai-web" ;; esac
  started=""
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
if systemctl --user cat syncthing.service >/dev/null 2>&1 && ! systemctl --user is-active -q syncthing; then
  systemctl --user start syncthing && started="$started syncthing"
fi
INVOKE=$HOME/.cache/omaweb-invokeai
if [ -x "$INVOKE/.venv/bin/invokeai-web" ] && ! curl -s -o /dev/null http://127.0.0.1:9090/; then
  (cd "$INVOKE" && exec .venv/bin/invokeai-web --root "$PWD/root" > run.log 2>&1) &
  started="$started invokeai"
  for _ in $(seq 60); do curl -s -o /dev/null http://127.0.0.1:9090/ && break; sleep 2; done
fi

# The Latte copy: the installed build and fixes, compiled for Catppuccin Latte.
LATTE=/usr/share/omarchy/themes/catppuccin-latte
step "building the Latte copy"
rm -rf "$L" && mkdir -p "$L/omaweb" || exit 1
# Everything but the compiled index: the reader's files (reader/,
# darkreader.json) too, or the reader has nothing to run and every reader
# view measures as unthemed. less/ is only read, so it's shared.
for f in "$DATA"/*; do
  case ${f##*/} in less|index.json) ;; *) cp -r "$f" "$L/omaweb/" ;; esac
done
ln -s "$DATA/less" "$L/omaweb/less"
XDG_DATA_HOME=$L OMAWEB_THEME_DIR=$LATTE OMAWEB_THEME_NAME=catppuccin-latte omaweb apply --no-fetch | tail -1

if [ "$ONLY" != latte ]; then
# A theme switch builds lazily (styles compile as pages ask, in the native
# host); the views here read the style files directly, so build them all.
omaweb apply --no-fetch | tail -1
step "start dark"
python3 tools/compare.py --all --jobs 4 --styles --fixed --out "$R/$TAG-dark" $SITES > "$R/$TAG-dark.log" 2>&1
fi
if [ "$ONLY" != dark ]; then
step "start latte"
XDG_DATA_HOME=$L python3 tools/compare.py --all --jobs 4 \
  --variants styles,styles+fixes,reader,reader+fixes,remap+fixes,omaweb \
  --index "$L/omaweb/index.json" --styles --fixed --out "$R/$TAG-latte" $SITES > "$R/$TAG-latte.log" 2>&1
fi

cleanup
step done
