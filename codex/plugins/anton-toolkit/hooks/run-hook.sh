#!/bin/sh
set -u

HOOK="${1:-}"
[ -n "$HOOK" ] || exit 0
shift

case "$HOOK" in
  post-edit-format|stop-gate|review-mark|review-gate) ;;
  *) exit 0 ;;
esac

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd) || exit 0

case "$(uname -s 2>/dev/null || printf '')" in
  MINGW*|MSYS*|CYGWIN*)
    PS_DIR="$SCRIPT_DIR"
    if command -v cygpath >/dev/null 2>&1; then
      PS_DIR=$(cygpath -w "$SCRIPT_DIR")
    fi
    exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$PS_DIR\\$HOOK.ps1" "$@"
    ;;
esac

if command -v python3 >/dev/null 2>&1; then
  exec python3 "$SCRIPT_DIR/hook-runner.py" "$HOOK" "$@"
fi

if command -v pwsh >/dev/null 2>&1; then
  exec pwsh -NoProfile -File "$SCRIPT_DIR/$HOOK.ps1" "$@"
fi

exit 0
