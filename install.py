#!/usr/bin/env python3
"""Wire ClawdPet into Claude Code (~/.claude/settings.json). Linux and macOS.

    python3 install.py              # add the hooks (+ a menu entry on Linux)
    python3 install.py --autostart  # ...and start the pet when you log in
    python3 install.py --uninstall  # remove everything this added
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "clawdpet-hook.sh")
RUN = os.path.join(HERE, "run.sh")
SETTINGS = os.path.expanduser("~/.claude/settings.json")
IS_MAC = sys.platform == "darwin"

DESKTOP = """[Desktop Entry]
Type=Application
Name=ClawdPet
Comment=A little Clawd that tells you what Claude Code is doing
Exec="{run}"
Icon=applications-games
Terminal=false
Categories=Utility;
"""
APP_FILE = os.path.expanduser("~/.local/share/applications/clawdpet.desktop")
AUTOSTART_FILE = os.path.expanduser("~/.config/autostart/clawdpet.desktop")

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.clawdpet</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>{run}</string></array>
  <key>RunAtLoad</key><true/>
  <key>StandardErrorPath</key><string>/tmp/clawdpet.log</string>
</dict>
</plist>
"""
PLIST_FILE = os.path.expanduser("~/Library/LaunchAgents/com.clawdpet.plist")

# event -> (matcher or None, timeout seconds)
EVENTS = {
    "SessionStart": (None, 5),
    "UserPromptSubmit": (None, 5),
    "PreToolUse": ("*", 5),
    "Notification": (None, 5),
    "Stop": (None, 5),
    "SessionEnd": (None, 5),
    "PermissionRequest": ("*", 180),
}


def is_ours(group):
    return any("clawdpet" in h.get("command", "") and "hook" in h.get("command", "")
               for h in group.get("hooks", []))


def make_executable(path):
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main():
    uninstall = "--uninstall" in sys.argv
    if not uninstall and not shutil.which("curl"):
        sys.exit("clawdpet: the hooks need curl, please install it first")

    settings = {}
    if os.path.exists(SETTINGS):
        with open(SETTINGS) as f:
            settings = json.load(f)
        backup = f"{SETTINGS}.bak-clawdpet-{int(time.time())}"
        shutil.copy2(SETTINGS, backup)
        print(f"backed up settings to {backup}")

    hooks = settings.setdefault("hooks", {})
    for event, (matcher, timeout) in EVENTS.items():
        groups = [g for g in hooks.get(event, []) if not is_ours(g)]
        if not uninstall:
            group = {"hooks": [{"type": "command", "command": f"'{HOOK}' {event}", "timeout": timeout}]}
            if matcher:
                group = {"matcher": matcher, **group}
            groups.append(group)
        if groups:
            hooks[event] = groups
        else:
            hooks.pop(event, None)
    if not hooks:
        settings.pop("hooks")

    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")

    if uninstall:
        for p in (APP_FILE, AUTOSTART_FILE, PLIST_FILE):
            if os.path.exists(p):
                os.remove(p)
        print("removed ClawdPet hooks and launchers")
        return

    make_executable(HOOK)
    make_executable(RUN)
    print(f"hooks added to {SETTINGS}")

    if IS_MAC:
        if "--autostart" in sys.argv:
            os.makedirs(os.path.dirname(PLIST_FILE), exist_ok=True)
            with open(PLIST_FILE, "w") as f:
                f.write(PLIST.format(run=RUN))
            subprocess.run(["launchctl", "load", PLIST_FILE], check=False)
            print(f"autostart: {PLIST_FILE}")
    else:
        os.makedirs(os.path.dirname(APP_FILE), exist_ok=True)
        with open(APP_FILE, "w") as f:
            f.write(DESKTOP.format(run=RUN))
        print(f"menu entry: {APP_FILE}")
        if "--autostart" in sys.argv:
            os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
            with open(AUTOSTART_FILE, "w") as f:
                f.write(DESKTOP.format(run=RUN))
            print(f"autostart: {AUTOSTART_FILE}")

    print(f"start the pet with: {RUN}")


if __name__ == "__main__":
    main()
