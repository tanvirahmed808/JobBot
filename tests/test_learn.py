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
    check("earlier jobs of that site without a form are tried again, other sites are left alone", st[j1] == "new" and st[j2] == "needs_you", st)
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
    off = dict(run, learn_from_me=False)
    pg.goto("https://b.example.com/job/1"); runner._watch_tab(pg, {"id": job}); pg.click("text=Los!"); pg.click("#fw"); pg.keyboard.type("Django"); pg.keyboard.press("Tab")
    db.x("DELETE FROM questions"); db.forget("b.example.com"); runner.learn_from_tabs(off)
    check("switched off in the Settings: nothing is noted", db.recall("b.example.com", "open")[0] is None and not db.q("SELECT 1 FROM questions"))
    pg.close(); runner.learn_from_tabs(run)
    check("a closed tab is not watched any more", pg not in runner._watch.of(uid))
    br.close()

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
for _ in range(4):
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
a = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://neu.myworkdayjobs.com/job/1", "Dev", "new", ""))
b_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("portal:P", "https://neu.jobs.personio.de/job/1", "Dev", "new", ""))
m_ = db.x("INSERT INTO jobs(source,url,title,status,note,created,updated) VALUES(?,?,?,?,?,0,0)", ("manual", "https://hand.myworkdayjobs.com/job/1", "Dev", "new", ""))
rows = db.q("SELECT * FROM jobs WHERE status='new' ORDER BY id")
check("a link you added yourself always comes first", runner._pick(rows, run)["id"] == m_)
rows = [r for r in rows if r["id"] != m_]
check("then the job most likely to go through, on a company the bot never saw", runner._pick(rows, run)["id"] == b_, runner._pick(rows, run)["url"])
ch = brain.chance(dict(db.q("SELECT * FROM jobs WHERE id=?", (b_,))[0])), brain.chance(dict(db.q("SELECT * FROM jobs WHERE id=?", (a,))[0]))
check("the chance of a job is known before it is tried", ch[0] > 0.8 and ch[1] < 0.2, ch)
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
