"""One job, one page: with 1 try nothing is opened a second time, and the same job under a second link is not opened again."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_once_")
import app as web
from bot import ats, config, forms, linkedin, runner

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"}); c.get("/api/state")
RUN = dict(config.get("run"), page_retries=1, one_per_company=True, dry_run=False)
opened, why = [], ["no submit button found"]
def fake(page, job, *a):
    opened.append(job["id"])
    if why[0]: raise forms.NeedsYou(why[0])
    return "applied", ""
linkedin.apply = ats.apply = fake
def add(n, title="AI Consultant (m/w/d)", company="EY", source="linkedin"):
    return db.add_job(f"https://www.linkedin.com/jobs/view/{n}/", source, title, company, "Germany")
row = lambda i: db.q("SELECT * FROM jobs WHERE id=?", (i,))[0]
run = lambda i, r=RUN: runner._apply_one(None, row(i), r)

a = add(1)
check("one try: it goes to you at once, not back into the queue", run(a) == "needs_you" and row(a)["status"] == "needs_you" and opened == [a], row(a))
b = add(2); run(b)
check("the same job under a second link is not opened", opened == [a] and row(b)["status"] == "skipped" and f"#{a}" in row(b)["note"], row(b))
o1, o2 = add(3, title="Data Engineer"), add(4, company="KPMG"); run(o1); run(o2)
check("another title or another company is opened", opened == [a, o1, o2])
db.set_job(b, status="new", note="set by you"); run(b)
check("your own retry is always done", opened[-1] == b)
m = add(5, source="manual"); run(m)
check("a link you added yourself is always done", opened[-1] == m)
db.x("UPDATE jobs SET status='needs_answer' WHERE id=?", (o1,)); d = add(6, title="Data Engineer"); run(d)
check("also while the first one waits for an answer", d not in opened)
db.set_job(o1, status="new", note="answers received - retrying"); why[0] = ""; run(o1)
check("... and the first one goes on when it is answered", opened[-1] == o1 and row(o1)["status"] == "applied")
e = add(7); run(e, dict(RUN, one_per_company=False))
check("setting off: opened as before", opened[-1] == e)
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
