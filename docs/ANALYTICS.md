# hyprwhspr local analytics log

## File
`transcriptions.jsonl` — one JSON object per successful dictation (append-only).

## How it is written
hyprwhspr `post_transcription_hook` runs:
`~/.local/share/hyprwhspr/analytics/log_transcription.py`

Stdin = final transcript text (after hyprwhspr preprocessing).
Stdout empty = text injected unchanged.

Also available from hyprwhspr:
- env `HYPRWHSPR_BACKEND`
- env `HYPRWHSPR_MODEL`

## Record schema (v1)

| field | type | meaning |
|-------|------|---------|
| `v` | int | schema version (currently 1) |
| `ts` | float | unix timestamp (seconds) |
| `iso` | string | local ISO-8601 timestamp |
| `date` | string | `YYYY-MM-DD` local |
| `hour` | int | 0–23 local hour |
| `weekday` | int | 0=Mon … 6=Sun |
| `chars` | int | character count |
| `words` | int | whitespace-split word count |
| `bytes` | int | UTF-8 byte length |
| `backend` | string | e.g. `rest-api` |
| `model` | string | configured model name if set |
| `language` | string/null | config language hint if set |
| `recording_mode` | string | e.g. `toggle` |
| `rest_endpoint_url` | string | Fun-ASR proxy URL when REST |
| `text` | string | full transcript |
| `source` | string | always `hyprwhspr` |

## Not in this file (elsewhere)

### systemd journal (`journalctl --user -u hyprwhspr.service`)
Operational events only, e.g.:
- Recording started / stopped
- Audio duration / sample rate
- REST request timing & HTTP status
- Inject method (`Typed via wtype` / clipboard paste)
- Errors, short-recording warnings

### Not stored today
- raw audio / waveforms
- mic device name
- app window that received paste
- latency breakdown (partials in journal only)
- PTT vs toggle mode of that press (gesture lives in hyprwhspr-escape journal)

## Useful commands
```bash
# analytics summary
hyprwhspr-stats
hyprwhspr-stats 30

# raw log
less ~/.local/share/hyprwhspr/analytics/transcriptions.jsonl

# ops log
journalctl --user -u hyprwhspr.service -f
```

## Privacy
Local only. Contains full transcript text. Delete/rotate if needed:
```bash
rm ~/.local/share/hyprwhspr/analytics/transcriptions.jsonl
```
