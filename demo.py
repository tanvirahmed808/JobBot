"""Demo mode: the dashboard with a made-up person, companies and jobs, for a screenshot. Started by start_demo.bat.

It has a folder of its own (data_demo/) and an address of its own (port 5006). It never opens data/, it can only be looked
at (every change is refused), the bot cannot be started, and nothing is sent to any other computer."""
import os
import re
import shutil
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.abspath(os.environ.get("JOBBOT_DEMO_DATA") or os.path.join(HERE, "data_demo"))   # another one only for the tests
MARK = os.path.join(FOLDER, "THIS_IS_DEMO_DATA.txt")
# before anything of the bot is loaded: from here on it knows no other data folder than this one
os.environ["JOBBOT_DATA"] = FOLDER
for _k in ("JOBBOT_REMOTE_VIEW", "JOBBOT_PROXY", "JOBBOT_HTTPS"):
    os.environ.pop(_k, None)
PORT = int(os.environ.get("JOBBOT_DEMO_PORT", "5006"))


def fresh_folder():
    """The demo folder is made new at every start (so the dates are of today). Only a folder this file made is emptied."""
    if os.path.isdir(FOLDER) and os.listdir(FOLDER) and not os.path.exists(MARK):
        sys.exit(f"{FOLDER} was not made by the demo - it is left alone. Rename it, then start the demo again.")
    shutil.rmtree(FOLDER, ignore_errors=True)
    os.makedirs(FOLDER, exist_ok=True)
    with open(MARK, "w", encoding="utf-8") as f:
        f.write("Made-up data for screenshots. Made new at every start of start_demo.bat.\n")


with socket.socket() as _s:
    if _s.connect_ex(("127.0.0.1", PORT)) == 0:      # a second start must not empty the folder under the first one
        sys.exit(f"\n  The demo is running already:  http://127.0.0.1:{PORT}\n")
fresh_folder()
import app as dashboard                                   # noqa: E402
from bot import config, db, runner                        # noqa: E402

assert os.path.abspath(db.DATA) == os.path.abspath(FOLDER), "the demo must never touch the real data folder"

LABEL = "Demo data"
REFUSED = "This is the demo: it can only be looked at. The bot does not start and nothing is saved."
NETWORK = "JobNet"      # what the demo calls the big job network everywhere
PORTALS = ["CareerHub", "WorkBoard"]
COMPANIES = ["Example GmbH", "Example Software AG", "Sample Systems GmbH", "Demo Cloud GmbH", "Placeholder Labs", "Example Health GmbH",
             "Sample Retail AG", "Demo Finance Ltd", "Example Mobility GmbH", "Sample Energy BV", "Demo Logistics GmbH", "Example Media AG"]
TITLES = ["Senior .NET Developer", "Full Stack Developer (Angular / .NET)", "Backend Engineer C#", "Software Engineer Cloud", "Frontend Developer Angular",
          "Senior Software Engineer", "Azure Cloud Developer", "Web Developer", "Platform Engineer", "API Developer"]
PLACES = ["Germany", "Germany", "Germany", "Netherlands", "Austria", "Switzerland"]
PROFILE = {"first_name": "Demo", "last_name": "User", "email": "demo.user@example.com", "phone": "+49 000 0000000", "address": "Example Street 1",
           "city": "Example City", "postal_code": "00000", "country": "Germany", "dob": "1990-01-01", "nationality": "", "gender": "", "linkedin": "", "github": "",
           "website": "https://www.example.com", "current_title": "Senior Software Developer", "salary": "60000", "salary_currency": "EUR", "start_date": "",
           "notice_period": "30 days", "total_years": 8, "has_degree": True, "degree": "Bachelor of Science in Computer Science", "work_permit": True,
           "needs_sponsorship": False, "eu_citizen": False, "willing_to_relocate": True, "onsite_ok": True, "heard_from": "Job board",
           "languages": {"english": "C1", "german": "B1"}, "cv_path": "files/Demo_CV.txt", "cover_letter_path": ""}
SKILLS = {"C#": 8, ".NET": 8, "ASP.NET": 7, "Angular": 5, "TypeScript": 5, "SQL Server": 8, "Azure": 4, "Docker": 3, "Microservices": 5}


