#!/bin/bash
# The hand-checked half of a run: each site in runs/manual.txt opened in a
# Chrome profile of its own (logged in, past its bot check) and shot in every
# view the full run has, by switching OmaWeb's engines, then laid side by side in one sheet
# per site under reports/manual/<tag>/. Run it once per theme.
#
#   tools/manual-views.sh setup         # just open the profile, to log in and click through checks
#   tools/manual-views.sh dark          # the sites without "# vpn"
#   tools/manual-views.sh latte --vpn   # only the "# vpn" ones
#   ONLY='pcpartpicker|192.168' tools/manual-views.sh latte   # only sites matching ONLY
#
# The profile is separate from your everyday Chrome and never syncs, so none of
# these tabs, logins or history end up there. It lives in $PROFILE; delete that
# folder to start over.
#
# The browser window must stay in view and in front while it runs: each page
# opens as a new tab, is shot with grim, and closed with Ctrl+W. Sheets of
# logged-in pages can show your account; they stay out of git. Engines are put
# back to OmaWeb's defaults at the end, stopped early or not.
set -u
cd "$(dirname "$0")/.."
tag=${1:?usage: tools/manual-views.sh setup | TAG [--vpn]}; vpn=${2:-}
PROFILE=${PROFILE:-$HOME/.local/share/omaweb-fixes/chrome}; mkdir -p "$PROFILE"; chmod 700 "$PROFILE"
browser() {
  setsid -f google-chrome-stable --user-data-dir="$PROFILE" --disable-sync --no-first-run \
    --no-default-browser-check "$@" >/dev/null 2>&1 </dev/null
}
if [ "$tag" = setup ]; then browser; exit; fi
out=reports/manual/$tag; mkdir -p "$out"
ow() { python3 ~/.config/omarchy/plugins/io.github.alxwolfenstein97.omaweb/bin/omaweb "$@" >/dev/null 2>&1; }
eng() { ow engine styles "$1"; ow engine reader "$2"; ow engine remap "$3"; ow engine fixes "$4"; }
trap 'eng on auto auto on' EXIT
trap 'exit 130' INT TERM HUP
font=$(fc-list | grep -i -m1 'DejaVuSans.ttf\|NotoSans-Regular' | cut -d: -f1)
active() { hyprctl activewindow -j | python3 -c 'import json,sys;c=json.load(sys.stdin);print(c.get("class") or "-", "%d,%d %dx%d" % (c["at"][0], c["at"][1]+90, c["size"][0], c["size"][1]-90))'; }
# Only ever this profile's window: your everyday Chrome has the same class, and
# Ctrl+W there would close your tabs.
ours() {
  local pid; pid=$(hyprctl activewindow -j | python3 -c 'import json,sys;print(json.load(sys.stdin).get("pid") or 0)')
  # Chrome's lock in the profile names the process that has it open: host-pid.
  [[ $(readlink "$PROFILE/SingletonLock" 2>/dev/null) == *-"$pid" ]]
}
grep -v '^\s*#' runs/manual.txt | grep -v '^\s*$' | while read -r url rest; do
  [ -n "${ONLY:-}" ] && ! [[ $url =~ $ONLY ]] && continue
  if [ "$vpn" = --vpn ]; then [[ $rest == *vpn* ]] || continue; else [[ $rest == *vpn* ]] && continue; fi
  browser "$url"; sleep 7
  ours || { echo "manual-views: its browser isn't in front, stopping"; exit 1; }
  # Escape closes a sign-in prompt (Google's) laid over the page.
  wtype -k Escape; sleep 1
  read -r cls geo <<<"$(active)"
  name=$(echo "$url" | sed -E 's#^https?://##; s#/$##; s#[/?=&@]#_#g')
  mkdir -p "$out/$name"
  views="site reader reader+fixes remap+fixes omaweb"
  python3 ~/.config/omarchy/plugins/io.github.alxwolfenstein97.omaweb/bin/omaweb match "$url" 2>/dev/null \
    | grep -v -i shinigami | grep -qi catppuccin && views="site styles styles+fixes reader reader+fixes remap+fixes omaweb"
  for v in $views; do
    case $v in
      site) eng off off off off ;; styles) eng on off off off ;; styles+fixes) eng on off off on ;;
      reader) eng off on off off ;; reader+fixes) eng off on off on ;; remap+fixes) eng off off on on ;;
      omaweb) eng on auto auto on ;;
    esac
    sleep 5; grim -g "$geo" -s 0.5 "$out/$name/$v.png"
  done
  # Further down, as the full run's scroll shots: two pages, in OmaWeb's view.
  if [[ $rest != *noscroll* ]] && ours; then
    wtype -k Next; wtype -k Next; sleep 3; grim -g "$geo" -s 0.5 "$out/$name/lower.png"
    views="$views lower"
  fi
  (cd "$out/$name" && montage -font "$font" -label '%t' -pointsize 22 $(printf '%s.png ' $views) -tile x1 -geometry 420x+4+4 "../$name.png" 2>/dev/null)
  echo "$out/$name.png"
  ours && wtype -M ctrl w -m ctrl
done
