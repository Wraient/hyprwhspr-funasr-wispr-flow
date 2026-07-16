#!/usr/bin/env python3
"""hyprwhspr post_transcription_hook.

- Always append analytics JSONL
- Prefix only for coding platforms (not general browsing)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
SHARE = HOME / ".local/share/hyprwhspr/analytics"
LOG_PATH = Path(os.environ.get(
    "HYPRWHSPR_ANALYTICS_LOG",
    SHARE / "transcriptions.jsonl",
))
PLATFORMS_FILE = SHARE / "coding_platforms.txt"

PREFIX = "[dictation] "

BROWSER_CLASSES = (
    "brave", "brave-browser", "chrome", "chromium", "google-chrome",
    "firefox", "librewolf", "zen", "vivaldi", "opera", "msedge", "microsoft-edge",
    "thorium", "floorp", "epiphany", "safari",
)

# Exact-ish desktop classes that are coding tools
DESKTOP_CLASS_TOKENS = (
    "code", "code-oss", "code - oss", "vscodium", "cursor", "windsurf",
    "sublime_text", "sublime-text", "jetbrains", "intellij", "pycharm",
    "webstorm", "phpstorm", "goland", "clion", "rider", "datagrip",
    "android-studio", "android studio", "zed", "zed-editor", "nvim",
    "neovim", "emacs", "helix", "kate", "qtcreator", "gnome-builder",
)

# In browsers, only these title keywords count (not normal websites)
WEB_TITLE_TOKENS = (
    "codex", "chatgpt", "chat gpt", "claude", "claude code", "cursor",
    "windsurf", "github copilot", "copilot", "replit", "bolt.new", "v0.dev",
    "lovable", "stackblitz", "codesandbox", "gitpod", "codespaces",
    "github.dev", "colab", "google colab", "databricks", "opencode",
    "open code", "gemini code", "sourcegraph", "cody", "aider", "devin",
    "continue.dev", "phind", "lovable.dev",
)


def load_platforms() -> list[str]:
    tokens: list[str] = []
    if PLATFORMS_FILE.exists():
        for line in PLATFORMS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            tokens.append(line.lower())
    tokens.sort(key=len, reverse=True)
    return tokens


def focused_window() -> dict:
    try:
        out = subprocess.check_output(
            ["hyprctl", "activewindow", "-j"],
            text=True,
            timeout=1,
            stderr=subprocess.DEVNULL,
        )
        return json.loads(out)
    except Exception:
        return {}


def _contains_token(hay: str, tok: str) -> bool:
    if not tok:
        return False
    if len(tok) <= 4:
        return re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", hay) is not None
    return tok in hay


def is_coding_platform(win: dict, tokens: list[str]) -> tuple[bool, str, str]:
    cls = " ".join(str(win.get(k) or "") for k in ("class", "initialClass")).lower()
    title = " ".join(str(win.get(k) or "") for k in ("title", "initialTitle")).lower()
    blob = f"{cls} | {title}"

    is_browser = any(b in cls for b in BROWSER_CLASSES)

    if is_browser:
        # Browsers: ONLY title-based agent product matches. Never class alone.
        for tok in sorted(set(list(WEB_TITLE_TOKENS) + [t for t in tokens if len(t) >= 5]), key=len, reverse=True):
            if _contains_token(title, tok):
                return True, tok, blob
        return False, "", blob

    # Non-browser: desktop class tokens (VS Code class is often just "Code")
    for tok in DESKTOP_CLASS_TOKENS:
        if _contains_token(cls, tok):
            return True, tok, blob

    # Non-browser title/class against platform list
    for tok in tokens:
        if _contains_token(blob, tok):
            return True, tok, blob

    return False, "", blob


def log_analytics(text: str, coding: bool, matched: str, blob: str) -> None:
    stripped = text.rstrip("\n")
    words = len(stripped.split()) if stripped.strip() else 0
    now = time.time()
    local = time.localtime(now)
    entry = {
        "v": 4,
        "ts": now,
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", local),
        "date": time.strftime("%Y-%m-%d", local),
        "hour": local.tm_hour,
        "weekday": local.tm_wday,
        "chars": len(stripped),
        "words": words,
        "bytes": len(stripped.encode("utf-8")),
        "backend": os.environ.get("HYPRWHSPR_BACKEND", ""),
        "model": os.environ.get("HYPRWHSPR_MODEL", ""),
        "coding_platform": coding,
        "matched_platform": matched,
        "focused_window": blob[:240],
        "text": stripped,
        "source": "hyprwhspr",
    }
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main() -> int:
    text = sys.stdin.read()
    tokens = load_platforms()
    win = focused_window()
    coding, matched, blob = is_coding_platform(win, tokens)
    log_analytics(text, coding, matched, blob)

    if coding and text.strip():
        sys.stdout.write(PREFIX + text.lstrip())
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
