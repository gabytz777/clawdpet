#!/usr/bin/env python3
"""Install ClawdPet as an app and wire it into Claude Code. Linux and macOS.

    python3 install.py              # app + hooks
    python3 install.py --autostart  # ...and start Clawd when you log in
    python3 install.py --no-hooks   # just the app, leave Claude Code alone
    python3 install.py --uninstall  # remove everything this added

Linux: adds ClawdPet to your app menu.  macOS: creates ~/Applications/ClawdPet.app.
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
ASSETS = os.path.join(HERE, "assets")
SETTINGS = os.path.expanduser("~/.claude/settings.json")
IS_MAC = sys.platform == "darwin"

# --- Linux
DESKTOP = """[Desktop Entry]
Type=Application
Name=ClawdPet
GenericName=Desktop pet
Comment=A little Clawd that keeps you posted on Claude Code and answers your questions
Exec="{run}" --app
Icon=clawdpet
Terminal=false
Categories=Utility;Development;
Keywords=claude;clawd;pet;
StartupNotify=false
"""
APP_FILE = os.path.expanduser("~/.local/share/applications/clawdpet.desktop")
AUTOSTART_FILE = os.path.expanduser("~/.config/autostart/clawdpet.desktop")
ICON_ROOT = os.path.expanduser("~/.local/share/icons/hicolor")
ICON_SIZES = (16, 32, 48, 64, 128, 256, 512)

# --- macOS
MAC_APP = os.path.expanduser("~/Applications/ClawdPet.app")
INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>ClawdPet</string>
  <key>CFBundleDisplayName</key><string>ClawdPet</string>
  <key>CFBundleIdentifier</key><string>com.clawdpet.app</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>ClawdPet</string>
  <key>CFBundleIconFile</key><string>clawdpet</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
"""
MAC_LAUNCHER = """#!/bin/sh
# Finder starts apps with a bare PATH; add the usual places for python3 and claude
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
exec "{run}" --app >"${{TMPDIR:-/tmp}}/clawdpet.log" 2>&1
"""
PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.clawdpet</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>{app}</string></array>
  <key>RunAtLoad</key><true/>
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


def make_executable(path):
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def write(path, text, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if executable:
        make_executable(path)


def remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


# ------------------------------------------------------------------ hooks --
def is_ours(group):
    return any("clawdpet" in h.get("command", "") and "hook" in h.get("command", "")
               for h in group.get("hooks", []))


def set_hooks(enable):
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
        if enable:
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
    write(SETTINGS, json.dumps(settings, indent=2) + "\n")
    print(("hooks added to " if enable else "hooks removed from ") + SETTINGS)


# -------------------------------------------------------------------- app --
def install_linux(autostart):
    for size in ICON_SIZES:
        src = os.path.join(ASSETS, f"icon-{size}.png")
        if os.path.exists(src):
            dst = os.path.join(ICON_ROOT, f"{size}x{size}", "apps", "clawdpet.png")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    svg_dst = os.path.join(ICON_ROOT, "scalable", "apps", "clawdpet.svg")
    os.makedirs(os.path.dirname(svg_dst), exist_ok=True)
    shutil.copy2(os.path.join(ASSETS, "icon.svg"), svg_dst)
    for cmd in (["gtk-update-icon-cache", "-f", "-t", ICON_ROOT],
                ["update-desktop-database", os.path.dirname(APP_FILE)]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    write(APP_FILE, DESKTOP.format(run=RUN))
    print(f"app menu entry: {APP_FILE}")
    if autostart:
        write(AUTOSTART_FILE, DESKTOP.format(run=RUN))
        print(f"starts at login: {AUTOSTART_FILE}")


def install_mac(autostart):
    remove(MAC_APP)
    contents = os.path.join(MAC_APP, "Contents")
    write(os.path.join(contents, "Info.plist"), INFO_PLIST)
    write(os.path.join(contents, "MacOS", "ClawdPet"), MAC_LAUNCHER.format(run=RUN), executable=True)
    os.makedirs(os.path.join(contents, "Resources"), exist_ok=True)
    shutil.copy2(os.path.join(ASSETS, "clawdpet.icns"), os.path.join(contents, "Resources", "clawdpet.icns"))
    # nudge Finder / Launchpad to pick up the new icon
    subprocess.run(["touch", MAC_APP], check=False)
    print(f"app: {MAC_APP}  (find it in Launchpad or Spotlight as ClawdPet)")
    if autostart:
        write(PLIST_FILE, PLIST.format(app=MAC_APP))
        subprocess.run(["launchctl", "load", PLIST_FILE], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"starts at login: {PLIST_FILE}")


def uninstall():
    set_hooks(False)
    if IS_MAC and os.path.exists(PLIST_FILE):
        subprocess.run(["launchctl", "unload", PLIST_FILE], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for p in (APP_FILE, AUTOSTART_FILE, PLIST_FILE, MAC_APP,
              os.path.join(ICON_ROOT, "scalable", "apps", "clawdpet.svg"),
              *[os.path.join(ICON_ROOT, f"{s}x{s}", "apps", "clawdpet.png") for s in ICON_SIZES]):
        remove(p)
    print("removed the ClawdPet app and launchers (this folder is left as is)")


def main():
    if "--uninstall" in sys.argv:
        uninstall()
        return
    if not shutil.which("curl"):
        sys.exit("clawdpet: needs curl, please install it first")

    make_executable(HOOK)
    make_executable(RUN)

    print("setting up Qt in .venv (only slow the first time)...")
    if subprocess.run([RUN, "--setup"]).returncode != 0:
        sys.exit("clawdpet: setup failed, see the messages above")

    if "--no-hooks" not in sys.argv:
        set_hooks(True)
    autostart = "--autostart" in sys.argv
    if IS_MAC:
        install_mac(autostart)
    else:
        install_linux(autostart)
    print("done! open ClawdPet from your apps, or it'll pop up when you start Claude Code")


if __name__ == "__main__":
    main()
