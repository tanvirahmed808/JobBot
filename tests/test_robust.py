"""What keeps the bot going by itself: the watchdog (a bot that hangs is brought back), pages that do not load are tried
again instead of counted as failed, and forms that hide behind a button, a toggle or an unusual dropdown are read.
Throw-away data folder; pages are made here, nothing is opened on the internet."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_robust_")
from bot import ats, config, forms, runner
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

uid = db.create_user("w@example.com", "W", "x")
db.use_user(uid); db.init(); config.ensure_defaults()

# ---- watchdog ----
killed, started = [], []
runner._kill_browser = lambda u: killed.append(u) or 1
runner._watchdog = lambda: None
s, ev = runner.state.of(uid), runner.stop_event.of(uid)
now = time.time()
s.update(running=True, status="applying", user_id=uid, target="linkedin", gen=1, beat=now, kicked=None); ev.gen, ev.seen = 1, now
off = dict(config.get("run"), watchdog_minutes=0); db.set_setting("run", off)
check("watchdog switched off in the Settings: nothing is closed", runner.watch_once(now + 10 * runner.STALL_SEC) == [] and not killed)
db.set_setting("run", dict(off, watchdog_minutes=15))
check("a bot that works is left alone", runner.watch_once(now + 60) == [] and not killed)
check("a silent bot gets its browser closed", runner.watch_once(now + runner.STALL_SEC + 5) == [(uid, "kicked")] and killed == [uid])
check("... only once", runner.watch_once(now + runner.STALL_SEC + 40) == [] and killed == [uid])
s["beat"] = now + runner.STALL_SEC + 60                      # it woke up
check("a bot that came back is fine again", runner.watch_once(now + runner.STALL_SEC + 90) == [] and s["kicked"] is None and s["running"])
runner.watch_once(now + 3 * runner.STALL_SEC)
real_start = runner.start
runner.start = lambda u, t="all": started.append((u, t)) or True
run = config.get("run"); run["auto_resume"] = True; db.set_setting("run", run)
did = runner.watch_once(now + 3 * runner.STALL_SEC + runner.GIVE_UP_SEC + 5)
check("a bot that never comes back is replaced by a fresh run on the same target", did == [(uid, "restarted")] and started == [(uid, "linkedin")] and not s["running"], did)
runner._me.gen = 1                                           # this thread plays the stuck bot of the old run
check("the old stuck run sees Stop for ever", ev.is_set() is True)
del runner._me.gen
check("... the user does not", ev.is_set() is False)
runner.start = real_start

# ---- a page that does not load is not a failed application ----
class Boom:
    def __init__(self, text): self.text = text
    def apply(self, *a): raise RuntimeError(self.text)
real_ats = runner.ats
db.add_job("https://example.com/job/1", "manual", "Tester")
job = db.q("SELECT * FROM jobs")[0]
runner.ats = Boom('Page.goto: net::ERR_INTERNET_DISCONNECTED at https://example.com/job/1\nCall log:\n  - navigating to "x"')
r1 = runner._apply_one(None, job, dict(config.get("run"), page_retries=3)); st1 = db.q("SELECT status, note FROM jobs")[0]
r2 = runner._apply_one(None, job, dict(config.get("run"), page_retries=3))
r3 = runner._apply_one(None, job, dict(config.get("run"), page_retries=3)); st3 = db.q("SELECT status, note FROM jobs")[0]
# ---- the connection drops outside of a job (login check, start of a search): the bot waits and goes on ----
def whole_run(errors):
    runs, slept = [], []
    def session(p):
        runs.append(1)
        if len(runs) <= len(errors): raise RuntimeError(errors[len(runs) - 1])
    keep_ = runner._session, runner._wait_online, runner._sleep, runner.viewer.close
    runner._session, runner._wait_online, runner._sleep, runner.viewer.close = session, (lambda: slept.append("online")), (lambda sec: slept.append(sec)), (lambda u: None)
    runner.stop_event.clear(); runner.state["gen"] = runner.stop_event.of(uid).gen = 7
    try: runner._main(uid, 7)
    finally:
        runner._session, runner._wait_online, runner._sleep, runner.viewer.close = keep_
        if hasattr(runner._me, "gen"): del runner._me.gen
    return len(runs), slept
OFF = "Page.goto: net::ERR_INTERNET_DISCONNECTED at https://www.linkedin.com/feed/"
check("no internet at the login check: the bot goes on when it is back", whole_run([OFF, OFF]) == (3, ["online", 15, "online", 30]))
check("a site that never answers does not keep it going for ever", whole_run([OFF] * 50)[0] == runner.OFFLINE_TIMES + 1)
check("another error still ends the run", whole_run(["something else"])[0] == 1)
# ---- stuck in the form: tried twice, then the next job; never twice once Send was pressed ----
def stuck(reason, n=2):
    class M:
        def apply(self, *a): raise runner.forms.NeedsYou(reason)
    old, runner.ats, runner_li = runner.ats, M(), runner.linkedin.apply
    runner.linkedin.apply = M().apply
    runner._tries.clear(); out = []
    try:
        for _ in range(3):
            db.x("UPDATE jobs SET status='new' WHERE id=?", (job["id"],))
            r = runner._apply_one(None, dict(job, note=""), dict(config.get("run"), page_retries=n))
            out.append((r, db.q("SELECT status FROM jobs WHERE id=?", (job["id"],))[0]["status"]))
    finally:
        runner.ats, runner.linkedin.apply = old, runner_li
        runner._tries.clear()
    return out[:2]
RP = {"delay_min_sec": 25, "delay_max_sec": 70, "search_pause_min_sec": 8, "search_pause_max_sec": 20}
span = lambda result, now, src="linkedin": (min(x := [runner.pause_after(result, now, src, RP) for _ in range(400)]), max(x))
sent, not_sent = span(None, "applied"), span("needs_you", "needs_you")
check("the long pause only after an application that was sent", sent[0] >= 25 and sent[1] > 20 and not_sent[0] >= 8 and not_sent[1] <= 20 and span("again", "new")[1] <= 20 and span(None, "dry_run")[0] >= 25 and span(None, "applied", "linkedin_external")[1] <= 20, (sent, not_sent))
AGAIN, STOP = ("again", "new"), ("needs_you", "needs_you")
for why, want in [("stuck on an Easy Apply step; empty: City", [AGAIN, STOP]), ("could not set 'Country' - set it yourself", [AGAIN, STOP]), ("form was not accepted: This field is required", [AGAIN, STOP]),
                  ("Send was clicked but the site did not confirm, so it is probably NOT sent", [STOP, STOP]), ("form was not accepted: no confirmation page", [STOP, STOP]),
                  ("submit clicked but no confirmation: ", [STOP, STOP]), ("submit button is disabled (missing field or captcha). ", [STOP, STOP]),
                  ("captcha was not solved in time (form is filled - open the link and finish)", [STOP, STOP]), ("this site needs an account / login - apply yourself", [STOP, STOP])]:
    got = stuck(why)
    check(f"tries when it says \"{why[:45]}\"", got == want, got)
check("one try only when you want that", stuck("stuck on an Easy Apply step", 1) == [STOP, STOP])
runner._tries.clear(); db.x("UPDATE jobs SET status='new'")
once = runner._apply_one(None, dict(job, note=""), dict(config.get("run"), page_retries=1))
once_st = db.q("SELECT status FROM jobs")[0]["status"]
runner._tries.clear(); db.x("UPDATE jobs SET status='new', note=''")
two = dict(config.get("run"), page_retries=2)
runner.ats = Boom("Page.goto: Timeout 45000ms exceeded.")
res = [runner._apply_one(None, dict(job, note=""), two) for _ in range(2)]
check("with 2 tries set: second failure and the bot moves on", res == ["retry", None] and db.q("SELECT status FROM jobs")[0]["status"] == "failed", res)
db.x("UPDATE jobs SET status='new'")
check("your own retry starts the count again", runner._apply_one(None, dict(job, note="set by you"), two) == "retry")
runner._tries.clear(); db.x("UPDATE jobs SET status='new', note=''")
runner.ats = Boom('Page.goto: net::ERR_INTERNET_DISCONNECTED at https://example.com/job/1')
check("the number of tries is your setting", once is None and once_st == "failed", (once, once_st))
check("connection lost: the job stays in the queue", r1 == "retry" and st1["status"] == "new" and "tried again" in st1["note"], st1)
check("... three times, then it says so in plain words", r2 == "retry" and r3 is None and st3["status"] == "failed" and "Call log" not in st3["note"] and "no internet" in st3["note"], st3)
runner._tries.clear()
runner.ats = Boom("Page.goto: Target page, context or browser has been closed")
try:
    runner._apply_one(None, job, config.get("run")); raised = False
except RuntimeError:
    raised = True
check("browser window closed in the middle of a job: the job goes back into the queue", raised and db.q("SELECT status FROM jobs")[0]["status"] == "new")
runner.ats = real_ats
check("plain words for a slow site", "too slow" in runner.plain_error("Page.goto: Timeout 45000ms exceeded.\nCall log:\n - x"))

# ---- forms ----
PAGE = """<html><body>
<a id=mail href="mailto:jobs@firma.example?subject=Bewerbung">Per E-Mail bewerben</a>
<a id=open href="#bewerben" onclick="document.getElementById('box').style.display='block'">Jetzt bewerben!</a>
<div id=box style="display:none"><div><div><form>
  <label for=n>Name *</label><input id=n name=n required>
  <label for=e>E-Mail *</label><input id=e name=e type=email required>
  <div style="position:absolute;left:-9999px"><label for=w>Website</label><input id=w name=website></div>
  <input name="hp_check" id=hp>
  <textarea name="g-recaptcha-response" style="width:250px;height:40px"></textarea>
  <div class="sel-container"><label id=al>Anrede *</label>
    <div class="sel-control" onmousedown="document.getElementById('menu').style.display='block'" style="width:200px;height:30px;border:1px solid">
      <div class="sel-singleValue" id=sv></div>
      <input id="react-select-7-input" aria-labelledby=al class="dummyInput" role=combobox readonly style="width:1px;height:1px;opacity:0;border:0;padding:0"></div>
    <div class="sel-menu" id=menu style="display:none">
      <div id="react-select-7-option-0" class="sel-option" onclick="sv.innerText='Frau';menu.style.display='none'">Frau</div>
      <div id="react-select-7-option-1" class="sel-option" onclick="sv.innerText='Herr';menu.style.display='none'">Herr</div></div></div>
  <input type=file name=cv>
  <input type=submit value="Bewerbung senden!">
