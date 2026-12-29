"""A CV per job (setting "tailor_cv", off by default): YOUR CV with one page in front that lists the skills
of your Skills list which the job text names - nothing else, nothing invented, and the usual CV whenever the
setting is off or a CV for the job cannot be made. Also: "only jobs posted in the last N days" for the
searches. Throw-away data folder, fake pages, nothing is sent."""
import functools, hashlib, http.server, json, os, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_data_")      # accounts go here, never into the real folder
import app as web
from bot import ats, config, discover, forms, tailor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; home = fixture.setup()
from pypdf import PdfReader
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info))

P, S = config.get("profile"), config.get("skills")
CV = db.abs_path(P["cv_path"])
def real_pdf(path, pages):                    # the sample CV of the tests is only a stub: make a real two-page PDF
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path, pagesize=(595.28, 841.89))
    for text in pages:
        c.setFont("Helvetica", 12); c.drawString(72, 760, text); c.showPage()
    c.save()
real_pdf(CV, ["Alex Sample - Curriculum vitae - page one", "Experience - page two"])
digest = lambda path: hashlib.sha256(open(path, "rb").read()).hexdigest()
cv_before, cv_pages = digest(CV), len(PdfReader(CV).pages)
text_of = lambda path, i=0: PdfReader(path).pages[i].extract_text()

# ---- off by default ----
check("off by default", config.DEFAULT_RUN["tailor_cv"] is False and config.get("run")["tailor_cv"] is False and config.DEFAULT_RUN["dry_run"] is True)

# ---- which skills: only yours, only the ones the job names ----
JOB = ("We are looking for a Senior Developer. You know C#, ASP.NET Core and Angular, you have worked with Kubernetes, "
       "Terraform and PostgreSQL, and you are not afraid of Microsoft SQL Server. Nice to have: Go, R, golang.")
rows = tailor.matching(JOB, S)
names = [r[0] for r in rows]
check("only skills of the Skills list that the job names", set(names) == {"C#", "ASP.NET", "Angular", "SQL Server", ".NET"} or set(names) == {"C#", "ASP.NET", "Angular", "SQL Server"}, names)
check("what the job asks for but you do not have is NOT listed", not {"Kubernetes", "Terraform", "PostgreSQL", "Go"} & set(names))
check("what you have but the job does not name is NOT listed", not {"Blazor", "Azure", "TypeScript", "Visual Studio", "Microservices"} & set(names))
check("years are the ones of your list, most experience first", dict(rows)["Angular"] == 6 and dict(rows)["C#"] == 8 and [r[1] for r in rows] == sorted((r[1] for r in rows), reverse=True))
mine = dict(S, **{"Go": 3, "R": 2, "Figma": 0, "Scrum": "x", "Power BI": 1.5})
rows2 = dict(tailor.matching("Go to market with R&D. Tools: Figma, scrum, Power BI.", mine))
check("a short name as a bare word is not taken for a skill", "Go" not in rows2 and "R" not in rows2, rows2)
check("skills you added by hand count, with or without years", rows2 == {"Figma": 0.0, "Scrum": 0.0, "Power BI": 1.5}, rows2)
check("no text, no skills, nothing", tailor.matching("", S) == [] and tailor.matching(JOB, {}) == [] and tailor.matching(JOB, None) == [])
check("experience wording", [tailor._experience(y) for y in (0, 0.5, 1, 1.5, 8)] == ["", "under 1 year", "1 year", "1.5 years", "8 years"])

# ---- a skill is named only when the text really names it ----
loose = {"REST API": 8, "React": 3, "Excel": 4, "Spring Boot": 2, "Swift": 1, "Git": 6, "Node.js": 2, "Machine Learning": 1, "MySQL": 3,
         "CI/CD": 4, "Selenium": 2, "Java": 5, "Ruby": 1}
