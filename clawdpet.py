#!/usr/bin/env python3
"""ClawdPet: a little pixel Clawd that lives on your desktop and tells you
what Claude Code is doing. Runs on Linux (X11) and macOS.

- walks along the bottom of your screen, climbs the side edges and
  hangs upside down from the top
- paces while Claude is working (and shows which tool it's running)
- jumps up and asks you when Claude needs a permission (Allow / Deny / Terminal)
- celebrates when Claude is done
- falls asleep when nothing's happening

Claude Code talks to it through hooks (clawdpet-hook.sh, set up by install.py).
Drag it with the left mouse button (drop it near an edge and it'll grab on),
right-click for the menu.
"""
import json
import math
import os
import random
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IS_MAC = sys.platform == "darwin"
if sys.platform.startswith("linux"):
    # Wayland doesn't let apps place their own windows; use X11 / XWayland.
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPolygonF, QRegion  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QVBoxLayout, QWidget,
)

PORT = int(os.environ.get("CLAWDPET_PORT", "47823"))
PERM_TIMEOUT = float(os.environ.get("CLAWDPET_PERM_TIMEOUT", "120"))
S = int(os.environ.get("CLAWDPET_SCALE", "6"))  # size of one "pixel"

FPS = 30
SLEEP_AFTER = 10 * 60  # seconds of quiet before napping
STALE_SESSION = 15 * 60
# When Claude Code starts the pet (--with-claude), it leaves again once Claude is
# closed. Opened as an app, it stays. CLAWDPET_AUTOCLOSE=0 always keeps it around.
AUTOCLOSE = "--with-claude" in sys.argv and os.environ.get("CLAWDPET_AUTOCLOSE", "1") == "1"
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon-256.png")

HALF = 7 * S          # half the pet's width (along the surface)
TALL = 9 * S          # pet height (away from the surface)
D = max(14 * S, TALL + 48) + 60   # pet window is a D x D square
M = 3                 # gap between the window edge and the surface

# which way is "down" for the pet on each surface (degrees)
ROT = {"floor": 0, "air": 0, "ceiling": 180, "left": 90, "right": -90}
# walking off one end of a surface puts you on the next one
CORNERS = {
    ("floor", "min"): ("left", "max"), ("floor", "max"): ("right", "max"),
    ("ceiling", "min"): ("left", "min"), ("ceiling", "max"): ("right", "min"),
    ("left", "max"): ("floor", "min"), ("right", "max"): ("floor", "max"),
    ("left", "min"): ("ceiling", "min"), ("right", "min"): ("ceiling", "max"),
}

ORANGE = QColor("#D97757")
ORANGE_DARK = QColor("#B85F42")
INK = QColor("#141413")
PAPER = QColor("#faf9f5")
RED = QColor("#c0392b")

QUESTION_TOOLS = {"AskUserQuestion", "ExitPlanMode", "EnterPlanMode"}

# what Claude is told when you ask through Clawd
ASK_PROMPT = (
    "The user is talking to you through ClawdPet, a little desktop pet. Your final message "
    "is shown in a tiny speech bubble, so keep it very short and in plain text: no markdown, "
    "no code blocks, no lists. If the user asked a question, answer it in at most 2-3 short "
    "sentences. If the user asked you to do something, do it, then reply with exactly 'done' "
    "followed by at most one short sentence about what you did, like 'done - added a "
    ".gitignore'. If you couldn't do it, say why in one sentence."
)
ASK_TIMEOUT = 15 * 60
FOLLOWUP_WINDOW = 15 * 60  # asks within this long continue the same conversation


