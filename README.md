# ClawdPet

A little pixel Clawd that lives on your desktop and keeps you posted on Claude Code:

- paces around while Claude works, with a bubble showing which tool it's running
- jumps up and asks you when Claude needs permission: **Allow** / **Deny** / **Terminal**
  (Terminal, or no answer within 2 minutes, falls back to Claude Code's normal prompt)
- celebrates when Claude is done, and tells you when Claude is waiting on you
- **click it to ask Claude something**: questions get a short answer in a speech
  bubble, tasks get done and Clawd just tells you "done!" (with a one-line recap)
- wanders, climbs the edges of your screen, hangs off the top, naps when it's quiet

Drag it around (drop it near an edge and it grabs on), right-click for the menu.

### Asking Clawd

Click Clawd, type, press Enter. It runs `claude -p` in the folder you last used
Claude Code in (or your home folder), with a note telling Claude to keep the reply
bubble-sized. Anything that needs permission pops up the usual Allow / Deny bubble.
Follow-ups within 15 minutes continue the same chat; right-click → **Start a new chat**
to reset, or **Stop asking** to cancel one that's running. These runs use your
Claude Code plan or API key like any other session.

Works on **macOS** and **Linux** (X11 / XWayland).

## Setup

You need `python3` (3.9+) and `curl`. On a Mac, if `python3` isn't there, running it
once offers to install Apple's command line tools.

```sh
git clone https://github.com/gabytz777/clawdpet.git
cd clawdpet
python3 install.py   # adds the hooks to ~/.claude/settings.json (backs it up first)
```

That's it. You now have a **ClawdPet app** (in your app menu on Linux, in
Launchpad / Spotlight / `~/Applications` on macOS) that you can open any time, even
without Claude Code running. On top of that, Clawd pops up by itself whenever you
start Claude Code and leaves again once the last Claude Code session is closed
(unless you opened the app yourself, then it stays). The very first start takes about a minute
while `run.sh` installs Qt into `./.venv`. Restart any Claude Code sessions that
were already open so they pick up the hooks.

- Start it from a terminal: `./run.sh`
- Just the app, without touching Claude Code's settings: `python3 install.py --no-hooks`
- Keep it around after Claude closes: untick **Close with Claude** in its right-click
  menu, or set `CLAWDPET_AUTOCLOSE=0`
- Don't launch it with Claude: set `CLAWDPET_AUTOSTART=0`
- Start with your login instead: `python3 install.py --autostart`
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
