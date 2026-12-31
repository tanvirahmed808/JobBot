"""The "Employment" and "Education" blocks of a form are filled from the CV that goes with it: company, title and dates of
the jobs you had - never with the date you could start the new one. Made-up CV, page made here."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
from bot import config, cvparse, db, forms
from playwright.sync_api import sync_playwright

bad = 0
def check(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print("OK  " if ok else "FAIL", name, "" if ok else f"-> {got!r}")

A = """Alex Sample
WORK EXPERIENCE
07/2026 – today  Senior Full Stack Developer
Sample Systems (SSY), Lahore, Pakistan
Project: Portal
● Built things.
01/2023 – 06/2026 Senior Developer
Demo Group, Abu Dhabi, UAE
EDUCATION
12/2013 – 11/2017 Bachelor of Science in Computer Science
Some University, Lahore
"""
B = """Alex Sample
EXPERIENCE
01/2023 – 06/2026
Abu Dhabi, UAE
(Remote)
Demo Group (ABC Projects), Senior Developer (.NET, Angular)
•Built things.
"""
C = """Alex Sample
EXPERIENCE
01/2023 – Present
Some words that name neither
•Built things.
11/2020 – 12/2022 Developer
Old Firm, Lahore
"""
where = db.user_dir()
def cv(name, text):
    with open(os.path.join(where, name), "w", encoding="utf-8") as f:
        f.write(text)
    return os.path.join(where, name)
a, b, c = cv("a.txt", A), cv("b.txt", B), cv("c.txt", C)
jobs, studies = cvparse.history(a)
check("date and title in one line, company below", [(j["company"], j["title"], j["start"], j["end"]) for j in jobs],
      [("Sample Systems (SSY)", "Senior Full Stack Developer", (2026, 7), None), ("Demo Group", "Senior Developer", (2023, 1), (2026, 6))])
check("studies are no job", studies, [{"start": (2013, 12), "end": (2017, 11)}])
check("company and title in one line below the place", [(j["company"], j["title"]) for j in cvparse.history(b)[0]], [("Demo Group", "Senior Developer")])
check("the newest job is not clear: nothing, instead of an older one", cvparse.history(c)[0], [])

MON = "".join(f"<option>{m}</option>" for m in ["Select...", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"])
def block(k, now=True):
    return f"""<fieldset><legend>Employment</legend>
<label for=co{k}>Company name*</label><input id=co{k} name=co{k} required><label for=ti{k}>Title*</label><input id=ti{k} name=ti{k} required>
<label for=sm{k}>Start date month*</label><select id=sm{k} name=sm{k} required>{MON}</select><label for=sy{k}>Start date year*</label><input id=sy{k} name=sy{k} type=number required>
<label for=em{k}>End date month*</label><select id=em{k} name=em{k} required>{MON}</select><label for=ey{k}>End date year*</label><input id=ey{k} name=ey{k} type=number required>
{f'<label><input type=checkbox name=now{k}>Current role</label>' if now else ''}</fieldset>"""
EDU = f"""<fieldset><label for=school>School</label><input id=school name=school><label for=esm>Start date month*</label><select id=esm name=esm required>{MON}</select>
<label for=esy>Start date year*</label><input id=esy name=esy required><label for=eey>End date year*</label><input id=eey name=eey required></fieldset>"""
page_of = lambda body: "<!doctype html><html><body><form>" + body + "<button>Submit application</button></form></body></html>"
VALUES = "() => Object.fromEntries([...document.querySelectorAll('input,select')].map(e => [e.name, e.type == 'checkbox' ? e.checked : e.tagName == 'SELECT' ? e.options[e.selectedIndex].text : e.value]))"
P, S = config.get("profile"), config.get("skills")

with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_context().new_page()
    n = 0
    def run(body, path):
        global n
        n += 1
        job = db.add_job(f"http://127.0.0.1/history{n}", "manual")
        page.set_content(page_of(body))
        try:
            forms.fill(page, job, dict(P, cv_path=path, start_date="2027-01-25"), S)
            err = ""
        except (forms.NeedsYou, forms.NeedAnswers) as e:
            err = type(e).__name__
        return page.evaluate(VALUES), err
    v, err = run(block(1) + block(2) + EDU, a)
    check("the job of today: its own start, \"Current role\" ticked, no end", ([v[k] for k in ("co1", "ti1", "sm1", "sy1", "em1", "ey1", "now1")], err),
          (["Sample Systems (SSY)", "Senior Full Stack Developer", "July", "2026", "Select...", "", True], ""))
    check("the second block gets the job before", [v[k] for k in ("co2", "ti2", "sm2", "sy2", "em2", "ey2", "now2")],
          ["Demo Group", "Senior Developer", "January", "2023", "June", "2026", False])
    check("the dates of the school", [v[k] for k in ("esm", "esy", "eey")], ["December", "2013", "2017"])
    v, err = run(block(1, now=False), a)
    today = time.localtime()
    check("no box for a job of today: until this month", (v["em1"][:3], v["ey1"], err), (time.strftime("%b", today) if today.tm_mon != 5 else "May", str(today.tm_year), ""))
    v, err = run(block(1), c)
    check("not clear in the CV: nothing is guessed", (v["co1"], v["sy1"], err), ("", "", "NeedsYou"))
    v, err = run("<label for=start>Earliest start date*</label><input id=start name=start type=date required>", a)
    check("the start date of the new job is still the one of your profile", (v["start"], err), ("2027-01-25", ""))
    check("nothing of it became a saved question", db.q("SELECT text FROM questions WHERE text LIKE 'Start date%' OR text LIKE 'Company name%' OR text LIKE 'Title%'"), [])
    br.close()
print("FAILED" if bad else "ALL OK")
sys.exit(1 if bad else 0)
