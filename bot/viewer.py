"""The bot's browser window shown inside the site.

On a server nobody sits in front of the bot's Chrome window, but its owner still has to use it: to log in to LinkedIn
or a job portal, and to tick a captcha. So the window is shown as a picture on the user's "Browser" tab, and the
clicks and keys made on that picture are passed on to the window.

What is typed is handed straight to the browser. It is never written to the log, the database or a file: the bot does
not know and does not keep anybody's password.

Each user's Chrome listens on an own port of this machine only (127.0.0.1); a second connection to that port is made
here, in a thread of its own, so the bot's work is not touched.
"""
import base64
import queue
import socket
import threading
import time

from . import db

IDLE_SEC = 40          # nobody looks at the picture any more: stop making it
FRAME_SEC = 0.3        # a new picture about three times a second
SIZE = (1280, 800)     # the bot's page size when its window is shown in the site
KEYS = {"Enter": 13, "Backspace": 8, "Tab": 9, "Escape": 27, "Delete": 46, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39,
        "ArrowDown": 40, "Home": 36, "End": 35, "PageUp": 33, "PageDown": 34, " ": 32}
BUTTONS = {0: "left", 1: "middle", 2: "right"}


def free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


class Viewer:
    def __init__(self, port):
        self.port, self.frame, self.tabs, self.pick, self.error = port, None, [], None, ""
        self.size, self.seen, self.alive, self.todo = SIZE, time.time(), True, queue.Queue()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def touch(self):
        self.seen = time.time()

    def close(self):
        self.alive = False

    # ---- runs in the viewer's own thread ----
    def _run(self):
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}", timeout=15000)
                ctx, shown, sess, named = browser.contexts[0], None, None, 0
                while self.alive and time.time() - self.seen < IDLE_SEC:
                    pages = [p for p in ctx.pages if not p.is_closed()]
                    if not pages:
                        time.sleep(0.3)
                        continue
                    if time.time() - named > 1.5:
                        named, tabs = time.time(), []
                        for i, p in enumerate(pages):
                            try:
                                title = p.title()[:80]
                            except Exception:
                                title = ""
                            tabs.append({"i": i, "title": title or p.url[:60], "url": p.url[:200]})
                        self.tabs = tabs
                    want = pages[self.pick] if self.pick is not None and 0 <= self.pick < len(pages) else pages[-1]
                    if want is not shown:
                        shown, sess = want, ctx.new_cdp_session(want)
                    try:
                        self._input(sess)
                        v = sess.send("Page.getLayoutMetrics").get("cssVisualViewport") or {}
                        if v.get("clientWidth") and v.get("clientHeight"):
                            self.size = (v["clientWidth"], v["clientHeight"])
                        shot = sess.send("Page.captureScreenshot", {"format": "jpeg", "quality": 55, "optimizeForSpeed": True})
                        self.frame = base64.b64decode(shot["data"])
                    except Exception as e:
                        if shown.is_closed() or "closed" in str(e).lower():
                            shown = sess = None
                            self.pick = None
                            continue
                        raise
                    time.sleep(FRAME_SEC)
        except Exception as e:
            self.error = str(e)[:200]
        finally:
            self.alive = False

    def _input(self, sess):
        """Hands on what was clicked and typed on the picture. Nothing of it is kept."""
        w, h = self.size
        for _ in range(200):
            try:
                e = self.todo.get_nowait()
            except queue.Empty:
                return
            t = e.get("t")
            if t in ("down", "up", "move"):
                kind = {"down": "mousePressed", "up": "mouseReleased", "move": "mouseMoved"}[t]
                sess.send("Input.dispatchMouseEvent", {"type": kind, "x": e["x"] * w, "y": e["y"] * h, "button": "none" if t == "move" else e["b"],
                                                       "buttons": 0 if t != "down" else 1, "clickCount": 0 if t == "move" else 1})
            elif t == "wheel":
                sess.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": e["x"] * w, "y": e["y"] * h, "deltaX": 0, "deltaY": e["dy"]})
            elif t == "text":
                sess.send("Input.insertText", {"text": e["text"]})
            elif t == "key":
                key, mods = e["key"], e["mods"]
                base = {"key": key, "modifiers": mods}
                if key in KEYS:
                    base.update(windowsVirtualKeyCode=KEYS[key], nativeVirtualKeyCode=KEYS[key], code="Space" if key == " " else key)
                if len(key) == 1 and not mods & 6:        # a letter, digit or sign (not together with Ctrl or Cmd)
                    sess.send("Input.dispatchKeyEvent", dict(base, type="keyDown", text=key))
                else:
                    if len(key) == 1:                     # Ctrl+A, Ctrl+C ...
                        base.update(windowsVirtualKeyCode=ord(key.upper()), code="Key" + key.upper())
                    sess.send("Input.dispatchKeyEvent", dict(base, type="rawKeyDown", **({"text": "\r"} if key == "Enter" else {})))
                sess.send("Input.dispatchKeyEvent", dict(base, type="keyUp"))


def clean(events):
    """Only well-formed clicks and keys get through to the browser."""
    out = []
    for e in (events or [])[:300]:
        if not isinstance(e, dict):
            continue
        t = e.get("t")
        try:
            if t in ("down", "up", "move", "wheel"):
                x, y = float(e.get("x")), float(e.get("y"))
                if not (0 <= x <= 1 and 0 <= y <= 1):
                    continue
                item = {"t": t, "x": x, "y": y}
                if t == "wheel":
                    item["dy"] = max(-2000.0, min(2000.0, float(e.get("dy") or 0)))
                else:
                    item["b"] = BUTTONS.get(int(e.get("b") or 0), "left")
                out.append(item)
            elif t == "text":
                text = str(e.get("text") or "")[:2000]
                if text:
                    out.append({"t": t, "text": text})
            elif t == "key":
                key = str(e.get("key") or "")
                if len(key) == 1 or key in KEYS:
                    out.append({"t": t, "key": key, "mods": int(e.get("mods") or 0) & 15})
        except (TypeError, ValueError):
            continue
    return out


_viewers = {}
_lock = threading.Lock()


def get(uid, port):
    """The viewer of this user's bot window; made when somebody looks, gone again when nobody does."""
    with _lock:
        v = _viewers.get(uid)
        if v and (not v.alive or v.port != port):
            v.close()
            v = None
        if not v and port:
            v = _viewers[uid] = Viewer(port)
        elif not port:
            _viewers.pop(uid, None)
        if v:
            v.touch()
        return v


def close(uid):
    with _lock:
        v = _viewers.pop(uid, None)
    if v:
        v.close()
