#!/bin/bash
# The full compare run: every list, every view, stock Catppuccin and Catppuccin
# Latte, with scroll shots. About ten hours on four browsers.
#
#   tools/final-run.sh            # reports/compare/<date>-dark and -latte
#   tools/final-run.sh mytag      # reports/compare/mytag-dark and -latte
#   tools/final-run.sh mytag latte  # only one half: dark or latte
#
# Sites: the page each Catppuccin style is for, every site a fix names, and
# runs/survey.txt, runs/distros.txt and runs/mine.txt when present. Each half runs on
# its own copy of the installed OmaWeb, built for the stock theme in
# reports/compare/dark-data and latte-data, so switching the desktop's theme
# during the run changes nothing it measures. Don't update OmaWeb itself
# meanwhile: the browsers use the installed extension and host. Syncthing and the InvokeAI test copy are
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
invoke_pid=""
cleanup() {
  case $started in *syncthing*) systemctl --user stop syncthing ;; esac
  case $started in *invokeai*) kill "$invoke_pid" 2>/dev/null ;; esac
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
  invoke_pid=$!
  started="$started invokeai"
  for _ in $(seq 60); do curl -s -o /dev/null http://127.0.0.1:9090/ && break; sleep 2; done
fi

# The copies: the installed build, fixes and ports, compiled for a stock theme.
# Everything but the compiled index: the reader's files (reader/,
# darkreader.json) too, or the reader has nothing to run and every reader
# view measures as unthemed. less/ is only read, so it's shared.
copy() {
  local dir=$1 name=$2
  rm -rf "$dir" && mkdir -p "$dir/omaweb" || exit 1
  for f in "$DATA"/*; do
    case ${f##*/} in less|index.json) ;; *) cp -r "$f" "$dir/omaweb/" ;; esac
  done
  ln -s "$DATA/less" "$dir/omaweb/less"
  # Built in full: the views read the style files directly.
  XDG_DATA_HOME=$dir OMAWEB_THEME_DIR=/usr/share/omarchy/themes/$name OMAWEB_THEME_NAME=$name \
    omaweb apply --no-fetch | tail -1
}
D=$PWD/$R/dark-data
if [ "$ONLY" != latte ]; then step "building the Catppuccin copy"; copy "$D" catppuccin; fi
if [ "$ONLY" != dark ]; then step "building the Latte copy"; copy "$L" catppuccin-latte; fi

if [ "$ONLY" != latte ]; then
step "start dark"
XDG_DATA_HOME=$D python3 tools/compare.py --all --jobs 4 \
  --index "$D/omaweb/index.json" --styles --fixed --out "$R/$TAG-dark" $SITES > "$R/$TAG-dark.log" 2>&1
fi
if [ "$ONLY" != dark ]; then
step "start latte"
XDG_DATA_HOME=$L python3 tools/compare.py --all --jobs 4 \
  --variants styles,styles+fixes,reader,reader+fixes,remap+fixes,omaweb \
  --index "$L/omaweb/index.json" --styles --fixed --out "$R/$TAG-latte" $SITES > "$R/$TAG-latte.log" 2>&1
fi

cleanup
step done
