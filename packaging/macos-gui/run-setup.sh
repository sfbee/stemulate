#!/bin/bash
set -eu
[[ "$#" == 3 ]] || exit 64
RES="$1"; SESSION="$2"; MODE="$3"
case "$MODE" in
 full) ENGINE="$RES/install-engine.sh";;
 force) ENGINE="$RES/install-engine.sh";;
 update) ENGINE="$RES/update-engine.sh";;
 *) exit 64;;
esac
# The status file is authoritative; logs are for display, not success detection.
finish() {
  code=$?
  trap - EXIT INT TERM
  printf '%s\n' "$code" > "$SESSION/result.tmp"
  mv -f "$SESSION/result.tmp" "$SESSION/result"
  exit "$code"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export STEMULATE_GUI=1
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
exec > "$SESSION/setup.log" 2>&1
echo "Stemulate graphical setup — $MODE"
echo "Validating installation resources…"
if [[ "$MODE" == force ]]; then
  /bin/bash "$ENGINE" --force
else
  /bin/bash "$ENGINE"
fi
