"""The add-ons: match with your skills, companies not to apply to, working hours, a cover letter per job, what came
back for an application and the follow-up list, e-mail to yourself. Every one of them does nothing until it is
switched on or filled in. Throw-away data folder; no mail is really sent (the mail server is a fake)."""
import os, re, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_data_")
import app as web
from bot import config, notify, runner, tailor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture
from pypdf import PdfReader

bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info) if info != "" else name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "alex.sample@example.com", "name": "Alex Sample", "password": "not-a-real-password"})
uid = db.get_user(email="alex.sample@example.com")["id"]
db.use_user(uid); config.ensure_defaults(); db.set_setting("setup_done", True)
db.set_setting("profile", fixture.PROFILE); db.set_setting("skills", fixture.SKILLS)
P, S, RUN = config.get("profile"), config.get("skills"), config.get("run")
post = lambda url, body: c.post(url, json=body)

# ---- nothing is on by itself ----
D = config.DEFAULT_RUN
check("all add-ons are off or empty by default, dry run stays on", D["min_match_percent"] == 0 and D["blocked_companies"] == "" and D["work_hours"] == ""
      and D["tailor_cover"] is False and D["cover_template"] == "" and D["notify_email"] is False and D["smtp_host"] == "" and D["dry_run"] is True)
class Page:
    def __init__(self, text): self.text = text
    def evaluate(self, js, arg=None): return self.text
JOB = "We look for a developer with C#, Angular, Kubernetes, Terraform, PostgreSQL, Docker and Python."
check("with the defaults a job is not looked at at all: the same profile", tailor.profile_for(Page(JOB), {"id": 1, "url": "https://x.example.com/j"}, P, RUN, S) is P)

# ---- match ----
pct, yours, others = tailor.match(JOB, S)
check("match: your skills against the others the job names", sorted(yours) == ["Angular", "C#"] and sorted(others) == ["Docker", "Kubernetes", "PostgreSQL", "Python", "Terraform"] and pct == 29, (pct, yours, others))
check("too few skills named: no number", tailor.match("You answer the phone. Excel is a plus.", S)[0] is None)
j1 = db.add_job("https://jobs.example.com/a", "portal:Local", "Dev", "Acme")
job = db.q("SELECT * FROM jobs WHERE id=?", (j1,))[0]
try:
    tailor.profile_for(Page(JOB), job, P, dict(RUN, min_match_percent=50), S); got = None
except tailor.NotForYou as e:
    got = str(e)
check("below your minimum: not applied to, and the reason says why", got and "29%" in got and "50%" in got and "Kubernetes" in got, got)
check("the match is stored with the job", db.q("SELECT score FROM jobs WHERE id=?", (j1,))[0]["score"] == 29)
check("at or above your minimum: goes on", tailor.profile_for(Page(JOB), job, P, dict(RUN, min_match_percent=29), S) is P)
j2 = db.add_job("https://jobs.example.com/mine", "manual", "", "")
check("a link you added yourself is never held back by the match",
      tailor.profile_for(Page(JOB), db.q("SELECT * FROM jobs WHERE id=?", (j2,))[0], P, dict(RUN, min_match_percent=90), S) is P)
check("no job text: not held back", tailor.profile_for(Page(""), job, P, dict(RUN, min_match_percent=90), S) is P)

# ---- companies not to apply to ----
B = {"blocked_companies": "Acme GmbH, Globex\nfoo"}
check("block list: by company name, whole words", tailor.blocked("ACME GmbH & Co. KG", "", B) == "acme gmbh" and tailor.blocked("Globex Corporation", "", B) == "globex"
      and tailor.blocked("Globexia AG", "", B) == "" and tailor.blocked("Food Inc", "", B) == "" and tailor.blocked("", "", B) == "")
check("block list: by the company's own site", tailor.blocked("", "https://globex.jobs.personio.de/job/1", B) == "globex" and tailor.blocked("", "https://notglobex.example.com/", B) == "")
check("empty list blocks nothing", tailor.blocked("Acme GmbH", "https://acme.example.com", {}) == "" and tailor.blocked("Acme", "", {"blocked_companies": " , "}) == "")
j3 = db.add_job("https://jobs.example.com/b", "portal:Local", "Dev", "Globex Corporation")
runner._apply_one(None, db.q("SELECT * FROM jobs WHERE id=?", (j3,))[0], dict(RUN, blocked_companies="globex"))
r = db.q("SELECT status, note FROM jobs WHERE id=?", (j3,))[0]
check("a job of a blocked company is skipped before anything is opened", r["status"] == "skipped" and "globex" in r["note"], r)

# ---- working hours ----
w = runner.working_now
check("hours: empty or unreadable = always", all(w({"work_hours": v}, h) for v in ("", None, "abc", "9", "25-99x") for h in (0, 12, 23)))
check("hours: 9-18", [w({"work_hours": "9-18"}, h) for h in (8, 9, 17, 18, 23)] == [False, True, True, False, False])
check("hours: over midnight 22-6", [w({"work_hours": "22 - 6"}, h) for h in (21, 22, 2, 5, 6, 12)] == [False, True, True, True, False, False])

# ---- a cover letter per job ----
LETTER = "Lahore, {date}\n\nDear team of {company},\n\nI apply for the position {position}. " + "I build software. " * 40 + "\n\nKind regards\n{name}"
jobc = {"id": 40, "source": "portal:Local", "title": "Senior .NET Developer (m/w/d) | Jobs at Demo GmbH", "company": "Demo GmbH"}
path = tailor.build_cover(jobc, P, LETTER)
text = " ".join((PdfReader(path).pages[0].extract_text() or "").split())
check("the letter is your text with the job filled in", "Dear team of Demo GmbH" in text and "position Senior .NET Developer (m/w/d)." in text and "Alex Sample" in text
      and time.strftime("%d.%m.%Y") in text and "{" not in text and "Jobs at" not in text, text[:300])
