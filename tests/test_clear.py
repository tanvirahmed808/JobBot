"""The "Clear queue" button and "Put back". Throw-away data, page served here."""
import os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_clear_")
import app as web
from bot import config, runner
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

PORT = 8791
c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"})
c.get("/api/state"); db.set_setting("setup_done", True)
add = lambda n, place="Germany": db.add_job(f"https://www.linkedin.com/jobs/view/{n}/", "linkedin", f"Job {n}", "X", place)
st = lambda i: tuple(db.q("SELECT status, note FROM jobs WHERE id=?", (i,))[0].values())
a, b, sent, need, skip = add(1), add(2, "USA"), add(3), add(4), add(5)
db.set_job(b, note="approved by you"); db.set_job(sent, status="applied", note="x"); db.set_job(need, status="needs_you", note="captcha"); db.set_job(skip, status="skipped", note="set by you")
was = st(a), st(b)

r = c.post("/api/queue/clear", json={}).get_json()
check("all waiting jobs go to Skipped", r["n"] == 2 and st(a)[0] == st(b)[0] == "skipped", r)
check("cleared jobs are not counted anywhere", c.get("/api/state").get_json()["counts"] == {"applied": 1, "needs_you": 1, "skipped": 1}, c.get("/api/state").get_json()["counts"])
check("no other job is touched", (st(sent), st(need), st(skip)) == (("applied", "x"), ("needs_you", "captcha"), ("skipped", "set by you")))
check("the bot has nothing to do", runner._next_job(dict(config.get("run"), linkedin_enabled=True), "all", config.get("search")) is None)
check("a cleared job is not found again as new", not add(1) and st(a)[0] == "skipped")
check("clearing an empty queue keeps what can be put back", c.post("/api/queue/clear", json={}).get_json()["n"] == 0 and c.get("/api/state").get_json()["queue_cleared"] == 2)
db.set_job(a, status="applied", note="set by you")
r = c.post("/api/queue/restore", json={}).get_json()
check("put back: with the old note, but not a job you marked since", r["n"] == 1 and st(b) == was[1] and st(a)[0] == "applied", (r, st(a), st(b)))
check("nothing to put back twice", c.post("/api/queue/restore", json={}).get_json()["n"] == 0 and st(skip)[0] == "skipped")
check("not without a login", web.app.test_client().post("/api/queue/clear", json={}).status_code in (302, 401, 403) and st(b)[0] == "new")

# ---- need you / failed / skipped: off the Dashboard, not gone ----
state = lambda: c.get("/api/state").get_json()
rows = lambda s: [j["id"] for j in c.get("/api/jobs?status=" + s).get_json()]
fail = add(6); db.set_job(fail, status="failed", note="error")
for k in ("needs_you", "failed", "skipped"):
    check(f"clear {k}", c.post("/api/jobs/hide", json={"status": k}).get_json()["n"] == 1)
s = state()
check("their numbers are gone, applied and the queue stay", not any(s["counts"].get(k) for k in ("needs_you", "failed", "skipped")) and s["counts"]["applied"] == 2 and s["counts"]["new"] == 1, s["counts"])
check("no reasons, no country numbers for them", not s["need_groups"] and not any(x["needs_you"] for x in s["by_country"]))
check("status and note are kept", (st(need), st(fail), st(skip)) == (("needs_you", "captcha"), ("failed", "error"), ("skipped", "set by you")))
check("the Jobs tab: gone from their list, found under Cleared", rows("failed") == [] and sorted(rows("hidden")) == sorted([need, fail, skip]) and len(rows("")) == 6)
c.post("/api/jobs/requeue", json={"status": "failed"})
check("Re-queue failed leaves the cleared ones alone", st(fail)[0] == "failed")
check("applied and waiting jobs cannot be hidden this way", c.post("/api/jobs/hide", json={"status": "applied"}).status_code == 400 and c.post("/api/jobs/hide", json={"status": "new"}).status_code == 400)
db.set_job(fail, status="new", note="set by you"); db.set_job(fail, status="failed", note="again")
check("a new result is shown again", state()["counts"].get("failed") == 1)
check("show again", c.post("/api/jobs/hide", json={"status": "needs_you", "back": True}).get_json()["n"] == 1 and rows("needs_you") == [need])

srv = make_server("127.0.0.1", PORT, web.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as p:
    br = p.chromium.launch(); pg = br.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"http://127.0.0.1:{PORT}/login")
    pg.evaluate("fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:'ann@example.com',password:'ann-password-1'})})")
    pg.wait_for_timeout(700); pg.goto(f"http://127.0.0.1:{PORT}/")
    pg.once("dialog", lambda d: d.accept()); pg.locator("#queueRow button", has_text="Clear need you (1)").click()
    shown = pg.locator("#queueRow button", has_text="Show need you again (1)"); shown.wait_for(timeout=8000); shown.click()
    pg.locator("#queueRow button", has_text="Clear need you (1)").wait_for(timeout=8000)
    check("the page clears and shows need you", st(need)[0] == "needs_you")
    btn = pg.locator("#queueRow button", has_text="Clear queue (1)"); btn.wait_for(timeout=8000)
    pg.once("dialog", lambda d: d.dismiss()); btn.click(); pg.wait_for_timeout(600)
    check("Cancel in the question: nothing happens", st(b)[0] == "new")
    pg.once("dialog", lambda d: d.accept()); btn.click()
    back = pg.locator("#queueRow button", has_text="Put 1 cleared job(s) back"); back.wait_for(timeout=8000)
    check("the button clears, and offers to put back", st(b)[0] == "skipped" and btn.count() == 0)
    back.click(); btn.wait_for(timeout=8000)
    check("the page puts them back", st(b)[0] == "new" and not errors, errors)
    br.close()
srv.shutdown()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
