"""Dashboard: on which day the applications went where, overall and for the dates you pick. Throw-away data."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_days_")
import app as web
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

PORT = 8793
c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"})
c.get("/api/state"); db.set_setting("setup_done", True)
noon = lambda ago: time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1)) - ago * 86400
iso = lambda ago: time.strftime("%Y-%m-%d", time.localtime(noon(ago)))
def sent(n, url, ago, country):
    i = db.add_job(url, "linkedin" if "linkedin" in url else "manual", f"Job {n}", "X", country)
    db.x("UPDATE jobs SET status='applied', applied_at=? WHERE id=?", (noon(ago) if ago is not None else None, i)); return i
sent(1, "https://www.linkedin.com/jobs/view/1/", 0, "Germany"); sent(2, "https://acme.jobs.personio.de/job/2", 0, "Germany")
sent(3, "https://www.linkedin.com/jobs/view/3/", 1, "UK"); sent(4, "https://www.linkedin.com/jobs/view/4/", 10, "Germany"); sent(5, "https://careers.example.com/5", None, "")
db.add_job("https://www.linkedin.com/jobs/view/6/", "linkedin", "Waiting", "X", "Germany")

get = lambda q="": c.get("/api/applied" + q).get_json()
a = get()
check("overall: every application, newest day first, the ones without a day last", a["total"] == 5 and [(d["day"], d["n"]) for d in a["days"]] == [(iso(0), 2), (iso(1), 1), (iso(10), 1), ("", 1)], a)
check("each day says where", {p["place"]: p["n"] for p in a["days"][0]["places"]} == {"LinkedIn": 1, "Personio": 1} and sum(p["n"] for p in a["places"]) == 5)
check("and which countries", a["countries"][0] == {"country": "Germany", "n": 3})
d = get(f"?from={iso(1)}&to={iso(1)}")
check("one day", d["total"] == 1 and d["countries"] == [{"country": "UK", "n": 1}] and len(d["days"]) == 1, d)
check("from a day on", get(f"?from={iso(6)}")["total"] == 3)
check("a wrong date is refused", c.get("/api/applied?from=nonsense").status_code == 400)
check("not without a login", web.app.test_client().get("/api/applied").status_code == 401)

srv = make_server("127.0.0.1", PORT, web.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as p:
    br = p.chromium.launch(); pg = br.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"http://127.0.0.1:{PORT}/login")
    pg.evaluate("fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:'ann@example.com',password:'ann-password-1'})})")
    pg.wait_for_timeout(700); pg.goto(f"http://127.0.0.1:{PORT}/")
    pg.locator("#days", has_text="5 application(s) overall").wait_for(timeout=8000)
    check("the page lists the days", pg.locator("#days tr").count() == 5)
    pg.locator("button[onclick='dayRange(1, 1)']").click()
    pg.locator("#days", has_text="1 application(s) on these dates").wait_for(timeout=8000)
    pg.wait_for_timeout(5000)
    check("the chosen dates stay while the page renews itself", pg.locator("#dayFrom").input_value() == iso(1) and "1 application(s) on these dates" in pg.locator("#days").inner_text())
    check("the tiles still show the overall number", "5" in pg.locator("#tiles .k-applied b").inner_text())
    pg.locator("#days button", has_text="Show jobs").click(); pg.locator("#jobs", has_text="Job 3").wait_for(timeout=8000)
    check("Show jobs opens the jobs of that day only", "Job 1" not in pg.locator("#jobs").inner_text() and not errors, errors)
    br.close()
srv.shutdown()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
