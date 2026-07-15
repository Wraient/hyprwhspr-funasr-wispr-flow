#!/usr/bin/env bash
# Remove hyprwhspr/Wispr temporary clipboard entries from:
#   1) cliphist
#   2) Vicinae clipboard history (~/.local/share/vicinae/clipboard.db)
set -uo pipefail

DELAY_SECS="${HYPRWHSPR_CLIP_DELAY:-2}"
STATE_DIR="${XDG_RUNTIME_DIR:-/tmp}/hyprwhspr-clip-cleanup"
VICINAE_DB="${XDG_DATA_HOME:-$HOME/.local/share}/vicinae/clipboard.db"
VICINAE_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/vicinae/clipboard-data"
mkdir -p "$STATE_DIR"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >>"$STATE_DIR/run.log" 2>/dev/null || true
}

delete_cliphist_by_preview() {
  local preview="$1"
  [[ -n "$preview" ]] || return 0
  # Exact / prefix match in recent list
  local line
  line="$(cliphist list 2>/dev/null | awk -F '\t' -v p="$preview" '
    {
      body=$0; sub(/^[^\t]+\t/, "", body)
      if (body==p || index(body,p)==1 || index(p,body)==1) { print; exit }
    }' || true)"
  if [[ -n "${line:-}" ]]; then
    printf '%s\n' "$line" | cliphist delete >/dev/null 2>&1 || true
    log "cliphist deleted preview=${preview:0:60}"
    return 0
  fi
  if cliphist delete-query "$preview" >/dev/null 2>&1; then
    log "cliphist deleted via query preview=${preview:0:60}"
  fi
}

delete_cliphist_by_length() {
  local paste_len="$1"
  local match id body
  match="$(cliphist list 2>/dev/null | awk -F '\t' -v n="$paste_len" '
    NR > 40 { exit }
    {
      body=$0; sub(/^[^\t]+\t/, "", body)
      blen=length(body)
      if (blen==n || blen==n-1 || blen==n+1) { print $1 "\t" body; exit }
    }' || true)"
  [[ -n "${match:-}" ]] || return 0
  id="${match%%$'\t'*}"
  body="${match#*$'\t'}"
  printf '%s\n' "$match" | cliphist delete >/dev/null 2>&1 || true
  log "cliphist deleted id=$id len=${#body}"
}

delete_vicinae() {
  local paste_len="$1"
  local preview="$2"
  [[ -f "$VICINAE_DB" ]] || return 0
  python3 - "$VICINAE_DB" "$VICINAE_DATA" "$paste_len" "$preview" <<'PY'
import os, sys, sqlite3
db, data_dir, paste_len_s, preview = sys.argv[1:5]
paste_len = int(paste_len_s) if paste_len_s.isdigit() else 0
preview = preview or ""
con = sqlite3.connect(db, timeout=5)
con.execute("PRAGMA foreign_keys=ON")
cur = con.cursor()
row = None
if preview:
    row = cur.execute(
        """
        SELECT s.id
        FROM selection s
        JOIN data_offer d ON d.selection_id=s.id
        WHERE d.mime_type LIKE 'text/%'
          AND (
            d.text_preview = ?
            OR d.text_preview LIKE ? || '%'
            OR ? LIKE substr(d.text_preview,1,80) || '%'
          )
        ORDER BY s.updated_at DESC LIMIT 1
        """,
        (preview, preview[:80], preview[:80]),
    ).fetchone()
if row is None and paste_len > 0:
    row = cur.execute(
        """
        SELECT s.id FROM selection s
        JOIN data_offer d ON d.selection_id=s.id
        WHERE d.mime_type LIKE 'text/%' AND d.size IN (?,?,?)
        ORDER BY s.updated_at DESC LIMIT 1
        """,
        (paste_len, paste_len-1, paste_len+1),
    ).fetchone()
if not row:
    print("NOMATCH")
    con.close()
    raise SystemExit(0)
sid = row[0]
pinned = cur.execute("SELECT pinned_at FROM selection WHERE id=?", (sid,)).fetchone()
if pinned and pinned[0]:
    print(f"PINNED {sid}")
    con.close()
    raise SystemExit(0)
offer_ids = [r[0] for r in cur.execute("SELECT id FROM data_offer WHERE selection_id=?", (sid,)).fetchall()]
cur.execute("DELETE FROM selection WHERE id=?", (sid,))
cur.execute("DELETE FROM data_offer WHERE selection_id=?", (sid,))
# fts cleanup trigger may handle; also try
try:
    cur.execute("DELETE FROM selection_fts WHERE selection_id=?", (sid,))
except Exception:
    pass
con.commit()
con.close()
n=0
for oid in offer_ids:
    path=os.path.join(data_dir, oid)
    if os.path.exists(path):
        try:
            os.remove(path); n+=1
        except OSError:
            pass
print(f"DELETED sid={sid} files={n}")
PY
}

schedule() {
  local paste_len="$1"
  local preview="$2"
  (
    sleep "$DELAY_SECS"
    [[ -n "$preview" ]] && delete_cliphist_by_preview "$preview"
    [[ "$paste_len" =~ ^[0-9]+$ ]] && delete_cliphist_by_length "$paste_len"
    out="$(delete_vicinae "$paste_len" "$preview" 2>&1 || true)"
    log "vicinae $out (len=$paste_len preview=${preview:0:50})"
  ) &
}

log "started delay=${DELAY_SECS}s watching hyprwhspr journal"

# Follow hyprwhspr user journal for injections
journalctl --user -u hyprwhspr.service -f -n 0 --output=cat 2>/dev/null | while IFS= read -r line; do
  case "$line" in
    *"[INJECT] Text injected ("*")"*|*"Text injected ("*")"*|*"Typed via wtype"*|*"Typed via ydotool"*)
      # Extract length if present
      paste_len="$(printf '%s\n' "$line" | sed -n 's/.*(\([0-9][0-9]*\) chars).*/\1/p' || true)"
      # Try current clipboard only if something is there and length matches
      preview="$(wl-paste --no-newline --type text 2>/dev/null || true)"
      if [[ -n "$paste_len" && -n "$preview" ]]; then
        if [[ ${#preview} -ne $paste_len && ${#preview} -ne $((paste_len-1)) && ${#preview} -ne $((paste_len+1)) ]]; then
          preview=""
        fi
      fi
      log "event line=${line:0:120} len=${paste_len:-?} preview_len=${#preview}"
      schedule "${paste_len:-0}" "$preview"
      ;;
  esac
done