def fill():
    now, day = time.time(), 86400
    uid = db.create_user("demo.user@example.com", "Demo User", "!")     # no password fits this: nobody logs in, the demo is simply open
    db.use_user(uid)
    config.ensure_defaults()
    with open(os.path.join(db.user_dir(), "files", "Demo_CV.txt"), "w", encoding="utf-8") as f:
        f.write("Demo User\nThis is a made-up CV for the demo.\n")
    db.set_setting("profile", {**config.get("profile"), **PROFILE})
    db.set_setting("skills", SKILLS)
    db.set_setting("search", {**config.get("search"), "keywords": [".NET Developer", "Angular Developer", "Software Engineer"], "countries": ["Germany", "Netherlands", "Austria"]})
    db.set_setting("portals", [{"name": n, "enabled": True, "search_url": f"https://www.{n.lower()}.example/jobs?q={{keyword}}&l={{location}}",
                                "link_regex": "/job/", "max_links": 15, "login_url": ""} for n in PORTALS])
    db.set_setting("setup_done", True)
    plan = ["applied"] * 46 + ["new"] * 21 + ["needs_you"] * 5 + ["needs_answer"] * 3 + ["skipped"] * 6 + ["failed"] * 2
    why = {"needs_you": "captcha - please finish it yourself", "skipped": "no longer accepting applications", "failed": "the site did not answer (tried several times)",
           "needs_answer": "1 question(s) waiting in the Questions tab"}
    waiting = []
    for i, status in enumerate(plan):
        company, title, country = COMPANIES[(i * 5 + i // 12) % len(COMPANIES)], TITLES[(i * 7 + i // 10) % len(TITLES)], PLACES[(i * 5 + i // 6) % len(PLACES)]
        host = [f"www.{NETWORK.lower()}.example", f"www.{PORTALS[0].lower()}.example", f"careers.{re.sub('[^a-z]+', '-', company.lower())}.example",
                f"www.{NETWORK.lower()}.example", f"www.{PORTALS[1].lower()}.example"][i % 5]
        source = "portal:" + {0: NETWORK, 3: NETWORK, 1: PORTALS[0], 4: PORTALS[1]}.get(i % 5, PORTALS[0])
        at = now - (i // 6) * day * .9 - (i % 6) * 2300 - 600 if status == "applied" else now - i * 900
        outcome = {9: "interview", 17: "interview", 26: "rejected", 31: "interview", 38: "offer"}.get(i, "")
        jid = db.x("INSERT INTO jobs(source,url,title,company,location,status,note,created,updated,applied_at,site,score,outcome) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (source, f"https://{host}/job/{1000 + i}", title, company, country, status, why.get(status, ""), at - 5000, at,
                    at if status == "applied" else None, host if status == "applied" else "", 62 + (i * 13) % 37, outcome))
        if status == "needs_answer":
            waiting.append(jid)
    for jid, (q, kind, opts) in zip(waiting, [("How many years of experience do you have with Kubernetes?", "text", []), ("Which team would you like to join?", "select", ["Platform", "Product", "Data"]),
                                              ("Would you like to work four or five days a week?", "radio", ["Four days", "Five days"])]):
        db.ask(q, kind, opts, jid)
    for q, a in [("How many years of experience do you have with C#?", "8"), ("Are you willing to relocate?", "Yes"), ("What is your notice period?", "30 days"),
                 ("How did you hear about us?", "Job board")]:
        db.x("UPDATE questions SET answer=? WHERE id=?", (a, db.ask(q, "text", [], None)))
    lines = []
    for r in db.q("SELECT * FROM jobs WHERE status='applied' ORDER BY applied_at DESC LIMIT 12"):
        lines += [(r["applied_at"], "info", f"APPLIED: #{r['id']} {r['title']} - {r['company']}"), (r["applied_at"] - 50, "info", f"applying: #{r['id']} {r['title']}")]
    lines.append((now - 300, "info", "discovery finished: 21 new job(s)"))
    for ts, level, msg in sorted(lines):
        db.x("INSERT INTO log(ts,level,msg) VALUES(?,?,?)", (ts, level, msg))
    for k, text in enumerate(["answered from your Skills instead of asking: \"years of experience with Docker\" = 3", "learned: how the form of careers.example-gmbh.example opens"]):
        db.x("INSERT INTO improvements(ts,text) VALUES(?,?)", (now - (k + 1) * 7000, text))
    return uid


def no_name(text):
    """The name of the real job network appears nowhere in the demo - neither on the page nor in its source."""
    return re.sub(r"linkedin", lambda m: NETWORK if m.group(0)[0] == "L" else NETWORK.lower(), text, flags=re.I)


BADGE = f"""<style>#demoLabel {{ position:fixed; left:50%; bottom:14px; transform:translateX(-50%); z-index:9999; background:#b45309; color:#fff; font:600 15px/1.3 system-ui,sans-serif;
  padding:9px 20px; border-radius:999px; box-shadow:0 4px 14px rgba(0,0,0,.25); pointer-events:none; white-space:nowrap }} body {{ padding-bottom:56px }}</style>
<div id="demoLabel">{LABEL} - made-up person, companies and jobs</div>
<script>document.addEventListener('click', e => {{ const a = e.target.closest && e.target.closest('a[href]'); if (a && a.host !== location.host) {{ e.preventDefault(); e.stopPropagation(); }} }}, true);
  window.open = () => null;</script>"""


def build():
    """The dashboard as a demo: open without a login, read only, labelled."""
    db.PLATFORMS = [(re.escape(n.lower()) + r"\.example", n) for n in [NETWORK] + PORTALS]
    uid = fill()
    runner.start = lambda *a, **k: False
    runner.resume = lambda *a, **k: None

    def never(*a, **k):
        raise RuntimeError("the demo opens no browser")
    runner._launch = never
    app = dashboard.app
    user = db.get_user(user_id=uid)

    def demo_guard():
        from flask import jsonify, redirect, request, session
        if request.method not in ("GET", "HEAD"):
            return jsonify(ok=False, error=REFUSED), 403
        if request.path == "/login":
            return redirect("/")
        session["uid"], session["pv"] = uid, dashboard.stamp_of(user)

    def demo_page(r):
        if r.mimetype in ("text/html", "application/json", "text/csv", "text/plain") and not r.direct_passthrough:
            text = no_name(r.get_data(as_text=True))
            if r.mimetype == "text/html":
                text = text.replace("</body>", BADGE + "</body>").replace("<title>", f"<title>{LABEL} - ", 1)
            r.set_data(text)
        return r
    app.before_request_funcs.setdefault(None, []).insert(0, demo_guard)
    app.after_request(demo_page)
    app.config["SESSION_COOKIE_NAME"] = "jobbot_demo"      # the login of the real dashboard on the same PC stays as it is
    return app


if __name__ == "__main__":
    print(f"\n  JobBot DEMO (made-up data):  http://127.0.0.1:{PORT}\n")
    build().run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