</form></div></div></div></body></html>"""
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    page = b.new_page()
    page.set_content(PAGE)
    f0 = forms.extract(page)
    check("a form that is still closed is not read as a form", f0 == [] and not ats.has_form(f0), f0)
    bt = page.evaluate(ats.BUTTONS_JS)
    check("'Jetzt bewerben!' is the Apply button, the e-mail link is not", bt["open"] and bt["openHref"] is None and bt["mail"] == "jobs@firma.example", bt)
    page.locator(f'[data-jbb="{bt["open"]}"]').click()
    fs = forms.extract(page)
    labels = [f["label"] for f in fs if f["kind"] != "file"]
    check("opened by a click: the form is there", ats.has_form(fs), labels)
    check("robot traps and the captcha's box are not questions", not any(x in " ".join(labels).lower() for x in ("website", "hp_check", "recaptcha")), labels)
    combo = next(f for f in fs if f["label"].startswith("Anrede"))
    opts = forms._combo_open(page, combo)
    check("a dropdown with a 1-pixel input: its list is read", opts == ["Frau", "Herr"], opts)
    forms._combo_close(page, combo)
    forms._combo_pick(page, combo, "Herr")
    check("... and an entry of it is chosen", page.evaluate("() => document.getElementById('sv').innerText") == "Herr")
    check("'Bewerbung senden!' is the Send button", bool(page.evaluate(ats.BUTTONS_JS)["submit"]))
    page.set_content("<html><body><div id='cookie-banner'><button onclick=\"this.parentElement.remove()\">Alle akzeptieren</button></div><form><button>OK</button></form></body></html>")
    check("a cookie banner that only offers Accept is closed", forms.dismiss_cookies(page) and page.locator("#cookie-banner").count() == 0)
    check("... and nothing else is pressed", forms.dismiss_cookies(page) is False)
    b.close()
import re
check("closed job pages are recognised", all(re.search(ats.CLOSED_RX, t, re.I) for t in ("We couldn’t find this job", "This job doesn’t exist or was removed.", "Diese Stelle ist bereits besetzt", "The position has been filled"))
      and re.search(ats.CLOSED_URL, "https://jobs.x.com/errorpage/?errortype=404") and not re.search(ats.CLOSED_RX, "Apply now for this job and find out more", re.I))

print("\nROBUST CORRECT" if not bad else "\nFAILED: " + ", ".join(bad))
sys.stdout.flush()
os._exit(1 if bad else 0)
