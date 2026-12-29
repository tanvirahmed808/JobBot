"""The bot's browser window inside the site (server mode): the picture, clicks and keys on it, and that one user can
never look into or steer another user's window. Also: several users' bots side by side. Throw-away data folder."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_view_")
import app as web
from bot import config, runner, viewer, forms
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)
def until(f, sec=15):
    end = time.time() + sec
    while time.time() < end:
        if f(): return True
        time.sleep(0.1)
    return False

a, b = web.app.test_client(), web.app.test_client()
a.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"})
b.post("/api/signup", json={"email": "ben@example.com", "name": "Ben B", "password": "ben-password-1"})

# ---- several bots side by side: each user's Start, Stop and state are their own ----
ran = {}
def fake_main(user_id):
    db.use_user(user_id); ran[user_id] = "running"
    runner.stop_event.wait(20)                       # this user's own Stop
    ran[user_id] = "stopped"; runner.state.update(running=False, status="stopped", user_id=None)
real_main, runner._main = runner._main, fake_main
for c_ in (a, b):
    c_.get("/api/state"); db.set_setting("setup_done", True)
check("two users start their bots at the same time", a.post("/api/start", json={}).get_json()["ok"] and b.post("/api/start", json={}).get_json()["ok"]
      and until(lambda: ran == {1: "running", 2: "running"}) and sorted(runner.running_bots()) == [1, 2])
check("each sees the own bot running", a.get("/api/state").get_json()["running"] and b.get("/api/state").get_json()["running"])
check("the same user cannot start a second one", a.post("/api/start", json={}).status_code == 400)
a.post("/api/stop")
check("Stop of one user stops only that user's bot", until(lambda: ran[1] == "stopped") and ran[2] == "running"
      and not a.get("/api/state").get_json()["running"] and b.get("/api/state").get_json()["running"], ran)
a.get("/api/state"); forms.CODE.of(2).update(want="Acme"); 
check("a security code typed by one user never reaches another user's bot", a.post("/api/code", json={"code": "123456"}).status_code == 409
      and b.post("/api/code", json={"code": "654321"}).get_json()["ok"] and forms.CODE.of(2)["value"] == "654321" and forms.CODE.of(1)["value"] == "")
forms.CODE.of(2).update(want="", value="")
old_max, runner.MAX_BOTS = runner.MAX_BOTS, 1
r = a.post("/api/start", json={})
check("the machine is full: a clear message, nothing started", r.status_code == 409 and "busy" in r.get_json()["error"] and ran[1] == "stopped", r.get_json())
runner.MAX_BOTS = old_max
b.post("/api/stop"); until(lambda: ran[2] == "stopped")
runner._main = real_main

# ---- the window inside the site ----
check("off unless the admin switches it on", runner.remote_view() is False and a.get("/api/state").get_json()["remote_view"] is False
      and a.get("/api/view/frame").headers.get("X-View") == "off")
check("only the admin can switch it on", b.post("/api/admin/server", json={"remote_view": True}).status_code == 403
      and a.post("/api/admin/server", json={"signup_open": True, "remote_view": True}).get_json()["ok"] and runner.remote_view() is True
      and b.get("/api/state").get_json()["remote_view"] is True)

PAGE = """<body style="margin:0"><button id="go" style="position:absolute;left:200px;top:100px;width:200px;height:60px" onclick="document.title='clicked'">Go</button>
<input id="box" style="position:absolute;left:200px;top:300px;width:300px;height:40px"><div style="height:3000px"></div></body>"""
db.use_user(1); config.ensure_defaults()
with sync_playwright() as pw:
    ctx = runner._launch(pw, dict(config.get("run"), headless=True, browser_channel="chromium"))
    port = runner.state.of(1)["debug_port"]
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_content(PAGE)
    check("the bot's window listens on a port of this machine and has the fixed page size", bool(port) and page.viewport_size == {"width": 1280, "height": 800}, (port, page.viewport_size))
    runner.state.of(1).update(running=True, user_id=1)
    pump = lambda sec: page.wait_for_timeout(int(sec * 1000))
    def wait(f, sec=20):
        end = time.time() + sec
        while time.time() < end:
            if f(): return True
            pump(0.15)
        return False
    got = {}
    def frame(): got["r"] = a.get("/api/view/frame"); return got["r"].status_code == 200
    check("the owner gets a picture of the window", wait(frame) and got["r"].data[:3] == b"\xff\xd8\xff" and got["r"].mimetype == "image/jpeg"
          and "no-store" in got["r"].headers.get("Cache-Control", ""), (got["r"].status_code, got["r"].headers.get("X-View")))
    check("the tabs are listed", wait(lambda: len(a.get("/api/view/tabs").get_json()["tabs"]) == 1))
    click = lambda x, y: a.post("/api/view/input", json={"events": [{"t": "move", "x": x, "y": y}, {"t": "down", "b": 0, "x": x, "y": y}, {"t": "up", "b": 0, "x": x, "y": y}]})
    click(300 / 1280, 130 / 800)
    check("a click on the picture lands on the same spot of the page", wait(lambda: page.title() == "clicked"), page.title())
    click(350 / 1280, 320 / 800)
    a.post("/api/view/input", json={"events": [{"t": "key", "key": k, "mods": 0} for k in "Hi 5!"] + [{"t": "key", "key": "Backspace", "mods": 0}, {"t": "text", "text": " pasted"}]})
    check("typing, Backspace and pasting reach the field", wait(lambda: page.input_value("#box") == "Hi 5 pasted"), page.input_value("#box"))
    a.post("/api/view/input", json={"events": [{"t": "wheel", "x": 0.5, "y": 0.5, "dy": 600}]})
    check("the wheel scrolls the page", wait(lambda: page.evaluate("scrollY") > 100), page.evaluate("scrollY"))
    r = a.post("/api/view/input", json={"events": [{"t": "down", "x": 5, "y": 0.1}, {"t": "key", "key": "F12"}, "junk", {"t": "evil"}, {"t": "text", "text": ""}]})
    check("malformed input is dropped", r.get_json()["ok"] and viewer.clean([{"t": "down", "x": 5, "y": 0.1}, {"t": "key", "key": "F12"}, "junk", {"t": "evil"}]) == [])
    # another user: no picture, no input, no tabs of this window
    v1 = viewer._viewers.get(1)
    check("another user gets no picture, no tab list and cannot click in this window",
          b.get("/api/view/frame").status_code == 204 and b.get("/api/view/tabs").get_json()["tabs"] == []
          and b.post("/api/view/input", json={"events": [{"t": "text", "text": "x"}]}).status_code == 409 and v1 is not None and v1.todo.empty() and 2 not in viewer._viewers)
    check("nobody logged in gets nothing", web.app.test_client().get("/api/view/frame").status_code == 401)
    tab2 = ctx.new_page(); tab2.set_content("<title>Second</title><body>two</body>")
    check("a new tab shows up and can be chosen", wait(lambda: [t["title"] for t in a.get("/api/view/tabs").get_json()["tabs"]] == ["clicked", "Second"])
          and a.post("/api/view/input", json={"pick": 0, "events": []}).get_json()["ok"] and v1.pick == 0)
    import json as _j
    logged = str(db.q("SELECT msg FROM log")) + "".join(open(os.path.join(dp, f), errors="ignore").read() for dp, _, fs in os.walk(db.DATA) for f in fs if f.endswith((".json", ".key")))
    check("what was typed is nowhere in the log or the settings", "Hi 5" not in logged and "pasted" not in logged)
    runner.state.of(1).update(running=False, user_id=None)
    check("bot stopped: the picture is off for the owner too", a.get("/api/view/frame").status_code == 204)
    viewer.close(1); pump(0.8)
    check("the bot's window is still open after the viewer left", not page.is_closed() and page.title() == "clicked")
    ctx.close()

print("VIEW AND SEVERAL BOTS CORRECT" if not bad else "FAILED: " + "; ".join(bad))
sys.stdout.flush(); os._exit(1 if bad else 0)
