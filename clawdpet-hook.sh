#!/bin/sh
# Claude Code hook -> ClawdPet. Usage: clawdpet-hook.sh <HookEventName>
# Hands the hook's JSON (stdin) to the pet, starting the pet first if a Claude
# session is starting and it isn't running yet. If the pet can't be reached this
# exits quietly and Claude Code behaves as usual.
PORT="${CLAWDPET_PORT:-47823}"
BASE="http://127.0.0.1:$PORT"
URL="$BASE/hook/$1"
ASK="X-Clawdpet-Ask: ${CLAWDPET_ASK:-0}"   # set when Clawd itself asked Claude something

case "$1" in
  SessionStart|UserPromptSubmit)
    if [ "${CLAWDPET_AUTOSTART:-1}" = "1" ] && ! curl -s --max-time 0.5 -o /dev/null "$BASE/ping"; then
      DIR=$(cd "$(dirname "$0")" && pwd)
      LOG="${TMPDIR:-/tmp}/clawdpet.log"
      if command -v setsid >/dev/null 2>&1; then
        setsid "$DIR/run.sh" --with-claude >"$LOG" 2>&1 </dev/null &
      else
        nohup "$DIR/run.sh" --with-claude >"$LOG" 2>&1 </dev/null &
      fi
      # deliver this event once the pet is up, without holding up Claude
      payload=$(cat)
      (
        i=0
        while [ $i -lt 120 ]; do
          curl -s --max-time 0.5 -o /dev/null "$BASE/ping" && break
          sleep 0.5; i=$((i + 1))
        done
        printf '%s' "$payload" | curl -s --max-time 1 -o /dev/null \
          -H 'Content-Type: application/json' -H "$ASK" --data-binary @- "$URL"
      ) >/dev/null 2>&1 </dev/null &
      exit 0
    fi
    ;;
esac

if [ "$1" = "PermissionRequest" ]; then
  # Waits for Allow / Deny on the pet. An empty reply means "ask in the terminal".
  out=$(curl -s --max-time 170 -H 'Content-Type: application/json' -H "$ASK" --data-binary @- "$URL" 2>/dev/null) \
    && [ -n "$out" ] && printf '%s\n' "$out"
else
  curl -s --max-time 1 -o /dev/null -H 'Content-Type: application/json' -H "$ASK" --data-binary @- "$URL" 2>/dev/null
fi
exit 0
