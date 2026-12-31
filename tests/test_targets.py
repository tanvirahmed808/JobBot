"""Start the bot on one target only (LinkedIn / one portal), and jobs going back into the queue by
themselves once their questions are answered. Throw-away data folder, no browser, nothing is sent."""
import os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import ats, config, db, forms, runner
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()

bad = []
def check(name, ok):
    if not ok:
        bad.append(name)

RUN = dict(config.get("run"))
portals = config.get("portals")
PERSONIO, INDEED = "portal:Web search: Personio jobs", "portal:Indeed (often blocks bots)"

# ---- targets ----
check("known targets", all(runner.target_ok(t, portals) for t in ("all", "linkedin", PERSONIO, INDEED)))
check("unknown targets", not any(runner.target_ok(t, portals) for t in ("", "portal:", "portal:Nope", "indeed", "manual")))
check("every saved portal has a login_url field", all("login_url" in p for p in portals))
check("Indeed and StepStone come with a login page", all(p["login_url"].startswith("https://") for p in portals if "Indeed" in p["name"] or "StepStone" in p["name"]))
check("portals that need no login have none", all(not p["login_url"] for p in portals if "Web search" in p["name"]))

# a portal list saved by the older version (no login_url) is upgraded; your own portals are not touched
mine = {"name": "My site", "enabled": True, "search_url": "https://jobs.example.com/?q={keyword}", "link_regex": "example", "max_links": 5}
db.set_setting("portals", [{k: v for k, v in p.items() if k != "login_url"} for p in portals] + [mine])
config.ensure_defaults()
up = {p["name"]: p for p in config.get("portals")}
check("upgrade adds the built-in login page", up["Indeed (often blocks bots)"]["login_url"] == "https://secure.indeed.com/auth")
check("upgrade leaves your own portal alone", up["My site"] == dict(mine, login_url=""))

li = db.add_job("https://www.linkedin.com/jobs/view/1/", "linkedin", "LI job")
pe = db.add_job("https://demo.jobs.personio.de/job/2", PERSONIO, "Personio job")
ind = db.add_job("https://de.indeed.com/viewjob?jk=3", INDEED, "Indeed job")
man = db.add_job("https://careers.example.com/4", "manual", "Pasted link")
nxt = lambda target, **over: (runner._next_job(dict(RUN, **over), target) or {}).get("id")
check("everything: LinkedIn first", nxt("all") == li)
check("everything with LinkedIn switched off: the other sites", nxt("all", linkedin_enabled=False) == pe)
check("target LinkedIn", nxt("linkedin") == li)
check("target LinkedIn works even if LinkedIn is off for the normal run", nxt("linkedin", linkedin_enabled=False) == li)
check("target Personio takes only Personio jobs", nxt(PERSONIO) == pe)
check("target Indeed takes only Indeed jobs", nxt(INDEED) == ind)
db.set_job(ind, status="skipped")
check("target with nothing left does not wander off to other sites", nxt(INDEED) is None)
check("daily limit still counts", nxt(PERSONIO, external_daily_limit=0) is None and nxt("linkedin", linkedin_daily_limit=0, linkedin_external=False) is None)

# ---- Easy Apply and company sites have a number per day each ----
db.x("UPDATE jobs SET status='skipped'")
ez = db.add_job("https://www.linkedin.com/jobs/view/11/", "linkedin", "Easy job"); db.x("UPDATE jobs SET badge='easy' WHERE id=?", (ez,))
co = db.add_job("https://www.linkedin.com/jobs/view/12/", "linkedin", "Company job"); db.x("UPDATE jobs SET badge='none' WHERE id=?", (co,))
nxt2 = lambda **over: nxt("linkedin", linkedin_external=True, own_model=False, **over)
check("both left: in the order they came", nxt2() == ez)
check("Easy Apply used up: the job on the company site goes on", nxt2(linkedin_daily_limit=0) == co)
check("company sites used up: Easy Apply goes on", nxt2(external_daily_limit=0) == ez)
check("both used up, or company sites switched off: nothing", nxt2(linkedin_daily_limit=0, external_daily_limit=0) is None and nxt("linkedin", linkedin_external=False, linkedin_daily_limit=0) is None)
check("no daily limit on company sites when it is switched off; Easy Apply keeps its own", nxt2(linkedin_daily_limit=0, external_daily_limit=0, limit_external=False) == co)
done = db.add_job("https://www.linkedin.com/jobs/view/13/", "linkedin_external", "Sent"); db.set_job(done, status="applied", applied_at=time.time())
check("one sent on a company site counts there, not for Easy Apply", nxt2(linkedin_daily_limit=1) == ez and nxt2(external_daily_limit=1) == ez and nxt2(linkedin_daily_limit=0, external_daily_limit=1) is None)
def limit(everything):
    def go(*a):
        e = runner.linkedin.DailyLimit(); e.everything = everything; raise e
    return go
