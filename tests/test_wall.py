"""A login that asks for the e-mail alone is a login, no button is pressed again and again, and a site that wants a login is not
opened once more for its next job. Throw-away data, pages made here."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_wall_")
import app as web
from bot import ats, config, runner
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"}); c.get("/api/state")
cv = os.path.join(db.user_dir(), "cv.pdf"); open(cv, "wb").write(b"%PDF-1.4 t")
db.set_setting("profile", dict(config.get("profile"), first_name="Ann", last_name="Example", email="ann@example.com", phone="+491701234567", cv_path=cv))
RUN = dict(config.get("run"), dry_run=False, page_retries=1, make_accounts=False, auto_answer=False, captcha_wait_minutes=0, tailor_cv=False)
MAKE = dict(RUN, make_accounts=True)

COUNT = "<script>document.addEventListener('click', e => { if (e.target.closest('button')) fetch('/pressed'); });</script>"
LOGIN = COUNT + """<h1>Sign in</h1><form onsubmit="return false"><label>Email <input type=email name=email></label><button>Continue</button></form><a href="#">Create an account</a>"""
LOOP = COUNT + """<h1>Apply for this job</h1><form onsubmit="return false"><label>First name* <input required></label><label>Email* <input type=email required></label><label>CV <input type=file></label><button>Next</button></form>"""
SHORT = COUNT + """<h1>Apply now: leave your e-mail</h1><form onsubmit="return false"><label>Email* <input type=email required></label><button>Submit application</button></form>"""
GOOD = """<form onsubmit="document.body.innerHTML='<h1>Thank you for your application</h1>';return false"><label>First name* <input required></label><label>Email* <input type=email required></label><label>CV* <input type=file required></label><button>Submit application</button></form>"""
pages, pressed, opened = {"login.bcg.example": LOGIN, "loop.example": LOOP, "good.example": GOOD, "short.example": SHORT}, [], []

with sync_playwright() as p:
    br = p.chromium.launch(); ctx = br.new_context()
    def serve(r):
        u = r.request.url
        if u.endswith("/pressed"): pressed.append(u); return r.fulfill(status=200, body="")
        if r.request.resource_type == "document": opened.append(u)
        r.fulfill(status=200, content_type="text/html", body=pages.get(db.host(u), "<p>nothing</p>"))
    ctx.route("**/*", serve)
    n = [0]
    def go(host_, run=RUN, note=None, source="portal:X"):
        n[0] += 1; pressed.clear(); opened.clear()
        i = db.add_job(f"https://{host_}/jobs/{n[0]}", source, f"Engineer number {n[0]}", f"Firm {n[0]}", "Germany")
        if note: db.set_job(i, note=note)
        pg = ctx.new_page(); res = runner._apply_one(pg, db.q("SELECT * FROM jobs WHERE id=?", (i,))[0], run)
        j = db.q("SELECT status, note FROM jobs WHERE id=?", (i,))[0]
        boxes = pg.evaluate("() => [...document.querySelectorAll('input[type=email]')].map(e => e.value)"); pg.close()
        return i, res, j["status"], j["note"], len(pressed), len(opened), boxes

    a = go("login.bcg.example")
    check("'Sign in - Email - Continue' is a login: nothing typed, nothing pressed", a[1] == "needs_you" and web.need_kind(a[3]) == "account" and a[4] == 0 and a[6] == [""], a)
    b = go("login.bcg.example")
    check("the next job of that site is not opened: on your list, no second tab", b[1] == "closed" and b[2] == "needs_you" and b[5] == 0 and web.need_kind(b[3]) == "account" and f"#{a[0]}" in b[3], b)
    check("... and without a long pause", runner.pause_after(b[1], b[2], "linkedin_external", RUN) <= 1)
    r = go("login.bcg.example", note="set by you")
    check("your own retry is always opened", r[5] == 1, r)
    m = go("login.bcg.example", run=MAKE)
    check("'Make accounts for me' switched on: the site is tried again, and the button is pressed twice at most", m[5] >= 1 and 1 <= m[4] <= 2 and "after your e-mail" in m[3], m)
    m2 = go("login.bcg.example", run=MAKE)
    check("... and not once more for its next job", m2[1] == "closed" and m2[5] == 0 and web.need_kind(m2[3]) == "account", m2)
    db.set_job(m[0], status="applied", note="x")
    check("after an application went through there, the site is open again", db.wall("https://login.bcg.example/x", 0, True) is None)

    l = go("loop.example")
    check("a form that does not go on: its button is pressed twice, not eleven times", l[2] == "needs_you" and l[4] == 2 and "stuck on the same page" in l[3], l)
    check("... that says nothing about other jobs of the site", db.wall("https://loop.example/x", 0) is None)
    g = go("good.example")
    check("a normal form is sent as before", g[2] == "applied", g)
    s = go("short.example")
    check("a real form that only asks for an e-mail is no login", s[4] >= 1, s)
    db.set_job(l[0], note="the site shows a robot check (captcha) before it shows the job - open the link yourself - company site: https://robot.example/1")
    x = go("robot.example")
    check("the same for a robot check", x[1] == "closed" and x[5] == 0, x)
    db.x("UPDATE jobs SET updated=updated-90000"); y = db.wall("https://robot.example/2", 0)
    check("after a day the site is looked at again", y is None, y)
    br.close()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