for text in ["Customer Support Agent. You are able to react calmly under pressure, enjoy the rest of your day after 4pm. No programming needed.",
             "Den Rest erledigen wir. Du pflegst Listen und Tabellen. Bitte kein Java.",
             "You excel at communication, the rest is up to you. Start in spring 2027, swift decisions, guard rails. Follow us on GitHub. "
             "Add 5 ml of water to each node. We use Jenkins, MariaDB and Playwright."]:
    check(f"ordinary words and other products are not your skills: {text[:40]}", tailor.matching(text, loose) == [], tailor.matching(text, loose))
named = dict(tailor.matching("You build RESTful APIs with Node.js and React, keep the code in Git, write CI/CD pipelines and know MySQL and Excel. "
                             "No Ruby needed.", loose))
check("the same skills when the text does name them", set(named) == {"REST API", "Node.js", "React", "Git", "CI/CD", "MySQL", "Excel"}, named)

# ---- the file ----
job = {"id": 7, "title": "Senior .NET Developer (m/w/d) | Jobs at Demo GmbH", "company": 'Demo: "GmbH" / Köln'}
path = tailor.build(job, P, rows)
first = text_of(path)
check("one page in front, the CV behind it unchanged", len(PdfReader(path).pages) == cv_pages + 1
      and text_of(path, 1) == text_of(CV, 0) and digest(CV) == cv_before, len(PdfReader(path).pages))
check("the LinkedIn address is printed whole, not cut off", P["linkedin"] in first.replace("\n", " ") and "…" not in first, first[:300])
manual = text_of(tailor.build({"id": 12, "source": "manual", "title": "Careers - Demo GmbH - Apply now | Senior Developer", "company": "Demo GmbH"}, P, rows))
check("a link you added: the tab title is not printed as the position", "Careers" not in manual and "Apply now" not in manual and "Demo GmbH" in manual, manual[:300])
other = tailor.build(dict(job, id=8), P, rows)
check("two jobs at one company: two different file names", os.path.basename(other) != os.path.basename(path) and "(8)" in os.path.basename(other), os.path.basename(other))
check("the page names you, the job and each skill with its years", "Alex Sample" in first and "Senior .NET Developer (m/w/d)" in first and "Jobs at" not in first
      and all(n in first for n in names) and "8 years" in first and "6 years" in first, first)
check("nothing on the page that is not yours", not any(w in first for w in ("Kubernetes", "Terraform", "PostgreSQL", "Blazor", "Azure")), first)
check("file name: your own, with the company", os.path.basename(path) == "Alex_Sample_CV - Demo GmbH Köln (7).pdf" and tailor.made_for(7) == path, os.path.basename(path))
path2 = tailor.build(dict(job, company=""), P, rows)
check("no company: the job number; one file per job", os.path.basename(path2) == "Alex_Sample_CV - 7.pdf" and os.listdir(os.path.dirname(path2)) == ["Alex_Sample_CV - 7.pdf"]
      and tailor.made_ids() == {7, 8, 12} and tailor.made_for(99) is None, os.listdir(os.path.dirname(path2)))
odd = tailor.build({"id": 9, "title": "Entwickler:in für „Größe“ – ŁÓDŹ ★", "company": "Żabka"}, dict(P, first_name="Jörg", last_name="Müßig"), rows)
check("letters of other languages do not break the page", "Jörg Müßig" in text_of(odd), text_of(odd)[:80])

# ---- when it is used ----
class Page:                                   # a page that only has a text
    def __init__(self, text): self.text = text
    def evaluate(self, js, arg=None): return self.text
on, off = {"tailor_cv": True}, {"tailor_cv": False}
check("setting off: the same profile, no file", tailor.profile_for(Page(JOB), {"id": 20}, P, off, S) is P and tailor.made_for(20) is None)
check("setting missing: the same profile", tailor.profile_for(Page(JOB), {"id": 20}, P, {}, S) is P)
p_on = tailor.profile_for(Page(JOB), {"id": 21, "title": "Dev", "company": "Acme"}, P, on, S)
check("setting on: a CV for this job", p_on["cv_path"] == tailor.made_for(21) and p_on["cv_path"] != CV and P["cv_path"] == "files/Alex_Sample_CV.pdf"
      and db.get_setting("profile")["cv_path"] == "files/Alex_Sample_CV.pdf")
