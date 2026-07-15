#!/usr/bin/env bash
# Install hyprwhspr + Fun-ASR (DashScope) Wispr Flow–like stack on Arch/Hyprland
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CFG="${XDG_CONFIG_HOME:-$HOME/.config}"
BIN="$HOME/.local/bin"

blue() { printf '\033[0;34m[INFO]\033[0m %s\n' "$*"; }
ok()   { printf '\033[0;32m[OK]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
die()  { printf '\033[0;31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

blue "Installing into $SHARE and $CFG"

command -v python3 >/dev/null || die "python3 required"
command -v ffmpeg >/dev/null || warn "ffmpeg not found (recommended for audio conversion)"
command -v wtype >/dev/null || warn "wtype not found (recommended for paste/type)"
command -v ydotool >/dev/null || warn "ydotool not found (optional paste fallback)"
command -v systemctl >/dev/null || die "systemd user services required"

mkdir -p "$BIN" "$CFG/hyprwhspr" "$CFG/systemd/user" \
  "$SHARE/hyprwhspr" "$SHARE/funasr-proxy" "$SHARE/hyprwhspr/analytics" \
  "$CFG/hypr/scripts"

# --- Fun-ASR proxy ---
blue "Setting up Fun-ASR proxy venv"
python3 -m venv "$SHARE/funasr-proxy/venv"
"$SHARE/funasr-proxy/venv/bin/pip" -q install -U pip
"$SHARE/funasr-proxy/venv/bin/pip" -q install dashscope websockets
install -m 755 "$ROOT/scripts/funasr-proxy-server.py" "$SHARE/funasr-proxy/server.py"

if [[ ! -f "$CFG/funasr-proxy.env" ]]; then
  install -m 600 "$ROOT/config/funasr-proxy.env.example" "$CFG/funasr-proxy.env"
  warn "Edit $CFG/funasr-proxy.env and set DASHSCOPE_API_KEY"
else
  ok "Keeping existing $CFG/funasr-proxy.env"
fi

# --- hyprwhspr source ---
if [[ ! -d "$SHARE/hyprwhspr/src/.git" && ! -f "$SHARE/hyprwhspr/src/bin/hyprwhspr" ]]; then
  blue "Cloning hyprwhspr"
  git clone --depth 1 https://github.com/goodroot/hyprwhspr.git "$SHARE/hyprwhspr/src"
else
  ok "hyprwhspr source already present"
fi

blue "Creating hyprwhspr venv (REST backend deps + GTK via system-site-packages)"
if [[ ! -x "$SHARE/hyprwhspr/venv/bin/python" ]]; then
  python3 -m venv --system-site-packages "$SHARE/hyprwhspr/venv"
fi
# ensure system site packages for gi/cairo
if grep -q 'include-system-site-packages' "$SHARE/hyprwhspr/venv/pyvenv.cfg"; then
  sed -i 's/include-system-site-packages = .*/include-system-site-packages = true/' "$SHARE/hyprwhspr/venv/pyvenv.cfg"
else
  echo 'include-system-site-packages = true' >> "$SHARE/hyprwhspr/venv/pyvenv.cfg"
fi
"$SHARE/hyprwhspr/venv/bin/pip" -q install -U pip wheel
"$SHARE/hyprwhspr/venv/bin/pip" -q install \
  'sounddevice>=0.5.0' 'numpy>=1.26.0' 'scipy>=1.10.0' \
  'evdev>=1.9.0' 'pyperclip>=1.11.0' 'requests>=2.32.0' \
  'websocket-client>=1.9.0' 'psutil>=7.0.0' 'pyudev>=0.24.4' \
  'pulsectl>=24.12.0' 'rich>=14.0.0'

# Patch launcher to prefer venv python
if [[ -f "$ROOT/patches/hyprwhspr-launcher" ]]; then
  install -m 755 "$ROOT/patches/hyprwhspr-launcher" "$SHARE/hyprwhspr/src/bin/hyprwhspr"
fi

# Apply pill visual patch
if [[ -f "$SHARE/hyprwhspr/src/lib/mic_osd/visualizations/pill.py" ]]; then
  install -m 644 "$ROOT/patches/pill.py" \
    "$SHARE/hyprwhspr/src/lib/mic_osd/visualizations/pill.py"
  ok "Installed custom pill visualization"
fi

# Prefer no-clipboard typing patch (best-effort on matching stock source)
if [[ -f "$SHARE/hyprwhspr/src/lib/src/text_injector.py" ]]; then
  if ! grep -q 'Typed via wtype (no clipboard)' "$SHARE/hyprwhspr/src/lib/src/text_injector.py"; then
    warn "text_injector no-clipboard patch may need manual re-apply after hyprwhspr updates"
  fi
fi

# Escape gesture + analytics + stats
install -m 755 "$ROOT/scripts/escape-gesture.py" "$SHARE/hyprwhspr/escape-gesture.py"
install -m 755 "$ROOT/analytics/log_transcription.py" "$SHARE/hyprwhspr/analytics/log_transcription.py"
install -m 755 "$ROOT/scripts/hyprwhspr-stats" "$BIN/hyprwhspr-stats"
install -m 755 "$ROOT/scripts/hyprwhspr-clipboard-cleanup.sh" "$CFG/hypr/scripts/hyprwhspr-clipboard-cleanup.sh"
ln -sfn "$SHARE/hyprwhspr/src/bin/hyprwhspr" "$BIN/hyprwhspr"
ln -sfn "$SHARE/hyprwhspr/escape-gesture.py" "$BIN/hyprwhspr-escape"

# Config
python3 - << PY
import json, os
from pathlib import Path
src = Path("$ROOT/config/config.json")
dst = Path("$CFG/hyprwhspr/config.json")
cfg = json.loads(src.read_text())
cfg["post_transcription_hook"] = str(Path.home() / ".local/share/hyprwhspr/analytics/log_transcription.py")
if dst.exists():
    print("Keeping existing config keys; merging essentials only")
    old = json.loads(dst.read_text())
    # merge: keep user's secrets if any, override stack keys
    for k,v in cfg.items():
        old[k]=v
    cfg=old
dst.write_text(json.dumps(cfg, indent=2)+"\n")
os.chmod(dst, 0o600)
print("wrote", dst)
PY

# systemd units
install -m 644 "$ROOT/systemd/"*.service "$CFG/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable funasr-proxy.service hyprwhspr.service hyprwhspr-escape.service hyprwhspr-clipboard-cleanup.service
systemctl --user restart funasr-proxy.service || true
systemctl --user restart hyprwhspr.service || true
systemctl --user restart hyprwhspr-escape.service || true
systemctl --user restart hyprwhspr-clipboard-cleanup.service || true

# Optional Hyprland bind
if [[ -d "$CFG/hypr" ]]; then
  BIND_FILE="$CFG/hypr/hyprwhspr-funasr.conf"
  install -m 644 "$ROOT/config/hyprland-bind.conf" "$BIND_FILE"
  if [[ -f "$CFG/hypr/hyprland.conf" ]] && ! grep -q 'hyprwhspr-funasr.conf' "$CFG/hypr/hyprland.conf" 2>/dev/null; then
    echo "source = $BIND_FILE" >> "$CFG/hypr/hyprland.conf" || true
    warn "Added source for $BIND_FILE — reload Hyprland (hyprctl reload)"
  fi
fi

ok "Install complete"
echo
echo "Next steps:"
echo "  1) Put your DashScope key in: $CFG/funasr-proxy.env"
echo "  2) systemctl --user restart funasr-proxy hyprwhspr hyprwhspr-escape"
echo "  3) Use CapsLock as Escape (apps); Escape tap/hold for dictation"
echo "  4) Backup hotkey: Super+Alt+D"
echo "  5) Stats: hyprwhspr-stats"
echo
echo "Optional Arch packages for pill OSD:"
echo "  sudo pacman -S gtk4 gtk4-layer-shell python-gobject python-cairo"