check("its file is named for the job, and is not taken for the job's CV", os.path.basename(path) == "Cover Letter - Alex Sample - Demo GmbH (40).pdf" and tailor.made_for(40) is None and 40 not in tailor.made_ids())
on = dict(RUN, tailor_cover=True, cover_template=LETTER)
p2 = tailor.profile_for(Page(JOB), jobc, P, on, S)
check("switched on: the form gets this letter, the CV stays the usual one", p2["cover_letter_path"] == path and p2["cv_path"] == P["cv_path"] and P["cover_letter_path"] == "files/Alex_Sample_Cover_Letter.pdf")
for name, j, tpl in [("company not known", dict(jobc, id=41, company=""), LETTER), ("a link you added: position not known", dict(jobc, id=42, source="manual"), LETTER),
                     ("unknown placeholder", dict(jobc, id=43), "Dear {recruiter}")]:
    p3 = tailor.profile_for(Page(JOB), j, P, dict(on, cover_template=tpl), S)
    check(f"cover letter, {name}: the usual letter, nothing made up", p3["cover_letter_path"] == P["cover_letter_path"], p3["cover_letter_path"])
check("switched on but no text: nothing happens", tailor.profile_for(Page(JOB), dict(jobc, id=44), P, dict(RUN, tailor_cover=True, cover_template="  "), S) is P)

# ---- what came back, and the follow-up list ----
db.x("DELETE FROM jobs")
day = 86400
ids = [db.add_job(f"https://jobs.example.com/s{i}", "portal:Local", f"Job {i}", "Acme") for i in range(4)]
for i, age in zip(ids, (10, 8, 2, 9)):
    db.set_job(i, status="applied", note="sent"); db.x("UPDATE jobs SET applied_at=? WHERE id=?", (time.time() - age * day, i))
waiting = db.add_job("https://jobs.example.com/q", "portal:Local", "Queued", "Acme")
listed = lambda st: sorted(j["id"] for j in c.get("/api/jobs", query_string={"meta": "1", "status": st}).get_json()["rows"])
check("follow-up: sent more than 7 days ago, no answer", listed("followup") == [ids[0], ids[1], ids[3]], listed("followup"))
check("marking what came back", post(f"/api/jobs/{ids[0]}/outcome", {"outcome": "interview"}).get_json()["ok"] and post(f"/api/jobs/{ids[1]}/outcome", {"outcome": "rejected"}).get_json()["ok"])
check("an answered application leaves the follow-up list", listed("followup") == [ids[3]] and listed("interview") == [ids[0]] and listed("rejected") == [ids[1]] and listed("offer") == [])
check("only what the page offers, only for sent applications", post(f"/api/jobs/{ids[2]}/outcome", {"outcome": "hired!!"}).status_code == 400
      and post(f"/api/jobs/{waiting}/outcome", {"outcome": "offer"}).get_json()["ok"] and db.q("SELECT outcome FROM jobs WHERE id=?", (waiting,))[0]["outcome"] in ("", None))
st = c.get("/api/state").get_json()
check("the Dashboard knows both", st["followup"] == 1 and st["outcomes"] == {"interview": 1, "rejected": 1}, (st["followup"], st["outcomes"]))
post("/api/settings", {"run": {"followup_days": 1}})
check("the days are yours to set", listed("followup") == [ids[2], ids[3]], listed("followup"))
post(f"/api/jobs/{ids[0]}/outcome", {"outcome": ""})
check("a mark can be taken back", listed("interview") == [] and ids[0] in listed("followup"))
csv_text = c.get("/export.csv", query_string={"status": "rejected"}).get_data(as_text=True)
check("the CSV has the answer", csv_text.splitlines()[0].endswith("place,answer,match_percent,country") and ",rejected," in csv_text, csv_text[:200])

# ---- e-mail to yourself (a fake mail server) ----
sent, fail = [], []
class FakeSMTP:
    def __init__(self, host, port, timeout=None, context=None):
        if fail: raise OSError("no connection to " + host)
        self.host, self.port = host, port
    def ehlo(self): pass
    def has_extn(self, name): return True
    def starttls(self, context=None): pass
    def login(self, user, password): self.who = (user, password)
    def send_message(self, msg): sent.append({"to": msg["To"], "from": msg["From"], "subject": msg["Subject"], "body": msg.get_content(), "server": (self.host, self.port), "login": self.who})
    def quit(self): pass
notify.smtplib.SMTP = notify.smtplib.SMTP_SSL = FakeSMTP
off = config.get("run")
notify.event(off, "x"); notify.tick(off)
check("switched off: nothing is kept, nothing is sent", sent == [] and not db.get_setting("notify_pending") and not notify.configured(off))
check("test mail without settings: says what is missing", post("/api/notify/test", {}).get_json()["ok"] is False and sent == [])
post("/api/settings", {"run": {"notify_email": True, "smtp_host": "smtp.example.com", "smtp_port": 587, "smtp_user": "alex.sample@example.com", "smtp_password": "app-pass", "notify_summary_hour": -1}})
mail = config.get("run")
r = post("/api/notify/test", {}).get_json()
check("test mail: from your account to yourself", r["ok"] and len(sent) == 1 and sent[0]["to"] == "alex.sample@example.com" and sent[0]["from"] == "alex.sample@example.com"
      and sent[0]["server"] == ("smtp.example.com", 587) and sent[0]["login"] == ("alex.sample@example.com", "app-pass"), (r, sent))
