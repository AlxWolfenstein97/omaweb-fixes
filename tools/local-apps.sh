#!/bin/bash
# Sets up the local apps whose Catppuccin styles the full run checks, on a box
# that doesn't have them: Syncthing (from the Arch repos; its service stays
# off, tools/final-run.sh starts it for the run) and a test copy of InvokeAI
# in ~/.cache/omaweb-invokeai (the web app only: CPU torch, no models, about
# 3 GB). Run it once; running it again changes nothing that's there.
set -eu
INVOKE=$HOME/.cache/omaweb-invokeai
INVOKE_VERSION=7.0.0

if ! command -v syncthing >/dev/null; then
  echo "local-apps: installing Syncthing (sudo asks for your password)"
  sudo pacman -S --needed --noconfirm syncthing
fi

if [ ! -x "$INVOKE/.venv/bin/invokeai-web" ]; then
  command -v uv >/dev/null || { echo "local-apps: needs uv (sudo pacman -S uv)"; exit 1; }
  echo "local-apps: installing InvokeAI $INVOKE_VERSION into $INVOKE"
  mkdir -p "$INVOKE/root"
  uv venv --python 3.12 "$INVOKE/.venv"
  uv pip install --python "$INVOKE/.venv" "invokeai==$INVOKE_VERSION" --torch-backend=cpu > "$INVOKE/install.log" 2>&1
  # Multi-user mode: with no account made, every run opens on the same
  # "Set up Invoke" page, a themed form, instead of an empty canvas.
  [ -f "$INVOKE/root/invokeai.yaml" ] || printf '%s\n' \
    '# Internal metadata - do not edit:' 'schema_version: 4.0.3' '' 'multiuser: true' > "$INVOKE/root/invokeai.yaml"
fi
echo "local-apps: ready (Syncthing on 8384, InvokeAI on 9090 while tools/final-run.sh runs)"