def find_claude():
    for c in (shutil.which("claude"), "~/.local/bin/claude", "~/.claude/local/claude",
              "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        if c:
            c = os.path.expanduser(c)
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
    return None

# ---------------------------------------------------------------- sprite ----
# 14 x 9 grid. Body rows 0-6, legs rows 7-8.
ARMS = {"down": (3, 4), "up": (1, 2), "mid": (2, 3)}
LEGS = {
    "stand": [(3, 7), (5, 7), (8, 7), (10, 7), (3, 8), (5, 8), (8, 8), (10, 8)],
    "walkA": [(3, 7), (5, 7), (8, 7), (10, 7), (3, 8), (8, 8)],
    "walkB": [(3, 7), (5, 7), (8, 7), (10, 7), (5, 8), (10, 8)],
    "none": [],
}


def eyes(kind, dx=0):
    if kind == "open":
        return [(4 + dx, 2), (4 + dx, 3), (9 + dx, 2), (9 + dx, 3)]
    if kind == "closed":
        return [(3, 3), (4, 3), (9, 3), (10, 3)]
    if kind == "happy":
        return [(4, 2), (3, 3), (5, 3), (9, 2), (8, 3), (10, 3)]
    if kind == "wide":
        return [(4, 1), (4, 2), (4, 3), (9, 1), (9, 2), (9, 3)]
    return []


def body_cells(arms):
    cells = {(x, y) for y in range(7) for x in range(2, 12)}
    for y in ARMS[arms]:
        cells.update({(0, y), (1, y), (12, y), (13, y)})
    return cells


def rot(x, y, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c - y * s, x * s + y * c


# ------------------------------------------------------------- helpers ----
def summarize(inp):
    if not isinstance(inp, dict):
        return ""
    for key in ("command", "file_path", "notebook_path", "url", "query", "pattern", "path",
                "description", "prompt", "skill"):
        v = inp.get(key)
        if isinstance(v, str) and v.strip():
            s = v.strip()
            break
    else:
        s = json.dumps(inp)[:300]
    return s.replace(os.path.expanduser("~"), "~")


def wrap_code(s, width=42, max_lines=6):
    out = []
    for line in (s or "").splitlines():
        while len(line) > width:
            out.append(line[:width])
            line = line[width:]
        out.append(line)
    if len(out) > max_lines:
        out = out[:max_lines]
        out[-1] = out[-1][: width - 1] + "…"
    return "\n".join(out)


def claude_running():
    """True/False if we can tell whether a `claude` process exists, None if we can't."""
    if not shutil.which("pgrep"):
        return None
    try:
        return subprocess.run(["pgrep", "-x", "claude"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=2).returncode == 0
    except Exception:
        return None


def find_sound(names):
    bases = (["/System/Library/Sounds"] if IS_MAC else
             ["/usr/share/sounds/freedesktop/stereo", "/usr/share/sounds/Yaru/stereo"])
    for base in bases:
        for n in names:
            for ext in (".aiff", ".oga", ".ogg", ".wav"):
                p = os.path.join(base, n + ext)
                if os.path.exists(p):
                    return p
    return None


PLAYER = shutil.which("afplay") if IS_MAC else (
    shutil.which("paplay") or shutil.which("pw-play") or shutil.which("aplay"))
SOUNDS = {
    "done": find_sound(["Glass", "complete", "message-new-instant"]),
    "alert": find_sound(["Funk", "dialog-warning", "bell", "message"]),
}

FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)


def setup_floating(w):
    w.setWindowFlags(FLAGS)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    if IS_MAC:
        w.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)


def on_all_desktops(w):
    """Show on every workspace / Space. Best effort, never fatal."""
    try:
        wid = int(w.winId())
        if IS_MAC:
            import objc  # from pyobjc
            view = objc.objc_object(c_void_p=wid)
            # canJoinAllSpaces | stationary | fullScreenAuxiliary
            view.window().setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))
        elif shutil.which("xprop"):
            subprocess.run(["xprop", "-id", str(wid), "-f", "_NET_WM_DESKTOP", "32c",
                            "-set", "_NET_WM_DESKTOP", "0xFFFFFFFF"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except Exception:
        pass


class Pending:
    """A permission request waiting for the human."""

    def __init__(self, data):
        self.data = data
        self.done = threading.Event()
        self.decision = None


class Bridge(QObject):
    """Carries things from the HTTP thread to the GUI thread."""
    event = Signal(str, object)
    perm = Signal(object)
    cancel = Signal(object)
    debug = Signal(object)
    answer = Signal(object)


# --------------------------------------------------------------- bubble ----
class Tail(QWidget):
    def __init__(self, side, bubble):
        super().__init__()
        self.side, self.bubble = side, bubble
        if side in ("top", "bottom"):
            self.setFixedSize(20, 10)
        else:
            self.setFixedSize(10, 20)

    def paintEvent(self, _e):
        W, H = self.width(), self.height()
        pts = {
            "bottom": [(1, 0), (W - 1, 0), (W / 2, H)],
            "top": [(1, H), (W - 1, H), (W / 2, 0)],
            "left": [(W, 1), (W, H - 1), (0, H / 2)],
            "right": [(0, 1), (0, H - 1), (W, H / 2)],
        }[self.side]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(RED if self.bubble.kind == "perm" else INK, 2))
        p.setBrush(PAPER)
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        # erase the stroke along the edge touching the bubble so they merge
        edge = {"bottom": QRectF(3, 0, W - 6, 2), "top": QRectF(3, H - 2, W - 6, 2),
                "left": QRectF(W - 2, 3, 2, H - 6), "right": QRectF(0, 3, 2, H - 6)}[self.side]
        p.fillRect(edge, PAPER)
        p.end()


class Bubble(QWidget):
    """The speech bubble: its own window so it can sit on whichever side of
    Clawd has room."""

    def __init__(self, app):
        super().__init__()
        setup_floating(self)
        self.app = app
        self.kind = None
        self.side = None

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)

        self.frame = QFrame()
        self.frame.setObjectName("bubble")
        self.frame.setMaximumWidth(330)
        v = QVBoxLayout(self.frame)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)
        grid.addWidget(self.frame, 1, 1)

        self.tails = {}
        for side, (r, c, align) in {
            "top": (0, 1, Qt.AlignmentFlag.AlignHCenter),
            "bottom": (2, 1, Qt.AlignmentFlag.AlignHCenter),
            "left": (1, 0, Qt.AlignmentFlag.AlignVCenter),
            "right": (1, 2, Qt.AlignmentFlag.AlignVCenter),
        }.items():
            t = Tail(side, self)
            grid.addWidget(t, r, c, align)
            t.hide()
            self.tails[side] = t

        self.title = QLabel(objectName="title", wordWrap=True)
        self.body = QLabel(objectName="body", wordWrap=True)
        self.code = QLabel(objectName="code")
        for w in (self.title, self.body, self.code):
            v.addWidget(w)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addStretch(1)
        self.buttons = QWidget()
        self.buttons.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        for text, name, decision in (
            ("Terminal", "ghost", None), ("Deny", "deny", "deny"), ("Allow", "allow", "allow"),
        ):
            b = QPushButton(text, objectName=name)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, d=decision: app.answer_permission(d))
            row.addWidget(b)
        v.addWidget(self.buttons)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.kind in ("msg", "activity"):
            self.app.hide_bubble()

    def fill(self, kind, title, body, code, buttons):
        self.kind = kind
        self.frame.setStyleSheet(BUBBLE_CSS.replace("BORDER", "#c0392b" if kind == "perm" else "#141413"))
        self.frame.layout().setContentsMargins(*((8, 5, 8, 5) if kind == "activity" else (10, 8, 10, 8)))
        for lab, text in ((self.title, title), (self.body, body), (self.code, wrap_code(code))):
            lab.setText(text or "")
            lab.setVisible(bool(text))
        self.buttons.setVisible(buttons)
        for t in self.tails.values():
            t.update()
        self._fit()

    def set_side(self, side):
        if side != self.side:
            self.side = side
            for s, t in self.tails.items():
                t.setVisible(s == side)
            self._fit()

    def _fit(self):
        self.layout().activate()
        self.adjustSize()