check("not made twice for one job", tailor.profile_for(Page("nothing here"), {"id": 21}, p_on, on, S) is p_on)
few = tailor.profile_for(Page("We need someone who knows Angular and likes people."), {"id": 22}, P, on, S)
check("fewer than two of your skills: the usual CV", few["cv_path"] == P["cv_path"] and tailor.made_for(22) is None)
again = tailor.profile_for(Page("We need someone who likes people."), {"id": 21, "title": "Dev", "company": "Acme"}, P, on, S)
check("a later try that uses the usual CV: the CV made earlier is no longer shown as this job's CV",
      again["cv_path"] == P["cv_path"] and tailor.made_for(21) is None and 21 not in tailor.made_ids(), tailor.made_for(21))
tailor.profile_for(Page(JOB), {"id": 26, "title": "Dev", "company": "Acme"}, P, on, S)
check("... the same when the setting was switched off in between", tailor.made_for(26) and tailor.profile_for(Page(JOB), {"id": 26}, P, off, S) is P
      and tailor.made_for(26) is None)
class Broken:
    def evaluate(self, js, arg=None): raise RuntimeError("page is gone")
check("the page cannot be read: the usual CV", tailor.profile_for(Broken(), {"id": 23}, P, on, S)["cv_path"] == P["cv_path"])
for name, prof in [("no CV", dict(P, cv_path="")), ("CV file is missing", dict(P, cv_path="files/nothing.pdf")), ("CV is not a PDF", dict(P, cv_path="files/cv.docx"))]:
    open(os.path.join(home, "files", "cv.docx"), "wb").write(b"PK not a pdf")
    got = tailor.profile_for(Page(JOB), {"id": 24}, prof, on, S)
    check(f"{name}: left as it is, no crash", got["cv_path"] == prof["cv_path"] and tailor.made_for(24) is None, got["cv_path"])
open(os.path.join(home, "files", "broken.pdf"), "wb").write(b"%PDF-1.4 this is not really a pdf")
check("a damaged CV file: the usual one is used", tailor.profile_for(Page(JOB), {"id": 25}, dict(P, cv_path="files/broken.pdf"), on, S)["cv_path"] == "files/broken.pdf")
check("the CV itself was never touched", digest(CV) == cv_before)

# ---- on real (fake) pages ----
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
BASE = "http://127.0.0.1:8770"
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8770), functools.partial(Quiet, directory=os.path.join(ROOT, "tests", "site")))
threading.Thread(target=srv.serve_forever, daemon=True).start()
LI = """<!doctype html><html><body><main><h1>Backend Developer</h1>
  <div id="job-details"><h2>About the job</h2><p>You build services with C# and Azure.</p></div>
  <section><h2>Similar jobs</h2><ul><li>Angular Developer</li><li>Blazor and TypeScript Engineer</li></ul></section></main></body></html>"""
