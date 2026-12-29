"""Yes/no questions whose markup is unusual: the bot must read question and options the right
way round, and stop (never pick) when it cannot tell the options apart. Fake pages only."""
import os, sys, threading, http.server, functools
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db, config, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


BASE = "http://127.0.0.1:8768"
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8768), functools.partial(Quiet, directory=os.path.join(ROOT, "tests", "site")))
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright

P, S = config.get("profile"), config.get("skills")   # willing_to_relocate=True, work_permit=False, needs_sponsorship=True
jid = db.add_job(BASE + "/radio.html", "manual")
checked = "() => Object.fromEntries([...document.querySelectorAll('input:checked')].map(e => [e.name, e.value]))"
bad = []
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context().new_page()
    page.goto(BASE + "/radio.html")
    got = {f["label"]: [o["label"] for o in f["options"]] for f in forms.extract(page) if f["kind"] == "radio"}
    exp = {"Are you open to relocating or do you live close by already?": ["Yes", "No"],
           "Do you have a valid work permit for Germany?": ["Yes", "No"],
           "Are you legally authorized to work in Germany?": ["Yes", "No"],
           "Will you now or in the future require sponsorship for employment visa status?": ["Yes", "No"],
           "In welchem Team möchten Sie arbeiten? *": ["Plattform", "Produkt"]}
    if got != exp:
        bad.append(("read", got))

    try:
        forms.fill(page, jid, P, S, linkedin=True); bad.append("expected the team question")
    except forms.NeedAnswers:
        qs = db.q("SELECT id, text FROM questions"); print("asked:", [q["text"] for q in qs])
        if len(qs) != 1 or "Team" not in qs[0]["text"]:
            bad.append(("asked", qs))
    c = page.evaluate(checked); print("filled from profile:", c)
    if c != {"relo": "1", "auth": "2", "spons": "Yes", "resid": "No"}:
        bad.append(("filled", c))

    # a saved answer that is not one of the question's options: the question is opened again, nothing is picked
    db.answer_question(qs[0]["id"], "Vertrieb")
    try:
        forms.fill(page, jid, P, S, linkedin=True); bad.append("expected the question to be asked again")
    except forms.NeedAnswers as e:
        left = db.q("SELECT id, answer FROM questions")
        print("unusable saved answer: asked again", e.qids)
        if e.qids != [qs[0]["id"]] or len(left) != 1 or left[0]["answer"] is not None:
            bad.append(("asked again", e.qids, left))
    if "team" in page.evaluate(checked):
        bad.append(("picked a team without your answer", page.evaluate(checked)))
    db.answer_question(qs[0]["id"], "Produkt")
    forms.fill(page, jid, P, S, linkedin=True)
    c = page.evaluate(checked)
    if c.get("team") != "Produkt":
        bad.append(("team", c))

    page.goto(BASE + "/radio_bad.html")
    try:
        forms.fill(page, jid, P, S, linkedin=True); bad.append("expected NeedsYou for unreadable options")
    except forms.NeedsYou as e:
        print("unreadable:", e)
    if page.evaluate(checked):
        bad.append(("picked an unreadable option", page.evaluate(checked)))
    b.close()
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("RADIO QUESTIONS CORRECT")
