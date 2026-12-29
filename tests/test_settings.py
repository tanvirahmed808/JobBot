"""One tick box or list of the page saves ONE setting and leaves the others alone; the search ignores capitals
also for ä ö ü; "I applied" keeps where the application went; old queued jobs wait when a shorter time is chosen;
a portal renamed during a normal run keeps its new jobs. Runs against a throw-away data folder."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_data_")      # BEFORE the app is imported: accounts go here
import app as web
from bot import config, runner

bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info) if info != "" else name)

c = web.app.test_client()
r = c.post("/api/signup", json={"email": "alex.sample@example.com", "name": "Alex Sample", "password": "not-a-real-password"})
uid = db.get_user(email="alex.sample@example.com")["id"]
db.use_user(uid); config.ensure_defaults(); db.set_setting("setup_done", True)
post = lambda url, body: c.post(url, json=body)
check("logged in", c.get("/api/state").status_code == 200, c.get("/api/state").status_code)

# ---- a part of the settings is merged, never stored as the whole ----
run0 = dict(config.get("run"), dry_run=True, linkedin_daily_limit=5, linkedin_enabled=False)
search0 = dict(config.get("search"), keywords=["Python Developer", "Data Engineer"], countries=["Germany"], exclude_title="senior", posted_within_days=14)
post("/api/settings", {"run": run0, "search": search0})
r = post("/api/settings", {"run": {"tailor_cv": True}}).get_json()
now = config.get("run")
check("one tick box saves one setting: dry run and the limits stay", now["tailor_cv"] is True and now["dry_run"] is True and now["linkedin_daily_limit"] == 5
      and now["linkedin_enabled"] is False and r["run"] == now, now)
r = post("/api/settings", {"search": {"posted_within_hours": 2, "posted_within_days": 1}}).get_json()
now = config.get("search")
check("the time next to Start saves the time only", now["posted_within_hours"] == 2 and now["keywords"] == ["Python Developer", "Data Engineer"]
      and now["countries"] == ["Germany"] and now["exclude_title"] == "senior" and r["search"] == now, now)
post("/api/settings", {"search": {k: v for k, v in now.items() if k != "posted_within_hours"}})
check("the Search tab saved with the same days: the hours stay", config.get("search")["posted_within_hours"] == 2)
post("/api/settings", {"search": dict({k: v for k, v in now.items() if k != "posted_within_hours"}, posted_within_days=5)})
check("the days changed on the Search tab: they count again", config.get("search")["posted_within_hours"] == 0 and config.get("search")["posted_within_days"] == 5)
check("not a group of settings: refused, nothing stored", post("/api/settings", {"run": "x"}).status_code == 400 and config.get("run")["dry_run"] is True)
check("a bad title pattern is still refused", post("/api/settings", {"search": {"exclude_title": "("}}).status_code == 400 and config.get("search")["exclude_title"] == "senior")

# ---- the search ignores capitals, also for letters outside a-z ----
a = db.add_job("https://jobs.example.com/1", "manual", "Übersetzer Englisch", "Österreichische Post AG", "München")
b = db.add_job("https://jobs.example.com/2", "manual", "GESCHÄFTSFÜHRER Vertrieb", "Müller GmbH", "Köln")
db.add_job("https://jobs.example.com/3", "manual", "Backend Developer", "Acme", "Berlin")
ids = lambda q: sorted(j["id"] for j in c.get("/api/jobs", query_string={"meta": "1", "q": q}).get_json()["rows"])
for q, want in [("übersetzer", [a]), ("ÜBERSETZER", [a]), ("österreichische", [a]), ("MÜNCHEN", [a]), ("geschäftsführer", [b]), ("KÖLN", [b]),
                ("müller köln", [b]), ("BACKEND", [3]), ("100%", []), ("_", [])]:
    check(f"search {q!r}", ids(q) == want, ids(q))
check("the CSV uses the same search", "Übersetzer" in c.get("/export.csv", query_string={"q": "übersetzer"}).get_data(as_text=True))

# ---- "I applied" keeps the company site of a LinkedIn job, whichever way its note says it ----
x = db.add_job("https://www.linkedin.com/jobs/view/900/", "linkedin_external", "Dev", "Ostwind")
db.set_job(x, status="dry_run", note="on ostwind.jobs.personio.de. form filled, NOT submitted (dry run). uploaded cv")
post(f"/api/jobs/{x}/status", {"status": "applied"})
job = db.q("SELECT * FROM jobs WHERE id=?", (x,))[0]
check("'I applied' on a job the bot left on a company site: the place stays", job["site"] == "ostwind.jobs.personio.de" and db.place_of(job) == "Personio", (job["site"], db.place_of(job)))
y = db.add_job("https://www.linkedin.com/jobs/view/901/", "linkedin_easy", "Dev", "Acme")
post(f"/api/jobs/{y}/status", {"status": "applied"})
check("an Easy Apply job stays a LinkedIn job", db.place_of(db.q("SELECT * FROM jobs WHERE id=?", (y,))[0]) == "LinkedIn")

# ---- "jobs of the last N hours": what the search found longer ago waits ----
db.x("DELETE FROM jobs")
day = 86400
old = db.add_job("https://jobs.example.com/old", "portal:Local", "Old"); db.x("UPDATE jobs SET created=? WHERE id=?", (time.time() - 20 * day, old))
mine = db.add_job("https://jobs.example.com/mine", "manual", "Mine"); db.x("UPDATE jobs SET created=? WHERE id=?", (time.time() - 20 * day, mine))
tried = db.add_job("https://jobs.example.com/tried", "portal:Local", "Tried")
db.x("UPDATE jobs SET created=?, note='answers received - retrying' WHERE id=?", (time.time() - 20 * day, tried))
new = db.add_job("https://jobs.example.com/new", "portal:Local", "New")
run = dict(config.get("run"), external_daily_limit=40)
order = []
for _ in range(5):
    j = runner._next_job(run, "all", {"posted_within_hours": 24})
    if not j:
        break
    order.append(j["id"]); db.set_job(j["id"], status="skipped")
check("24 hours chosen: the 20 day old job of a search waits; your own link, a job already worked on and the new one go",
      order == [mine, tried, new] and db.q("SELECT status FROM jobs WHERE id=?", (old,))[0]["status"] == "new", order)
check("30 days chosen: it is taken", runner._next_job(run, "all", {"posted_within_hours": 0, "posted_within_days": 30})["id"] == old)
check("no search given (older callers): no age rule", runner._next_job(run, "all")["id"] == old)

# ---- a portal renamed while a normal run searches it ----
before = [{"name": "Local", "search_url": "https://s.example.com/?q={keyword}", "link_regex": "x"}, {"name": "Other", "search_url": "https://o.example.com/", "link_regex": "y"}]
after = [dict(before[0], name="Renamed"), before[1]]
check("the same portal under a new name is recognised", config.renamed_portals(before, after) == {"Local": "Renamed"} and web.renamed_portals is config.renamed_portals)
check("a removed portal is not a renamed one", config.renamed_portals(before, [before[1]]) == {} and config.renamed_portals(before, before) == {})
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot", "runner.py"), encoding="utf-8").read()
check("every kind of run moves the jobs of a renamed portal", "for old, new in config.renamed_portals(portals, config.get(\"portals\")).items():" in src)

for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("SETTINGS, SEARCH AND QUEUE CORRECT")
