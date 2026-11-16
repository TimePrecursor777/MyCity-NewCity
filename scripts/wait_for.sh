#!/usr/bin/env bash
# Wait until a log contains a pattern or a process exits, then print the log tail.
# Usage: scripts/wait_for.sh LOGFILE PATTERN PROCESS_MATCH   (run in background)
until grep -qE "$2" "$1" 2>/dev/null || ! pgrep -f "$3" >/dev/null; do sleep 30; done; tail -5 "$1"
