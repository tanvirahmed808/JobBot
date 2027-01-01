"""Public job lists (bot/feeds.py) and the forms they lead to. Nothing is asked for on the internet: the lists are made here."""
import json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_feeds_")
import app as web
from bot import ats, config, discover, feeds, forms
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

c = web.app.test_client()
c.post("/api/signup", json={"email": "ann@example.com", "name": "Ann A", "password": "ann-password-1"}); c.get("/api/state")

# ---- your portals get the two lists once ----
names = lambda: [p["search_url"] for p in config.get("portals")]
check("a new account has both lists", names()[:2] == ["feed:arbeitnow", "feed:companies"])
mine = [{"name": "Mine", "enabled": True, "search_url": "https://x.example.com/{keyword}", "link_regex": "x", "max_links": 5, "login_url": ""}]
db.set_setting("portals", mine); db.set_setting("feeds_added", False); config.ensure_defaults()
check("an older account gets them too, its own portals stay", names() == ["feed:arbeitnow", "feed:companies", mine[0]["search_url"]])
db.set_setting("portals", mine); config.ensure_defaults()
check("taken out by you: they stay out", names() == [mine[0]["search_url"]])

# ---- places and dates ----
for place, want in [("Dubai, UAE", {"united arab emirates"}), ("Riyadh", {"saudi arabia"}), ("Abu Dhabi; London", {"united arab emirates", "united kingdom"}), ("München", {"germany"}), ("Doha", {"qatar"}),
                    ("Zürich, Switzerland", {"switzerland"}), ("Sigmaringen", set()), ("Join us", set()), ("Austin, TX, US", {"united states"}), ("Romania", {"romania"}), ("Muscat, Oman", {"oman"})]:
    check(f"place: {place}", feeds.lands(place) == want, feeds.lands(place))
check("countries as you write them", [feeds.land(x) for x in ("KSA", "UAE", "Germany", "Oman")] == ["saudi arabia", "united arab emirates", "germany", "oman"])
check("dates: text, seconds, milliseconds, nothing", abs(feeds.stamp(time.time() * 1000) - time.time()) < 2 and feeds.stamp("2026-12-25T10:30:00-05:00") > 1e9 and feeds.stamp(None) == feeds.stamp("soon") == 0)

# ---- the lists ----
now, old = time.time() - 3600, time.time() - 40 * 86400
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))
an = lambda slug, title, place, t=now, remote=False: {"url": f"https://www.arbeitnow.com/jobs/companies/a/{slug}", "title": title, "company_name": "Firm " + slug, "location": place, "created_at": int(t), "remote": remote}
LISTS = {
    "arbeitnow.com/api/job-board-api?page=1": {"data": [an("1", "C# Developer", "Berlin"), an("2", "C# Developer", "London"), an("3", "Cook", "Berlin"), an("4", "C# Entwickler (m/w/d)", "Versmold"),
        an("5", "C# Developer", "Versmold"), an("6", "C# Werkstudent", "Berlin"), an("7", "C# Lead", "Berlin", old)]},
    "boards/acme/jobs": {"jobs": [{"absolute_url": "https://job-boards.greenhouse.io/acme/jobs/11?gh_jid=11", "title": "Senior C# Developer", "location": {"name": "Dubai"}, "first_published": iso(now), "id": 11, "company_name": "Acme"},
        {"absolute_url": "https://acme.com/jobs?gh_jid=12", "title": "C# Architect", "location": {"name": "Riyadh, Saudi Arabia"}, "first_published": iso(now), "id": 12}]},
    "postings/levco": [{"applyUrl": "https://jobs.lever.co/levco/a1/apply", "text": "C# Engineer", "categories": {"allLocations": ["Doha", "Paris"]}, "createdAt": now * 1000}],
    "recco.recruitee.com": {"offers": [{"careers_url": "https://recco.recruitee.com/o/c-dev", "title": "C# Dev", "city": "Hamburg", "country": "Germany", "published_at": iso(now)}]}}
XML = f"<workzag-jobs><position><id>77</id><office>Hannover</office><name>C# Entwickler (m/w/d)</name><createdAt>{iso(now)}</createdAt></position></workzag-jobs>".encode()
asked = []
def fake(url, *a, **k):
    asked.append(url)
    if "perco.jobs.personio.de" in url: return XML
    hit = next((v for k_, v in LISTS.items() if k_ in url), None)
    if hit is None: raise OSError("404")
    return json.dumps(hit).encode()
feeds.get, feeds.COMPANIES = fake, "greenhouse: acme gone\nlever: levco"
feeds.target = lambda url: "" if url.endswith("/4") else "https://jobs.lever.co/x/" + url[-1] + "?utm_source=arbeitnow.com"
S = dict(config.get("search"), countries=["Germany"], keywords=["C# Developer"], exclude_title="werkstudent", include_title="", remote_only=False, remote_countries=[], posted_within_hours=72)
ev, say = threading.Event(), lambda t: None
r = feeds.find("arbeitnow", S, 72, say, ev)
check("arbeitnow: your words, country, time and no excluded title; the company's own page is the link", [x["url"] for x in r] == ["https://jobs.lever.co/x/1"], r)
feeds.target = lambda url: "https://jobs.lever.co/x/" + url[-1]
check("a small town counts as Germany only when the title is written the German way", [x["url"][-1] for x in feeds.find("arbeitnow", S, 72, say, ev)] == ["1", "4"])
check("remote only: a job that does not say so is left out", feeds.find("arbeitnow", dict(S, remote_only=True), 72, say, ev) == [])

