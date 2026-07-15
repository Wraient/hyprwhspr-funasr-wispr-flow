#!/usr/bin/env python3
"""Append one JSON line per successful dictation (stdin = transcript).

Empty stdout keeps the injected text unchanged (hyprwhspr post_transcription_hook).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

SCHEMA_VERSION = 1
LOG_PATH = Path(
    os.environ.get(
        "HYPRWHSPR_ANALYTICS_LOG",
        Path.home() / ".local/share/hyprwhspr/analytics/transcriptions.jsonl",
    )
)


def _config_bits() -> dict:
    """Optional extras from hyprwhspr config (best-effort)."""
    out = {}
    cfg_path = Path.home() / ".config/hyprwhspr/config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return out
    for key in (
        "language",
        "transcription_backend",
        "recording_mode",
        "rest_endpoint_url",
        "mic_osd_style",
    ):
        if key in cfg and cfg[key] is not None:
            out[key] = cfg[key]
    return out


def main() -> int:
    text = sys.stdin.read()
    # Do not print transcript — empty stdout means "leave text unchanged".
    stripped = text.rstrip("\n")
    words = len(stripped.split()) if stripped.strip() else 0
    chars = len(stripped)
    now = time.time()
    local = time.localtime(now)

    entry = {
        # schema
        "v": SCHEMA_VERSION,
        # time
        "ts": now,
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", local),
        "date": time.strftime("%Y-%m-%d", local),
        "hour": local.tm_hour,
        "weekday": local.tm_wday,  # 0=Mon .. 6=Sun
        # size
        "chars": chars,
        "words": words,
        "bytes": len(stripped.encode("utf-8")),
        # engine (from hyprwhspr hook env when available)
        "backend": os.environ.get("HYPRWHSPR_BACKEND", "")
        or "",
        "model": os.environ.get("HYPRWHSPR_MODEL", "") or "",
        # config snapshot (for later analytics)
        **{f"cfg_{k}" if k in ("language",) else k: v for k, v in {
            "language": _config_bits().get("language"),
            "recording_mode": _config_bits().get("recording_mode"),
            "rest_endpoint_url": _config_bits().get("rest_endpoint_url"),
        }.items() if v is not None},
        # payload
        "text": stripped,
        "source": "hyprwhspr",
    }

    # Flatten config cleanly
    cfg = _config_bits()
    if cfg.get("language") is not None:
        entry["language"] = cfg.get("language")
    if cfg.get("recording_mode"):
        entry["recording_mode"] = cfg["recording_mode"]
    if cfg.get("rest_endpoint_url"):
        entry["rest_endpoint_url"] = cfg["rest_endpoint_url"]
    if cfg.get("transcription_backend") and not entry.get("backend"):
        entry["backend"] = cfg["transcription_backend"]

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
