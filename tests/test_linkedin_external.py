"""A LinkedIn job without Easy Apply: the bot follows the Apply button to the company's site and
applies there. Fake pages only (tests/site/li_ext*.html -> job.html -> apply.html)."""
import os, sys, json, threading, http.server, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db, config, linkedin, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


BASE = "http://127.0.0.1:8767"
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8767), functools.partial(Quiet, directory=os.path.join(ROOT, "tests", "site")))
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright

# LinkedIn's redirect wrapper -> the company address; LinkedIn's own pages are never an apply target
u = linkedin._unwrap
checks = [
    (u("https://www.linkedin.com/redir/redirect/?url=https%3A%2F%2Fdemo.jobs.personio.de%2Fjob%2F123&urlhash=abc"), "https://demo.jobs.personio.de/job/123"),
    (u("https://www.linkedin.com/safety/go?url=https%3A%2F%2Fcareers.example.com%2Fjobs%2F7"), "https://careers.example.com/jobs/7"),
    (u("https://careers.example.com/jobs/7"), "https://careers.example.com/jobs/7"),
    (u("https://www.linkedin.com/jobs/view/123/"), ""), (u("https://de.linkedin.com/jobs/view/123/apply"), ""),
    (u(""), ""), (u("javascript:void(0)"), ""),
]
bad = [(i, got, exp) for i, (got, exp) in enumerate(checks) if got != exp]
for b in bad:
    print("FAIL unwrap", b)

P, S = config.get("profile"), config.get("skills")
assert config.get("run")["dry_run"] is True, "dry run must be ON by default"
jid = db.add_job(BASE + "/li_ext.html", "linkedin", "Senior .NET Developer")
job = db.q("SELECT * FROM jobs WHERE id=?", (jid,))[0]
st = lambda m: None
ON = {"linkedin_external": True, "captcha_wait_minutes": 0.1}
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()

    off = linkedin.apply(page, job, P, S, {"dry_run": True, "linkedin_external": False}, st)
    print("setting off:", off); assert off[0] == "skipped", off

    try:
        linkedin.apply(page, job, P, S, dict(ON, dry_run=True), st); raise SystemExit("expected questions")
    except forms.NeedAnswers:
        qs = db.q("SELECT id,text FROM questions"); print("asked:", [q["text"] for q in qs]); assert len(qs) == 2, qs
    for q in qs:
        db.answer_question(q["id"], "0" if "Kubernetes" in q["text"] else "Produkt")
    assert db.q("SELECT source FROM jobs WHERE id=?", (jid,))[0]["source"] == "linkedin_external"

    dry = linkedin.apply(page, job, P, S, dict(ON, dry_run=True), st)
    print("dry:", dry)
    assert dry[0] == "dry_run" and dry[1].startswith("on 127.0.0.1:8767"), dry
    assert page.locator("form#f").count() == 1 and page.inner_text("#out") == "", "dry run must NOT submit"
    assert len(ctx.pages) == 1, "the tab LinkedIn opened must be closed again"

    res = linkedin.apply(page, job, P, S, dict(ON, dry_run=False), st)
    print("real:", res); assert res[0] == "applied", res
    d = json.loads(page.inner_text("#out"))
    exp = {"first_name": "Alex", "last_name": "Sample", "email": P["email"], "salary": "65000", "german": "Grundkenntnisse (A1-A2)",
           "permit": "n", "years_csharp": "8", "years_k8s": "0", "team": "Produkt", "cv": "Alex_Sample_CV.pdf", "privacy": True, "pool": False}
    wrong = {k: (d.get(k), v) for k, v in exp.items() if d.get(k) != v}

    # an Apply link to a site that forces an account: stop and hand over, never go there
    jid2 = db.add_job(BASE + "/li_ext_account.html", "linkedin", "Cloud Engineer")
    job2 = db.q("SELECT * FROM jobs WHERE id=?", (jid2,))[0]
    try:
        linkedin.apply(page, job2, P, S, dict(ON, dry_run=False), st); raise SystemExit("expected NeedsYou")
    except forms.NeedsYou as e:
        print("account site:", e); assert "needs an account" in str(e) and "myworkdayjobs" in str(e), e
        assert "myworkdayjobs" not in page.url
    b.close()
if bad or wrong:
    print("MISMATCH:", wrong or bad); raise SystemExit(1)
print("LINKEDIN EXTERNAL FLOW CORRECT")
