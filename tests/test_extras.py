"""One application per job, the yes-or-no list, the visa / word / salary filters, the report, the e-mail draft, AI drafts
(with a stand-in for the API: no real call is made) and reading the mailbox (with made-up mails: no mailbox is opened)."""
import os, sys, tempfile, time, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_extras_")
import app as web
from bot import ai, config, forms, mailbox, runner, tailor

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "eve@example.com", "name": "Eve Example", "password": "eve-password-1"})
db.use_user(1); config.ensure_defaults()
run = config.get("run")
check("new settings have safe defaults", run["one_per_company"] is True and run["review_below_percent"] == 0 and run["ai_drafts"] is False and run["read_mail"] is False and run["skip_no_sponsorship"] is False)

# ---- one application per job ----
check("title key ignores (m/w/d), city and punctuation", db.title_key("Senior Software Engineer .NET (all genders) - Augsburg") == db.title_key("Senior Software Engineer .NET (m/w/d), Berlin") == "senior software engineer .net")
a = db.add_job("https://x.example/1", "portal:P", "Senior Software Engineer .NET (all genders)", "Adesso SE", "Germany")
b = db.add_job("https://x.example/2", "portal:P", "Senior Software Engineer .NET (all genders) - Berlin", "adesso SE", "Germany")
d = db.add_job("https://x.example/3", "portal:P", "Data Engineer (m/w/d)", "Adesso SE", "Germany")
db.x("UPDATE jobs SET status='applied', applied_at=? WHERE id=?", (time.time(), a))
job = lambda i: db.q("SELECT * FROM jobs WHERE id=?", (i,))[0]
check("the same job in another city is found", db.same_job(job(b)) == a and db.same_job(job(d)) is None)
class Fake:
    calls = []
    def apply(self, page, j, *x): Fake.calls.append(j["id"]); return "applied", "ok"
real = runner.ats; runner.ats = Fake()
runner._apply_one(None, job(b), run)
check("... and not applied to twice", job(b)["status"] == "skipped" and "applied to already" in job(b)["note"] and Fake.calls == [], job(b)["note"])
runner._apply_one(None, job(d), run)
check("another job of the same company is applied to", job(d)["status"] == "applied" and Fake.calls == [d])

# ---- filters and the yes-or-no list ----
skills = {"Python": 5, "SQL": 5}
text = "We need Python, SQL, Java, Kubernetes and Go. Salary 45.000 - 55.000 € per year. We are unable to offer visa sponsorship for this role."
def gate(**kw):
    j = dict(job(d), source="portal:P")
    try:
        tailor.gate(j, dict(run, **kw), skills, text); return "ok"
    except tailor.NeedsReview as e: return "review: " + str(e)
    except tailor.NotForYou as e: return "skip: " + str(e)
check("nothing switched on: the job passes", gate() == "ok")
check("visa: a job that gives no sponsorship is left out", gate(skip_no_sponsorship=True).startswith("skip: the job says it gives no visa"), gate(skip_no_sponsorship=True))
check("words: a job with one of your words is left out", "contains 'kubernetes'" in gate(skip_if_text="SAP, kubernetes"), gate(skip_if_text="SAP, kubernetes"))
check("words: part of a word does not count", gate(skip_if_text="Kube, Jav") == "ok")
check("salary: read from the text", tailor.top_salary(text) == 55000 and tailor.top_salary("EUR 70k - 85k") == 85000 and tailor.top_salary("founded 2015, 12.000 employees, 3.500 € per month") is None, (tailor.top_salary(text), tailor.top_salary("EUR 70k - 85k")))
check("salary: below your minimum is left out, above is not", gate(min_salary_year=60000).startswith("skip: the job names a salary up to 55,000") and gate(min_salary_year=50000) == "ok", gate(min_salary_year=60000))
check("match 50%: under 'look first' goes on the list", gate(review_below_percent=60).startswith("review: match 50%"), gate(review_below_percent=60))
check("... under the minimum it is left out, above both it passes", gate(min_match_percent=55, review_below_percent=60).startswith("skip: match 50%") and gate(min_match_percent=20, review_below_percent=30) == "ok")
check("settings that need the job's text are known", tailor.reads(dict(run, review_below_percent=50)) and tailor.reads(dict(run, skip_if_text="x y z")) and not tailor.reads(run))
class Unsure:
    def apply(self, page, j, *x): raise tailor.NeedsReview("match 40% - under the 60% you want to look at first.")
