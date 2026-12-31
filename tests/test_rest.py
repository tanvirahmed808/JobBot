"""A field only the user can do (a file the bot does not have, a password, an unreadable list): the bot fills everything
else, sends nothing, leaves that tab open and goes on. Throw-away data, pages made here."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_rest_")
from bot import ats, config, forms, runner
import app as web
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann Example", "password": "ann-password-1"}); c.get("/api/state")
cv = os.path.join(db.user_dir(), "cv.pdf"); open(cv, "wb").write(b"%PDF-1.4 test")
P = dict(config.get("profile"), first_name="Ann", last_name="Example", email="ann@example.com", phone="+491701234567", cv_path=cv)
RUN = dict(config.get("run"), dry_run=False, auto_answer=False, captcha_wait_minutes=0, make_accounts=False)
db.set_setting("run", RUN); db.set_setting("profile", P)

HEAD = "<!doctype html><title>Job</title><body><h1>Apply</h1><form onsubmit='window.top.SENT=(window.top.SENT||0)+1;return false'>"
BASE = """<label>First name* <input id=fn name=first_name required></label><label>Last name* <input id=ln name=last_name required></label>
<label>Email* <input id=em type=email name=email required></label>"""
UP = "<div><label for=cv>CV*</label><input id=cv type=file required></div><div><label for=ot>Other*</label><input id=ot type=file required></div><div><label for=er>Employment reference*</label><input id=er type=file required></div>"
END = "<label>Phone* <input id=ph name=phone required></label><button type=submit>Submit Application</button></form></body>"
val = lambda pg: pg.evaluate("() => ['fn','ln','em','ph'].map(i => document.getElementById(i).value)")
n_files = lambda pg, i: pg.evaluate("i => document.getElementById(i).files.length", i)
full = lambda v: v[:3] == ["Ann", "Example", "ann@example.com"] and "1701234567" in v[3].replace(" ", "")

with sync_playwright() as p:
    br = p.chromium.launch(); ctx = br.new_context()
    pages = {"/files": HEAD + UP + BASE + END,                      # the uploads stand first: nothing was filled before
             "/pw": HEAD + BASE + "<label>Choose a password* <input id=pw type=password name=pw required></label>" + "<label>CV* <input id=cv type=file required></label>" + END,
             "/ask": HEAD + UP + BASE + "<label>What is your favourite animal and why?* <input id=qq required></label>" + END,
             "/fine": HEAD + "<label>CV* <input id=cv type=file required></label>" + BASE + END}
    ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html", body=pages.get("/" + r.request.url.rsplit("/", 1)[-1], "<p>nothing</p>")))
    def go(path):
        db.add_job(f"https://jobs.example.com{path}", "manual", "Dev", "X", "Germany")
        job = db.q("SELECT * FROM jobs WHERE url LIKE ?", ("%" + path,))[0]
        pg = ctx.new_page()
        try:
            return pg, job, ats.apply(pg, job, P, [], RUN, lambda t: None)
        except (forms.NeedsYou, forms.NeedAnswers) as e:
            return pg, job, e

    pg, job, e = go("/files")
    check("two files are missing: it is handed to you, with both named", isinstance(e, forms.NeedsYou) and "Other" in str(e) and "Employment reference" in str(e), e)
    check("... and everything else is filled", full(val(pg)), val(pg))
    check("... the CV is there, no other file was put in its place", (n_files(pg, "cv"), n_files(pg, "ot"), n_files(pg, "er")) == (1, 0, 0))
    check("... nothing was sent", not pg.evaluate("() => window.SENT"))
    check("... the reason stays 'A file is missing', and it is not tried a second time", web.need_kind(str(e)) == "upload" and not runner.may_try_again(str(e)))
    parked = []
    check("... its tab stays open and the bot goes on in another one", runner._park_job(ctx, pg, parked, job) is pg and runner._tidy(ctx, pg, parked, dict(RUN, stuck_keep_tab=True, stuck_tabs_max=8)) is not pg and not pg.is_closed() and full(val(pg)))
    parked_page = pg

    pg, _, e = go("/pw")
    check("a password: yours, the fields around it are filled", isinstance(e, forms.NeedsYou) and web.need_kind(str(e)) == "account" and full(val(pg)) and n_files(pg, "cv") == 1, (e, val(pg)))
    check("... the bot typed no password and sent nothing", pg.evaluate("() => document.getElementById('pw').value") == "" and not pg.evaluate("() => window.SENT"))

    pg, _, e = go("/ask")
    check("a form you finish yourself puts no question on the Dashboard", isinstance(e, forms.NeedsYou) and not db.q("SELECT 1 FROM questions WHERE text LIKE '%favourite animal%'") and full(val(pg)), e)
    check("... the unknown question is left empty, not guessed", pg.evaluate("() => document.getElementById('qq').value") == "")

    pg, _, e = go("/fine")
    check("a form without such a field is sent as before", pg.evaluate("() => window.SENT") == 1, e)
    br.close()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
