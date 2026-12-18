#!/usr/bin/env bash
# Marlim3 UI launcher for engines running inside WSL.
#
#   run-wsl.sh --run  <cwd> <control-file> <token> <engine> [args...]
#   run-wsl.sh --stop <control-file> <token>
#
# --run starts the engine in a new session (its own process group) and writes
# "<token> <pgid> <start-time>" to the control file. --stop signals only that
# group, after checking the token and that the group leader is still the same
# process (its start time), so a recycled PID is never signalled. Processes are
# never selected by name.
set -u

leader_start() {  # field 22 of /proc/<pid>/stat, robust to spaces in comm
  local stat
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
  stat=${stat##*) }
  set -- $stat
  printf '%s' "${20}"
}

group_alive() {
  # kill -0 needs no procps (a minimal distribution has no ps, and "not alive" would leave the engine running)
  kill -0 -- "-$1" 2>/dev/null || return 1
  command -v ps >/dev/null 2>&1 || return 0
  ps -eo pgid=,stat= | awk -v g="$1" '$1 == g && $2 !~ /^Z/ { found = 1 } END { exit !found }'
}

case "${1:-}" in
  --run)
    shift
    cwd=$1 control=$2 token=$3
    shift 3
    cd -- "$cwd" || { echo "Cannot enter $cwd" >&2; exit 125; }
    exec setsid --wait bash "$0" --leader "$control" "$token" "$@"
    ;;
  --leader)
    shift
    control=$1 token=$2
    shift 2
    printf '%s %s %s\n' "$token" "$$" "$(leader_start $$)" > "$control.tmp" && mv -f "$control.tmp" "$control"
    # A handler (not "ignore") so the engine keeps default signal dispositions.
    trap ':' TERM INT
    "$@" &
    child=$!
    while :; do
      wait "$child"
      status=$?
      kill -0 "$child" 2>/dev/null || break
    done
    exit "$status"
    ;;
  --stop)
    shift
    control=$1 expected=$2
    # a Stop right after the start: wait for the leader to record its group (up to 30 s)
    for _ in $(seq 600); do [ -f "$control" ] && break; sleep 0.05; done
    [ -f "$control" ] || { echo "Missing process group identity" >&2; exit 1; }
    read -r token group started < "$control"
    [ "$token" = "$expected" ] || { echo "Token mismatch" >&2; exit 1; }
    case "$group" in ''|*[!0-9]*) echo "Invalid group" >&2; exit 1 ;; esac
    [ "$group" -gt 1 ] || exit 1
    group_alive "$group" || exit 0
    [ "$(leader_start "$group")" = "$started" ] || { echo "Group leader changed" >&2; exit 1; }
    kill -TERM -- "-$group" 2>/dev/null
    for _ in $(seq 60); do group_alive "$group" || exit 0; sleep 0.05; done
    kill -KILL -- "-$group" 2>/dev/null
    for _ in $(seq 60); do group_alive "$group" || exit 0; sleep 0.05; done
    echo "Process group still alive" >&2
    exit 1
    ;;
  *)
    echo "usage: $0 --run|--stop ..." >&2
    exit 2
    ;;
esac