sent.clear()
now = time.time()
notify.event(mail, "2 question(s) wait for your answer: #5 Dev"); notify.event(mail, "Needs you: #6 Dev - captcha")
notify.tick(mail, now)
check("what needs you goes out in ONE mail", len(sent) == 1 and "needs you (2)" in sent[0]["subject"] and "#5 Dev" in sent[0]["body"] and "captcha" in sent[0]["body"]
      and not db.get_setting("notify_pending"), sent)
notify.event(mail, "Needs you: #7"); notify.tick(mail, now + 60)
check("not a mail every minute: the next one waits", len(sent) == 1 and len(db.get_setting("notify_pending")) == 1)
notify.tick(mail, now + notify.GAP_SEC + 5)
check("... and goes out after the pause", len(sent) == 2 and "#7" in sent[1]["body"])
sent.clear()
summary = dict(mail, notify_summary_hour=0)
notify.tick(summary, now); notify.tick(summary, now + 30)
check("the summary of the day: once a day", len(sent) == 1 and sent[0]["subject"].startswith("JobBot today:") and "Applied in total" in sent[0]["body"], sent)
sent.clear(); fail.append(1)
notify.event(mail, "Needs you: #8"); notify.tick(mail, now + 3 * notify.GAP_SEC)
check("the mail server cannot be reached: the bot goes on, the line is kept for the next try", sent == [] and len(db.get_setting("notify_pending")) == 1
      and post("/api/notify/test", {}).get_json()["ok"] is False)
fail.clear()
check("the mail password stays in your own settings and is merged like the rest", config.get("run")["smtp_password"] == "app-pass" and config.get("run")["dry_run"] is True)

# --- LinkedIn's search may drop the time filter: the job's own page is asked
from bot import linkedin
A = linkedin.age_hours
check("the job page's age is read in English and German", A("Berlin · Reposted 2 weeks ago · Over 100 applicants") == 336 and A("Hamburg · vor 3 Tagen · 12 Bewerber") == 72
      and A("5 hours ago") == 5 and A("vor 2 Wochen") == 336 and A("vor 4 Monaten") == 2880 and A("1 month ago") == 720 and A("Berlin, Germany") is None,
      [A("Berlin · Reposted 2 weeks ago"), A("Hamburg · vor 3 Tagen"), A("vor 4 Monaten")])
week = {"posted_within_days": 7, "posted_within_hours": 0}
check("only a job clearly older than the setting is left out", linkedin.too_old("Reposted 2 weeks ago", week) and not linkedin.too_old("1 week ago", week)
      and not linkedin.too_old("3 days ago", week) and not linkedin.too_old("no date here", week)
      and linkedin.too_old("3 days ago", {"posted_within_hours": 48}) and not linkedin.too_old("2 days ago", {"posted_within_hours": 48}))