with sync_playwright() as pw:
    b = pw.chromium.launch(); page = b.new_context().new_page()
    page.set_content(LI)
    check("LinkedIn: only the description of this job, not the other jobs on the page",
          [r[0] for r in tailor.matching(tailor.job_text(page, linkedin=True), S)] == ["C#", "Azure"], tailor.job_text(page, linkedin=True))
    page.set_content("<html><body><main><h1>Backend Developer</h1><ul><li>Angular Developer</li><li>C# Engineer</li></ul></main></body></html>")
    check("LinkedIn: no description found, so no CV is made from the rest of the page", tailor.job_text(page, linkedin=True) == "")
    # a company page: the description counts - not the menu, the cookie note, the form or the other jobs
    page.set_content("""<html><body><nav><a href="#">Why we moved from Angular to Blazor</a></nav>
      <div class="cookie-banner">We use Microsoft Azure Application Insights.</div>
      <main><h1>Office Assistant (m/w/d)</h1><p>You answer the phone and order office supplies. You work with C# developers and keep
      our SQL Server licences in order. No technical knowledge is needed.</p>
      <form><label>Years of experience with TypeScript? <input name="q1"></label></form>
      <section><h2>Similar jobs</h2><ul><li><a href="#">Senior Angular Developer</a></li><li><a href="#">JavaScript Engineer</a></li></ul></section>
      <div class="related-jobs">Microservices Architect</div></main>
      <footer>We love microservices.</footer></body></html>""")
    got = [r[0] for r in tailor.matching(tailor.job_text(page), S)]
    check("company page: only the description of the job", sorted(got) == ["C#", "SQL Server"], (got, tailor.job_text(page)))
    page.set_content("""<html><head><script type="application/ld+json">{"@context": "https://schema.org", "@type": "JobPosting", "title": "Dev",
      "description": "&lt;p&gt;You build web applications with Angular and TypeScript for our customers in the whole of Europe, together with a team of six. """
      + "You plan, build and run them. " * 8 + """&lt;/p&gt;"}</script></head>
      <body><main><p>Read our blog about Blazor and Azure.</p></main></body></html>""")
    got = [r[0] for r in tailor.matching(tailor.job_text(page), S)]
    check("the job as the page describes it for search engines comes first", sorted(got) == ["Angular", "TypeScript"], got)

    # a whole application on a company site: job page -> form -> the file that goes in
    def run_job(run):
        jid = db.add_job(f"{BASE}/job.html?n={len(db.q('SELECT id FROM jobs'))}", "manual")
        job = db.q("SELECT * FROM jobs WHERE id=?", (jid,))[0]
        for _ in range(3):
            try:
                res = ats.apply(page, job, P, S, dict(run, dry_run=False, captcha_wait_minutes=0.1), lambda m: None)
                return jid, res, json.loads(page.inner_text("#out"))
            except forms.NeedAnswers as e:      # the form's two extra questions
                for r in db.q("SELECT id, text FROM questions WHERE answer IS NULL"):
                    db.answer_question(r["id"], "0" if "Kubernetes" in r["text"] else "Produkt")
        raise SystemExit("the fake form kept asking")
    jid, res, sent = run_job(off)
    check("setting off: the usual CV goes in", res[0] == "applied" and sent["cv"] == "Alex_Sample_CV.pdf" and tailor.made_for(jid) is None, (res, sent.get("cv")))
    jid, res, sent = run_job(on)
    made = tailor.made_for(jid)
    check("setting on: the CV made for this job goes in", res[0] == "applied" and made and sent["cv"] == os.path.basename(made) and sent["cv"].startswith("Alex_Sample_CV - "), (res, sent.get("cv")))
    check("... with the skills of the job page", made and all(w in text_of(made) for w in ("C#", "Angular")) and "Blazor" not in text_of(made), made and text_of(made))
    check("the cover letter is the usual one", sent["cover"] == "Alex_Sample_Cover_Letter.pdf", sent.get("cover"))
    b.close()

# ---- the Jobs tab can show it ----
client = web.app.test_client()
client.post("/api/signup", json={"email": "alex.sample@example.com", "name": "Alex Sample", "password": "not-a-real-password"})
db.use_user(1); config.ensure_defaults()
db.set_setting("profile", P); db.set_setting("skills", S)
os.makedirs(os.path.join(db.user_dir(), "files"), exist_ok=True)
open(os.path.join(db.user_dir(), "files", "Alex_Sample_CV.pdf"), "wb").write(open(CV, "rb").read())
j1, j2 = db.add_job("https://careers.example.com/1", "manual", "With own CV", "Acme"), db.add_job("https://careers.example.com/2", "manual", "Usual CV", "")
tailor.build({"id": j1, "title": "With own CV", "company": "Acme"}, P, rows)
flags = {j["id"]: j["own_cv"] for j in client.get("/api/jobs?meta=1").get_json()["rows"]}
check("the list says which job got its own CV", flags == {j1: True, j2: False}, flags)
r = client.get(f"/api/jobs/{j1}/cv")
check("it can be opened", r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:4] == b"%PDF" and "Acme" in r.headers.get("Content-Disposition", ""), r.headers.get("Content-Disposition"))
r.close()
check("a job without one says so", client.get(f"/api/jobs/{j2}/cv").status_code == 404 and client.get("/api/jobs/99999/cv").status_code == 404)
check("not without login", web.app.test_client().get(f"/api/jobs/{j1}/cv").status_code == 401)
r = client.post("/api/settings", json={"run": dict(config.get("run"), tailor_cv=True)})
check("the setting can be switched on", r.status_code == 200 and config.get("run")["tailor_cv"] is True and config.get("run")["dry_run"] is True)

