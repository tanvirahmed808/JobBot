import os, sys, json, threading, http.server, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db, config, linkedin, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8766), functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.path.join(ROOT, "tests/site")))
srv.RequestHandlerClass.log_message = lambda *a: None
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
P, S = config.get("profile"), config.get("skills")
jid = db.add_job("http://127.0.0.1:8766/li.html", "linkedin_easy", "Senior .NET Developer")
job = db.q("SELECT * FROM jobs WHERE id=?", (jid,))[0]
st = lambda m: None
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context().new_page()
    try:
        linkedin.apply(page, job, P, S, {"dry_run": False}, st); raise SystemExit("expected question")
    except forms.NeedAnswers:
        qs = db.q("SELECT id,text FROM questions"); print("asked:", [q["text"] for q in qs]); assert len(qs) == 1 and "MLOps" in qs[0]["text"]
        db.answer_question(qs[0]["id"], "0")
    print("dry:", linkedin.apply(page, job, P, S, {"dry_run": True}, st))
    res = linkedin.apply(page, job, P, S, {"dry_run": False}, st); print("real:", res)
    d = json.loads(page.inner_text("#out")); print(d)
    exp = {"email":"alex.sample@example.com","phone":"3036976702","res":"new","csharp":"8","mlops":"0","german":"None","auth":"No","spons":"Yes","salary":"65000","follow":False}
    bad = {k:(d.get(k),v) for k,v in exp.items() if d.get(k)!=v}
    print("MISMATCH:", bad) if bad else print("LINKEDIN FLOW CORRECT")
    b.close()
