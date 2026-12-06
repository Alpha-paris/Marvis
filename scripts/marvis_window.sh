# Opens Marvis in its own desktop window (Marvis.app), never in a browser tab. Used by the launcher.
open_window() {
  local url="$1"
  if [ -n "${ROOT:-}" ] && [ -d "$ROOT/Marvis.app" ]; then
    open "$ROOT/Marvis.app"          # the server is already running: Marvis.app just shows its window
    return 0
  fi
  open "$url"                         # (only if Marvis.app is missing)
}