real_apply = runner.linkedin.apply
row = lambda i: db.q("SELECT * FROM jobs WHERE id=?", (i,))[0]
runner.linkedin.apply = limit(False); runner._apply_one(None, dict(row(ez)), dict(RUN))
check("LinkedIn says stop: no Easy Apply today, company sites go on, the job stays", nxt2() == co and row(ez)["status"] == "new")
runner.linkedin.apply = limit(True); runner._apply_one(None, dict(row(ez)), dict(RUN))
check("LinkedIn opens nothing any more: left alone altogether", nxt2() is None)
runner.state["easy_limit_day"] = runner.state["linkedin_limit_day"] = None
seen = {}
def later(page, job, profile, skills, run, status):
    seen.update(run); raise runner.linkedin.NotToday()
runner.linkedin.apply = later
check("a job of the kind that is used up stays in the queue", runner._apply_one(None, dict(row(ez)), dict(RUN, linkedin_daily_limit=0)) == "later" and row(ez)["status"] == "new" and seen["_easy_full"] is True and seen["_ext_full"] is False)
runner.linkedin.apply = real_apply

# ---- the login wait ends when you say you are logged in (or when the bot is stopped) ----
class Page:
    def __init__(self): self.went = []
    def goto(self, url, **kw): self.went.append(url)
for release in (runner.continue_event, runner.stop_event):
    runner.stop_event.clear(); page = Page()
    threading.Timer(0.6, release.set).start()
    t0 = time.time()
    runner._wait_login(page, {"name": "Indeed", "login_url": "https://secure.indeed.com/auth"})
    check("login wait released", page.went == ["https://secure.indeed.com/auth"] and 0.4 < time.time() - t0 < 5 and runner.state["login_wait"] == "")
runner.stop_event.clear(); page = Page()
runner._wait_login(page, {"name": "Bad", "login_url": "javascript:alert(1)"})
check("a login page that is not a web address is never opened", page.went == [])

# ---- answers arrive -> the job goes back into the queue by itself ----
q1 = db.ask("Wie viele Jahre Erfahrung haben Sie mit Kubernetes?", "text", [], pe)
q2 = db.ask("In welchem Team möchten Sie arbeiten?", "select", ["Plattform", "Produkt"], pe)
db.set_job(pe, status="needs_answer", note="2 question(s) waiting")
st = lambda i: db.q("SELECT status FROM jobs WHERE id=?", (i,))[0]["status"]
db.answer_question(q1, "0")
check("one of two answers: still waiting", st(pe) == "needs_answer" and db.requeue_answered() == 0)
db.answer_question(q2, "Produkt")
check("all answers: back in the queue", st(pe) == "new")
db.set_job(pe, status="needs_answer", note="stuck: every question has an answer")
check("the bot's own check finds a job that was left waiting", db.requeue_answered() == 1 and st(pe) == "new")
db.set_job(man, status="needs_answer", note="no question linked")
check("a job without any linked question is not touched", db.requeue_answered() == 0 and st(man) == "needs_answer")

# a job that "needs you" is never retried by itself: its page was left open for you, you may have finished it by hand
for note in ("captcha was not solved in time", "your saved answer 'Vertrieb' is not one of the options of 'Team' here"):
    db.set_job(man, status="needs_you", note=note)
    db.link(man, q2)
    db.answer_question(q2, "Plattform")
    check("needs-you job is NOT retried when an answer changes", st(man) == "needs_you" and db.requeue_answered() == 0)

# you answer while the bot is still filling that form: the job goes straight back into the queue - once
real = ats.apply
def asks_again(*a, **k):
    raise forms.NeedAnswers([q1, q2])
ats.apply = asks_again
job = db.q("SELECT * FROM jobs WHERE id=?", (pe,))[0]
check("answered meanwhile -> back in the queue", runner._apply_one(None, job, RUN) is None and st(pe) == "new")
# ... but a form that keeps asking an answered question must not be retried forever
check("the second time in a row -> handed to you", runner._apply_one(None, job, RUN) == "needs_you" and st(pe) == "needs_you" and db.requeue_answered() == 0)
check("and it starts counting again after that", runner._apply_one(None, job, RUN) is None and st(pe) == "new")
q3 = db.ask("Gehaltsvorstellung?", "text", [], pe)
def asks_new(*a, **k):
    raise forms.NeedAnswers([q3])
ats.apply = asks_new
check("a new question -> waits for your answer", runner._apply_one(None, job, RUN) is None and st(pe) == "needs_answer")
ats.apply = asks_again
check("a question in between: 'in a row' starts again", runner._apply_one(None, job, RUN) is None and st(pe) == "new")
runner._again.clear()

# where an application went
def sent(note):
    return "applied", note
for src, url, note, site in (("linkedin_external", "https://www.linkedin.com/jobs/view/77/", "on acme.jobs.personio.de. uploaded cv", "acme.jobs.personio.de"),
                             ("manual", "https://www.careers.example.com/88", "uploaded cv", "careers.example.com")):
    j = db.add_job(url, src, "Where")
    ats.apply = lambda *a, _n=note, **k: sent(_n)
    from bot import linkedin
    real_li, linkedin.apply = linkedin.apply, ats.apply
    runner._apply_one(None, db.q("SELECT * FROM jobs WHERE id=?", (j,))[0], RUN)
    linkedin.apply = real_li
    check(f"site stored for {src}", db.q("SELECT site FROM jobs WHERE id=?", (j,))[0]["site"] == site)
ats.apply = real
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("TARGETS AND RE-QUEUE CORRECT")
