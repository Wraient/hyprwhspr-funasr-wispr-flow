# hyprwhspr local analytics log

## File
`~/.local/share/hyprwhspr/analytics/transcriptions.jsonl`

## Writer
`post_transcription_hook` -> `analytics/log_transcription.py`

Empty stdout keeps injected text unchanged (no dictation prefix).

## Fields
`v`, `ts`, `iso`, `date`, `hour`, `weekday`, `chars`, `words`, `bytes`, `backend`, `model`, optional config snapshot, `text`, `source`.

## Commands
```bash
hyprwhspr-stats
hyprwhspr-stats 30
less ~/.local/share/hyprwhspr/analytics/transcriptions.jsonl
journalctl --user -u hyprwhspr.service -f
```