from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page()
    pg.set_content("""<main><button id=keep onclick="document.title='wrong'">Next</button><ul><li><a href="/jobs/view/1">Job</a></li></ul></main>
      <div id=toast><div><p>You're now using AI-powered job search. Some filters may no longer be available, but you can type them into search to refine your results. <a href="#">Learn more</a></p></div>
      <button aria-label="Dismiss" onclick="document.getElementById('toast').remove()">x</button></div>""")
    first = linkedin.close_note(pg)
    check("LinkedIn's AI-search note is closed and nothing else is clicked", first == "closed" and pg.locator("#toast").count() == 0 and pg.title() != "wrong"
          and linkedin.close_note(pg) == "" and pg.title() != "wrong")
    cx = br.new_context(); cx.add_init_script("window.__jb_note_test = 1"); cx.add_init_script(linkedin.HIDE_NOTE_JS)
    pg = cx.new_page()
    note_page = os.path.join(tempfile.mkdtemp(prefix="jobbot_note_"), "p.html")
    open(note_page, "w", encoding="utf-8").write("""<main><h1>Jobs</h1><ul><li><a href="/jobs/view/1">C# Developer</a></li></ul><div id=pages>1 2 3 Next</div></main>
      <script>setTimeout(() => { const d = document.createElement('div'); d.id = 'toasts';
        d.innerHTML = `<div class=toast><div><p>You're now using AI-powered job search. Some filters may no longer be available, but you can type them into search to refine your results. <a href="#">Learn more</a></p></div><span class=x></span></div>`;
        document.body.appendChild(d); }, 400)</script>""")
    pg.goto("file:///" + note_page.replace(os.sep, "/"))   # a real page load: the bot's script runs before the page's own
    pg.wait_for_timeout(1200)
    check("the note is taken off the screen as soon as LinkedIn draws it, the page itself stays", not pg.locator("text=AI-powered job search").is_visible()
          and pg.locator("h1").is_visible() and pg.locator("#pages").is_visible() and pg.locator("a").first.is_visible())
    other = br.new_page(); other.add_init_script(linkedin.HIDE_NOTE_JS)
    open(note_page, "w", encoding="utf-8").write("<p>We explain AI-powered job search here.</p>"); other.goto("file:///" + note_page.replace(os.sep, "/")); other.wait_for_timeout(500)
    check("on any other site nothing is hidden", other.locator("p").is_visible())
    # --- the search itself: LinkedIn's new page first (asked in words), the old address only when that cannot be read
    import threading, urllib.parse as up
    linkedin.SEARCH_PAUSE = (0, 0)
    asked, mode = [], {"new": True}
    def box(i, title, firm, foot):   # one job of LinkedIn's new search page, built as that page builds it
        t = f'<p><span>{title}</span><span aria-hidden="true">{title}</span></p>' if title else ""
        return (f'<div role="button" tabindex="0" componentkey="job-card-component-ref-{i}"><div componentkey="job-card-component-ref-{i}">{t}<div><p>{firm}</p></div><p>Germany (Remote)</p>'
                + "".join(f"<p>{x}</p>" for x in foot) + "</div></div><hr>")
    NEW_PAGE = (box(4500000001, "C# Developer (m/w/d) (Verified job)", "Nordwind GmbH", ["<span>Posted 14 hours ago</span><span aria-hidden=true>14 hours ago</span>", "Easy Apply"])
                + box(4500000002, "Senior .NET Engineer", "Südwind AG", ["Posted 3 hours ago"])
                + box(4500000003, "Angular Developer", "Applied GmbH", ["Applied", "Posted 1 hour ago"])
                + box(4500000004, "Account-Manager", "Ostwind", ["Posted 2 hours ago", "Easy Apply"])
                + box(4500000005, "Senior Softwareentwickler C#", "Old AG", ["Posted 3 days ago"])
                + box(4500000008, "", "Not drawn yet AG", ["Posted 1 hour ago"])
                + '<a href="/jobs/search-results/?currentJobId=4500000001&keywords=x" aria-label="Is this information helpful?">Is this information helpful?</a>')
    def fake(route):
        u = route.request.url; asked.append(u)
        if "/jobs/search-results/" in u:
            body = NEW_PAGE if mode["new"] else '<a href="/x?currentJobId=4500000006">Is this information helpful?</a>' + box(4500000007, "C# Lonely job", "X", [])
        else:
            body = '<ul><li><a href="/jobs/view/senior-dev-at-acme-4500000009/">Old address job</a>\nAcme</li></ul>' if "start=0" in u else "<p></p>"
        route.fulfill(status=200, content_type="text/html", body="<html><head><meta charset=utf-8></head><body>" + body + "</body></html>")
    pg = br.new_page(); pg.route("**/*", fake)
    S7 = {"countries": ["Germany"], "keywords": ["C# Developer", "Senior .NET Full Stack Developer"], "posted_within_days": 1, "posted_within_hours": 24}
    n = linkedin.discover(pg, dict(S7, keywords=["C# Developer"]), lambda t: None, threading.Event(), easy_only=False)
    q0 = up.parse_qs(up.urlparse(asked[0]).query)
    got = {r["url"][-11:-1]: (r["title"], r["company"]) for r in db.q("SELECT url, title, company FROM jobs WHERE url LIKE '%/jobs/view/45000000%'")}
    check("LinkedIn's new page is asked in words and read: only jobs about your search words, not applied to, not older than asked",
          n == 1 and len(asked) == 1 and q0 == {"keywords": ["C# Developer in Germany posted in the past 24 hours"]}
          and got == {"4500000001": ("C# Developer (m/w/d)", "Nordwind GmbH")}, (n, asked, got))
    n = linkedin.discover(pg, S7, lambda t: None, threading.Event(), easy_only=False)
    got = {r["url"][-11:-1] for r in db.q("SELECT url FROM jobs WHERE url LIKE '%/jobs/view/45000000%'")}
    check("a second search word brings its own jobs from the same list; other trades, old jobs and undrawn boxes stay out",
          n == 1 and got == {"4500000001", "4500000002"}, (n, got))
    check("the words that say what a job is about", linkedin.core_words(["Senior .NET Full Stack Developer", "AI/LLM", "Software Developer"]) == {".net", "ai", "llm", "software", "developer"}
          and linkedin.about("Softwareentwickler * .NET C# / .NET Core", [".NET Developer"]) and not linkedin.about("Cloud Engineer", [".NET Developer", "AI/ML"])
          and linkedin.about("AI Engineer", ["AI/ML"]) and not linkedin.about("Maintenance Lead", ["AI/ML"])
          and linkedin.age_hours("Posted 14 hours ago14 hours ago") == 14)
    check("Easy Apply only and hours are said in words too", linkedin.in_words({"posted_within_hours": 6}, True) == "posted in the past 24 hours easy apply"
          and linkedin.in_words({"posted_within_days": 30}, False) == "posted in the past month")
    _r = {"posted_within_days": 7, "remote_only": True}
    _pg = dict(linkedin.search_pages("C# Developer", "USA", _r, False)); _po = dict(linkedin.search_pages("C# Developer", "USA", {"posted_within_days": 7}, False))
    check("Remote jobs only: said in words on the new search, LinkedIn's own filter on the old one - and nothing of it when the box is off",
          "remote" in _pg["new"] and "f_WT=2" in _pg["old"] and "remote" not in _po["new"].lower() and "f_WT" not in _po["old"]
          and re.search(linkedin.REMOTE_RX, "Senior Dev · United States (Remote)", re.I) and not re.search(linkedin.REMOTE_RX, "Senior Dev · Dallas, TX (On-site)", re.I)
          and config.DEFAULT_SEARCH["remote_only"] is False, (_pg, _po))
    _rc = {"posted_within_days": 7, "remote_countries": ["USA", "uk "]}
    _us, _de = dict(linkedin.search_pages("C# Developer", "USA", _rc, False)), dict(linkedin.search_pages("C# Developer", "Germany", _rc, False))
    check("Remote jobs only per country: asked for the countries you ticked, not for the others",
          "f_WT=2" in _us["old"] and "remote" in _us["new"] and "f_WT" not in _de["old"] and "remote" not in _de["new"].lower()
          and "f_WT=2" in dict(linkedin.search_pages("C# Developer", "UK", _rc, False))["old"], (_us, _de))
    db.x("DELETE FROM jobs WHERE url LIKE '%/jobs/view/45000000%'")
    n = linkedin.discover(pg, dict(S7, keywords=["C# Developer"]), lambda t: None, threading.Event(), easy_only=True)
    check("Easy Apply only: the new list's own mark is used", n == 1 and db.q("SELECT 1 FROM jobs WHERE url LIKE '%4500000001%'") and "easy+apply" in asked[-1].lower().replace("%20", "+"), (n, asked[-1]))
    asked.clear(); mode["new"] = False
    n = linkedin.discover(pg, dict(S7, posted_within_days=7, posted_within_hours=0), lambda t: None, threading.Event(), easy_only=True)
    kinds = ["new" if "/search-results/" in u else "old" for u in asked]
    check("the new page cannot be read: the old address is used, and for the next search word straight away",
          n == 1 and kinds == ["new", "old", "old", "old", "old"] and "f_AL=true" in asked[1] and "f_TPR=r604800" in asked[1]
          and db.q("SELECT 1 FROM jobs WHERE url='https://www.linkedin.com/jobs/view/4500000009/'")
          and not db.q("SELECT 1 FROM jobs WHERE url LIKE '%4500000006%' OR url LIKE '%4500000007%'")
          and os.path.exists(os.path.join(db.user_dir(), "debug", "linkedin_search.html")), (n, kinds))
    br.close()

