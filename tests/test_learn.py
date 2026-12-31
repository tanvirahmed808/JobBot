"""The bot learns: where the fixed wordings find no Apply button it tries what else looks like one and remembers,
per site, what opened the form; and in a tab left open for you it notes the button you press and the answers you
type, and does that itself next time. Throw-away data folder; pages are made here, nothing is opened on the internet."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_learn_")
from bot import ats, config, forms, runner
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

uid = db.create_user("l@example.com", "L", "x")
db.use_user(uid); db.init(); config.ensure_defaults()
run = config.get("run")
db.set_setting("profile", dict(config.get("profile"), first_name="Lea", last_name="Test", full_name="Lea Test", email="l@example.com", nationality=""))
check("learning is on unless you switch it off", run.get("self_learn") is True and run.get("learn_from_me") is True)

FORM = """<form id=f style="display:none"><label for=n>Name</label><input id=n><label for=e>E-Mail</label><input id=e type=email>
  <label for=fw>Which web framework do you like most?</label><input id=fw>
  <label for=nat>Nationality</label><input id=nat>
  <label for=pw>Password</label><input id=pw type=password>
  <label for=sec>Security code</label><input id=sec>
  <label for=sh>Preferred shift</label><select id=sh><option value="">-</option><option value=a>Early shift</option><option value=b>Late shift</option></select>
  <input type=file name=cv><button type=button onclick="document.body.innerHTML='<h1>Thank you for your application</h1>'">Send it</button></form>"""
def site(button, opens=True):
    return f"""<html><body><h1>Developer</h1><script>window.hit = []</script>
      <a href="#" onclick="hit.push('li');return false">Apply with LinkedIn</a> <button onclick="hit.push('login')">Login to apply</button>
      <button onclick="hit.push('alert')">Job alert for applications</button>
      <button onclick="hit.push('x');{"document.getElementById('f').style.display='block'" if opens else ""}">{button}</button>{FORM}</body></html>"""
pages = {"a.example.com": site("Werde Teil des Teams - jetzt mitmachen"), "b.example.com": site("Los!"), "c.example.com": site("Interesse? Hier entlang", opens=False)}

with sync_playwright() as p:
    br = p.chromium.launch(headless=True)
    ctx = br.new_context()
    ctx.expose_binding("jbTell", runner._heard); ctx.add_init_script(runner.LEARN_JS)
    ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=pages.get(db.host(r.request.url), "<html></html>")))
    pg = ctx.new_page()

    # ---- by itself ----
    j1 = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://a.example.com/job/9", "Old one", "needs_you", db.NO_FORM_NOTE))
    j2 = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://other.example.com/job/9", "Elsewhere", "needs_you", db.NO_FORM_NOTE))
    pg.goto("https://a.example.com/job/1")
    b = pg.evaluate(ats.BUTTONS_JS)
    check("the fixed wordings find no Apply button on this page", not b["open"] and not b["next"], b)
    got = ats.find_form(pg, run)
    hit = pg.evaluate("() => window.hit")
    check("the bot finds the button that opens the form by itself", got is pg and ats.has_form(forms.extract(pg)), hit)
    check("... without pressing LinkedIn, Login or the job alert", hit == ["x"], hit)
    check("... and remembers it for this site", db.recall("a.example.com", "open")[0] == "Werde Teil des Teams - jetzt mitmachen", db.learned())
    st = {r["id"]: r["status"] for r in db.q("SELECT id, status FROM jobs")}
    check("earlier jobs of that site are NOT sent again by the bot itself (you may have sent them by hand) - it says they can be tried again",
          st[j1] == "needs_you" and st[j2] == "needs_you" and any("Try again" in i["text"] and "a.example.com" in i["text"] for i in db.improvements()), st)
    pg.goto("https://a.example.com/job/2"); ats.find_form(pg, run)
    check("the next job there: the learned button again, counted", db.recall("a.example.com", "open")[1] >= 2, db.learned())
    pg.goto("https://c.example.com/job/1")
    check("a button that opens nothing: no form, nothing learned", ats.find_form(pg, run) is None and db.recall("c.example.com", "open")[0] is None)
    db.remember("c.example.com", "open", "Interesse? Hier entlang"); pg.goto("https://c.example.com/job/1"); ats.find_form(pg, run)
    check("what was learned and stopped working is forgotten", db.recall("c.example.com", "open")[0] is None)

    db.forget("a.example.com")
    fresh = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://a.example.com/job/3", "Dev", "new", ""))
    try:
        res = ats.apply(pg, {"id": fresh, "url": "https://a.example.com/job/3", "title": "Dev", "note": ""}, config.get("profile"), config.get("skills"), dict(run, dry_run=True), lambda t: None)
    except Exception as e:
        res = f"{type(e).__name__}: {e}"
    check("a whole application: the form is found and filled instead of 'no Apply button found'",
          "no application form" not in str(res) and "could not find" not in str(res) and db.recall("a.example.com", "open")[0], res)
    # a form inside a frame (the applicant system of the company, built into its page)
    pages["frame.example.com"] = "<html><body><h1>Developer</h1><iframe src='https://consent.cookiebot.example/x' width=10 height=10></iframe><iframe src='https://boards.ats.example/embed/job_app?for=acme' width=600 height=400></iframe></body></html>"
    pages["boards.ats.example"] = "<html><body><form><label for=e>E-Mail</label><input id=e type=email><input name=n><input type=file name=cv><button type=submit>Submit application</button></form></body></html>"
    pages["consent.cookiebot.example"] = "<html><body><form><input type=email><button>Accept</button></form></body></html>"
    pg.goto("https://frame.example.com/job/1"); pg.wait_for_timeout(600)
    check("the page itself shows no form, the form is in a frame: its own address is found (not the cookie frame)",
          not ats.has_form(forms.extract(pg)) and ats.framed_form(pg) == "https://boards.ats.example/embed/job_app?for=acme", ats.framed_form(pg))
    fj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://frame.example.com/job/1", "Dev", "new", ""))
    try:
        res = ats.apply(pg, {"id": fj, "url": "https://frame.example.com/job/1", "title": "Dev", "note": ""}, config.get("profile"), config.get("skills"), dict(run, dry_run=True), lambda t: None)
    except Exception as e:
        res = f"{type(e).__name__}: {e}"
    check("a whole application there: the form in the frame is opened and filled", "no application form" not in str(res) and "boards.ats.example" in pg.url, res)

    # ---- from you ----
    job = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://b.example.com/job/1", "B job", "needs_you", db.NO_FORM_NOTE))
    waits = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://z.example.com/job/1", "Waits", "needs_answer", ""))
    qid = db.ask("Which web framework do you like most?", "text", [], waits)
    other = ctx.new_page(); other.goto("https://b.example.com/job/7"); other.click("text=Los!")
    pg.goto("https://b.example.com/job/1")
    check("'Los!' is nothing the bot would try by itself", ats.find_form(pg, run) is None and db.recall("b.example.com", "open")[0] is None)
    pg.goto("https://b.example.com/job/1")
    runner._watch_tab(pg, {"id": job})
    pg.click("text=Los!")
    for sel, text in (("#fw", "Flask"), ("#nat", "Pakistani"), ("#pw", "hunter2secret"), ("#sec", "991122"), ("#n", "Somebody Else")):
        pg.click(sel); pg.keyboard.type(text); pg.keyboard.press("Tab")
    pg.select_option("#sh", "b") if False else (pg.focus("#sh"), pg.keyboard.press("ArrowDown"), pg.keyboard.press("ArrowDown"), pg.keyboard.press("Tab"))
    pg.wait_for_timeout(300)
    runner.learn_from_tabs(run)
    check("you pressed 'Los!' in the open tab and the form came: learned for this site", db.recall("b.example.com", "open")[0] == "Los", db.learned())
    check("... what you do in a tab that was not left open for you is not noted", len(runner._watch.of(uid)) == 1)
    bank = {r["text"]: r["answer"] for r in db.q("SELECT text, answer FROM questions")}
    check("an answer you typed is kept with your answers", bank.get("Which web framework do you like most?") == "Flask", bank)
    check("... and the job that waited for exactly that answer goes on", db.q("SELECT status FROM jobs WHERE id=?", (waits,))[0]["status"] == "new")
    check("an answer that belongs in the profile goes there", config.get("profile").get("nationality") == "Pakistani", config.get("profile").get("nationality"))
    check("passwords and codes are never kept", not any("hunter2" in str(v) or "991122" in str(v) for v in list(bank.values()) + [str(config.get("profile")), str(db.learned())]), bank)
    check("what the bot knows already (your name) is not saved again", "Name" not in bank, bank)
    check("a choice you made in a list is kept too", bank.get("Preferred shift") in ("Early shift", "Late shift"), bank)
    pg.goto("https://b.example.com/job/2"); 
    check("next job on that site: the bot presses 'Los!' itself", ats.find_form(pg, run) is pg and ats.has_form(forms.extract(pg)))
    pg.goto("https://b.example.com/job/1"); runner._watch_tab(pg, {"id": job}); pg.click("text=Los!")
    runner.learn_from_tabs(run)
    check("not sent yet: the job still waits for you", db.q("SELECT status FROM jobs WHERE id=?", (job,))[0]["status"] == "needs_you")
    pg.click("text=Send it"); pg.wait_for_timeout(200); runner.learn_from_tabs(run)
    r = db.q("SELECT status, note FROM jobs WHERE id=?", (job,))[0]
    check("you sent it yourself in the open tab: marked as applied", r["status"] == "applied" and "open tab" in r["note"], dict(r))
    # a site with words of its own for "sent": the bot does not know them, you press "I applied", it learns them
    pages["d.example.com"] = site("Los!").replace("Thank you for your application", "Geschafft - deine Unterlagen sind jetzt bei uns")
    dj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://d.example.com/job/1", "D job", "needs_you", "Send was clicked but the site did not confirm"))
    pg.goto("https://d.example.com/job/1"); runner._watch_tab(pg, {"id": dj}); pg.click("text=Los!"); pg.click("text=Send it"); pg.wait_for_timeout(200)
    runner.learn_from_tabs(run)
    check("words for 'sent' the bot does not know: the job still waits", db.q("SELECT status FROM jobs WHERE id=?", (dj,))[0]["status"] == "needs_you" and not ats.is_success(pg))
    db.set_job(dj, "applied", "marked by you"); runner.learn_from_tabs(run)
    check("you press 'I applied': the bot learns this site's words for 'sent'", db.recall("d.example.com", "success")[0] == "Geschafft - deine Unterlagen sind jetzt bei uns" and ats.is_success(pg), db.learned())
    pg.goto("https://d.example.com/job/2")
    check("... and does not see them where they are not", not ats.is_success(pg))
    # a Send button in words no fixed rule knows
    def form_page(buttons):
        return "<html><body><form><label for=e>E-Mail</label><input id=e type=email><input type=file name=cv><input name=n>" + buttons + "</form><button type=submit>Outside</button></body></html>"
    pg.set_content(form_page("<button type=button>Datei hochladen</button><button type=submit>Ab die Post</button><button type=submit>Abbrechen</button>"))
    check("the fixed wordings do not know this Send button", not pg.evaluate(ats.BUTTONS_JS)["submit"])
    alt = pg.evaluate(ats.SEND_JS, None)
    check("the one submit button of the form itself is taken - not Cancel, not Upload, not a button outside the form", alt and alt["text"] == "Ab die Post", alt)
    pg.set_content(form_page("<button type=submit>Ab die Post</button><button type=submit>Und los</button>"))
    check("two of them and nothing learned: the bot does not choose", pg.evaluate(ats.SEND_JS, None) is None)
    check("... with the wording learned for this site it does", (pg.evaluate(ats.SEND_JS, "und los") or {}).get("text") == "Und los")
    pg.set_content("<html><body><form><input name=q><button type=submit>Finden</button></form></body></html>")
    check("a form without an e-mail field (a search box) is never sent", pg.evaluate(ats.SEND_JS, None) is None)
    off = dict(run, learn_from_me=False)
    # ---- setting "Answer new questions by itself": your own defaults, never for what must be true about you ----
    from bot import answers as _an
    R = {"auto_answer": True, "auto_experience": "Yes", "auto_years": "3", "auto_text": "Happy to tell you more in a call."}
    da = lambda t, k="text", o=(): _an.default_answer(t, k, list(o), R)
    check("defaults: yes/no about experience, years with a skill, a written answer",
          da("Do you have hands-on experience with Rust?", "radio", ["Yes", "No"]) == "Yes" and da("Hast du Erfahrung mit Kafka? *", "select", ["Bitte wählen", "Ja", "Nein"]) == "Ja"
          and da("How many years of work experience do you have with Rust?") == "3" and da("What makes our product interesting to you?", "textarea") == R["auto_text"])
    check("defaults are never used for permits, visa, citizenship, salary, consents, where you live - and never to pick from a list of other answers",
          all(da(t, k, o) is None for t, k, o in (("Are you legally authorized to work in the United States?", "radio", ["Yes", "No"]),
              ("Will you now or in the future require sponsorship?", "radio", ["Yes", "No"]), ("Are you a US citizen?", "radio", ["Yes", "No"]),
              ("What is your salary expectation?", "text", []), ("I agree to the privacy policy", "radio", ["Yes", "No"]), ("Do you speak Portuguese?", "radio", ["Yes", "No"]),
              ("Have you ever been convicted of an offense?", "select", ["Yes", "No"]), ("Which best describes your experience with AWS?", "select", ["None", "Some", "Expert"]),
              ("Do you currently live in NJ?", "radio", ["Yes", "No"]), ("Search", "text", []), ("Password", "text", []), ("How would you rate your SQL skills on a scale from 1-5?", "text", []))))
    check("... and not at all while the setting is off (it is off unless you switch it on)",
          _an.default_answer("Do you have experience with Rust?", "radio", ["Yes", "No"], dict(R, auto_answer=False)) is None and config.DEFAULT_RUN["auto_answer"] is False)
    pages["auto.example.com"] = """<html><body><form><label for=n>Name</label><input id=n required><label for=e>E-Mail</label><input id=e type=email required>
      <fieldset><legend>Do you have hands-on experience with Rust? *</legend><label><input type=radio name=r value=y required> Yes</label><label><input type=radio name=r value=n> No</label></fieldset>
      <label for=y>How many years of work experience do you have with Rust? *</label><input id=y required>
      <fieldset><legend>Have you ever been convicted of a criminal offense? *</legend><label><input type=radio name=w value=y required> Yes</label><label><input type=radio name=w value=n> No</label></fieldset>
      <button type=submit>Send</button></form></body></html>"""
    aj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://auto.example.com/job/1", "Auto", "new", ""))
    db.set_setting("run", dict(config.get("run"), **R)); db.x("DELETE FROM improvements")
    pg.goto("https://auto.example.com/job/1")
    try:
        forms.fill(pg, aj, config.get("profile"), {})
        r_auto = "filled"
    except Exception as e:
        r_auto = type(e).__name__
    open_q = [r["text"] for r in db.q("SELECT text FROM questions WHERE (answer IS NULL OR answer='')")]
    check("on a form: the two questions are answered by your defaults and filled in, only the one about a conviction is asked",
          r_auto == "NeedAnswers" and len(open_q) == 1 and "convicted" in open_q[0] and pg.evaluate("() => document.querySelector('input[name=r][value=y]').checked")
          and pg.input_value("#y") == "3" and not pg.evaluate("() => !!document.querySelector('input[name=w]:checked')"), (r_auto, open_q))
    check("... each one is listed under Improvements and kept on the Questions tab, where you can change it",
          sum("answered by your default" in i["text"] for i in db.improvements()) == 2 and db.bank_answer("How many years of work experience do you have with Rust? *") == "3")
    db.set_setting("run", dict(config.get("run"), auto_answer=False)); db.x("DELETE FROM questions WHERE text LIKE '%Rust%' OR text LIKE '%convicted%'")
    # ---- "auto_experience" = cv: the answer comes from Skills and CV ----
    CV = ("Senior .NET developer. Built REST APIs with C#, .NET 9 and SQL Server, Angular front ends, Redis caching and Azure DevOps pipelines. "
          "Developed modules for a hospital management system and an ERP. LLM integration with GPT-4o and prompt engineering in client projects. ") * 3
    SK = {"C#": 8, "SQL Server": 8, "PostgreSQL": 1, "Angular": 6, "Azure": 1, "Artificial Intelligence (AI)": 2}
    PR = {"country": "Pakistan", "city": "Lahore", "total_years": 8, "current_title": "Senior Developer", "work_permit": False, "needs_sponsorship": False}
    cvr = {"auto_answer": True, "auto_unclear": False, "auto_experience": "cv", "auto_years": "", "auto_text": ""}
    by = lambda t, k="radio", o=("Yes", "No"), told=(), run_=None: _an.default_answer(t, k, list(o) if k in ("radio", "select") else [], run_ or cvr, PR, SK, CV, told)
    check("from the CV: a technology that is in it is Yes, one that is not is No",
          by("Have you worked with Redis?") == "Yes" and by("Do you have hands-on experience implementing LaunchDarkly, including feature flags?") == "No"
          and by("Have you worked with any of the following: Databricks, Snowflake or Palantir?") == "No" and by("Have you worked with Redis or Snowflake?") == "Yes",
          (by("Have you worked with Redis?"), by("Do you have hands-on experience implementing LaunchDarkly, including feature flags?")))
    check("... years: databases are the years with SQL Server, something unknown is 0, your profession is your years in total",
          by("How many years of work experience do you have with Databases?", "text") == "8" and by("How many years of work experience do you have with ServiceNow?", "text") == "0"
          and by("How many years of Information Technology experience do you currently have?", "text") == "8"
          and by("How many years of experience do you have with ServiceNow?*", "select", ("Select an option", "0-1 Year", "2-4 Years", "5+ Years")) == "0-1 Year")
    check("... unclear is asked: healthcare with a hospital system in the CV, half of a list, project management, years of something only named in the CV, sales",
          all(v is None for v in (by("Do you have experience working in the healthcare industry?"), by("Do you have experience with Redis and Snowflake?"),
              by("How many years of Project Management experience do you have?", "text"), by("How many years of experience do you have with Redis?", "text"),
              by("Do you have B2B or SaaS sales experience?"), by("How many years of work experience do you have with AI Strategy?", "text"))))
    check("... without a readable CV nothing is concluded from what is missing", _an.default_answer("Have you worked with Snowflake?", "radio", ["Yes", "No"], cvr, PR, SK, "", ()) is None)
    told = [("Have you ever signed a non-compete agreement? *", "No"), ("Are you willing to sign a non-compete?", "Yes")]
    check("the same fact in other words: your earlier No about a non-compete is used, never for \"are you willing to sign one\", and nothing without an earlier answer",
          by("Are you currently bound by a noncompete or similar agreement?*", "select", ("Select an option", "Yes", "No", "Unsure"), told) == "No"
          and by("Are you willing to sign a non-compete?", told=told[:1]) is None and by("Do you have a non-competition agreement?") is None
          and by("Have you been a government employee in the past five (5) years?") is None)
    check("\"why this job\" is a few sentences from the profile, a question about something else is asked",
          "8 years" in (by("Why do you want to work at our company?", "textarea") or "") and by("Which of our core values resonates most with you and why?", "textarea") is None)
    yn = lambda t, p_=PR: _an.yes_no(_an.question(t), p_)
    check("facts of the profile: local to Texas - No from Pakistan; authorized without restriction - No without a permit; without sponsorship is asked",
          yn("are you local to Texas ...?") is False and yn("Are you legally authorized to work in the United States without restriction?* Required") is False
          and yn("Are you eligible to work in the U.S. without visa sponsorship?") is None and yn("Are you legally authorized to work in the United States without restriction?", dict(PR, work_permit=True)) is not False
          and yn("Are you local to Texas?", dict(PR, country="United States")) is None and yn("Do you need sponsorship to work without restriction?") is not True)
    check("a box called Search, Enter or Password is no question: never answered from the answer bank",
          (db.x("INSERT INTO questions(qkey,text,kind,options,answer,created) VALUES(?,?,'text','[]','8',0)", (db.qkey("Search"), "Search")) or True) and db.bank_answer("Search") is None)
    db.x("DELETE FROM questions WHERE text='Search'")
    pages["follow.example.com"] = """<html><body><form><label for=n>Name</label><input id=n required><label for=e>E-Mail</label><input id=e type=email required>
      <fieldset><legend>Have you worked with Snowflake or Databricks? *</legend><label><input type=radio name=r value=y required> Yes</label><label><input type=radio name=r value=n> No</label></fieldset>
      <label for=w>If yes, which of these technologies do you have experience with? *</label><input id=w required>
      <button type=submit>Send</button></form></body></html>"""
    fj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://follow.example.com/job/1", "Follow", "new", ""))
    db.set_setting("run", dict(config.get("run"), **cvr)); real_cv = config.cv_text; config.cv_text = lambda: CV
    pg.goto("https://follow.example.com/job/1")
    try:
        forms.fill(pg, fj, config.get("profile"), SK); r_f = "filled"
    except Exception as e:
        r_f = f"{type(e).__name__}: {e}"
    check("on a form: Snowflake is answered No from the CV, and \"If yes, which ones?\" after it gets N/A - which is not kept as your answer",
          r_f == "filled" and pg.evaluate("() => document.querySelector('input[name=r][value=n]').checked") and pg.input_value("#w") == "N/A"
          and not db.q("SELECT 1 FROM questions WHERE text LIKE 'If yes, which%'"), (r_f, pg.input_value("#w")))
    wj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://follow.example.com/job/2", "Waits", "needs_answer", ""))
    db.ask("How many years of work experience do you have with ServiceNow?", "text", [], wj)
    n_open = forms.answer_open(config.get("run"), config.get("profile"), SK)
    check("switched on later: a question that waits is answered and its job goes back into the queue",
          n_open >= 1 and db.bank_answer("How many years of work experience do you have with ServiceNow?") == "0" and db.q("SELECT status FROM jobs WHERE id=?", (wj,))[0]["status"] == "new", n_open)
    config.cv_text = real_cv
    db.x("DELETE FROM jobs WHERE id IN (?,?)", (fj, wj)); db.x("DELETE FROM job_questions WHERE job_id IN (?,?)", (fj, wj))
    # a list without the answer you usually give ("LinkedIn"): the entry that says the same
    pages["heard.example.com"] = """<html><body><form><label for=e>E-Mail</label><input id=e type=email required>
      <label for=h>How did you hear about us? *</label><select id=h required><option>Please select</option><option>Flyer</option><option>Other</option></select>
      <button type=submit>Send</button></form></body></html>"""
    pg.goto("https://heard.example.com/job/1"); db.set_setting("run", dict(config.get("run"), auto_unclear=True))
    try:
        forms.fill(pg, fj, dict(config.get("profile"), heard_from="LinkedIn"), SK); r_h = pg.input_value("#h")
    except Exception as e:
        r_h = f"{type(e).__name__}: {e}"
    check("on a form: the place you say is not in the list, Other is taken instead of asking", r_h == "Other", r_h)
    db.set_setting("run", dict(config.get("run"), auto_answer=False)); db.x("DELETE FROM questions WHERE text LIKE '%Snowflake%' OR text LIKE '%ServiceNow%'")
    # ---- LinkedIn does not go on: the box that was left empty as "optional" is needed ----
    from bot import linkedin as _li
    LI = """<html><body><main><h1>Dev</h1><button onclick="open1()">Easy Apply</button></main><div id=d></div><script>
      let step = 1; const d = document.getElementById('d');
      function open1() { d.innerHTML = '<div role=dialog style="height:300px"><p>Apply to Acme</p><div id=b></div><button onclick="next()">' + (step < 2 ? 'Next' : 'Submit application') + '</button></div>';
        document.getElementById('b').innerHTML = step < 2 ? BODY : '<p>Review your application</p>'; }
      const BODY = `%s`;
      function next() { if (step == 2) { document.body.innerHTML = '<div role=dialog>Your application was sent to Acme</div>'; return; }
        const i = document.querySelector('#b input'); if (NEVER || !i.value) { i.setAttribute('aria-invalid', 'true'); document.getElementById('er').innerText = 'Enter a whole number'; return; } step = 2; open1(); }
      const NEVER = %s;</script></body></html>"""
    box = '<label for=q>How many years of work experience do you have with ServiceNow?</label><input id=q aria-describedby=er><span id=er></span>'
    pages["li1.example.com"], pages["li2.example.com"] = LI % (box, "false"), LI % (box, "true")
    db.set_setting("run", dict(config.get("run"), skip_optional=True))
    db.x("INSERT INTO questions(qkey,text,kind,options,answer,created) VALUES(?,?,'text','[]',NULL,0)", (db.qkey("How many years of work experience do you have with ServiceNow?"), "How many years of work experience do you have with ServiceNow?"))
    lrun = dict(config.get("run"), dry_run=False)
    def li(host, n=[0]):
        n[0] += 1
        lid = db.x("INSERT INTO jobs(url,title,company,source,status,note,created,updated) VALUES(?,?,?,?,?,?,0,0)", (f"https://{host}/job/{n[0]}", "Dev", "Acme", "linkedin", "new", ""))
        try:
            return _li.apply(pg, db.q("SELECT * FROM jobs WHERE id=?", (lid,))[0], config.get("profile"), {}, lrun, lambda m: None)[0]
        except Exception as e:
            return f"{type(e).__name__}: {e}"
    first = li("li1.example.com")
    db.x("UPDATE questions SET answer='0' WHERE text LIKE '%ServiceNow%'")
    check("LinkedIn stays on the step because of a box that is not marked as required: the question is asked instead of \"stuck\", and with the answer the application goes out",
          first.startswith("NeedAnswers") and li("li1.example.com") == "applied", first)
    second = li("li2.example.com")
    check("... and when it still does not go on, the note names the box and what LinkedIn says", "NeedsYou" in second and "Enter a whole number" in second, second)
    shut = "<html><body><main><h1>Dev</h1><button>Easy Apply</button></main>%s</body></html>"
    pages["li3.example.com"] = shut % "<div role=alert>Something went wrong with this job</div>"
    pages["li4.example.com"] = shut % "<div role=dialog>We limit daily submissions to help each application get attention. Save this job and continue applying tomorrow.</div>"
    three = [li("li3.example.com") for _ in range(3)]
    check("the Easy Apply window does not open: the note says what LinkedIn shows; after three in a row LinkedIn rests and the queue is kept",
          "Something went wrong" in three[0] and three[1].startswith("NeedsYou") and three[2].startswith("DailyLimit"), three)
    check("LinkedIn says that today's limit is reached: that is no fault of the job", li("li4.example.com").startswith("DailyLimit"))
    db.x("DELETE FROM questions WHERE text LIKE '%ServiceNow%'")
    # ---- never "applied" without an application, never a second Send, never the wrong button ----
    pages["reg.example.com"] = """<html><body><h1>Create your account</h1><button onclick="document.body.innerHTML='<h1>Thank you for registering</h1>'">Register now</button></body></html>"""
    rj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://reg.example.com/job/1", "Reg", "needs_you", "this site needs an account"))
    pg.goto("https://reg.example.com/job/1"); runner._watch_tab(pg, {"id": rj}); pg.click("text=Register now"); pg.wait_for_timeout(200); runner.learn_from_tabs(run)
    check("you only registered in the open tab (\"Thank you for registering\"): the job is NOT marked as applied",
          db.q("SELECT status FROM jobs WHERE id=?", (rj,))[0]["status"] == "needs_you")
    pages["head.example.com"] = """<html><body><h1>Karriere bei der ACME Gruppe</h1><button onclick="1">Mehr erfahren</button></body></html>"""
    hj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://head.example.com/job/1", "Head", "needs_you", "x"))
    pg.goto("https://head.example.com/job/1"); runner._watch_tab(pg, {"id": hj}); pg.click("text=Mehr erfahren"); pg.wait_for_timeout(200)
    db.set_job(hj, "applied", "marked by you"); runner.learn_from_tabs(run)
    check("you applied somewhere else and pressed \"I applied\": the headline of the page left open is not learned as this site's \"sent\" words",
          not db.recall("head.example.com", "success")[0], db.recall("head.example.com", "success"))
    pages["thx.example.com"] = """<html><body><h1>Customer Success Manager</h1><p>Vielen Dank für dein Interesse an uns!</p><form id=f><label for=n>Name</label><input id=n>
      <label for=e>E-Mail</label><input id=e type=email><input type=file name=cv><button type=submit>Bewerbung absenden</button></form></body></html>"""
    pg.goto("https://thx.example.com/job/customer-success-manager")
    was = ats.is_success(pg)
    check("a form page that says \"Vielen Dank\" from the start: Send is not taken as confirmed while the form is still there",
          was and not ats.sent(pg, was) and (pg.evaluate("() => document.getElementById('f').remove()") or True) and ats.sent(pg, was))
    pages["nl.example.com"] = """<html><body><h1>Job</h1><form><input type=email name=mail><button type=submit>Los gehts</button></form></body></html>"""
    pg.goto("https://nl.example.com/job/1")
    check("the Send fallback never presses the one button of a newsletter box", pg.evaluate(ats.SEND_JS, None) is None)
    pages["pw.example.com"] = """<html><body><form><label for=n>Name</label><input id=n required><label for=e>E-Mail</label><input id=e type=email required>
      <label for=p>Password</label><input id=p type=password required><button type=submit>Send</button></form></body></html>"""
    pg.goto("https://pw.example.com/job/1")
    try:
        forms.fill(pg, hj, config.get("profile"), [])
        r_pw = "filled"
    except Exception as e:
        r_pw = type(e).__name__ + ": " + str(e)
    check("a password box on an application form is never asked as a question and never answered from the bank",
          r_pw.startswith("NeedsYou") and "password" in r_pw and not db.q("SELECT 1 FROM questions WHERE text LIKE '%assword%'"), r_pw)
    pg.goto("https://b.example.com/job/1"); runner._watch_tab(pg, {"id": job}); pg.click("text=Los!"); pg.click("#fw"); pg.keyboard.type("Django"); pg.keyboard.press("Tab")
    db.x("DELETE FROM questions"); db.forget("b.example.com"); runner.learn_from_tabs(off)
    check("switched off in the Settings: nothing is noted", db.recall("b.example.com", "open")[0] is None and not db.q("SELECT 1 FROM questions"))
    pg.close(); runner.learn_from_tabs(run)
    check("a closed tab is not watched any more", pg not in runner._watch.of(uid))
    br.close()

# ---- small things the real sites showed ----
from bot import answers as _answers
pj = dict(config.get("profile"), _job_title="Senior .NET Developer", current_title="Lead Developer")
ask = lambda q, pr=pj: (_answers.decide({"kind": "text", "label": q, "options": []}, pr, {}) or {}).get("value")
check("'Which position are you applying for?' gets the title of the job (known, not guessed)",
      ask("AUF WELCHE STELLE BEWIRBST DU DICH?") == "Senior .NET Developer" and ask("Which position are you applying for?") == "Senior .NET Developer")
check("... a bare 'Position' or 'Job title' does not (it may mean your current one), and without a title the bot asks",
      ask("Position") is None and ask("Job title") is None and ask("Which position are you applying for?", config.get("profile")) is None)
check("an error message of the page is never put to you as a question", forms.NOT_A_QUESTION.search("Es ist ein Fehler aufgetreten") and forms.NOT_A_QUESTION.search("An error occurred")
      and not forms.NOT_A_QUESTION.search("Have you ever made an error at work?"))

# ---- what one user's bot learns about a site helps the other users of this server ----
db.remember("shared.example.com", "open", "Hier lang"); db.remember("shared.example.com", "success", "Danke, Lea!")
u2 = db.create_user("second@example.com", "Second", "x")
db.use_user(u2); db.init(); config.ensure_defaults()
check("another user's bot knows the button the first one found", db.recall("shared.example.com", "open") == ("Hier lang", 0), db.recall("shared.example.com", "open"))
check("... but nothing personal: not the site's words of thanks, no answers, no list of what the other learned",
      db.recall("shared.example.com", "success")[0] is None and db.learned() == [] and not db.q("SELECT 1 FROM questions"))
db.forget("shared.example.com", "open")
db.use_user(uid)
check("when it stops working for one, it is corrected for all", db.recall("shared.example.com", "open")[0] == "Hier lang" and (db.forget("shared.example.com", "open") or True) and db.recall("shared.example.com", "open")[0] is None)

# ---- a form the site turned down: what it names as missing becomes a question, not a whole form for you ----
import re as _re
E1 = "Missing entry for required field: Place of Residence | Place of Residence | Missing entry for required field: Which of the following have you implemented in a project before? | Which of the following have you implemented in a project before?"
E2 = "* | Lebenslauf* erforderlich | Lea_CV.pdf 252.78 KB | 252.78 KB | Das hat nicht geklappt. Bitte versuch’s nochmal. | Wie hast Du von diesem Job erfahren?* erforderlich"
check("the fields a site names as missing are read", ats.missing_fields(E1) == ["Place of Residence", "Which of the following have you implemented in a project before?"]
      and ats.missing_fields(E2) == ["Wie hast Du von diesem Job erfahren?"], (ats.missing_fields(E1), ats.missing_fields(E2)))
check("... a plain 'this field is required' names nothing", ats.missing_fields("This field is required and can not be left empty. | candidate.locations.value") == [])
mj = db.x("INSERT INTO jobs(url,title,status,note,created,updated) VALUES(?,?,?,?,0,0)", ("https://m.example.com/job/1", "M", "new", ""))
db.set_setting("profile", dict(config.get("profile"), city="Lahore", country="Pakistan"))
ids = ats.ask_missing(E1 + " | First name is required", {"id": mj}, config.get("profile"), config.get("skills"))
asked = [r["text"] for r in db.q("SELECT text FROM questions WHERE id IN (%s)" % ",".join("?" * len(ids)), tuple(ids))] if ids else []
check("what the bot has no answer for is asked as a question; what it knows (your name) is not asked again",
      "Which of the following have you implemented in a project before?" in asked and "First name" not in asked, asked)
check("... and the Improvements list says so", any("named what is missing" in i["text"] for i in db.improvements()))
check("a site's own 'that did not work, try again' is not taken for a wrong field", all(_re.search(ats.SITE_ERROR_RX, t, _re.I) for t in (
      "There was an error submitting your application. Please try again.", "Das hat nicht geklappt. Bitte versuch’s nochmal.",
      "Deine Bewerbung konnte aufgrund eines technischen Fehlers nicht übermittelt werden. Bitte versuche es später erneut.")) and not _re.search(ats.SITE_ERROR_RX, "Place of Residence is required", _re.I))

# ---- the bot's own model: trains itself, tests itself, tunes itself, is only used when it passes ----
from bot import brain
import json as _json, time as _time
yes = [brain.score("button", brain.button_feats(t)) for t in ("Jetzt bewerben", "Apply for this job", "Postuler à cette offre", "Solliciteer direct")]
no = [brain.score("button", brain.button_feats(t)) for t in ("Zurück zur Übersicht", "Share this job", "Datenschutz", "Read more")]
check("from the first day: Apply buttons in several languages score high, other buttons low", min(yes) > 0.7 and max(no) < 0.3, (yes, no))
st = next(m for m in brain.stats() if m["model"] == "button")
check("... tested on wordings it was not trained on, with next to nothing of its own seen yet", st["ready"] and st["acc"] >= 0.6 and st["n"] <= 6, st)
ranked = ats._rank([{"text": "Interested? Get started", "yes": True}, {"text": "Bewerbung jetzt starten und bewerben", "yes": False}, {"text": "Share job", "yes": False}, {"text": "Online bewerben", "yes": True}], None)
check("the likeliest button is tried first; one the fixed words do not know is added when the model is sure; the rest is left alone",
      {c["text"] for c in ranked[:2]} == {"Online bewerben", "Bewerbung jetzt starten und bewerben"} and ranked[2]["text"] == "Interested? Get started", [c["text"] for c in ranked])
# on this user's sites the form opens with an odd wording, and "apply" buttons there lead nowhere: what happens counts more than what it began with
before = brain.score("button", brain.button_feats("Mitmachen im Team"))
for i in range(14):
    brain.learn("button", f"mitmachen im team {i}", brain.button_feats(f"Mitmachen im Team {i}"), 1)
    brain.learn("button", f"infos anfordern {i}", brain.button_feats(f"Infos anfordern {i}"), 0)
after = brain.score("button", brain.button_feats("Mitmachen im Team"))
st = next(m for m in brain.stats() if m["model"] == "button")
check("it learns a wording it did not know from what happens", before < 0.6 < 0.85 < after and st["n"] >= 28 and st["rounds"] >= 3, (before, after, st))
check("... and now it is tested on what really happened", st["ready"] and st["acc"] > 0.8, st)
# checked against real life: what it expected is compared with what happened
l0 = brain.live("button")
p0 = brain.expect("button", "mitmachen im team heute", brain.button_feats("Mitmachen im Team heute"))
brain.learn("button", "mitmachen im team heute", brain.button_feats("Mitmachen im Team heute"), 1)
check("what it expected is written down and compared with what happened", p0 > 0.5 and brain.live("button") == (l0[0] + 1, l0[1] + 1), (p0, brain.live("button")))
for i in range(25):
    db.x("INSERT OR REPLACE INTO brain_preds(model,key,p,ts,hit) VALUES('button',?,?,?,0)", (f"wrong{i}", 0.9, _time.time()))
brain.train("button")
check("a model that is wrong in real life is switched off, whatever its own test says - the fixed rules decide",
      brain.score("button", brain.button_feats("Apply now")) is None and any("switched off" in i["text"] for i in db.improvements()), brain.stats())
db.x("DELETE FROM brain_preds"); brain.train("button")
check("... and comes back when it is right again", brain.score("button", brain.button_feats("Apply now")) is not None)
# it tunes itself
rows = [(f"k{i}", ["w:a%d" % (i % 9), "w:b%d" % (i % 4)], int(i % 4 == 0), 1.0) for i in range(120)]
good, bad_ = brain.cross_check(rows, {"rate": 0.15, "decay": 0.0, "epochs": 30}), brain.cross_check(rows, {"rate": 0.0001, "decay": 0.0, "epochs": 1})
check("its own test tells good settings from bad ones", good[0] > 0.95 and good[1] < bad_[1], (good, bad_))
for k, f, y, w in rows:
    db.x("INSERT INTO brain_examples(model,key,feats,label,ts,w) VALUES('tune',?,?,?,?,1)", (k, _json.dumps(f), y, _time.time()))
db.x("INSERT INTO brain_models(model,data) VALUES('tune',?)", (_json.dumps({"weights": {}, "ready": False, "rounds": 0, "seen": 0, "params": {"rate": 0.0001, "decay": 0.0, "epochs": 1}, "acc": 0, "counts": {}}),))
brain._cache.of(uid).pop("tune", None)
for _ in range(7):
    brain.train("tune")
tuned = brain._data("tune")
check("started with bad settings, it found better ones by itself and says so", tuned["params"]["rate"] > 0.01 and tuned["ready"] and any("tuned itself" in i["text"] for i in db.improvements()), tuned["params"])
old_w = brain.fit([(["w:x"], 1, 1.0), (["w:y"], 0, 1.0)] * 5)
check("newer examples count more than old ones", brain._rows("tune")[0][3] > 0.99 and (db.x("UPDATE brain_examples SET ts=ts-200*86400 WHERE model='tune' AND key='k0'") or True) and next(r for r in brain._rows("tune") if r[0] == "k0")[3] < 0.3)
li = {"id": 9001, "url": "https://www.linkedin.com/jobs/view/9001/", "source": "linkedin_external", "company": "Acme GmbH", "note": "needs an account - company site: https://acme.myworkdayjobs.com/x"}
f_own = brain.job_feats(li, {"acme": {9001: "https://acme.myworkdayjobs.com/x"}})
f_other = brain.job_feats(dict(li, id=9002, source="linkedin", note=""), {"acme": {9001: "https://acme.myworkdayjobs.com/x"}})
check("a job is judged only by what is known before it is opened: not by what its own try showed",
      "x:unknown" in f_own and not any("workday" in x for x in f_own) and "xa:workday" in f_other and "x:external" in f_other, (f_own, f_other))
db.x("DELETE FROM jobs")
for i in range(30):
    db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", f"https://good{i % 3}.jobs.personio.de/job/{i}", "Dev", "applied", ""))
    db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", f"https://firma{i % 4}.myworkdayjobs.com/job/{i}", "Dev", "needs_you", "this site needs an account"))
db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://slow.example.com/1", "Dev", "failed", "no internet connection when the page was opened"))
brain.learn_jobs()
sj = next(m for m in brain.stats() if m["model"] == "job")
check("every job the bot worked on is an example - not the ones that only failed because of the connection", sj["n"] == 60 and sj["ready"] and sj["rounds"] <= 2, sj)
q_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://quic.example.com/1", "Dev", "failed", "Page.goto: net::ERR_QUIC_PROTOCOL_ERROR at https://quic.example.com/1"))
old_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,?)", ("portal:P", "https://alt.example.com/1", "Dev", "needs_you", "no application form or Apply button found", _time.time() - 50 * 86400))
brain.learn_jobs()
ex_ = {r["key"]: r["ts"] for r in db.q("SELECT key, ts FROM brain_examples WHERE model='job'")}
check("a browser / network error is not held against the site; an example carries the day it happened, not today",
      str(q_) not in ex_ and len(ex_) == 61 and abs(ex_[str(old_)] - (_time.time() - 50 * 86400)) < 60, len(ex_))
db.x("UPDATE jobs SET status='new', note='' WHERE id=?", (old_,))
brain.learn_jobs()
check("a job that is in the queue again: its old result is no example any more",
      not db.q("SELECT 1 FROM brain_examples WHERE model='job' AND key=?", (str(old_),)) and next(m for m in brain.stats() if m["model"] == "job")["n"] == 60)
db.x("DELETE FROM jobs WHERE id IN (?,?)", (q_, old_))
a = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://neu.myworkdayjobs.com/job/1", "Dev", "new", ""))
b_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://neu.jobs.personio.de/job/1", "Dev", "new", ""))
m_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("manual", "https://hand.myworkdayjobs.com/job/1", "Dev", "new", ""))
rows = db.q("SELECT * FROM jobs WHERE status='new' ORDER BY id")
check("a link you added yourself always comes first", runner._pick(rows, run)["id"] == m_)
rows = [r for r in rows if r["id"] != m_]
check("then the job most likely to go through, on a company the bot never saw", runner._pick(rows, run)["id"] == b_, runner._pick(rows, run)["url"])
ch = brain.chance(dict(db.q("SELECT * FROM jobs WHERE id=?", (b_,))[0])), brain.chance(dict(db.q("SELECT * FROM jobs WHERE id=?", (a,))[0]))
check("the chance of a job is known before it is tried", ch[0] > 0.8 and ch[1] < 0.2, ch)
wa, wb = brain.why(dict(db.q("SELECT * FROM jobs WHERE id=?", (a,))[0])), brain.why(dict(db.q("SELECT * FROM jobs WHERE id=?", (b_,))[0]))
check("... and why, in plain words", "0 of 30 went through" in wa and "30 of 30 went through" in wb, (wa, wb))
db.x("UPDATE jobs SET updated=?, applied_at=NULL WHERE status IN ('applied','needs_you')", (_time.time() - 10 * 86400,))
db.x("UPDATE jobs SET updated=? WHERE id IN (SELECT id FROM jobs WHERE status='applied' LIMIT 20)", (_time.time() - 3600,))
db.x("UPDATE jobs SET updated=? WHERE id IN (SELECT id FROM jobs WHERE status='needs_you' LIMIT 5)", (_time.time() - 3600,))
tr = brain.trend()
check("is it getting better: this week against the week before", tr == {"now": (20, 25), "before": (10, 35)}, tr)
check("... the other one is not left out: it is next", runner._pick([r for r in rows if r["id"] != b_], run)["id"] == a)
check("model switched off in the Settings: jobs in the order they came", runner._pick(rows, dict(run, own_model=False))["id"] == a)
db.x("DELETE FROM improvements")
db.x("UPDATE jobs SET status='applied' WHERE id=?", (b_,)); runner._after_apply({"id": b_}, 0, run)
im = db.improvements()
check("after an application the Improvements list says what the model learned from it", len(im) == 1 and im[0]["job_id"] == b_ and "60 -> 61 examples" in im[0]["text"], im)
runner._after_apply({"id": b_}, im and db.q("SELECT MAX(id) m FROM improvements")[0]["m"], run)
check("... and says so when a job taught nothing new", "nothing new" in db.improvements()[0]["text"], db.improvements()[:1])

print("\nLEARNING CORRECT" if not bad else "\nFAILED: " + ", ".join(bad))
sys.stdout.flush()
os._exit(1 if bad else 0)
