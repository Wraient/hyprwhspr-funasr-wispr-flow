# hyprwhspr + Fun-ASR (Wispr Flow–like on Hyprland)

A ready-to-run stack that turns [hyprwhspr](https://github.com/goodroot/hyprwhspr) into a **Wispr Flow–style** global dictation experience on **Arch Linux + Hyprland**, using **Alibaba DashScope Fun-ASR realtime** as the speech engine.

This repository packages the configuration, services, and helper tools developed for a working daily-driver setup:

- Global hotkey dictation (Escape gestures + Super+Alt+D backup)
- Caps Lock → Escape for apps (Escape reserved for dictation)
- Fun-ASR via a small local OpenAI-compatible proxy
- Compact **pill** mic OSD (tuned levels + clean finish animation)
- No start/stop beeps
- Prefer **type text without clipboard** (avoids Vicinae / cliphist pollution)
- Local **analytics JSONL** log + `hyprwhspr-stats`
- systemd user services for everything

> **Not affiliated** with Wispr Flow, hyprwhspr, or Alibaba.  
> Fun-ASR requires your own DashScope API key (paid/free quota depends on Alibaba account).

---

## Features

| Feature | Details |
|---------|---------|
| **Backend** | `fun-asr-realtime` through local proxy `127.0.0.1:8787` |
| **UX** | Hold Escape = push-to-talk; tap Escape = toggle; Caps Lock = Escape |
| **Pill OSD** | Adaptive mic bars, calm processing state, settle+fade finish (no checkmark) |
| **Paste** | Prefer `wtype` typing (no clipboard); clipboard cleanup fallback |
| **Analytics** | `~/.local/share/hyprwhspr/analytics/transcriptions.jsonl` |
| **Platform** | Arch/Manjaro-style Hyprland; systemd user units |

---

## Architecture

```
Mic → hyprwhspr (record)
        ↓ REST multipart WAV
   funasr-proxy (:8787)
        ↓ DashScope WebSocket (intl)
   fun-asr-realtime
        ↓ text
   hyprwhspr inject (wtype / paste)
        ↓ optional
   analytics JSONL + clipboard cleanup
```

---

## Quick start

### 1. Prerequisites

```bash
# Core tools
sudo pacman -S python python-pip git ffmpeg wtype ydotool

# Pill overlay (recommended)
sudo pacman -S gtk4 gtk4-layer-shell python-gobject python-cairo

# Clipboard helpers (optional cleanup)
sudo pacman -S wl-clipboard cliphist
```

You need:

- Wayland / Hyprland
- PipeWire / Pulse-compatible mic
- User in `input` + `audio` groups
- A **DashScope international** API key for Fun-ASR

### 2. Install this stack

```bash
git clone https://github.com/Wraient/hyprwhspr-funasr-wispr-flow.git
cd hyprwhspr-funasr-wispr-flow
./install.sh
```

### 3. Add your API key

```bash
chmod 600 ~/.config/funasr-proxy.env
$EDITOR ~/.config/funasr-proxy.env
# set DASHSCOPE_API_KEY=...

systemctl --user restart funasr-proxy hyprwhspr hyprwhspr-escape
```

### 4. Use it

| Input | Action |
|-------|--------|
| **Hold Escape** | Push-to-talk (release → transcribe + insert) |
| **Tap Escape** | Toggle listening on/off |
| **Caps Lock** | Sends Escape to apps |
| **Super+Alt+D** | Backup toggle |

---

## Configuration

### Main config

`~/.config/hyprwhspr/config.json` (template in `config/config.json`)

Important keys used by this fork/stack:

```json
{
  "transcription_backend": "rest-api",
  "rest_endpoint_url": "http://127.0.0.1:8787/v1/audio/transcriptions",
  "prefer_clipboard_paste": false,
  "audio_feedback": false,
  "mic_osd_enabled": true,
  "mic_osd_style": "pill",
  "grab_keys": false,
  "clipboard_behavior": true,
  "clipboard_clear_delay": 1.0,
  "post_transcription_hook": "~/.local/share/hyprwhspr/analytics/log_transcription.py"
}
```

### Fun-ASR proxy env

`~/.config/funasr-proxy.env` (from `config/funasr-proxy.env.example`)

Uses **international** DashScope endpoints by default:

- `https://dashscope-intl.aliyuncs.com/api/v1`
- `wss://dashscope-intl.aliyuncs.com/api-ws/v1/inference`

China-region keys need different URLs.

---

## systemd services

| Unit | Role |
|------|------|
| `funasr-proxy.service` | Local Fun-ASR OpenAI-compatible proxy |
| `hyprwhspr.service` | Dictation daemon + pill OSD |
| `hyprwhspr-escape.service` | Caps/Escape gestures |
| `hyprwhspr-clipboard-cleanup.service` | Removes leaked dictation clips from Vicinae/cliphist |

```bash
systemctl --user status funasr-proxy hyprwhspr hyprwhspr-escape
journalctl --user -u hyprwhspr -f
curl -s http://127.0.0.1:8787/health
```

---

## Analytics

Every successful dictation appends one JSON line:

`~/.local/share/hyprwhspr/analytics/transcriptions.jsonl`

Fields include timestamp, words/chars, backend, and full text.  
See [docs/ANALYTICS.md](docs/ANALYTICS.md).

```bash
hyprwhspr-stats      # last 7 days + all-time
hyprwhspr-stats 30   # last 30 days
```

Operational timing/errors live in journald, not the JSONL file.

---

## Repository layout

```
config/           # config templates (no secrets)
systemd/          # user unit files
scripts/          # proxy, escape gesture, cleanup, stats
analytics/        # transcription logger
patches/          # pill visualization + launcher preference
install.sh        # one-shot installer
docs/             # analytics schema notes
```

---

## Security notes

- **Never commit** `funasr-proxy.env` or API keys.
- Rotate any key that was pasted into chat or logs.
- The Escape gesture exclusive-grabs keyboards; touchpads/mice are not grabbed.
- Clipboard cleanup is best-effort; prefer no-clipboard typing path.

---

## Troubleshooting

**Dictation won’t start**

```bash
systemctl --user restart hyprwhspr hyprwhspr-escape funasr-proxy
hyprwhspr record status
journalctl --user -u hyprwhspr-escape -n 50
```

**Keys / trackpad feel broken**

```bash
systemctl --user stop hyprwhspr-escape   # emergency restore input
# then update escape-gesture and restart
```

**401 Unauthorized from Fun-ASR**

- Confirm key is **intl** DashScope, not China-only
- Confirm `DASHSCOPE_*` URLs in env file

**Pill overlay missing**

```bash
sudo pacman -S gtk4 gtk4-layer-shell python-gobject python-cairo
# LD_PRELOAD is set in hyprwhspr.service for libgtk4-layer-shell.so
```

---

## Credits

- [hyprwhspr](https://github.com/goodroot/hyprwhspr) — excellent Linux dictation shell  
- Alibaba DashScope **Fun-ASR realtime** — speech engine  
- This stack — packaging, Fun-ASR proxy, Escape/Caps gestures, pill polish, analytics, clipboard hygiene  

---

## License

MIT for the packaging/scripts in this repository.  
hyprwhspr remains under its own license. Fun-ASR usage is subject to Alibaba Cloud terms.