# --- the same question in other words is not asked again; a few plain questions come from the profile
from bot import answers
def know(text, answer, kind="text", options=None):
    qid = db.ask(text, kind, options or [], None); db.x("UPDATE questions SET answer=? WHERE id=?", (answer, qid))
know("Postcode", "54700"); know("State", "Punjab"); know("Do you require visa sponsorship?", "Yes")
know("Can you work on site in Düsseldorf and visit customers there regularly?", "Yes"); know("Can you start on 4 January 2027 at the latest?", "Yes")
know("How many years of experience do you have with Python?", "2"); know("Why would you like to work at DVT?", "N/A")
B = db.bank_answer
check("the same question in other words gets your earlier answer", B("Postal") == "54700" and B("ZIP code *") == "54700" and B("Postal Code (required)") == "54700"
      and B("Province") == "Punjab" and B("Please tell us: do you need visa sponsorship?") == "Yes", [B("Postal"), B("ZIP code *"), B("Province"), B("Please tell us: do you need visa sponsorship?")])
check("but not a question that only looks alike", B("Do you not require visa sponsorship?") is None and B("Can you work on site in Hamburg and visit customers there regularly?") is None
      and B("Can you start on 5 January 2027 at the latest?") is None and B("How many years of experience do you have with Java?") is None
      and B("Why would you like to work at Acme?") is None and B("Country") is None,
      [B("Do you not require visa sponsorship?"), B("Can you work on site in Hamburg and visit customers there regularly?"), B("How many years of experience do you have with Java?")])
know("Zip", "99999")
check("two earlier answers that differ: you are asked", B("Postal") is None)
r_ = config.get("run"); r_["reuse_similar_answers"] = False; db.set_setting("run", r_)
db.x("DELETE FROM questions WHERE text='Zip'")
check("switched off in the settings: only the very same question counts", B("Postal") is None and B("Postcode") == "54700")
r_["reuse_similar_answers"] = True; db.set_setting("run", r_)
PF = {"dob": "1993-01-10", "total_years": 8, "salary": "65000", "salary_currency": "EUR", "city": "Lahore", "country": "Pakistan"}
D = lambda kind, label, options=None, p=PF: answers.decide({"kind": kind, "label": label, "options": options or []}, p, {})
SAL = ["Select an option", "Under €70,000", "€70,000 – €75,000", "€75,001 – €80,000", "€80,001+"]
check("plain questions from the profile: adult, years after graduation, salary range, town, the one way to consent",
      D("radio", "Are you at least 18 years old?", ["Yes", "No"])["patterns"] == answers.YES
      and D("radio", "Are you at least 18 years old?", ["Yes", "No"], dict(PF, dob="2015-01-01"))["patterns"] == answers.NO
      and D("radio", "Are you at least 18 years old?", ["Yes", "No"], dict(PF, dob="")) is None
      and D("radio", "Do you have at least 5 years of professional experience, post-graduation?", ["Yes", "No"])["patterns"] == answers.YES
      and D("radio", "Do you have at least 12 years of professional experience, post-graduation?", ["Yes", "No"])["patterns"] == answers.NO
      and D("select", "What are your gross annual salary expectations for this role (in EUR)?", SAL) == {"action": "choose_index", "index": 1}
      and D("select", "What are your gross annual salary expectations?", SAL, dict(PF, salary="72000"))["index"] == 2
      and D("select", "What are your gross annual salary expectations?", SAL, dict(PF, salary="95000"))["index"] == 4
      and D("select", "What is your current salary?", SAL) is None and D("select", "Salary expectations (in USD)?", SAL) is None
      and D("text", "Town")["value"] == "Lahore"
      and D("select", "GDPR notice acknowledgement*", ["Select an option", "I confirm"]) == {"action": "choose_index", "index": 1}
      and D("select", "GDPR notice acknowledgement*", ["Select an option", "I do not agree"]) is None
      and D("checkbox", "(Required) Allow us to process your personal information. *")["action"] == "check")

# --- "do you have experience with X?" comes from the Skills list; office, eligibility, language, the one agree box
SK = {"AI / LLM": 2, "C#": 8, "Kubernetes": 1, "Angular": 6}
DS = lambda kind, label, options=None, p=PF, sk=SK, req=True: answers.decide({"kind": kind, "label": label, "options": options or [], "required": req}, p, sk)
YN = ["Yes", "No"]
check("experience with a skill of your list: yes, in whatever words it is asked",
      DS("radio", "Do you have hands-on experience building RAG or agentic systems with Python (e.g. LangChain/LangGraph)?", YN)["patterns"] == answers.YES
      and DS("radio", "Have you personally built and deployed an AI/ML application into a production environment?", YN)["patterns"] == answers.YES
      and DS("select", "Do you have hands-on experience building, prototyping, or shipping LLM-based products or AI agent frameworks?*", ["Yes", "No", "Willing to learn"])["patterns"] == answers.YES
      and DS("text", "Do you have experience with C#?")["value"] == "Yes"
      and DS("radio", "Do you have 5+ years of experience with C#?", YN)["patterns"] == answers.YES
      and DS("radio", "Do you have 5+ years of experience with Kubernetes?", YN)["patterns"] == answers.NO)
