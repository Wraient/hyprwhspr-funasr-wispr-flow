# hyprwhspr + Fun-ASR (Wispr Flow-like on Hyprland)

Ready-to-run stack: [hyprwhspr](https://github.com/goodroot/hyprwhspr) + Alibaba **Fun-ASR realtime** for a Wispr Flow-style dictation UX on Arch/Hyprland.

Not affiliated with Wispr Flow, hyprwhspr, or Alibaba. Requires your own DashScope API key.

## Features

- Fun-ASR via local localhost proxy (configurable high port)
- Escape hold = PTT; Escape tap = toggle
- Caps Lock = cancel while recording; Escape when idle
- Super+Alt+D backup toggle
- Pill OSD (adaptive bars, calm processing, settle+fade finish)
- No start/stop beeps
- Word overrides + filler-word filter
- Silence auto-stop off (`silence_timeout: 0`)
- Prefer wtype typing without clipboard
- Local analytics JSONL + `hyprwhspr-stats` (does not rewrite text)
- systemd user autostart

## Quick start

```bash
sudo pacman -S python python-pip git ffmpeg wtype ydotool wl-clipboard gtk4 gtk4-layer-shell python-gobject python-cairo
git clone https://github.com/Wraient/hyprwhspr-funasr-wispr-flow.git
cd hyprwhspr-funasr-wispr-flow
./install.sh
chmod 600 ~/.config/funasr-proxy.env
# set DASHSCOPE_API_KEY
systemctl --user restart funasr-proxy hyprwhspr hyprwhspr-escape
```

## Hotkeys

| Input | Action |
|-------|--------|
| Hold Escape | Push-to-talk |
| Tap Escape | Toggle listen |
| Caps Lock (recording) | Cancel (no paste) |
| Caps Lock (idle) | Escape for apps |
| Super+Alt+D | Backup toggle |

## Config

- `~/.config/hyprwhspr/config.json` (template in `config/config.json`)
- `~/.config/funasr-proxy.env` (from `config/funasr-proxy.env.example`)

Important defaults in this stack:

- `filter_filler_words: true`
- `word_overrides` for coding terms
- `silence_timeout: 0`
- `audio_feedback: false`
- `prefer_clipboard_paste: false`
- `mic_osd_style: pill`
- analytics-only `post_transcription_hook`

## Services

```bash
systemctl --user status funasr-proxy hyprwhspr hyprwhspr-escape
journalctl --user -u hyprwhspr -f
hyprwhspr-stats
```

## Security

Never commit API keys. Proxy binds 127.0.0.1 only.

## License

MIT for packaging/scripts in this repo. Upstream licenses still apply.
