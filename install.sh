#!/bin/sh
# Installs a launcher entry into the application menu / autostart.
#
#   ./install.sh                 # application menu entry only
#   ./install.sh --autostart     # menu entry + start at login
#   ./install.sh --stop          # remove menu/autostart entries and stop a running app unit
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DESKTOP="$HOME/.local/share/applications/llama-gadget.desktop"
AUTOSTART_DESKTOP="$HOME/.config/autostart/llama-gadget.desktop"

AUTOSTART=0
UNINSTALL=0
for arg in "$@"; do
  case "$arg" in
    --autostart|--auto-start)
      AUTOSTART=1
      ;;
    --stop|--uninstall)
      UNINSTALL=1
      ;;
  esac
done

if [ "$UNINSTALL" -eq 1 ]; then
  systemctl --user stop llama-gadget-app 2>/dev/null || true
  rm -f "$AUTOSTART_DESKTOP" "$APP_DESKTOP"
  echo "Uninstalled menu/autostart entries."
  exit 0
fi

mkdir -p "$HOME/.local/share/applications"
cat > "$APP_DESKTOP" <<D
[Desktop Entry]
Type=Application
Name=Llama Gadget
Comment=Chat with the local always-on LLM and toggle its service
Exec=$DIR/run.sh
Icon=utilities-terminal
Categories=Utility;
Terminal=false
D

if [ "$AUTOSTART" -eq 1 ]; then
  mkdir -p "$HOME/.config/autostart"
  cp "$APP_DESKTOP" "$AUTOSTART_DESKTOP"
fi

# Ensure virtual environment and dependencies are ready on Arch/CachyOS (PEP 668)
if [ ! -d "$DIR/.venv" ] && [ -f "$DIR/requirements.txt" ]; then
  if command -v python3 >/dev/null 2>&1; then
    echo "Creating virtual environment at $DIR/.venv..."
    python3 -m venv "$DIR/.venv" 2>/dev/null || true
    if [ -f "$DIR/.venv/bin/pip" ]; then
      "$DIR/.venv/bin/pip" install --upgrade pip 2>/dev/null || true
      "$DIR/.venv/bin/pip" install -r "$DIR/requirements.txt" 2>/dev/null || true
    fi
  fi
fi

if [ "$AUTOSTART" -eq 1 ]; then
  echo "Installed with login autostart."
else
  echo "Installed."
fi