class AskBox(QWidget):
    """Little text box for asking Claude something. Unlike the other windows it
    takes keyboard focus."""

    def __init__(self, app):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if IS_MAC:
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.app = app

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="bubble")
        frame.setStyleSheet(BUBBLE_CSS.replace("BORDER", "#D97757") + ASK_CSS)
        outer.addWidget(frame)
        v = QVBoxLayout(frame)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)
        self.title = QLabel(objectName="title")
        v.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("ask a question or give it a task...")
        self.edit.setMinimumWidth(260)
        self.edit.returnPressed.connect(self._submit)
        row.addWidget(self.edit)
        send = QPushButton("Ask", objectName="allow")
        send.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        send.clicked.connect(self._submit)
        row.addWidget(send)
        v.addLayout(row)
        self.hint = QLabel(objectName="hint")
        v.addWidget(self.hint)

    def open(self, where, followup):
        self.title.setText(f"ask claude  ·  in {where}")
        self.hint.setText("continuing your last chat · Esc to close" if followup
                          else "Enter to send · Esc to close")
        self.adjustSize()
        self.show()
        self.raise_()
        if IS_MAC:
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass
        self.activateWindow()
        self.edit.setFocus()

    def _submit(self):
        text = self.edit.text().strip()
        if text:
            self.edit.clear()
            self.hide()
            self.app.ask(text)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)