# ---- only jobs posted in the last N days ----
d = discover.days_of
h = discover.hours_of
check("hours chosen next to Start count before the days", h({"posted_within_hours": 2, "posted_within_days": 7}) == 2 and d({"posted_within_hours": 2}) == 1
      and h({"posted_within_hours": 50}) == 50 and d({"posted_within_hours": 50}) == 3 and h({"posted_within_hours": 0, "posted_within_days": 3}) == 72
      and h({"posted_within_days": 3}) == 72 and h({"posted_within_hours": "x"}) == 168 and h({"posted_within_hours": 999999}) == 8760)
check("days: a number from 1 to 365, 7 when unreadable", [d({"posted_within_days": v}) for v in (1, "3", 7.0, 0, -5, 9999, "x", None, "")] == [1, 3, 7, 7, 1, 365, 7, 7, 7] and d({}) == 7,
      [d({"posted_within_days": v}) for v in (1, "3", 7.0, 0, -5, 9999, "x", None, "")])
ddg = "https://html.duckduckgo.com/html/?q=site%3Ajobs.personio.de+%22dev%22+Germany"
w = discover.with_age
check("web search: day, week, month, year", [w(ddg, n).split("&df=")[1] for n in (1, 3, 7, 14, 30, 90)] == ["d", "w", "w", "m", "m", "y"])
check("the search words are not changed", w(ddg, 7).startswith(ddg + "&") and w(ddg, 7).count("?") == 1)
check("Indeed and StepStone", w("https://de.indeed.com/jobs?q=dev&l=Berlin", 3).endswith("&fromage=3")
      and w("https://www.stepstone.de/jobs/dev/in-berlin", 1).endswith("?ag=age_1") and w("https://www.stepstone.de/jobs/dev/in-berlin", 7).endswith("?ag=age_7")
      and w("https://www.stepstone.de/jobs/dev/in-berlin", 30) == "https://www.stepstone.de/jobs/dev/in-berlin")
check("a portal that already says it itself, or an unknown site: left alone", w(ddg + "&df=m", 1) == ddg + "&df=m"
      and w("https://jobs.example.com/search?q=dev", 3) == "https://jobs.example.com/search?q=dev" and w("https://notduckduckgo.com.example/?q=x", 3) == "https://notduckduckgo.com.example/?q=x"
      and w("not a link [", 3) == "not a link [")
check("the age goes into the address itself, not behind a # or a second ?",
      w("https://de.indeed.com/jobs?q=dev#results", 3) == "https://de.indeed.com/jobs?q=dev&fromage=3#results"
      and w("https://de.indeed.com/jobs?", 3) == "https://de.indeed.com/jobs?fromage=3", (w("https://de.indeed.com/jobs?q=dev#results", 3), w("https://de.indeed.com/jobs?", 3)))
seen = []
class Search:
    def goto(self, url, **k): seen.append(url)
    def wait_for_timeout(self, ms): pass
    def evaluate(self, js): return []
portals = [{"name": "A", "enabled": True, "search_url": ddg.replace("dev", "{keyword}").replace("Germany", "{location}"), "link_regex": "x", "max_links": 5},
           {"name": "B", "enabled": True, "search_url": "https://jobs.example.com/s?q={keyword}&age={days}", "link_regex": "x", "max_links": 5}]
discover.run(Search(), portals, {"keywords": ["C# Developer"], "countries": ["Germany"], "posted_within_days": 3}, lambda m: None, threading.Event())
check("the searches carry the days", len(seen) == 2 and seen[0].endswith("&df=w") and "C%23+Developer" in seen[0] and seen[1] == "https://jobs.example.com/s?q=C%23+Developer&age=3", seen)
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("CV PER JOB AND JOB AGE CORRECT")
