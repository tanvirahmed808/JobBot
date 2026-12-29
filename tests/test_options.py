"""A saved answer is only used when it IS one of the options a form offers. "3" must not pick "30 Tage"
and "Male" must not pick "Female": the form's own options are shown to you instead, and the same question
with other options on another site is asked once more for those options. Fake pages only."""
import os, sys, threading, http.server, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import answers, db, config, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


BASE = "http://127.0.0.1:8769"
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8769), functools.partial(Quiet, directory=os.path.join(ROOT, "tests", "site")))
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright

P, S = config.get("profile"), config.get("skills")
FRIST, ANGABE = "Wie lang ist Ihre Frist bis zum Wechsel (Monate)? *", "Welche Angabe trifft auf Sie zu? *"
bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info))

# ---- the rule itself: only the option that is exactly your answer ----
def chosen(label, opts, saved):
    qid = db.ask(label, "select", [], None); db.answer_question(qid, saved)
    d = answers.decide({"kind": "select", "label": label, "options": opts, "required": True}, P, S)
    i = answers.pick(opts, d["patterns"])
    return None if i is None else opts[i]
check("'No' is not 'Not yet'", chosen("Frage eins?", ["Not yet", "None of the above"], "No") is None)
check("'No' picks 'No'", chosen("Frage zwei?", ["Not yet", "None of the above", "No"], "No") == "No")
check("'Ja' is not 'Ja, mit Einschränkungen'", chosen("Frage drei?", ["Ja, mit Einschränkungen", "Nein"], "Ja") is None)
check("capital letters and spaces around do not matter", chosen("Frage vier?", ["  ja  ", "nein"], "JA") == "  ja  ")
check("a dot in your answer is a dot", chosen("Frage fünf?", ["C#xNET", "Java"], "C#.NET") is None)

# ---- on forms ----
q1 = db.ask(FRIST, "text", [], None); db.answer_question(q1, "3")          # answered as free text on another site
q2 = db.ask(ANGABE, "text", [], None); db.answer_question(q2, "Male")
ja = db.add_job(BASE + "/options_a.html", "manual")
jb = db.add_job(BASE + "/options_b.html", "manual")
picked = "() => Object.fromEntries([...document.querySelectorAll('select')].map(e => [e.name, e.options[e.selectedIndex].text]))"
ans = lambda i: db.q("SELECT answer FROM questions WHERE id=?", (i,))[0]["answer"]
opts = lambda i: db.q("SELECT options FROM questions WHERE id=?", (i,))[0]["options"]
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context().new_page()
    page.goto(BASE + "/options_a.html")
    try:
        forms.fill(page, ja, P, S); check("expected both questions to be asked again", False)
    except forms.NeedAnswers as e:
        check("free-text answers are asked again, now with the options", sorted(e.qids) == sorted([q1, q2]) and ans(q1) is None and ans(q2) is None
              and "30 Tage" in opts(q1) and "Female" in opts(q2), (e.qids, opts(q1)))
    got = page.evaluate(picked)
    check("nothing was picked ('3' is not '30 Tage', 'Male' is not 'Female')", got == {"frist": "Bitte wählen", "angabe": "Bitte wählen"}, got)

    db.answer_question(q1, "3 Monate"); db.answer_question(q2, "Männlich")
    page.goto(BASE + "/options_a.html"); forms.fill(page, ja, P, S)
    got = page.evaluate(picked)
    check("your answers from the options are used", got == {"frist": "3 Monate", "angabe": "Männlich"}, got)

    # the same question on another site, with other options
    page.goto(BASE + "/options_b.html")
    try:
        forms.fill(page, jb, P, S); check("expected the question for the other options", False); q3 = None
    except forms.NeedAnswers as e:
        q3 = e.qids[0]
        row = db.q("SELECT * FROM questions WHERE id=?", (q3,))[0]
        check("asked once more, for these options", len(e.qids) == 1 and q3 not in (q1, q2) and row["text"] == FRIST
              and "1-3 Monate" in row["options"] and row["answer"] is None, row)
        check("the earlier answer stays", ans(q1) == "3 Monate")
        check("the job waits for that question", db.q("SELECT 1 FROM job_questions WHERE job_id=? AND question_id=?", (jb, q3)))
    check("nothing picked on the other form", page.evaluate(picked) == {"frist": "Bitte wählen"}, page.evaluate(picked))
    try:
        forms.fill(page, jb, P, S); check("still waiting", False)
    except forms.NeedAnswers as e:
        check("asking twice gives the same question, not a new one", e.qids == [q3] and len(db.q("SELECT id FROM questions")) == 8, e.qids)

    db.set_job(jb, status="needs_answer")
    db.answer_question(q3, "1-3 Monate")
    check("answered -> that job is back in the queue", db.q("SELECT status FROM jobs WHERE id=?", (jb,))[0]["status"] == "new")
    page.goto(BASE + "/options_b.html"); forms.fill(page, jb, P, S)
    check("other form uses the answer given for its options", page.evaluate(picked) == {"frist": "1-3 Monate"}, page.evaluate(picked))
    page.goto(BASE + "/options_a.html"); forms.fill(page, ja, P, S)
    check("first form still uses the first answer", page.evaluate(picked)["frist"] == "3 Monate", page.evaluate(picked))

    # an answer that is none of its own options (cannot happen from the dashboard): the bot stops, it does not guess or loop
    db.x("UPDATE questions SET answer='etwas anderes' WHERE id=?", (q3,))
    page.goto(BASE + "/options_b.html")
    try:
        forms.fill(page, jb, P, S); check("expected NeedsYou", False)
    except forms.NeedsYou as e:
        print("stops:", e)
    check("still nothing guessed", page.evaluate(picked) == {"frist": "Bitte wählen"}, page.evaluate(picked))
    b.close()
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("SAVED ANSWERS AND OPTIONS CORRECT")
