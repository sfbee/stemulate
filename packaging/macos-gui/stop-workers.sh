#!/bin/bash
# Explicit force-repair only. No sudo, no broad pkill, no project file operations.
set -euo pipefail
export LC_ALL=C
HERE="$(cd "$(dirname "$0")" && pwd -P)"
OWNER="$(/usr/bin/id -u)"
[[ "$OWNER" != 0 ]] || { echo "Do not run worker recovery as root."; exit 1; }
LIST_ONLY=0
case "${1:-}" in
  "") ;;
  --list) LIST_ONLY=1;;
  *) exit 64;;
esac
[[ "$#" -le 1 ]] || exit 64
TMP="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/stemulate-stop.XXXXXXXX")"
trap 'rm -rf "$TMP"' EXIT
snapshot() {
  /bin/ps -ww -axo pid=,ppid=,pgid=,uid=,stat=,lstart=,command= > "$TMP/ps"
  /usr/bin/awk -v owner="$OWNER" -f "$HERE/process-targets.awk" "$TMP/ps" > "$TMP/targets"
}
same_process() {
  local pid="$1" stamp="$2" cmd="$3" actual=""
  [[ "$pid" =~ ^[0-9]+$ && "$pid" -gt 1 && "$pid" != "$$" ]] || return 1
  # PIDs may be reused. Verify owner, full command line and start time again
  # immediately before every signal. Zombies are treated as already exited.
  actual="$(/bin/ps -ww -p "$pid" -o pid=,ppid=,pgid=,uid=,stat=,lstart=,command= 2>/dev/null |
    /usr/bin/awk -v owner="$OWNER" -v mode=identity -v target="$pid" -f "$HERE/process-targets.awk" || true)"
  [[ "$actual" == "$stamp"$'\t'"$cmd" ]]
}
send_signal() {
  local sig="$1" pid="$2" stamp="$3" cmd="$4"
  if same_process "$pid" "$stamp" "$cmd"; then
    kill -s "$sig" "$pid" 2>/dev/null || true
  fi
}
remaining() {
  local pid kind stamp cmd
  while IFS=$'\t' read -r pid kind stamp cmd; do
    if same_process "$pid" "$stamp" "$cmd"; then return 0; fi
  done < "$TMP/targets"
  return 1
}
snapshot
if [[ "$LIST_ONLY" == 1 ]]; then
  /usr/bin/awk -F '\t' '{print $1, $2}' "$TMP/targets"
  exit 0
fi
# Rescan for a worker scheduled between the initial snapshot and GUI exit.
for pass in 1 2 3; do
  if [[ ! -s "$TMP/targets" ]]; then
    echo "Force repair: no remaining installed Stemulate processes."
    exit 0
  fi
  while IFS=$'\t' read -r pid kind stamp cmd; do
    echo "Force repair: stopping Stemulate $kind PID $pid."
    send_signal TERM "$pid" "$stamp" "$cmd"
    # TERM waits on paused processes until they resume; validate again.
    send_signal CONT "$pid" "$stamp" "$cmd"
  done < "$TMP/targets"
  for attempt in 1 2 3 4 5; do
    if ! remaining; then break; fi
    /bin/sleep 1
  done
  if remaining; then
    while IFS=$'\t' read -r pid kind stamp cmd; do
      if same_process "$pid" "$stamp" "$cmd"; then
        echo "Force repair: worker PID $pid did not exit; force stopping."
        send_signal KILL "$pid" "$stamp" "$cmd"
      fi
    done < "$TMP/targets"
    /bin/sleep 1
    if remaining; then
      echo "A verified Stemulate process could not be stopped. Cannot safely continue."
      exit 1
    fi
  fi
  snapshot
done
if [[ -s "$TMP/targets" ]]; then
  echo "Stemulate workers keep restarting. Close the app and retry."
  exit 1
fi
echo "Force repair: no remaining installed Stemulate processes."
