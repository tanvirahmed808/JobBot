"""The countries next to Start: search and apply only there, the jobs of the others wait. Throw-away data, page served here."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_places_")
import app as web
from bot import config, runner
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

PORT = 8783
c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"})
c.get("/api/state"); db.set_setting("setup_done", True)
db.set_setting("search", dict(config.get("search"), countries=["Germany", "USA", "UAE"], keywords=["C#"], posted_within_days=30))
RUN = dict(config.get("run"), linkedin_enabled=True, linkedin_external=True, own_model=False, limit_external=False)
de = db.add_job("https://www.linkedin.com/jobs/view/1/", "linkedin", "A", "X", "Germany")
us = db.add_job("https://www.linkedin.com/jobs/view/2/", "linkedin", "B", "Y", "USA")
po = db.add_job("https://jobs.example.com/3", "portal:Demo", "C", "Z", "UAE")
nxt = lambda target="all", run=RUN: (runner._next_job(run, target, config.get("search")) or {}).get("id")
pick = lambda *names: c.post("/api/settings", json={"search": {"run_countries": list(names)}})

# ---- which job comes next ----
check("nothing chosen: every country, in the order they came", nxt() == de)
pick("usa")
check("one country: only its jobs, however it is written", nxt() == us and config.get("search")["countries"] == ["Germany", "USA", "UAE"])
pick("UAE")
check("the same for the other portals", nxt() == po and nxt("linkedin") is None)
pick("UAE", "Germany")
check("two countries", nxt() == de)
pick("Bahrain")
check("a country without jobs: nothing, not another country", nxt() is None)
man = db.add_job("https://careers.example.com/4", "manual", "Mine")
check("a link you added yourself always goes", nxt() == man)
db.set_job(man, status="skipped")
check("something else than a list is refused", c.post("/api/settings", json={"search": {"run_countries": "USA"}}).status_code == 400 and config.get("search")["run_countries"] == ["Bahrain"])

# ---- the search of a running bot: the chosen countries only, and a new choice at once ----
class Tab:
    def is_closed(self): return False
class Ctx:
    pages = [Tab()]
    def add_init_script(self, *a): pass
    def expose_binding(self, *a): pass
    def new_page(self): return Tab()
    def close(self): pass
searched = []
def discover(page, search, status, stop, easy_only=True):
    searched.append(list(search["countries"]))
    if len(searched) == 1: pick("Oman", "Qatar")
    elif len(searched) == 2: pick()
    else: runner.stop_event.set()
    return 0
keep = runner._launch, runner.linkedin.discover, runner.linkedin.ensure_login, runner.discover.run, runner._sleep, runner._next_job
runner._launch, runner.linkedin.discover, runner.linkedin.ensure_login = (lambda p, r: Ctx()), discover, (lambda *a: True)
runner.discover.run, runner._sleep, runner._next_job = (lambda *a: 0), (lambda s: None), (lambda *a, **k: None)
db.set_setting("run", RUN); pick("USA"); runner.stop_event.clear(); runner.state["target"] = "all"
threading.Timer(20, runner.stop_event.set).start()
try:
    runner._session(None)
finally:
    runner._launch, runner.linkedin.discover, runner.linkedin.ensure_login, runner.discover.run, runner._sleep, runner._next_job = keep
    runner.stop_event.clear()
check("the search takes the chosen countries; a new choice is searched at once", searched == [["USA"], ["Oman", "Qatar"], ["Germany", "USA", "UAE"]], searched)

# ---- no more jobs in the queue than you want: search a few, apply, search on where it stopped ----
db.x("DELETE FROM jobs"); pick(); db.set_setting("run", dict(RUN, queue_max=3)); looked, applied, most, num = [], [], [0], [100]
db.set_setting("search", dict(config.get("search"), countries=["Germany", "USA"], keywords=["C#", "Java"], run_countries=[]))
class Page2(Tab):
    url = "https://www.linkedin.com/jobs/search-results/?f_TPR=r1"
    mouse = type("M", (), {"move": lambda *a: None, "wheel": lambda *a: None})()
    def goto(self, url, **k): looked.append(url)
    def wait_for_timeout(self, ms): pass
    def evaluate(self, js, *a):
        if js == runner.linkedin.CARDS_JS:     # every search lists two jobs of its own
            k = 1000 + 10 * sorted(set(looked)).index(looked[-1])
            return [{"id": str(k + i), "title": "C# Java Developer", "company": f"Firm {k + i}", "text": "Easy Apply" if i == 1 else "", "applied": False, "kind": "old"} for i in (0, 1)]
        return False
page2 = Page2(); Ctx.pages = [page2]
keep = runner._launch, runner.linkedin.ensure_login, runner.linkedin.search_pages, runner.linkedin.close_note, runner.discover.run, runner._sleep, runner._apply_one, runner.linkedin.GUARD["on"], runner._tidy
runner._tidy = lambda *a: page2
runner._launch, runner.linkedin.ensure_login = (lambda p, r: Ctx()), (lambda *a: True)
runner.linkedin.search_pages = lambda kw, country, *a: [("old", f"https://x/{country}/{kw}")]
runner.linkedin.close_note = lambda pg: ""
portal_rounds = []
runner.discover.run = lambda *a: portal_rounds.append(1) or 0
runner._sleep = lambda sec: sec == 30 and runner.stop_event.set()     # idle: everything is done
def one(page, job, run):
    most[0] = max(most[0], db.q("SELECT COUNT(*) n FROM jobs WHERE status='new'")[0]["n"])
    applied.append(job["url"]); db.set_job(job["id"], status="applied"); return None
runner._apply_one = one
db.set_setting("run", dict(RUN, queue_max=3, linkedin_guard=False, search_pause_min_sec=0, search_pause_max_sec=0, delay_min_sec=1, delay_max_sec=1)); runner.stop_event.clear()
threading.Timer(25, runner.stop_event.set).start()
try:
    runner._session(None)
finally:
    runner._launch, runner.linkedin.ensure_login, runner.linkedin.search_pages, runner.linkedin.close_note, runner.discover.run, runner._sleep, runner._apply_one, runner.linkedin.GUARD["on"], runner._tidy = keep
    runner.stop_event.clear()
check("never more than your number in the queue", most[0] == 3, most)
check("nothing is lost: every job of all four searches was applied to, each once", len(applied) == 8 and len(set(applied)) == 8, applied)
check("it goes on where it stopped instead of starting over; the portals come after that", looked[0].endswith("Germany/C#") and looked[-1].endswith("USA/Java") and len(looked) <= 6 and len(portal_rounds) == 1, (looked, portal_rounds))
Q = runner.discover.Queue(lambda: 999, 0, {})
check("0 = no limit", Q.full("linkedin", 1) is False)

# ---- the box on the page ----
db.x("DELETE FROM jobs"); db.set_setting("search", dict(config.get("search"), countries=["Germany", "USA", "UAE"]))
for i, place in enumerate(["Germany", "USA", "UAE"]): db.add_job(f"https://jobs.example.com/p{i}", "portal:Demo", "J", "F", place)
srv = make_server("127.0.0.1", PORT, web.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width": 1280, "height": 800}); pg = ctx.new_page(); errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    ctx.request.post(f"http://127.0.0.1:{PORT}/api/login", data={"email": "ann@example.com", "password": "ann-password-1"})
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_selector("#startPlaces", state="visible", timeout=10000)
    text = lambda: pg.inner_text("#startPlacesText")
    def saved(want):
        for _ in range(40):
            if config.get("search")["run_countries"] == want: return True
            time.sleep(.1)
        return False
    check("at first: all countries", text() == "All countries")
    pg.click("#startPlaces summary"); body = pg.inner_text("#startPlacesList")
    check("the list shows your countries and how many jobs wait there", all(x in body for x in ("All countries", "Germany", "USA", "UAE", "1 waiting")), body)
    pg.check('#startPlacesList input[data-c="Germany"]')
    check("one tick is saved and shown", saved(["Germany"]) and text() == "Germany", (config.get("search")["run_countries"], text()))
    pg.check('#startPlacesList input[data-c="UAE"]')
    check("a second one, the list stays open", saved(["Germany", "UAE"]) and text() == "Germany, UAE" and pg.is_visible("#startPlacesList"))
    if len(sys.argv) > 1: pg.screenshot(path=sys.argv[1])
    pg.reload(); pg.wait_for_selector("#startPlaces", state="visible")
    pg.wait_for_function("document.querySelector('#startPlacesText').textContent !== 'All countries'", timeout=8000)
    check("after a reload it is still so", text() == "Germany, UAE")
    pg.click("#startPlaces summary"); pg.check("#startPlacesList input[data-all]")
    check("\"All countries\" takes every tick away", saved([]) and text() == "All countries" and pg.locator("#startPlacesList input[data-c]:checked").count() == 0)
    pg.click("h1")
    check("a click elsewhere closes the list, no error on the page", not pg.is_visible("#startPlacesList") and not errors, errors)
    b.close()
srv.shutdown()
print("COUNTRIES CORRECT" if not bad else "FAILED: " + "; ".join(bad))
sys.stdout.flush(); os._exit(1 if bad else 0)