check("a skill that is not in your list, leading a team, a 'not': you are asked",
      DS("radio", "Do you have experience with SAP ABAP?", YN) is None and DS("radio", "Have you led an AI or platform engineering team?", YN) is None
      and DS("radio", "Do you have experience with LLMs?", YN, sk={"C#": 8}) is None
      and DS("radio", "Do you have no experience with Angular?", YN) is None)
PO = dict(PF, onsite_ok=True, work_permit=False, languages={"english": "C1", "german": "A1"})
ELIG = ["Yes, I am currently eligible to work (work permit/visa/citizenship) in the country to which I am applying.",
        "No, I am not currently eligible to work (work permit/visa/citizenship) in the country to which I am applying."]
d1 = DS("radio", "Eligibility:", ELIG, PO); d2 = DS("radio", "Eligibility:", ELIG, dict(PO, work_permit=True))
check("office days, the right to work said in the options, the language you prefer, the one required agree box",
      DS("select", "The team connects in person at our Karlsruhe office 3 days a week. Are you comfortable with this setup?*", YN, PO)["patterns"] == answers.YES
      and DS("select", "The team connects in person at our Karlsruhe office 3 days a week. Are you comfortable with this setup?*", YN, dict(PO, onsite_ok=False))["patterns"] == answers.NO
      and DS("radio", "Our New Ways of Working require weekly office attendance. Are you open to coming to the office?", YN, PO)["patterns"] == answers.YES
      and d1 and re.search(d1["patterns"][0], ELIG[1]) and not re.search(d1["patterns"][0], ELIG[0]) and d2 and re.search(d2["patterns"][0], ELIG[0])
      and DS("select", "Which communication language do you prefer?*", ["German", "English"], PO) == {"action": "choose_index", "index": 1}
      and DS("select", "I agree that my application documents and all other personal data may be transmitted within the group.", ["I agree."], PO) == {"action": "choose_index", "index": 0}
      and DS("select", "I agree that my application documents and all other personal data may be transmitted within the group.", ["I agree."], PO, req=False) is None, (d1, d2))

# --- an upload the site sends to its file server at once: the bot sees whether it arrived
from bot import forms as _forms
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page()
    way = {"s3": "drop"}
    def serve(route):
        u = route.request.url
        if u.endswith("/store"):
            return route.abort("connectionreset") if way["s3"] == "drop" else route.fulfill(status=200, body="ok")
        route.fulfill(status=200, content_type="text/html", body="""<html><body><div id=g><input type=file id=resume data-jb="7"></div>
          <input type=file id=plain data-jb="8">
          <script>document.getElementById('resume').addEventListener('change', e => { const n = e.target.files[0].name;
            document.getElementById('g').innerHTML = '<div role=progressbar></div>';
            fetch('/store', { method: 'POST', body: 'x' }).then(() => { document.getElementById('g').innerHTML = '<p>' + n + '</p>'; }).catch(() => {}); });</script></body></html>""")
    pg.route("**/*", serve)
    cvf = os.path.join(tempfile.mkdtemp(prefix="jobbot_up_"), "My CV.pdf"); open(cvf, "wb").write(b"%PDF-1.4")
    pg.goto("http://files.example.com/form"); t0 = time.time()
    lost_it = _forms.put_file(pg, "7", cvf, wait_ms=50)
    way["s3"] = "ok"; pg.goto("http://files.example.com/form")
    took = _forms.put_file(pg, "7", cvf, wait_ms=50)
    plain = _forms.put_file(pg, "8", cvf, wait_ms=50)
    check("an upload that never reached the site's file server is noticed; one that arrived, and a plain field, are fine",
          lost_it is False and took is True and plain is True and issubclass(_forms.UploadStuck, _forms.NeedsYou), (lost_it, took, plain))
    br.close()
calls = []
def flaky(page, job, profile, skills, run, status):
    calls.append(1)
    if len(calls) < 3:
        raise _forms.UploadStuck("the site did not take your CV")
    return "applied", "ok"
class Wait:
    def wait_for_timeout(self, ms): pass
old_inner = runner.ats._apply; runner.ats._apply = flaky
res = runner.ats.apply(Wait(), {"id": 1, "url": "https://x.example.com/j"}, {}, {}, {"page_retries": 3}, lambda t: None)
calls.clear(); runner.ats._apply = lambda *a: (_ for _ in ()).throw(_forms.UploadStuck("the site did not take your CV"))
try:
    runner.ats.apply(Wait(), {"id": 1, "url": "https://x.example.com/j"}, {}, {}, {}, lambda t: None); gave_up = ""
except _forms.NeedsYou as e:
    gave_up = str(e)
runner.ats._apply = old_inner
check("the form is opened again when the CV did not arrive; after 2 tries (or as many as you set) the job waits for you, nothing is sent without the CV",
      res == ("applied", "ok") and "2 tries" in gave_up, (res, gave_up))

