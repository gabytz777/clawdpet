# ClawdPet

A little pixel Clawd that lives on your desktop and keeps you posted on Claude Code:

- paces around while Claude works, with a bubble showing which tool it's running
- jumps up and asks you when Claude needs permission: **Allow** / **Deny** / **Terminal**
  (Terminal, or no answer within 2 minutes, falls back to Claude Code's normal prompt)
- celebrates when Claude is done, and tells you when Claude is waiting on you
- wanders, climbs the edges of your screen, hangs off the top, naps when it's quiet

Drag it around (drop it near an edge and it grabs on), click to poke it,
right-click for the menu.

Works on **macOS** and **Linux** (X11 / XWayland).

## Setup

You need `python3` (3.9+) and `curl`. On a Mac, if `python3` isn't there, running it
once offers to install Apple's command line tools.

```sh
cd clawdpet
python3 install.py   # adds the hooks to ~/.claude/settings.json (backs it up first)
./run.sh             # starts Clawd; the first run installs Qt into ./.venv (~1 min)
```

Restart any open Claude Code sessions so they pick up the hooks.

- Start with your login: `python3 install.py --autostart`
- Remove everything: `python3 install.py --uninstall`
- Options (environment variables): `CLAWDPET_SCALE` (size, default 6),
  `CLAWDPET_PERM_TIMEOUT` (seconds, default 120), `CLAWDPET_PORT` (default 47823)

If the pet isn't running, the hooks do nothing and Claude Code works as normal.

## How it works

`install.py` registers `clawdpet-hook.sh` for a few Claude Code hook events. The hook
`curl`s the event to the pet on `127.0.0.1` (nothing leaves your machine). For
permission requests the hook waits for your click and passes the answer back to
Claude Code.

## Notes

- If you move the folder, run `python3 install.py` again so the hooks point to the new place.
- macOS: the first time, the system may ask whether Python can receive incoming
  network connections. The pet only listens on 127.0.0.1, so either answer works.
