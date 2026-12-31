"""Cancel a question: not asked again, its job is taken off the list, and "Ask again" takes that back. Throw-away data."""
import os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_cancel_")
from bot import config, runner
import app as web
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

PORT = 8795
c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann Example", "password": "ann-password-1"}); c.get("/api/state")
db.set_setting("setup_done", True)
cv = os.path.join(db.user_dir(), "cv.pdf"); open(cv, "wb").write(b"%PDF-1.4 test")
db.set_setting("profile", dict(config.get("profile"), first_name="Ann", last_name="Example", email="ann@example.com", phone="+491701234567", cv_path=cv))
RUN = dict(config.get("run"), dry_run=False, auto_answer=False, captcha_wait_minutes=0, make_accounts=False); db.set_setting("run", RUN)
form = lambda extra: ("<!doctype html><title>Job</title><body><h1>Apply</h1><form onsubmit='window.SENT=1;return false'><label>CV* <input type=file required></label>" + extra +
    "<label>First name* <input id=fn required></label><label>Last name* <input required></label><label>Email* <input id=em type=email required></label><button type=submit>Submit Application</button></form></body>")
Q1, Q2 = "What is your favourite animal and why?", "Which song do you sing in the morning?"
box = lambda q: f"<label>{q}* <input class=qq required></label>"
pages = {"1": form(box(Q1) + box(Q2)), "2": form(box(Q2)), "3": form(box(Q1))}
st = lambda i: tuple(db.q("SELECT status, hidden, note FROM jobs WHERE id=?", (i,))[0].values())
qs = lambda: {q["text"].rstrip("* "): q for q in c.get("/api/questions").get_json()}
cancel = lambda q, **k: c.post(f"/api/questions/{q['id']}/cancel", json=k).get_json()
state = lambda: c.get("/api/state").get_json()

with sync_playwright() as p:
    br = p.chromium.launch(); ctx = br.new_context()
    ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html", body=pages.get(r.request.url.rsplit("/", 1)[-1], "<p>nothing</p>")))
    def go(n):
        i = db.add_job(f"https://jobs{n}.example.com/{n}", "manual", f"Dev {n}", f"Firm {n}", "Germany")
        i = db.q("SELECT id FROM jobs WHERE url LIKE ?", (f"%/{n}",))[0]["id"]
        pg = ctx.new_page(); return pg, i, runner._apply_one(pg, db.q("SELECT * FROM jobs WHERE id=?", (i,))[0], RUN)
    _, j1, _ = go("1"); _, j2, _ = go("2")
    check("two jobs wait for two questions", st(j1)[0] == st(j2)[0] == "needs_answer" and state()["pending_questions"] == 2, (st(j1), st(j2)))

    r = cancel(qs()[Q1])
    check("cancel: the job that waits for it is off the list", r["jobs"] == 1 and st(j1)[:2] == ("skipped", 1), (r, st(j1)))
    check("the other question stays, another job waits for it", st(j2)[0] == "needs_answer" and state()["pending_questions"] == 1 and not qs()[Q2]["cancelled"])
    check("the cancelled job is counted nowhere", state()["counts"] == {"needs_answer": 1}, state()["counts"])

    pg, j3, res = go("3")
    check("the same question on another form is not asked again", res == "needs_you" and state()["pending_questions"] == 1 and web.need_kind(st(j3)[2]) == "cancelled", (res, st(j3)))
    check("... that form is filled, the field is empty, nothing is sent", pg.evaluate("() => [document.getElementById('fn').value, document.getElementById('em').value, document.querySelector('.qq').value, window.SENT || 0]") == ["Ann", "ann@example.com", "", 0])

    cancel(qs()[Q1], back=True)
    check("Ask again: question and job are back", state()["pending_questions"] == 2 and st(j1)[:2] == ("needs_answer", 0) and not qs()[Q1]["cancelled"], st(j1))
    r = c.post("/api/questions/cancel_all", json={}).get_json()
    check("Cancel all", r["n"] == 2 and state()["pending_questions"] == 0 and st(j1)[0] == st(j2)[0] == "skipped", (r, st(j1), st(j2)))
    c.post(f"/api/questions/{qs()[Q2]['id']}", json={"answer": "None"})
    check("a later answer counts again", not qs()[Q2]["cancelled"] and qs()[Q2]["answer"] == "None")
    check("an answered question cannot be cancelled away", cancel(qs()[Q2])["jobs"] == 0 and qs()[Q2]["answer"] == "None" and not qs()[Q2]["cancelled"])
    check("not without a login", web.app.test_client().post("/api/questions/cancel_all", json={}).status_code == 401)

    # ---- the page ----
    cancel(qs()[Q1], back=True)
    srv = make_server("127.0.0.1", PORT, web.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
    pg = br.new_context().new_page(); errors = []; pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"http://127.0.0.1:{PORT}/login")
    pg.evaluate("fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:'ann@example.com',password:'ann-password-1'})})")
    pg.wait_for_timeout(700); pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1200); pg.evaluate("show('questions')")
    b = pg.locator("#questions button", has_text="Cancel"); b.wait_for(timeout=8000); b.click()
    again = pg.locator("#questions button", has_text="Ask again"); again.wait_for(timeout=8000)
    check("the page cancels a question", state()["pending_questions"] == 0 and b.count() == 0)
    again.click(); b.wait_for(timeout=8000)
    check("the page asks it again", state()["pending_questions"] == 1 and not errors, errors)
    srv.shutdown(); br.close()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