e = db.add_job("https://x.example/5", "portal:P", "Platform Engineer", "Beta GmbH", "Germany")
runner.ats = Unsure()
check("the bot puts such a job on the list", runner._apply_one(None, job(e), run) == "review" and job(e)["status"] == "review")
st = c.get("/api/state").get_json()
check("the Dashboard counts it", st["review"] == 1)
c.post(f"/api/jobs/{e}/status", json={"status": "new"})
check("your yes: back in the queue, marked as approved", job(e)["status"] == "new" and job(e)["note"] == "approved by you")
db.x("UPDATE jobs SET source='portal:P' WHERE id=?", (e,))
try:
    tailor.gate(job(e), dict(run, review_below_percent=60, skip_no_sponsorship=True), skills, text); passed = True
except tailor.NotForYou:
    passed = False
check("a job you said yes to is not held back again", passed)
runner.ats = real

# ---- report ----
db.x("UPDATE jobs SET outcome='interview' WHERE id=?", (a,))
rp = c.get("/api/state").get_json()["report"]
place = next(g for g in rp if g["kind"] == "place"); country = next(g for g in rp if g["kind"] == "country")
check("report: answers by place and by country", place["applied"] == 2 and place["interview"] == 1 and country["name"] == "Germany" and country["interview"] == 1, rp)

# ---- e-mail draft ----
m = db.add_job("https://firma.example/job", "manual", "AI Engineer", "Firma")
db.x("UPDATE jobs SET status='needs_you', note=? WHERE id=?", ("this company takes applications by e-mail only (bewerbung@firma.example) - there is no form to fill", m))
r = c.get(f"/api/jobs/{m}/mail").get_json()
check("e-mail draft: address, subject and a letter with your name", r["ok"] and r["to"] == "bewerbung@firma.example" and "AI Engineer" in r["subject"] and "Eve Example" in r["body"] and "AI Engineer" in r["body"], r)
check("no address known: no draft", c.get(f"/api/jobs/{d}/mail").status_code == 404)
check("such jobs are their own group", web.need_kind(job(m)["note"]) == "email")

# ---- AI drafts (a stand-in for the API) ----
import anthropic
sent = {}
class FakeMessages:
    def create(self, **kw):
        sent.update(kw)
        return types.SimpleNamespace(stop_reason=sent.get("_stop", "end_turn"), content=[types.SimpleNamespace(type="thinking", thinking=""), types.SimpleNamespace(type="text", text="I built agents for five years.")])
class FakeClient:
    def __init__(self, **kw): sent["_key"] = kw.get("api_key"); self.beta = types.SimpleNamespace(messages=FakeMessages())
real_client = anthropic.Anthropic; anthropic.Anthropic = FakeClient
qid = db.ask("Why do you want to work here?", "textarea", [], d)
r = c.post(f"/api/questions/{qid}/draft", json={}).get_json()
check("AI drafts are off until you switch them on", not r["ok"] and "switched off" in r["error"] and not sent)
run2 = dict(run, ai_drafts=True, ai_api_key="test-key-not-real"); db.set_setting("run", run2)
r = c.post(f"/api/questions/{qid}/draft", json={}).get_json()
facts = " ".join(b["text"] for b in sent["system"])
check("a draft comes back", r["ok"] and r["text"] == "I built agents for five years.", r)
check("the request: your key, the model, the question, your skills, and the rule not to invent", sent["_key"] == "test-key-not-real" and sent["model"] == "claude-opus-5-6" and "Why do you want to work here?" in sent["messages"][0]["content"] and "Never invent" in facts and "Eve" in facts, (sent.get("model"), facts[:200]))
check("the draft is not saved as an answer", not db.q("SELECT answer FROM questions WHERE id=?", (qid,))[0]["answer"])
sent["_stop"] = "refusal"
check("a declined request says so", "declined" in c.post(f"/api/questions/{qid}/draft", json={}).get_json()["error"])
anthropic.Anthropic = real_client; db.set_setting("run", run)

