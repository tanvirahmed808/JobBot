"""The bot answers more by itself - but only from what YOU told it (profile, skills, your saved answers):
yes/no questions with a text box, where you live / where you heard of the job, the same question with
another "(required)" mark, your introduction video, and starting again after a restart of the dashboard.
Throw-away data folder, no browser, nothing is sent."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_data_")      # accounts and the "was running" note go here
from bot import answers, config, runner
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()

bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info))

P, S = config.get("profile"), config.get("skills")   # relocate yes, work permit no, needs sponsorship, lives in Lahore, Pakistan
def tx(label, kind="text", itype="text", profile=None):
    d = answers.decide({"kind": kind, "label": label, "input_type": itype, "required": True}, profile or P, S)
    return d and d.get("value")
def ch(label, opts):
    d = answers.decide({"kind": "radio", "label": label, "options": opts, "required": True}, P, S)
    if d is None:
        return None
    i = answers.pick(opts, d["patterns"])
    return None if i is None else opts[i]

# ---- yes/no questions that come with a text box ----
for label, want in [
    ("If you are not currently located in Louisiana, are you willing to relocate? *", "Yes"),
    ("Do you currently require, or will you require in the future, a work permit or visa sponsorship? *", "Yes"),
    ("Are you legally authorized to work in Germany?", "No"),
    ("Do you have a valid work permit for Germany?", "No"),
    ("Do you need a work permit to work in Germany?", "Yes"),
    ("Are you an EU citizen?", "No"),
    ("Do you currently live in Germany?", "No"),
    ("Do you currently live in Pakistan?", "Yes"),
    ("Haben Sie eine gültige Arbeitserlaubnis für Deutschland?", "Nein"),
    ("Sind Sie bereit, für diese Stelle umzuziehen?", "Ja"),
    ("Can you work on-site in our Berlin office three days a week?", "Yes"),
    ("Do you have a university degree?", "Yes"),
    ("Would you like to be added to our talent pool for future positions?", "No"),
]:
    check(f"text yes/no: {label[:50]}", tx(label) == want, tx(label))
    check(f"textarea too: {label[:40]}", tx(label, "textarea", "") == want)
# ... but nothing is made up when the question wants more than yes or no, or the profile does not cover it
for label in ["Have you led an AI, DevOps, or platform engineering team? If yes, how many people?",
              "Are you willing to relocate? Please explain your situation.",
              "Do you have experience within the medical field?",
              "Do you have experience in B2B marketing?",
              "Have you worked with the WhatsApp Business API?",
              "Do you have relevant experience in the medical field?",
              "Why would you like to work at DVT?",
              "This position is located in Munich. How does that fit your personal situation? *",
              "Can you describe a production LLM/AI system you built?"]:
    check(f"asked, not answered: {label[:50]}", tx(label) is None, tx(label))
for label in ["Do you have experience in B2B marketing?", "Have you worked with the WhatsApp Business API?",
              "Do you have relevant experience in the medical field?", "Do you have experience within the medical field?"]:
    check(f"asked as yes/no options too: {label[:45]}", ch(label, ["Yes", "No"]) is None, ch(label, ["Yes", "No"]))
# ... nor when the question is turned around, holds two questions, or uses a rule word in another sense
P2 = dict(P, needs_sponsorship=False)
for label in ["Are you legally authorized to work in Germany without visa sponsorship?", "Are you able to work in the EU without sponsorship?",
              "Are you a non-EU citizen?", "Do you have any restrictions on your right to work in the UK?",
              "Haben Sie keine Arbeitserlaubnis für Deutschland?", "Sind Sie nicht bereit umzuziehen?",
              "Do you have several years of professional experience with Kubernetes?", "Verfügen Sie über mehrjährige Berufserfahrung in der Pflege?",
              "Haben Sie mehrjährige Berufserfahrung mit SAP ABAP?", "Verfügen Sie über mehrjährige Berufserfahrung als Projektleiter?",
              "Do you have relevant professional experience in Java?", "Do you have several years of software development experience with Rust?",
              "Do you have several years of professional experience in sales?",
              "Have you worked in hybrid cloud environments?", "Are you a certified Scrum Master?",
              "Do you have experience with data protection regulations such as GDPR?",
              "Do you live within commuting distance of our Munich office?", "Have you used the WhatsApp Business API?",
              "Have you built WhatsApp or SMS integrations?", "Have you ever applied for another position at our company?",
              "Do you have a degree in Marketing?", "Have you worked at a start-up before?",
              "How much do you know about our company?", "How much do you know about Kubernetes?", "Where did you learn to program?",
              "How did you learn C#?", "How would you learn about a new codebase?", "Where did you find your biggest professional challenge?",
              "Are you available for a video interview? Please share your Calendly link"]:
    got = (tx(label), tx(label, "textarea", ""), ch(label, ["Yes", "No"]))
    check(f"not answered by a loose word: {label[:50]}", got == (None, None, None), got)
two = "Are you willing to relocate to Berlin, and do you require visa sponsorship?"
check("two questions in one: answered only when both answers are the same", tx(two) == "Yes" and tx(two, profile=P2) is None, (tx(two), tx(two, profile=P2)))
for label in ["Ich bin damit einverstanden, dass meine Daten für 2 Jahre im Talentpool gespeichert werden (Datenschutzerklärung).",
              "I agree that my data is kept in the talent pool for two years in accordance with the privacy policy.",
              "Yes, keep my profile in your talent pool so you can match my skills and experience with future positions (see privacy policy)."]:
    d = answers.decide({"kind": "checkbox", "label": label, "required": False}, P, S)
    check(f"talent pool stays declined: {label[:40]}", d and d["action"] == "uncheck" and ch(label, ["Yes", "No"]) == "No", d)
check("talent pool / marketing consent is still declined", ch("May we send you our newsletter and marketing e-mails?", ["Yes", "No"]) == "No"
      and ch("Do you want to be considered for other open positions?", ["Yes", "No"]) == "No")
check("several years of professional experience: from your total years", ch("Verfügen Sie über mehrjährige Berufserfahrung?", ["Ja", "Nein"]) == "Ja")
check("a field that is not text is left alone", tx("Are you willing to relocate?", "text", "date") != "Yes")

# ---- where you are, where you heard of the job ----
check("where are you located", tx("Where are your currently located? *") == "Lahore, Pakistan" and tx("Where do you currently live?") == "Lahore, Pakistan")
check("where did you hear", tx("Where did you hear about Saudi Azm? *") == "LinkedIn" and tx("How did you find out about this position?") == "LinkedIn")
check("a relocation question is not answered with your address", tx("Are you willing to relocate to our Berlin location?") == "Yes")

# ---- the same question with another "(required)" mark ----
q1 = db.ask("Do you have a residence permit for Germany?* (required)", "select", ["Please select", "yes", "no"], None)
db.answer_question(q1, "no")
check("same question, other mark", db.bank_answer("Do you have a residence permit for Germany? *") == "no"
      and db.bank_answer("Do you have a residence permit for Germany?* (erforderlich)") == "no"
      and db.bank_answer("Do you have a residence permit for Germany") == "no")
check("another question is another question", db.bank_answer("Do you have a residence permit for Austria? *") is None
      and db.bank_answer("Do you need a residence permit for Germany?* (required)") is None
      and db.bank_answer("Is a residence permit for Germany required?") is None)
q2 = db.ask("Town* (required)", "text", [], None); db.answer_question(q2, "Lahore")
q3 = db.ask("Town (optional)", "text", [], None); db.answer_question(q3, "Karachi")
check("two different answers to the same words: not clear, so none is used", db.bank_answer("Town *") is None and db.bank_answer("Town* (required)") == "Lahore")

# ---- introduction video ----
vid = lambda label: answers.decide({"kind": "file", "label": label, "required": True}, P, S)
check("video upload field", vid("Introduction video *") == {"action": "file", "which": "video"} and vid("Upload your Vorstellungsvideo") == {"action": "file", "which": "video"})
for label, want in [("CV / Resume (PDF only, no videos)", "cv"), ("Upload your CV or a video introduction *", "cv"), ("Resume or video resume", "cv"),
                    ("Lebenslauf (kein Video)", "cv"), ("Cover letter or video message", "cover")]:
    check(f"a CV field that mentions video is a CV field: {label}", vid(label).get("which") == want, vid(label))
check("cv and cover letter fields are unchanged", vid("CV or resume *")["which"] == "cv" and vid("Cover letter")["which"] == "cover" and vid("Arbeitszeugnis")["action"] == "skip")
link = "https://youtu.be/example"
check("video link is written only when you gave one", tx("Intro video link (Video guidelines are in the job description)* (required)") is None
      and tx("Intro video link (Video guidelines are in the job description)* (required)", profile=dict(P, intro_video_link=link)) == link)
L = dict(P, intro_video_link=link)
check("the video link is not written where another link is asked", tx("Link to a video demo of a project you built", profile=L) is None
      and tx("LinkedIn profile or video portfolio", profile=L) != link)
check("new profile fields exist and are empty", config.DEFAULT_PROFILE["intro_video_path"] == "" and config.DEFAULT_PROFILE["intro_video_link"] == "")

# ---- start again by itself after a restart of the dashboard ----
check("off by default", config.DEFAULT_RUN["auto_resume"] is False and config.DEFAULT_RUN["dry_run"] is True)
uid = db.create_user("alex.sample@example.com", "Alex Sample", "x")
db.use_user(uid); config.ensure_defaults(); db.set_setting("setup_done", True)
started = []
real_main = runner._main
runner._main = lambda user_id: started.append(user_id)       # no browser in this test
def reset():
    runner.state.update(running=False, user_id=None, target="all")
marker = os.path.join(db.DATA, str(uid), "resume.json")
check("nothing to resume at first", runner.resume() is False and not os.path.exists(marker))
check("start remembers", runner.start(uid, "linkedin") and json.load(open(marker)) == {"user_id": uid, "target": "linkedin", "pid": os.getpid()})
reset()
check("restart with the setting off: stays stopped", runner.resume() is False and len(started) == 1)
check("... and the note is used up: it cannot start a bot on a later day", not os.path.exists(marker))
db.set_setting("run", dict(config.get("run"), auto_resume=True))
check("the setting switched on later: a bot that was not running does not start", runner.resume() is False and not runner.state["running"])
runner.start(uid, "linkedin"); reset()
check("restart with the setting on: starts again, same target", runner.resume() is True and runner.state["target"] == "linkedin" and runner.state["user_id"] == uid)
check("... and the bot that started wrote a new note", json.load(open(marker))["target"] == "linkedin")
with open(marker, "w") as f:
    json.dump({"user_id": uid, "target": "all", "pid": os.getpid() + 1}, f)
runner._forget(own=True)
check("a bot that ends leaves the note of another dashboard's bot alone", os.path.exists(marker))
runner._forget()
check("only one dashboard on a data folder", runner.single_instance() is True and runner.single_instance() is True)
import subprocess
two = subprocess.run([sys.executable, "-c", "import sys, os; sys.path.insert(0, os.getcwd()); from bot import db, runner; "
                      f"db.DATA = {db.DATA!r}; print(runner.single_instance())"], capture_output=True, text=True,
                     cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
check("a second dashboard on the same folder is refused", two.stdout.strip() == "False", (two.stdout, two.stderr[-300:]))
runner.start(uid, "linkedin")
check("already running: not started twice", runner.resume() is False)
runner.stop(); reset(); runner.stop_event.clear()
check("you pressed Stop: stays stopped after a restart", not os.path.exists(marker) and runner.resume() is False)
with open(marker, "w") as f:
    json.dump({"user_id": uid, "target": "portal:Gone"}, f)
check("a target that no longer exists: stays stopped (not everything instead)", runner.resume() is False and not runner.state["running"])
reset()
for junk in ("", "{", '{"user_id": 999}', '{"user_id": "x"}', "[]"):
    with open(marker, "w") as f:
        f.write(junk)
    check(f"unreadable note {junk!r}: stays stopped", runner.resume() is False)
db.use_user(uid); db.set_setting("setup_done", False)
with open(marker, "w") as f:
    json.dump({"user_id": uid, "target": "all"}, f)
check("setup not finished: stays stopped", runner.resume() is False)

# a run that ended by itself (the browser could not start, a crash) is not started again after a restart
db.set_setting("setup_done", True)
def no_browser(p, run):
    raise RuntimeError("no browser in this test")
runner._main, runner._launch = real_main, no_browser
reset(); runner.stop_event.clear()
check("starts", runner.start(uid, "all") and os.path.exists(marker) or not runner.state["running"])
runner.state["thread"].join(60)
check("it ended by itself: nothing to start again", not runner.state["running"] and not os.path.exists(marker) and runner.resume() is False,
      (runner.state["running"], os.path.exists(marker)))

# ---- two questions are the same question only when their words are the same ----
intro = "Bitte beachten Sie die folgenden Hinweise zu unserem Bewerbungsverfahren und beantworten Sie die Frage wahrheitsgemäß. " * 3
a, b = intro + "Besitzen Sie einen Führerschein der Klasse B? *", intro + "Sind Sie vorbestraft? *"
check("a long shared introduction does not make two questions one", db.qkey(a) != db.qkey(b) and db.qkey(a) == db.qkey(a.replace("Bitte", "BITTE").replace("? *", " ?*")) and len(db.qkey(a)) <= 250)
check("other alphabets and accents stay in the key", db.qkey("Возраст? *") == "возраст" and db.qkey("Возраст? *") != db.qkey("Гражданство? *")
      and db.qkey("Años de experiencia") != db.qkey("Aos de experiencia"))
check("the usual keys are what they were", db.qkey("Do you have a C# / .NET background? *") == "do you have a c# .net background" and db.qkey("Größe (cm)") == "größe cm")
qa = db.ask(a, "radio", ["Ja", "Nein"], None); db.answer_question(qa, "Ja")
check("the answer of one is not the answer of the other", db.bank_answer(a) == "Ja" and db.bank_answer(b) is None)
check("no words, no answer", db.qkey("***") == "" and db.bank_answer("***") is None)
check("a link with stray brackets does not break anything", db.host("https://[bad/x") == "" and db.host("https://www.acme.de/jobs") == "acme.de")
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("ANSWERS BY ITSELF, VIDEO AND RESUME CORRECT")