# ------------------------------------------------------------------ pet ----
class ClawdPet(QWidget):
    def __init__(self, bridge):
        super().__init__()
        setup_floating(self)
        self.setFixedSize(D, D)
        self.setWindowTitle("ClawdPet")

        self.bubble = Bubble(self)
        bridge.event.connect(self.handle_event)
        bridge.perm.connect(self.enqueue_permission)
        bridge.cancel.connect(self.cancel_permission)
        bridge.debug.connect(self._debug)
        bridge.answer.connect(self._on_answer)
        self.bridge = bridge
        self.askbox = AskBox(self)
        self.ask_proc = None
        self.ask_question = None
        self.ask_sid = None
        self.ask_time = 0
        self.ask_cwd = None
        self.last_cwd = None

        # --- state
        self.t = 0
        self.mode = "idle"  # idle | working | alert | happy | sleep
        self.mode_until = 0
        self.jump = 0.0
        self.vy_jump = 0.0
        self.facing = 1
        self.walking = False
        self.target = None
        self.then = None
        self.next_think = time.time() + 2
        self.sitting = False
        self.blink_until = 0
        self.next_blink = time.time() + 3
        self.particles = []
        self.last_event = time.time()
        self.sessions = {}  # session_id -> last seen time (while working)
        self.alive = set()  # sessions we've heard from and that haven't ended
        self.autoclose = AUTOCLOSE
        self.saw_claude = bool(claude_running())
        self.perms = []
        self.bubble_kind = None  # None | perm | msg | activity
        self.bubble_hide_at = None
        self.backlog = []
        self.show_activity = True
        self.sounds_on = True
        self.drag = None
        self.falling = False
        self.vy = 0.0
        self._mask_for = None
        self._win_pos = None
        self._bub_pos = None

        # anchor = the point on screen where Clawd's feet touch the surface
        self.surface = "floor"
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.px = float(scr.x() + scr.width() - HALF - 40)
        self.py = float(scr.y() + scr.height())

        on_all_desktops(self)
        on_all_desktops(self.bubble)
        self._place_windows()
        self.show()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(int(1000 / FPS))

        # every so often: has Claude Code been closed (or crashed) without telling us?
        self.watchdog = QTimer(self)
        self.watchdog.timeout.connect(self._watchdog)
        self.watchdog.start(20_000)

    def _watchdog(self):
        if self.ask_proc:
            return  # our own `claude -p` would count as Claude running
        running = claude_running()
        if running:
            self.saw_claude = True
        elif running is False and self.saw_claude:
            self._maybe_quit()

    def _maybe_quit(self):
        """Quit once no Claude Code is left. Only does process checks when we can
        see a `claude` process; otherwise goes by the sessions we've heard end."""
        if not self.autoclose or self.perms:
            return
        running = claude_running()
        if running:
            self.saw_claude = True
            return
        if (running is False and self.saw_claude) or not self.alive:
            QApplication.instance().quit()

    # ------------------------------------------------------- geometry --
    def _bounds(self):
        from PySide6.QtCore import QPoint
        scr = QGuiApplication.screenAt(QPoint(int(self.px), int(self.py) - 1)) \
            or QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        return g.x(), g.y(), g.x() + g.width(), g.y() + g.height()

    def _feet_in_window(self):
        return {
            "floor": (D / 2, D - M), "air": (D / 2, D - M), "ceiling": (D / 2, M),
            "left": (M, D / 2), "right": (D - M, D / 2),
        }[self.surface]

    def _range(self, surf):
        L, T, R, B = self._bounds()
        if surf in ("floor", "ceiling"):
            return L + HALF, R - HALF
        return T + HALF, B - HALF

    def _along(self):
        return self.px if self.surface in ("floor", "ceiling") else self.py

    def _set_along(self, v):
        if self.surface in ("floor", "ceiling"):
            self.px = v
        else:
            self.py = v

    def _snap(self):
        """Stick the anchor onto the current surface."""
        L, T, R, B = self._bounds()
        s = self.surface
        if s == "floor":
            self.py = B
        elif s == "ceiling":
            self.py = T
        elif s == "left":
            self.px = L
        elif s == "right":
            self.px = R
        if s != "air":
            lo, hi = self._range(s)
            self._set_along(max(lo, min(hi, self._along())))

    def _center(self):
        """Middle of Clawd's body, in screen coordinates."""
        dx, dy = rot(0, -TALL / 2, ROT[self.surface])
        return self.px + dx, self.py + dy

    # --------------------------------------------------------- bubble --
    def show_bubble(self, kind, title, body="", code="", buttons=False, timeout=None):
        if self.askbox.isVisible():
            if kind == "activity" or self.askbox.edit.text().strip():
                return  # don't cover the ask box while you're typing
            self.askbox.hide()
        self.bubble_kind = kind
        self.bubble.fill(kind, title, body, code, buttons)
        self._bub_pos = None
        self._place_bubble()
        self.bubble.show()
        self.bubble_hide_at = time.time() + timeout if timeout else None

    def hide_bubble(self):
        self.bubble_kind = None
        self.bubble_hide_at = None
        self.bubble.hide()
        if not self.perms and self.backlog:
            kind, title, body, code, timeout = self.backlog.pop(0)
            self.show_bubble(kind, title, body, code, False, timeout)

    def message(self, title, body="", code="", timeout=8):
        if self.bubble_kind == "perm":
            self.backlog = (self.backlog + [("msg", title, body, code, timeout)])[-3:]
            return
        self.show_bubble("msg", title, body, code, False, timeout)

    def _place_near(self, w):
        """Put a bubble-like window next to Clawd, on whichever side has room."""
        side = {"floor": "bottom", "air": "bottom", "ceiling": "top",
                "left": "left", "right": "right"}[self.surface]
        bw, bh = w.width(), w.height()
        cx, cy = self._center()
        gap = TALL / 2 + 10
        if side == "bottom":
            x, y = cx - bw / 2, cy - gap - 12 - bh
        elif side == "top":
            x, y = cx - bw / 2, cy + gap + 12
        elif side == "left":
            x, y = cx + gap + 4, cy - bh / 2
        else:
            x, y = cx - gap - 4 - bw, cy - bh / 2
        L, T, R, B = self._bounds()
        w.move(int(max(L, min(R - bw, x))), int(max(T, min(B - bh, y))))

    def _place_bubble(self):
        if self.askbox.isVisible():
            self._place_near(self.askbox)
        if self.bubble_kind is None:
            return
        side = {"floor": "bottom", "air": "bottom", "ceiling": "top",
                "left": "left", "right": "right"}[self.surface]
        self.bubble.set_side(side)
        bw, bh = self.bubble.width(), self.bubble.height()
        cx, cy = self._center()
        gap = TALL / 2 + 10
        if side == "bottom":
            x, y = cx - bw / 2, cy - gap - 12 - bh
        elif side == "top":
            x, y = cx - bw / 2, cy + gap + 12
        elif side == "left":
            x, y = cx + gap + 4, cy - bh / 2
        else:
            x, y = cx - gap - 4 - bw, cy - bh / 2
        L, T, R, B = self._bounds()
        pos = (int(max(L, min(R - bw, x))), int(max(T, min(B - bh, y))))
        if pos != self._bub_pos:
            self._bub_pos = pos
            self.bubble.move(*pos)

    # ---------------------------------------------------- permissions --
    def enqueue_permission(self, p):
        self.perms.append(p)
        self._wake()
        if len(self.perms) == 1:
            self._sound("alert")
        self._show_current_perm()

    def _show_current_perm(self):
        if not self.perms:
            self.hide_bubble()
            return
        d = self.perms[0].data
        project = os.path.basename(d.get("cwd") or "") or "claude"
        tool = d.get("tool_name", "a tool")
        more = f"   (+{len(self.perms) - 1} more)" if len(self.perms) > 1 else ""
        self.show_bubble("perm", f"{project} wants to use {tool}{more}", "can i let it?",
                         d.get("summary", ""), buttons=True)
        self.mode = "alert"

    def answer_permission(self, decision):
        if not self.perms:
            return
        p = self.perms.pop(0)
        p.decision = decision
        p.done.set()
        self._after_perm(decision)

    def cancel_permission(self, p):
        if p in self.perms:
            idx = self.perms.index(p)
            self.perms.remove(p)
            p.done.set()
            if idx == 0:
                self._after_perm(None)

    def _after_perm(self, decision):
        if self.perms:
            self._show_current_perm()
            return
        self.hide_bubble()
        if decision == "allow":
            self._hop(9)
            self.mode = "working"
        elif decision == "deny":
            self.mode = "idle"
        else:
            self.mode = "working" if self.sessions else "idle"

    # --------------------------------------------------------- events --
    def handle_event(self, ev, d):
        sid = d.get("session_id") or "?"
        project = os.path.basename(d.get("cwd") or "") or "claude"
        now = time.time()
        self._wake()
        if d.get("_ask"):
            # Clawd's own `claude -p`: show what it's doing, skip the greetings
            # and celebrations (the answer bubble covers that)
            if ev == "PreToolUse" and self.show_activity and self.bubble_kind in (None, "activity"):
                self.show_bubble("activity", f"{project}: {d.get('tool_name', 'tool')}",
                                 code=summarize(d.get("tool_input")), timeout=6)
            elif ev in ("Stop", "SessionEnd"):
                for p in [p for p in self.perms if p.data.get("session_id") == sid]:
                    self.cancel_permission(p)
            return
        if d.get("cwd"):
            self.last_cwd = d["cwd"]
        if ev == "SessionEnd":
            self.alive.discard(sid)
            # give /clear (end + start) and the closing claude process a moment
            QTimer.singleShot(4000, self._maybe_quit)
        else:
            self.alive.add(sid)

        if ev == "SessionStart":
            if d.get("source") in (None, "startup"):
                self.message("hi!", f"new claude session in {project}", timeout=4)
                self._hop(8)
        elif ev == "UserPromptSubmit":
            self.sessions[sid] = now
            if self.mode != "alert":
                self.mode = "working"
            if self.bubble_kind in (None, "activity"):
                self.show_bubble("activity", f"{project}: on it!", timeout=3)
        elif ev == "PreToolUse":
            self.sessions[sid] = now
            if self.mode != "alert":
                self.mode = "working"
            if self.show_activity and self.bubble_kind in (None, "activity"):
                self.show_bubble("activity", f"{project}: {d.get('tool_name', 'tool')}",
                                 code=summarize(d.get("tool_input")), timeout=6)
        elif ev == "Notification":
            ntype = d.get("notification_type") or ""
            msg = d.get("message") or "Claude needs your attention"
            if ntype == "permission_prompt" and any(p.data.get("session_id") == sid for p in self.perms):
                return  # already asking about this one
            if ntype == "idle_prompt":
                self.sessions.pop(sid, None)
            self.mode = "alert"
            self.mode_until = now + 6
            self._sound("alert")
            self.message(f"{project} needs you", msg, timeout=20)
        elif ev == "AttentionTool":
            self.mode = "alert"
            self.mode_until = now + 6
            self._sound("alert")
            self.message(f"{project} has a question", "check your terminal", timeout=20)
        elif ev == "Stop":
            self.sessions.pop(sid, None)
            for p in [p for p in self.perms if p.data.get("session_id") == sid]:
                self.cancel_permission(p)
            self.mode = "happy"
            self.mode_until = now + 3.5
            self._hop(11)
            self._sparkle(14)
            self._sound("done")
            self.message("done!", f"claude finished in {project}", timeout=10)
        elif ev == "SessionEnd":
            self.sessions.pop(sid, None)
            for p in [p for p in self.perms if p.data.get("session_id") == sid]:
                self.cancel_permission(p)
            if not self.sessions and self.mode == "working":
                self.mode = "idle"

    def _debug(self, data):
        if "ask" in data:
            self.ask(data["ask"])
        if data.get("hello"):
            self._wake()
            self.autoclose = False  # opened as an app: stay
            self._hop(10)
            self.message("i'm right here!", "click me to ask claude something", timeout=4)
        if data.get("close_ask"):
            self.askbox.hide()
        if data.get("open_ask"):
            self.askbox.open(self._short_dir(self._ask_dir()), False)
            self._place_near(self.askbox)
        if "surface" in data:
            self.surface = data["surface"]
            self.walking = False
            self.falling = False
            self._snap()
            self.next_think = time.time() + data.get("hold", 10)

    def _wake(self):
        self.last_event = time.time()
        if self.mode == "sleep":
            self.mode = "idle"
            self.sitting = False

    def _sound(self, name):
        path = SOUNDS.get(name)
        if self.sounds_on and PLAYER and path:
            try:
                subprocess.Popen([PLAYER, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

    # --------------------------------------------------------- motion --
    def _hop(self, strength):
        if self.jump <= 0.5:
            self.vy_jump = strength

    def _sparkle(self, n, kind="spark"):
        # particles live in Clawd's own (rotated) coordinates, feet at 0,0
        for _ in range(n):
            self.particles.append({
                "x": random.uniform(-40, 40), "y": -TALL + random.uniform(-10, 10),
                "vx": random.uniform(-1.5, 1.5), "vy": random.uniform(-3.5, -1),
                "life": random.randint(25, 45), "kind": kind,
            })

    def _let_go(self):
        """Drop off a wall or the ceiling."""
        cx, cy = self._center()
        self.surface = "air"
        self.px, self.py = cx, cy + TALL / 2
        self.falling = True
        self.vy = 0.0
        self.walking = False
        self.sitting = False

    def _go(self, target, then=None):
        self.target = target
        self.then = then
        self.walking = True
        self.sitting = False

    def _go_end(self, end):
        lo, hi = self._range(self.surface)
        self._go(lo if end == "min" else hi, ("corner", end))

    def _tick(self):
        self.t += 1
        now = time.time()

        for sid, seen in list(self.sessions.items()):
            if now - seen > STALE_SESSION:
                del self.sessions[sid]
        if self.bubble_hide_at and now > self.bubble_hide_at:
            self.hide_bubble()
        if self.mode in ("happy", "alert") and not self.perms and self.mode_until and now > self.mode_until:
            self.mode_until = 0
            self.mode = "working" if self.sessions else "idle"
        if self.mode == "working" and not self.sessions:
            self.mode = "idle"
        if self.mode == "idle" and now - self.last_event > SLEEP_AFTER:
            self.mode = "sleep"
            self.walking = False

        if self.drag:
            pass
        elif self.falling:
            self.vy += 1.4
            self.py += self.vy
            L, T, R, B = self._bounds()
            self.px = max(L + HALF, min(R - HALF, self.px))
            if self.py >= B:
                self.surface = "floor"
                self.falling = False
                self._snap()
                if self.vy > 8:
                    self._hop(min(self.vy * 0.35, 10))
                self.vy = 0
                self.next_think = now + random.uniform(1, 3)
        else:
            self._behave(now)

        if self.jump > 0 or self.vy_jump > 0:
            self.jump += self.vy_jump
            self.vy_jump -= 1.6
            if self.jump <= 0:
                self.jump = 0
                self.vy_jump = 0

        if self.mode == "alert" and self.t % 22 == 0:
            self._hop(7)
        if self.mode == "happy" and self.t % 16 == 0:
            self._hop(8)
            self._sparkle(3)
        if self.mode == "sleep" and self.surface == "floor" and self.t % 45 == 0:
            self.particles.append({"x": 30, "y": -TALL + 10, "vx": 0.4, "vy": -0.7,
                                   "life": 70, "kind": "z"})

        for p in self.particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            if p["kind"] == "spark":
                p["vy"] += 0.12
            p["life"] -= 1
        self.particles = [p for p in self.particles if p["life"] > 0]

        if now > self.next_blink:
            self.blink_until = now + 0.15
            self.next_blink = now + random.uniform(2.5, 6)

        self._place_windows()
        self.update()

    def _place_windows(self):
        fx, fy = self._feet_in_window()
        pos = (int(round(self.px - fx)), int(round(self.py - fy)))
        if pos != self._win_pos:
            self._win_pos = pos
            self.move(*pos)
        self._update_mask()
        self._place_bubble()

    def _behave(self, now):
        self._snap()
        surf = self.surface

        if self.mode == "sleep":
            self.walking = False
            if surf != "floor":
                self._let_go()  # nap on the floor, not upside down
            return
        if self.mode in ("alert", "happy"):
            self.walking = False
            return

        if now > self.next_think and not self.walking:
            self._think(now)

        if self.walking and self.target is not None:
            climbing = surf in ("left", "right")
            speed = (2.2 if self.mode == "working" else 1.1) * (0.75 if climbing else 1)
            cur = self._along()
            delta = self.target - cur
            if abs(delta) <= speed:
                self._set_along(self.target)
                self.walking = False
                then, self.then = self.then, None
                self.next_think = now + (random.uniform(0.3, 1.2) if self.mode == "working"
                                         else random.uniform(1.5, 6))
                if then and then[0] == "corner":
                    self.surface, end = CORNERS[(surf, then[1])]
                    lo, hi = self._range(self.surface)
                    self._set_along(lo if end == "min" else hi)
                    self._snap()
                    self.next_think = now + random.uniform(0.2, 1.0)
                elif then and then[0] == "drop":
                    self._let_go()
            else:
                self._set_along(cur + (speed if delta > 0 else -speed))
                sign = 1 if delta > 0 else -1
                # which way Clawd looks, in its own rotated frame
                self.facing = sign if surf in ("floor", "left") else -sign

    def _think(self, now):
        surf = self.surface
        lo, hi = self._range(surf)
        cur = self._along()
        r = random.random()

        if self.mode == "working":
            self._go(max(lo, min(hi, cur + random.choice([-1, 1]) * random.uniform(40, 120))))
            return

        if surf == "floor":
            if r < 0.40:
                self._go(random.uniform(lo, hi))
            elif r < 0.65:
                near = "min" if cur - lo < hi - cur else "max"
                far = "max" if near == "min" else "min"
                self._go_end(near if random.random() < 0.7 else far)
            elif r < 0.82:
                self.sitting = True
                self.next_think = now + random.uniform(5, 12)
            else:
                self.next_think = now + random.uniform(2, 5)
        elif surf in ("left", "right"):
            if r < 0.25:
                self._go(random.uniform(lo, hi))
            elif r < 0.45:
                self._go_end("min")          # up and onto the ceiling
            elif r < 0.72:
                self._go_end("max")          # back down to the floor
            elif r < 0.85:
                self._let_go()
            else:
                self.next_think = now + random.uniform(2, 5)  # just hang there
        elif surf == "ceiling":
            if r < 0.30:
                self._go(random.uniform(lo, hi))
            elif r < 0.65:
                self._go_end(random.choice(["min", "max"]))
            elif r < 0.82:
                self._go(random.uniform(lo, hi), ("drop",))
            else:
                self.next_think = now + random.uniform(2, 5)

    # -------------------------------------------------------- drawing --
    def _update_mask(self):
        """Only Clawd (plus room to hop and sparkle) catches the mouse; the
        rest of the window lets clicks through."""
        if self._mask_for == self.surface:
            return
        self._mask_for = self.surface
        x0, y0, x1, y1 = -HALF - 3 * S, -TALL - 60, HALF + 3 * S, 6
        fx, fy = self._feet_in_window()
        pts = [rot(x, y, ROT[self.surface]) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
        xs = [fx + p[0] for p in pts]
        ys = [fy + p[1] for p in pts]
        self.setMask(QRegion(int(min(xs)), int(min(ys)),
                             int(max(xs) - min(xs)), int(max(ys) - min(ys))))

    def paintEvent(self, _e):
        p = QPainter(self)
        now = time.time()
        mode = self.mode
        surf = self.surface

        arms, legs, eye, dx, drop = "down", "stand", "open", 0, 0
        if self.walking:
            legs = "walkA" if (self.t // 5) % 2 == 0 else "walkB"
            dx = self.facing
        if mode == "working" and not self.walking:
            arms = "mid" if (self.t // 4) % 2 == 0 else "down"  # typing
        if mode == "happy":
            arms, eye = "up", "happy"
        if mode == "alert":
            eye = "wide"
            arms = "up" if (self.t // 8) % 2 == 0 else "mid"
        if mode == "sleep" or (self.sitting and mode == "idle" and surf == "floor"):
            legs, drop = "none", 2
        if mode == "sleep":
            eye = "closed"
        if eye == "open" and now < self.blink_until:
            eye = "closed"
        if self.drag or self.falling:
            arms, legs, eye = "up", "stand", "wide"

        fx, fy = self._feet_in_window()
        p.translate(fx, fy)
        p.rotate(ROT[surf])

        if surf == "floor" and not self.drag:
            shrink = max(0.35, 1 - self.jump / 80)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 56))
            p.drawEllipse(QPointF(0, 0), HALF * shrink, 3 * shrink)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        ox = -HALF
        oy = -TALL - int(self.jump)

        def px(x, y, color):
            p.fillRect(QRectF(ox + x * S, oy + (y + drop) * S, S, S), color)

        for (x, y) in body_cells(arms):
            px(x, y, ORANGE)
        for (x, y) in LEGS[legs]:
            px(x, y, ORANGE_DARK)
        for (x, y) in eyes(eye, dx):
            px(x, y, INK)

        if mode == "alert" and (self.t // 10) % 2 == 0:
            bx, by = ox + 14 * S + 2, oy - 2 * S
            p.fillRect(QRectF(bx, by, S, 3 * S), RED)
            p.fillRect(QRectF(bx, by + 4 * S, S, S), RED)

        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for q in self.particles:
            alpha = min(1.0, q["life"] / 15)
            if q["kind"] == "z":
                c = QColor(INK)
                c.setAlphaF(alpha * 0.8)
                p.setPen(c)
                f = QFont("monospace")
                f.setBold(True)
                f.setPixelSize(int(12 + (70 - q["life"]) / 8))
                p.setFont(f)
                p.drawText(QPointF(q["x"], q["y"]), "z")
            else:
                c = QColor(random.choice(["#ffd14d", "#D97757", "#ffffff"]))
                c.setAlphaF(alpha)
                x, y = int(q["x"]), int(q["y"])
                p.fillRect(QRectF(x - 1, y - 4, 3, 9), c)
                p.fillRect(QRectF(x - 4, y - 1, 9, 3), c)
        p.end()

    # ---------------------------------------------------------- mouse --
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            g = e.globalPosition()
            self.drag = {"rx": g.x(), "ry": g.y(), "moved": False}

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        g = e.globalPosition()
        if abs(g.x() - self.drag["rx"]) + abs(g.y() - self.drag["ry"]) > 4:
            self.drag["moved"] = True
        if self.drag["moved"]:
            # hold Clawd by the top of its head
            self.surface = "air"
            self.walking = self.sitting = self.falling = False
            self.jump = self.vy_jump = 0
            self.px, self.py = g.x(), g.y() + TALL - S

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.drag:
            return
        moved = self.drag["moved"]
        self.drag = None
        self._wake()
        if moved:
            L, T, R, B = self._bounds()
            cy = self.py - TALL / 2
            if self.px - L < 60:
                self.surface, self.py = "left", cy
                self._snap()
            elif R - self.px < 60:
                self.surface, self.py = "right", cy
                self._snap()
            elif self.py - TALL - T < 50:
                self.surface = "ceiling"
                self._snap()
            else:
                self.falling = True
                self.vy = 0
            self.next_think = time.time() + random.uniform(1, 3)
        else:
            self._hop(10)
            if self.perms:
                self._show_current_perm()
            elif self.ask_proc:
                self.message("still on it...", self.ask_question, timeout=4)
            elif self.askbox.isVisible():
                self.askbox.hide()
            else:
                if self.bubble_kind in ("msg", "activity"):
                    self.hide_bubble()
                cwd = self._ask_dir()
                followup = bool(self.ask_sid and cwd == self.ask_cwd
                                and time.time() - self.ask_time < FOLLOWUP_WINDOW)
                self.askbox.open(self._short_dir(cwd), followup)
                self._place_near(self.askbox)

    # ----------------------------------------------------------- asking --
    def _ask_dir(self):
        """Ask in the project you last used Claude in (or your home folder)."""
        if self.last_cwd and os.path.isdir(self.last_cwd):
            return self.last_cwd
        return os.path.expanduser("~")

    @staticmethod
    def _short_dir(path):
        home = os.path.expanduser("~")
        return "~" if path == home else os.path.basename(path.rstrip("/")) or path

    def ask(self, question):
        claude = find_claude()
        if not claude:
            self.message("can't find claude", "is Claude Code installed and on your PATH?", timeout=8)
            return
        cwd = self._ask_dir()
        cmd = [claude, "-p", question, "--output-format", "json", "--append-system-prompt", ASK_PROMPT]
        if self.ask_sid and cwd == self.ask_cwd and time.time() - self.ask_time < FOLLOWUP_WINDOW:
            cmd += ["--resume", self.ask_sid]
        env = dict(os.environ, CLAWDPET_ASK="1", CLAWDPET_PORT=str(PORT))
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except OSError as err:
            self.message("couldn't start claude", str(err), timeout=8)
            return
        self.ask_proc, self.ask_question, self.ask_cwd = proc, question, cwd
        self.sessions["__ask__"] = time.time()
        self.mode = "working"
        self.show_bubble("activity", f"{self._short_dir(cwd)}: thinking...", code=question, timeout=6)

        def wait():
            try:
                out, err = proc.communicate(timeout=ASK_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                err = "took too long, gave up"
            self.bridge.answer.emit({"proc": proc, "out": out, "err": err, "code": proc.returncode})

        threading.Thread(target=wait, daemon=True).start()

    def stop_asking(self):
        if self.ask_proc:
            self.ask_proc.terminate()

    def _on_answer(self, r):
        if r["proc"] is not self.ask_proc:
            return
        self.ask_proc = None
        self.sessions.pop("__ask__", None)
        if self.bubble_kind == "activity":
            self.hide_bubble()
        text, failed = "", True
        try:
            data = json.loads(r["out"] or "{}")
            text = (data.get("result") or "").strip()
            failed = bool(data.get("is_error")) or not text
            if data.get("session_id"):
                self.ask_sid = data["session_id"]
                self.ask_time = time.time()
        except ValueError:
            pass
        if failed:
            why = text or (r["err"] or "").strip().splitlines()[-1:] or ["no answer"]
            why = why if isinstance(why, str) else why[0]
            if r["code"] in (-15, 143):
                why = "stopped"
            self.mode = "idle"
            self.message("hmm, that didn't work", why[:300], timeout=10)
            return
        if len(text) > 600:
            text = text[:597] + "..."
        if text.lower().startswith("done"):
            rest = text[4:].lstrip(" .!:-–—").strip()
            self.mode = "happy"
            self.mode_until = time.time() + 3
            self._hop(11)
            self._sparkle(14)
            self._sound("done")
            self.message("done!", rest, timeout=10)
        else:
            self.mode = "idle"
            self._hop(8)
            self.message("claude says", text, timeout=min(60, 8 + len(text) / 15))

    def contextMenuEvent(self, e):
        m = QMenu()

        def item(label, cb, check=None):
            a = m.addAction(label)
            if check is not None:
                a.setCheckable(True)
                a.setChecked(check)
            a.triggered.connect(lambda *_: cb())

        def toggle(attr):
            setattr(self, attr, not getattr(self, attr))

        def climb():
            self._wake()
            L, T, R, B = self._bounds()
            self._go_end("min" if self.px - L < R - self.px else "max")

        def come_down():
            self._wake()
            self._let_go()

        def nap():
            if self.mode == "sleep":
                self._wake()
            else:
                self.mode = "sleep"

        item("Show activity", lambda: toggle("show_activity"), self.show_activity)
        item("Sounds", lambda: toggle("sounds_on"), self.sounds_on)
        if self.surface == "floor":
            item("Go climb!", climb)
        else:
            item("Come down", come_down)
        item("Wake up" if self.mode == "sleep" else "Take a nap", nap)
        item("Hide bubble", self.hide_bubble)
        if self.ask_proc:
            item("Stop asking", self.stop_asking)
        elif self.ask_sid:
            item("Start a new chat", lambda: setattr(self, "ask_sid", None))
        item("Close with Claude", lambda: toggle("autoclose"), self.autoclose)
        m.addSeparator()
        item("Quit", QApplication.instance().quit)
        m.exec(e.globalPos())


ASK_CSS = """
QLineEdit {
  border: 2px solid #141413; border-radius: 6px; padding: 4px 6px;
  background: #ffffff; color: #141413; font-size: 10pt;
}
#hint { color: #8a877c; font-size: 8pt; }
"""

BUBBLE_CSS = """
#bubble { background-color: #faf9f5; border: 2px solid BORDER; border-radius: 10px; }
QLabel { color: #141413; background: transparent; }
#title { font-weight: bold; font-family: "Menlo", "DejaVu Sans Mono", monospace; font-size: 10pt; }
#body { font-size: 10pt; }
#code {
  font-family: "Menlo", "DejaVu Sans Mono", monospace; font-size: 9pt;
  background-color: #efece3; border-radius: 4px; padding: 4px 6px;
}
QPushButton {
  border-radius: 6px; padding: 3px 12px; border: 2px solid #141413;
  font-weight: bold; color: #141413; background-color: #ffffff;
}
QPushButton#allow { background-color: #D97757; color: #ffffff; }
QPushButton#allow:hover { background-color: #c4643f; }
QPushButton#deny:hover { background-color: #f3d6d0; }
QPushButton#ghost { background-color: transparent; color: #6b6a63; border-color: #b9b6ab; }
"""


# --------------------------------------------------------------- server ----
def make_handler(bridge):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _client_gone(self):
            try:
                r, _, _ = select.select([self.connection], [], [], 0)
                if r:
                    return self.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True
            return False

        def do_GET(self):
            if self.path == "/ping":
                self._send(200, b'{"ok": true}')
            elif self.path == "/hello":  # the app was opened again: say hi
                bridge.debug.emit({"hello": True})
                self._send(200, b'{"ok": true}')
            else:
                self._send(404)

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, OSError):
                self._send(400)
                return

            data["_ask"] = self.headers.get("X-Clawdpet-Ask") == "1"
            if self.path == "/hook/PermissionRequest":
                self._permission(data)
            elif self.path.startswith("/hook/"):
                bridge.event.emit(self.path[len("/hook/"):], data)
                self._send(200)
            elif self.path == "/debug":  # testing: {"surface": "left", "hold": 30}
                bridge.debug.emit(data)
                self._send(200, b'{"ok": true}')
            else:
                self._send(404)

        def _permission(self, data):
            tool = data.get("tool_name", "")
            if tool in QUESTION_TOOLS:  # questions/plans: just point at the terminal
                bridge.event.emit("AttentionTool", data)
                self._send(200)
                return
            p = Pending({
                "session_id": data.get("session_id"), "cwd": data.get("cwd"),
                "tool_name": tool, "summary": summarize(data.get("tool_input")), "_ask": data["_ask"],
            })
            bridge.perm.emit(p)
            deadline = time.time() + PERM_TIMEOUT
            while not p.done.wait(0.4):
                if time.time() > deadline or self._client_gone():
                    bridge.cancel.emit(p)
                    break
            if p.decision == "allow":
                decision = {"behavior": "allow"}
            elif p.decision == "deny":
                decision = {"behavior": "deny", "message": "The user denied this via ClawdPet."}
            else:
                decision = None  # empty reply: Claude Code shows its normal prompt
            body = b"" if decision is None else json.dumps({"hookSpecificOutput": {
                "hookEventName": "PermissionRequest", "decision": decision}}).encode()
            try:
                self._send(200, body)
            except OSError:
                pass

    return Handler


def hide_dock_icon():
    if not IS_MAC:
        return
    try:
        from AppKit import NSApplication  # from pyobjc
        NSApplication.sharedApplication().setActivationPolicy_(1)  # accessory
    except Exception:
        pass


def main():
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), None)
    except OSError:
        # already running? then just wave
        import urllib.request
        try:
            if "--with-claude" not in sys.argv:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/hello", timeout=1).read()
            print("clawdpet: already running")
            sys.exit(0)
        except OSError:
            print(f"clawdpet: something else is using port {PORT}", file=sys.stderr)
            sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("ClawdPet")
    app.setQuitOnLastWindowClosed(False)
    if os.path.exists(ICON):
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(ICON))
    hide_dock_icon()

    bridge = Bridge()
    pet = ClawdPet(bridge)  # noqa: F841 (keep a reference)
    server.RequestHandlerClass = make_handler(bridge)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"clawdpet: listening on 127.0.0.1:{PORT}", flush=True)

    # let Ctrl+C in the terminal quit
    import signal
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    keepalive = QTimer()
    keepalive.timeout.connect(lambda: None)
    keepalive.start(300)

    code = app.exec()
    server.shutdown()
    sys.exit(code)


if __name__ == "__main__":
    main()