# --- a security code the site e-mails you: asked for on the Dashboard, typed in by the bot
import threading as _th
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page()
    pg.set_content("""<p>Security code</p><p>We sent a code to your e-mail. Enter it to submit your application.</p>
      <div>""" + "".join(f'<input id="security-input-{i}" maxlength="1" oninput="this.nextElementSibling && this.nextElementSibling.focus()">' for i in range(8)) + """</div>
      <input id=first_name value="Alex"><button>Submit application</button>""")
    info = _forms.code_step(pg)
    _mine = _forms.CODE.of()     # the Dashboard hands the code to THIS user's bot
    _th.Timer(0.6, lambda: _mine.update(value="28632220")).start()
    seen_want = []
    got = _forms.wait_code(pg, "job-boards.example.com", 0.2, lambda t: seen_want.append(_forms.CODE["want"]))
    typed = _forms.type_code(pg, got or "")
    vals = pg.evaluate("() => [...document.querySelectorAll('[id^=security-input]')].map(e => e.value).join('')")
    check("the code is asked for, handed over and typed into its boxes - one character each, nothing else is touched",
          info == {"n": 8, "each": True, "empty": 8} and got == "28632220" and typed and vals == "28632220" and seen_want[:1] == ["job-boards.example.com"]
          and _forms.CODE == {"want": "", "value": ""} and pg.input_value("#first_name") == "Alex", (info, got, typed, vals))
    check("you typed it into the page yourself: the bot notices and goes on", _forms.wait_code(pg, "x", 0.2) == "")
    pg.set_content('<label for=c>Verification code</label><input id=c><input id=other>')
    one = _forms.code_step(pg); ok1 = _forms.type_code(pg, "AB12CD")
    pg2 = br.new_page(); pg2.set_content("<label for=a>First name</label><input id=a><input maxlength=1><input maxlength=1>")
    check("one box for the whole code works too; a form without a code step is left alone; nobody answers: time is over",
          one["n"] == 1 and ok1 and pg.input_value("#c") == "AB12CD" and pg.input_value("#other") == "" and _forms.code_step(pg2) is None
          and (pg.fill("#c", "") or True) and _forms.wait_code(pg, "x", 0.03) is None)
    br.close()
db.use_user(uid)
runner.state["user_id"] = uid; _forms.CODE.update(want="", value="")
r_no = c.post("/api/code", json={"code": "28632220"})
_forms.CODE["want"] = "job-boards.example.com"
r_bad = c.post("/api/code", json={"code": "<script>"}); r_ok = c.post("/api/code", json={"code": " 2863 2220 "})
check("the Dashboard hands the code to the waiting bot only", r_no.status_code == 409 and r_bad.status_code == 400 and r_ok.get_json()["ok"] and _forms.CODE["value"] == "28632220")
_forms.CODE.update(want="", value=""); runner.state["user_id"] = None

# --- "Most recent employer": from the profile, never a guess
PE = dict(PF, current_employer="Nordwind GmbH", current_title="Senior Developer")
val = lambda r: (r or {}).get("value")
check("your current / most recent employer and job title come from the profile",
      [val(D("text", q, p=PE)) for q in ("Most Recent Employer*", "Current company", "Current or most recent employer", "Aktueller Arbeitgeber", "Name of your current employer?")] == ["Nordwind GmbH"] * 5
      and val(D("text", "Current job title", p=PE)) == "Senior Developer" and val(D("text", "Most recent position *", p=PE)) == "Senior Developer")
check("no employer in the profile = asked; other people's employers and longer questions are never filled",
      D("text", "Most Recent Employer*", p=dict(PF, current_employer="")) is None
      and all(D("text", q, p=PE) is None for q in ("Why did you leave your last employer?", "Name of your manager at your current employer", "Previous employer", "Employer of your reference", "Company you want to work for")))

# --- a CV of its own for a country
import io as _io
db.use_user(uid)
sr = config.get("search"); sr["countries"] = ["Germany", "Netherlands"]; db.set_setting("search", sr)
PR = config.get("profile")
os.makedirs(os.path.dirname(db.abs_path(PR["cv_path"])), exist_ok=True)
if not os.path.exists(db.abs_path(PR["cv_path"])):
    open(db.abs_path(PR["cv_path"]), "wb").write(b"%PDF-1.4 usual")
check("no country has a CV of its own at first: every job gets the usual one", config.cv_for({"location": "Germany"}, PR) is PR
      and [x["file"] for x in c.get("/api/cvs").get_json()["cvs"]] == ["", ""])
up = lambda country, name=None: c.post("/api/cvs", data=dict({"country": country}, **({"file": (_io.BytesIO(b"%PDF-1.4 de"), name)} if name else {})), content_type="multipart/form-data")
r1 = up("Germany", os.path.basename(PR["cv_path"]))   # the same file name as the usual CV
de = config.cv_for({"location": "Deutschland"}, PR)
check("Germany gets its own CV, also written 'Deutschland'; the usual CV file is not replaced; other countries keep the usual one",
      r1.get_json()["ok"] and de["cv_path"] != PR["cv_path"] and os.path.exists(db.abs_path(de["cv_path"])) and de["_cv_country"] == "Germany"
      and open(db.abs_path(de["cv_path"]), "rb").read() == b"%PDF-1.4 de" and open(db.abs_path(PR["cv_path"]), "rb").read() != b"%PDF-1.4 de"
      and config.cv_for({"location": "Netherlands"}, PR) is PR and config.cv_for({"location": ""}, PR) is PR and config.cv_for({}, PR) is PR
      and config.get("profile")["cv_path"] == PR["cv_path"], de)
same = lambda loc: config.cv_for({"location": loc}, PR).get("cv_path") == de["cv_path"]
check("the country is found in a longer place too: 'Berlin, Germany', 'München, Bayern, Deutschland', 'Germany (Remote)'",
      same("Berlin, Germany") and same("München, Bayern, Deutschland") and same("Germany (Remote)") and same("Remote - Germany")
      and config.cv_for({"location": "Dubai, United Arab Emirates"}, PR) is PR and config.cv_for({"location": "New York, NY, US"}, PR) is PR
      and config.country_of("KSA") == "saudi arabia" and config.country_of("Georgia, United States") == "united states")
