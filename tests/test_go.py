"""The bot keeps going: each LinkedIn search is read several pages deep, jobs found beyond the queue limit are kept (LinkedIn is
not asked for them again), and "Search now" or another choice ends the wait for the next search. Throw-away data, made-up pages."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_go_")
import app as web
from bot import config, runner
L = runner.linkedin

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"}); c.get("/api/state")
db.set_setting("search", dict(config.get("search"), countries=["Germany"], keywords=["C#", "Java"], run_countries=[], posted_within_hours=24, include_title="", exclude_title=""))
RUN = dict(config.get("run"), linkedin_enabled=True, linkedin_external=True, own_model=False, limit_external=False, linkedin_guard=False, queue_max=10,
           search_pages=5, search_pause_min_sec=0, search_pause_max_sec=0, delay_min_sec=1, delay_max_sec=1, auto_answer=False)
db.set_setting("run", RUN)

class Page:
    """LinkedIn's new search page: 4 pages with 6 jobs each, then no Next button."""
    mouse = type("M", (), {"move": lambda *a: None, "wheel": lambda *a: None})()
    def __init__(self): self.opened, self.at, self.url, self.nexts = [], 0, "", 0
    def is_closed(self): return False
    def goto(self, url, **k): self.opened.append(url); self.url, self.at = url, 0
    def wait_for_timeout(self, ms): pass
    def evaluate(self, js, *a):
        if js == L.NEXT_JS:
            if self.at >= 3: return False
            self.at += 1; self.nexts += 1; return True
        if js == L.CARDS_JS:
            base = 100000 * (1 + (self.url.endswith("Java"))) + 100 * self.at
            return [{"id": str(base + i), "title": "C# Java Developer", "company": f"Firm {base + i}", "text": "Full-time", "applied": False, "kind": "new"} for i in range(6)]
        return False
page = Page()
class Ctx:
    pages = [page]
    def add_init_script(self, *a): pass
    def expose_binding(self, *a): pass
    def new_page(self): return page
    def close(self): pass
applied, most, portals, idle, NOW = [], [0], [], [], {}
def one(pg, job, run):
    most[0] = max(most[0], db.q("SELECT COUNT(*) n FROM jobs WHERE status='new'")[0]["n"])
    applied.append(job["url"]); db.set_job(job["id"], status="applied"); return None
def nap(sec):
    if sec != 30: return
    idle.append((len(page.opened), page.nexts, c.get("/api/state").get_json()["idle_until"]))
    if len(idle) == 1: NOW["r"] = c.post("/api/search_now", json={}).status_code
    elif len(idle) == 2: db.set_setting("search", dict(config.get("search"), posted_within_hours=168))
    elif len(idle) == 3: runner.stop_event.set()
    else: runner.stop_event.set()
keep = {k: getattr(L, k) for k in ("ensure_login", "search_pages", "close_note", "NEW_PAGE_MIN")}
L.ensure_login, L.search_pages, L.close_note, L.NEW_PAGE_MIN = (lambda *a: True), (lambda kw, country, *a: [("new", f"https://x/{kw}")]), (lambda pg: ""), 1
keep2 = runner._launch, runner._tidy, runner._apply_one, runner._sleep, runner.discover.run
runner._launch, runner._tidy, runner._apply_one, runner._sleep = (lambda p, r: Ctx()), (lambda *a: page), one, nap
runner.discover.run = lambda *a: portals.append(1) or 0
uid = db.q("SELECT 1 x") and 1
check("Search now needs a running bot", c.post("/api/search_now", json={}).status_code == 400)
runner.state.update(running=True, user_id=1, target="all"); runner.stop_event.clear(); threading.Timer(40, runner.stop_event.set).start()
began = time.time()
try:
    runner._session(None)
finally:
    runner._launch, runner._tidy, runner._apply_one, runner._sleep, runner.discover.run = keep2
    for k, v in keep.items(): setattr(L, k, v)
    runner.stop_event.clear(); runner.state.update(running=False, user_id=None)
check("every page of the list is read: all 48 jobs of two searches, each once", len(applied) == len(set(applied)) == 48, len(applied))
check("never more than 10 in the queue", most[0] == 10, most)
check("LinkedIn was asked only once per search for them", idle and idle[0][:2] == (2, 6), idle)
check("then it is idle and says when it searches next", idle and idle[0][2] > time.time() + 60, idle)
check("Search now: searched again without waiting", NOW.get("r") == 200 and len(idle) > 1 and idle[1][0] == 4, (NOW, idle))
check("a longer time chosen while it runs: searched at once", len(idle) > 2 and idle[2][0] == 6, idle)
check("the setting is kept in its bounds", [runner.search_pages({"search_pages": v}) for v in (0, 3, 99, "x")] == [1, 3, 10, 5])

# a later round of the same choice reads two pages only
page.opened, page.nexts = [], 0
L.search_pages, L.close_note, L.NEW_PAGE_MIN = (lambda kw, country, *a: [("new", f"https://x/{kw}")]), (lambda pg: ""), 1
L.GUARD["on"], L.SEARCH_PAUSE = False, (0, 0)
L.discover(page, dict(config.get("search"), _pages=2), lambda t: None, runner.stop_event, easy_only=False)
check("a later round reads two pages per search", page.nexts == 2, page.nexts)
for k, v in keep.items(): setattr(L, k, v)

# the same job twice: no page is opened, so no long pause after it
a = db.add_job("https://www.linkedin.com/jobs/view/1/", "linkedin", "AI Consultant", "EY", "Germany"); db.set_job(a, status="needs_you", note="captcha")
b = db.add_job("https://www.linkedin.com/jobs/view/2/", "linkedin", "AI Consultant", "EY", "Germany")
r = runner._apply_one(None, db.q("SELECT * FROM jobs WHERE id=?", (b,))[0], dict(RUN, one_per_company=True))
check("a job posted twice costs a second, not ten", r == "twin" and runner.pause_after(r, "skipped", "linkedin", RUN) <= 1, r)
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
