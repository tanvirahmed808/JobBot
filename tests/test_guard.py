"""LinkedIn says it is too much, warns or logs out: the bot slows down or leaves LinkedIn alone, and the queue is kept.
Pages made here, no real site."""
import os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
from bot import config, db, linkedin, runner
from playwright.sync_api import sync_playwright

bad = 0
def check(name, ok, info=""):
    global bad
    bad += not ok
    print("OK  " if ok else "FAIL", name, "" if ok else info)

RUN = dict(config.get("run"), dry_run=False, linkedin_enabled=True, linkedin_external=True, own_model=False, search_pause_min_sec=5, search_pause_max_sec=5)
JOB = "<main><h1>Developer</h1><p>" + "We use automated tools, security check pipelines and look for unusual activity in networks. " * 30 + "</p></main>"
PAGES = {
    "/jobs/view/1/": (200, JOB),
    "/jobs/view/2/": (429, "<p>Too many requests</p>"),
    "/jobs/view/3/": (200, JOB + '<div role="dialog">We noticed unusual activity from your account. It looks like you use automated tools.</div>'),
    "/jobs/view/4/": (200, "<p>Your account is temporarily restricted</p>"),
    "/jobs/view/5/": (200, JOB + '<div role="dialog">Easy Apply to Acme - do you have experience with automated tools?</div>'),
    "/checkpoint/challenge/": (200, "<p>Let's do a quick check</p>"), "/login": (200, "<p>Sign in</p>"),
    "/jobs/view/7/": (999, "<p>denied</p>"),
}
def serve(route):
    path = "/" + route.request.url.split("/", 3)[3].split("?")[0]
    code, body = PAGES.get(path, (200, "<p>nothing</p>"))
    route.fulfill(status=code, content_type="text/html", body="<!doctype html><html><body>" + body + "</body></html>")
U = "https://www.linkedin.com"

with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(); page.route("**/*", serve)
    def level(path):
        r = page.goto(U + path)
        try:
            linkedin.look(page, r); return None
        except linkedin.Warned as e:
            return e.level
    check("the text of a job is never taken for a warning", level("/jobs/view/1/") is None)
    check("the Easy Apply window is no warning", level("/jobs/view/5/") is None)
    check("too many pages", (level("/jobs/view/2/"), level("/jobs/view/7/")) == ("slow", "slow"))
    check("a warning in a window, a page with nothing but a warning, a security check", [level(x) for x in ("/jobs/view/3/", "/jobs/view/4/", "/checkpoint/challenge/")] == ["stop"] * 3)
    check("logged out is no warning", level("/login") == "login")

    # ---- a whole job ----
    jobs = {k: db.add_job(f"{U}/jobs/view/{k}/", "linkedin", f"Job {k}", "Acme") for k in (2, 3)}
    row = lambda k: db.q("SELECT * FROM jobs WHERE id=?", (jobs[k],))[0]
    real_time, now = time.time, time.time()
    nxt = lambda: (runner._next_job(RUN, "linkedin") or {}).get("id")
    check("fast at first", runner.pause_after(None, "needs_you", "linkedin", RUN) == 5 and nxt() is not None)
    r = runner._apply_one(page, row(2), RUN); g = runner.guard()
    check("too many: a short rest, the job stays in the queue", r == "later" and row(2)["status"] == "new" and nxt() is None and 15 * 60 < g["until"] - now < 25 * 60, (r, g))
    runner.time.time = lambda: now + 26 * 60
    try:
        check("after the rest: on again, slowly", nxt() is not None and min(runner.pause_after(None, "needs_you", "linkedin", RUN) for _ in range(50)) >= 25)
        check("... other sites are not slowed down", runner.pause_after(None, "needs_you", "portal:X", RUN) == 5)
        runner._apply_one(page, row(2), RUN)
        check("the second time: LinkedIn is left alone until tomorrow", runner.guard()["until"] - now > 11 * 3600 and nxt() is None)
        runner.guard_clear()
        check("you say it is fine: on again, slowly", nxt() is not None and runner.slowly(RUN))
    finally:
        runner.time.time = real_time
    db.set_setting("linkedin_guard_state", {})
    runner._apply_one(page, row(3), RUN)
    check("a warning: stopped at once, also after a new start", row(3)["status"] == "new" and nxt() is None and runner.guard()["until"] - now > 11 * 3600 and "unusual activity" in runner.guard()["why"])
    check("switched off in the settings: no rest", (runner._next_job(dict(RUN, linkedin_guard=False), "linkedin") or {}).get("id") is not None)
    db.set_setting("linkedin_guard_state", {})
    # ---- logged out in the middle: the queue is not turned into "needs you" ----
    # (moved on by the page itself: a real redirect would leave the pages made here and open the real site)
    PAGES["/jobs/view/3/"] = (200, "<script>location.replace('/login')</script>")
    r = runner._apply_one(page, row(3), RUN)
    check("logged out: the job stays in the queue, the bot asks for the login", r == "later" and row(3)["status"] == "new" and runner.state["li_lost"] is True and not runner.rests(RUN), (r, dict(row(3))))
    # ---- the search ----
    page.unroute("**/*"); page.route("**/*", lambda route: route.fulfill(status=429, body="Too many requests"))
    linkedin.SEARCH_PAUSE = (0, 0)
    try:
        linkedin.discover(page, {"countries": ["Germany"], "keywords": ["C#"]}, lambda t: None, threading.Event()); got = None
    except linkedin.Warned as e:
        got = e.level
    check("the search stops at the first sign too", got == "slow", got)
    b.close()
print("FAILED" if bad else "ALL OK")
sys.exit(1 if bad else 0)