check("another country can be added, a wrong file type is refused, the list shows it all",
      up("Austria", "cv at.docx").get_json()["ok"] and up("Spain", "photo.png").status_code == 400 and up("", "x.pdf").status_code == 400
      and [(x["country"], bool(x["file"])) for x in c.get("/api/cvs").get_json()["cvs"]] == [("Germany", True), ("Netherlands", False), ("Austria", True)])
seen = {}
old_apply, old_ats = runner.linkedin.apply, runner.ats.apply
runner.ats.apply = lambda page, job, profile, skills, run, status: (seen.update(cv=profile["cv_path"]) or ("dry_run", ""))
jd = db.add_job("https://jobs.example.com/de-1", "portal:Local", "Dev", "Nordwind", "Germany")
jn = db.add_job("https://jobs.example.com/nl-1", "portal:Local", "Dev", "Nordwind", "Netherlands")
runner._apply_one(None, db.q("SELECT * FROM jobs WHERE id=?", (jd,))[0], config.get("run")); got_de = seen["cv"]
runner._apply_one(None, db.q("SELECT * FROM jobs WHERE id=?", (jn,))[0], config.get("run")); got_nl = seen["cv"]
runner.ats.apply = old_ats
check("the bot applies with the country's CV", got_de == de["cv_path"] and got_nl == PR["cv_path"], (got_de, got_nl))
check("back to the usual CV for a country", up("Germany").get_json()["ok"] and config.cv_for({"location": "Germany"}, PR) is PR)

# --- the dashboard country by country
db.use_user(uid)
db.x("DELETE FROM jobs")
def job(n, country, status, when=None):
    j = db.add_job(f"https://jobs.example.com/c-{n}", "portal:Local", f"Job {n}", "Firm", country)
    db.x("UPDATE jobs SET status=?, applied_at=? WHERE id=?", (status, when, j)); return j
job(1, "Germany", "applied", time.time()); job(2, "Germany", "applied", time.time() - 3 * 86400); job(3, "germany", "needs_you"); job(4, "Germany", "new")
job(5, "Netherlands", "applied", time.time() - 86400); job(6, "", "needs_answer")
bc = c.get("/api/state").get_json()["by_country"]
check("country by country: applied, today, waiting - most applications first, capitals do not split a country",
      [(x["country"].lower(), x["applied"], x["today"], x["needs_you"], x["new"], x["total"]) for x in bc[:2]] == [("germany", 2, 1, 1, 1, 4), ("netherlands", 1, 0, 0, 0, 1)]
      and (bc[2]["country"], bc[2]["needs_answer"], bc[2]["total"]) == ("", 1, 1), bc)
rows_ = lambda q_: c.get("/api/jobs?meta=1&" + q_).get_json()
check("the Jobs list and the CSV can be narrowed to one country",
      rows_("country=Germany")["total"] == 4 and rows_("country=germany&status=applied")["total"] == 2 and rows_("country=Netherlands")["total"] == 1
      and rows_("country=-")["total"] == 1 and rows_("country=Spain")["total"] == 0 and rows_("")["total"] == 6
      and len(c.get("/export.csv?country=Germany&status=applied").get_data(as_text=True).strip().splitlines()) == 3
      and c.get("/export.csv?country=Netherlands").get_data(as_text=True).strip().splitlines()[1].split(",")[-1] == "Netherlands")

# --- the bot's browser window is closed while it works: it is opened again
class Gone:
    pages = []
    def __init__(self, alive): self.alive = alive
    def add_init_script(self, s): pass
    def new_page(self):
        if not self.alive:
            raise Exception("BrowserContext.new_page: Target page, context or browser has been closed")
        runner.stop_event.set()
        return object()
    def close(self): pass
def closed_run(times_closed, reopen):
    launches = []
    def fake_launch(p, run):
        launches.append(1)
        return Gone(alive=len(launches) > times_closed)
    old_launch, old_dash = runner._launch, runner._open_dashboard
    runner._launch, runner._open_dashboard = fake_launch, lambda ctx, run: None
    r = config.get("run"); r["reopen_browser"] = reopen; db.set_setting("run", r)
    runner.stop_event.clear(); mark = db.q("SELECT IFNULL(MAX(id),0) m FROM log")[0]["m"]
    try:
        runner._main(1)
    finally:
        runner._launch, runner._open_dashboard = old_launch, old_dash
        runner.stop_event.clear(); db.use_user(1)
    return len(launches), " | ".join(x["msg"] for x in db.q("SELECT msg FROM log WHERE id>?", (mark,)))
check("the pause between searches comes from the settings and is never upside down", runner.search_pause({}) == (8, 20)
      and runner.search_pause({"search_pause_min_sec": 30, "search_pause_max_sec": 10}) == (30, 30)
      and runner.search_pause({"search_pause_min_sec": "x", "search_pause_max_sec": -5}) == (8, 8) and config.get("run")["search_pause_min_sec"] == 8)
runner._sleep = lambda sec: None
n, said = closed_run(1, True)
check("window closed once: the bot opens it again and goes on", n == 2 and "opening it again and going on (1 of 3)" in said and "so the bot stopped" not in said, (n, said))
n, said = closed_run(99, True)
check("closed again and again: three new tries, then it stops and says why", n == 4 and "(3 of 3)" in said and "so the bot stopped" in said, (n, said))
n, said = closed_run(1, False)
check("with the setting off the bot stops at once, as before", n == 1 and "so the bot stopped" in said and "opening it again" not in said, (n, said))

for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("ADD-ONS CORRECT")
