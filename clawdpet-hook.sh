#!/bin/sh
# Claude Code hook -> ClawdPet. Usage: clawdpet-hook.sh <HookEventName>
# Hands the hook's JSON (stdin) to the pet. If the pet isn't running this
# exits quietly and Claude Code behaves as usual.
PORT="${CLAWDPET_PORT:-47823}"
URL="http://127.0.0.1:$PORT/hook/$1"

if [ "$1" = "PermissionRequest" ]; then
  # Waits for Allow / Deny on the pet. An empty reply means "ask in the terminal".
  out=$(curl -s --max-time 170 -H 'Content-Type: application/json' --data-binary @- "$URL" 2>/dev/null) \
    && [ -n "$out" ] && printf '%s\n' "$out"
else
  curl -s --max-time 1 -o /dev/null -H 'Content-Type: application/json' --data-binary @- "$URL" 2>/dev/null
fi
exit 0