db.add_job("https://recco.recruitee.com/o/other", "manual", "Seen before"); i = db.add_job("https://www.linkedin.com/jobs/view/5/", "linkedin", "On LinkedIn")
db.set_job(i, status="needs_you", note="captcha - company site: https://perco.jobs.personio.de/job/5?x=1")
check("companies the bot has met are in the list, before the built-in ones", feeds.companies() == [("personio", "perco.jobs.personio.de"), ("recruitee", "recco"), ("greenhouse", "acme"), ("greenhouse", "gone"), ("lever", "levco")], feeds.companies())
r = feeds.find("companies", dict(S, countries=["UAE", "KSA", "Qatar", "Germany"]), 72, say, ev)
check("the four systems are read, each job with your name of its country", sorted((x["country"], x["url"]) for x in r) == sorted([("UAE", "https://job-boards.greenhouse.io/acme/jobs/11?gh_jid=11"), ("KSA", "https://job-boards.greenhouse.io/acme/jobs/12"),
      ("Qatar", "https://jobs.lever.co/levco/a1/apply"), ("Germany", "https://recco.recruitee.com/o/c-dev"), ("Germany", "https://perco.jobs.personio.de/job/77")]), r)
asked.clear(); feeds.find("companies", S, 72, say, ev)
check("a company without a list is not asked again", not any("/gone/" in u for u in asked) and any("/acme/" in u for u in asked))
check("nothing about you is in an address that is asked for", not any("ann" in u.lower() or "example.com" in u for u in asked))

# ---- as a portal, with the limit of the queue ----
P = [{"name": "Lists", "enabled": True, "search_url": "feed:companies", "link_regex": "", "max_links": 15, "login_url": ""}]
waiting = lambda: db.q("SELECT COUNT(*) n FROM jobs WHERE status='new' AND source='portal:Lists'")[0]["n"]
left, S4 = {}, dict(S, countries=["UAE", "KSA", "Qatar", "Germany"], run_countries=[])
def round_():
    q = discover.Queue(waiting, 2, left); n = discover.run(None, P, dict(S4, _queue=q), say, ev); return n, q.stopped
one = round_(); asked.clear(); db.x("UPDATE jobs SET status='applied' WHERE status='new'"); two = round_(); again = len(asked); db.x("UPDATE jobs SET status='applied' WHERE status='new'"); three = round_()
check("two at a time, all five come, the lists are read once", (one, two, three) == ((2, True), (2, True), (1, False)) and again == 0 and len(asked) == 0, (one, two, three, again))
check("an unknown list does not stop the others", discover.run(None, [dict(P[0], search_url="feed:nonsense"), P[0]], S4, say, ev) == 0)

# ---- the forms ----
with sync_playwright() as p:
    br = p.chromium.launch(); pg = br.new_page()
    icon = lambda i: f'<label for="{i}"><svg width=24 height=24><desc><p>SVGs not supported by this browser.</p></desc></svg></label>'
    up = lambda i, n, acc, req: f'<div><span id="{i}_l">{n}</span><div>{icon(i)}<input type=file id="{i}" accept="{acc}" aria-labelledby="{i}_l d{i}" {req}><label role=button for="{i}" id="d{i}">Choisissez un fichier</label></div></div>'
    pg.set_content(up("a", "Photo", ".png,image/png", "") + up("b", "CV", ".pdf", "required") + '<label for=c>Resume*</label><input id=c type=file><label>Email <input type=email></label>')
    f = [x for x in forms.extract(pg) if x["kind"] == "file"]
    check("upload boxes with an icon are called what stands over them", f[0]["label"].startswith("Photo") and f[1]["label"].startswith("CV") and f[2]["label"] == "Resume*", [x["label"] for x in f])
    from bot import answers
    d = [answers.decide(x, dict(config.get("profile"), cv_path="cv.pdf"), []) for x in f]
    check("... the CV goes into the CV box, not into the photo", d[1] == {"action": "file", "which": "cv"} and d[0].get("action") != "file", d)
    # a link of another site that leads to a Personio job page: the bot goes on to the form itself
    seen = []
    def serve(r):
        u = r.request.url; seen.append(u)
        if "short.example" in u: r.fulfill(status=200, content_type="text/html", body="<script>location.href='https://perco.jobs.personio.de/job/77'</script>")
        elif "/apply" in u: r.fulfill(status=200, content_type="text/html", body="<form><label>Email* <input type=email required></label><label>CV* <input type=file required></label><button>Send</button></form>")
        else: r.fulfill(status=200, content_type="text/html", body="<h1>C# Entwickler</h1><p>A text about the job, without any button.</p>")
    ctx = br.new_context(); ctx.route("**/*", serve); pg = ctx.new_page()
    cv = os.path.join(db.user_dir(), "cv.pdf"); open(cv, "wb").write(b"%PDF-1.4 t")
    res = ats.apply(pg, {"id": 1, "url": "https://short.example/1", "title": "C#", "source": "portal:Lists"}, dict(config.get("profile"), email="ann@example.com", cv_path=cv), [], dict(config.get("run"), dry_run=True, captcha_wait_minutes=0), say)
    check("a link that leads to a Personio page: straight to the form there (dry run, nothing sent)", res[0] == "dry_run" and any("/job/77/apply" in u for u in seen), (res, seen))
    br.close()
print("\n" + ("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")); sys.exit(1 if bad else 0)
