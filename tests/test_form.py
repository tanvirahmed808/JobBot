import os, sys, json, threading, http.server, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db, config, ats, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8766), functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.path.join(ROOT, "tests/site")))
srv.RequestHandlerClass.log_message = lambda *a: None
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
P, S = config.get("profile"), config.get("skills")
jid = db.add_job("http://127.0.0.1:8766/job.html", "manual")
job = db.q("SELECT * FROM jobs WHERE id=?", (jid,))[0]
st = lambda m: print("   status:", m)
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context().new_page()
    print("1) first run (dry run) - expect questions")
    try:
        print("   ->", ats.apply(page, job, P, S, {"dry_run": True, "captcha_wait_minutes": 0.1}, st)); raise SystemExit("expected NeedAnswers")
    except forms.NeedAnswers as e:
        qs = db.q("SELECT id,text,kind,options FROM questions"); [print("   Q:", q["text"], q["options"]) for q in qs]
        assert len(qs) == 2, qs
    for q in qs:
        db.answer_question(q["id"], "0" if "Kubernetes" in q["text"] else "Produkt")
    print("2) dry run after answers:", ats.apply(page, job, P, S, {"dry_run": True}, st)[0])
    print("3) real submit")
    res = ats.apply(page, job, P, S, {"dry_run": False, "captcha_wait_minutes": 0.1}, st)
    print("   ->", res)
    d = json.loads(page.inner_text("#out")); print(json.dumps(d, ensure_ascii=False))
    exp = {"first_name":"Alex","last_name":"Sample","email":P["email"],"phone":P["phone"],"birthday":"1993-01-10","salary":"65000",
           "available_from":"01.02.2027","german":"Grundkenntnisse (A1-A2)","permit":"n","relo":"y","years_csharp":"8","years_k8s":"0",
           "team":"Produkt","why":"","cv":"Alex_Sample_CV.pdf","cover":"Alex_Sample_Cover_Letter.pdf","privacy":True,"pool":False,"declined":True}
    bad = {k:(d.get(k),v) for k,v in exp.items() if d.get(k)!=v}
    print("MISMATCH:", bad) if bad else print("ALL FIELDS CORRECT, result:", res[0])
    b.close()