# ---- mailbox (made-up mails) ----
now = time.time()
f = db.add_job("https://acme.jobs.personio.de/job/9", "portal:P", "Backend Developer (m/w/d)", "Acme Robotics GmbH", "Germany")
g = db.add_job("https://boards.greenhouse.io/zeta/jobs/1", "portal:P", "ML Engineer", "Zeta", "Germany")
for i in (f, g): db.x("UPDATE jobs SET status='applied', applied_at=?, outcome='' WHERE id=?", (now - 86400, i))
mail = lambda i, sender, subject, body, ts=None: {"id": i, "sender": sender, "subject": subject, "text": body, "ts": ts or now}
check("wording: rejection, invitation, plain receipt", mailbox.classify(mail("1", "", "Your application", "Unfortunately we decided to move forward with other candidates.")) == "rejected"
      and mailbox.classify(mail("2", "", "Ihre Bewerbung", "leider müssen wir Ihnen absagen")) == "rejected"
      and mailbox.classify(mail("3", "", "Next steps", "We would like to invite you to an interview next week.")) == "interview"
      and mailbox.classify(mail("4", "", "Thanks", "We received your application and will review it. If selected for an interview we will contact you.")) is None)
done = mailbox.apply_outcomes([
    mail("m1", "Acme Robotics Recruiting <no-reply@personio.de>", "Your application at Acme Robotics", "Unfortunately we will not be moving forward."),
    mail("m2", "Talent <jobs@zeta.io>", "Next steps", "We would like to schedule a call with you. Please share your availability."),
    mail("m3", "Someone <x@other.example>", "Newsletter", "Unfortunately our sale ended."),
    mail("m4", "Acme Robotics <hr@acme-robotics.com>", "Old news", "Unfortunately no.", ts=now - 5 * 86400)])
check("answers are written onto the right applications", sorted(done) == sorted([(f, "rejected"), (g, "interview")]) and job(f)["outcome"] == "rejected" and job(g)["outcome"] == "interview", done)
check("the same mail is not counted twice", mailbox.apply_outcomes([mail("m1", "Acme Robotics <a@b.c>", "Acme Robotics", "Unfortunately no")]) == [])
codes = [mail("c1", "Greenhouse <no-reply@greenhouse.io>", "Security code for your application to Ionos", "Your security code is 28632220. It expires soon."),
         mail("c2", "Shop <shop@other.example>", "Order 99887766", "Thanks for your order 99887766")]
check("security code: taken from the site's mail only", mailbox.code_in(codes, "job-boards.eu.greenhouse.io") == "28632220" and mailbox.code_in(codes[1:], "job-boards.eu.greenhouse.io") == "")
check("reading mail is off until you switch it on", not mailbox.configured(run) and mailbox.find_code(run, "x", now) == "")

# ---- the same question in other words: answered once, known everywhere ----
from bot import answers
P = dict(config.get("profile"), notice_period="30 days", address="", nationality="", gender="male")
opts = lambda *l: [{"jb": str(i), "label": x, "checked": False} for i, x in enumerate(l)]
dn = answers.decide({"kind": "radio", "label": "Kündigungsfrist", "required": True, "options": opts("4 Wochen zum Monatsende", "3 Monate zum Monatsende", "sofort")}, P, {})
check("notice period '30 days' picks '4 Wochen' in a list", dn and dn.get("action") == "choose_index" and dn["index"] == 0, dn)
check("... and nothing when two options say the same", answers.notice_option("30 days", ["1 month", "4 weeks"]) is None)
check("which answers belong in the profile", [answers.profile_key(x) for x in ("Straße und Hausnummer", "Straße", "Nationalität", "Most Recent Employer*", "PLZ", "Hausnummer", "Name of a reference")] == ["address", "address", "nationality", "current_employer", "postal_code", None, None])
q1 = db.ask("Straße und Hausnummer", "text", [], d)
check("an address you type as an answer is kept in the profile", c.post(f"/api/questions/{q1}", json={"answer": "Musterweg 12"}).get_json()["learned_profile"] == "address" and config.get("profile")["address"] == "Musterweg 12")
P2 = config.get("profile")
t = lambda label: (answers.decide({"kind": "text", "label": label, "required": True, "value": ""}, P2, {}) or {}).get("value")
check("... so every wording is answered from it", t("Straße *") == "Musterweg 12" and t("Street address") == "Musterweg 12" and t("Hausnummer") == "12" and t("Anschrift") == "Musterweg 12", (t("Straße *"), t("Hausnummer"), t("Anschrift")))
q2 = db.ask("Nationalität", "text", [], d); c.post(f"/api/questions/{q2}", json={"answer": "Pakistani"})
P3 = config.get("profile")
check("nationality: German wording too", (answers.decide({"kind": "text", "label": "Staatsangehörigkeit *", "required": True, "value": ""}, P3, {}) or {}).get("value") == "Pakistani")

print("\nEXTRAS CORRECT" if not bad else "\nFAILED: " + ", ".join(bad))
sys.stdout.flush(); os._exit(1 if bad else 0)
