"""Jobs from lists that sites publish for programs: no browser, no login, no captcha, and every job leads straight to the
company's own form.

"feed:arbeitnow"  the public list of arbeitnow.com (Germany and its neighbours)
"feed:companies"  the public lists of single companies on Greenhouse, Lever, Recruitee and Personio. Which companies: the ones
                  below, and every company whose form on one of these systems the bot has come across - so the list grows by itself.

Used as the search address of a job portal (Job portals tab). Only the address of the list is asked for; nothing about you is sent."""
import json
import re
import time
import urllib.error
import urllib.parse as up
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from . import answers, config, db

COMPANIES = """greenhouse: bybit binance scaleai tamara celonis deliveroo helsing elastic anthropic databricks mongodb datadog stripe gitlab
isaraerospace okx wolt autoscout24 trivago careem intercom n26 staffbase cloudflare figma faire flix ripple brex turing canonical
hellofresh commercetools contentful sumup scout24 raisin
lever: netlight binance palantir toptal"""
MOST = 400             # companies asked in one round
PAGES = 12             # of arbeitnow, 300 jobs each

# towns in job lists are often written without their country
TOWNS = {
    "germany": "berlin hamburg münchen munich köln cologne frankfurt stuttgart düsseldorf dusseldorf leipzig dortmund essen bremen dresden hannover hanover "
               "nürnberg nuremberg duisburg bochum wuppertal bielefeld bonn münster karlsruhe mannheim augsburg wiesbaden mainz aachen kiel lübeck freiburg "
               "heidelberg darmstadt regensburg ingolstadt würzburg ulm potsdam jena erfurt rostock kassel saarbrücken paderborn braunschweig konstanz walldorf ottobrunn taufkirchen",
    "united arab emirates": "dubai sharjah ajman",
    "saudi arabia": "riyadh jeddah dammam khobar neom", "qatar": "doha", "oman": "muscat", "bahrain": "manama",
    "united kingdom": "london manchester edinburgh bristol cambridge oxford leeds glasgow birmingham belfast", "sweden": "stockholm gothenburg göteborg malmö",
    "denmark": "copenhagen københavn aarhus", "canada": "toronto vancouver montreal montréal ottawa calgary",
    "australia": "sydney melbourne brisbane perth adelaide canberra", "united states": "boston seattle chicago austin denver atlanta",
    "austria": "wien vienna graz linz salzburg", "switzerland": "zürich zurich bern basel luzern genf geneva zug", "france": "paris lyon toulouse", "netherlands": "amsterdam rotterdam",
    "spain": "madrid barcelona", "ireland": "dublin", "poland": "warsaw warszawa krakow"}
PHRASES = {"united arab emirates": ["abu dhabi", "al ain"], "united states": ["new york", "san francisco", "los angeles", "remote - us"], "saudi arabia": ["al khobar", "saudi"]}
OTHER_COUNTRIES = ("bahrain", "oman", "qatar", "kuwait", "jordan")
GERMAN = re.compile(r"\((?:[mwfdx]\s*[/|]\s*){2}[mwfdx]\)|\(all genders\)|\(gn\)", re.I)
REMOTE = re.compile(r"\bremote\b|home ?office|work from home|anywhere", re.I)


def get(url, most=12_000_000, timeout=12):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "job-search/1.0"}), timeout=timeout) as r:
        return r.read(most)


def land(name):
    """A country as you wrote it ("UAE", "KSA") as its first name in answers.COUNTRIES."""
    low = (name or "").strip().lower()
    return next((names[0] for names in answers.COUNTRIES if low in names), low)


def lands(place):
    """Every country a job's place names, itself or by a town: "Dubai; London" -> two."""
    low, out = " " + re.sub(r"\s+", " ", (place or "").lower()) + " ", set()
    words = set(re.findall(r"[a-zäöüßéø]+", low))
    for names in answers.COUNTRIES:
        if any(re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", low) for n in names if n not in ("us", "america")) or (names[0] == "united states" and re.search(r",\s*us\b", low)):
            out.add(names[0])
    for c, towns in TOWNS.items():
        if words & set(towns.split()):
            out.add(c)
    for c, phrases in PHRASES.items():
        if any(p in low for p in phrases):
            out.add(c)
    return out | {c for c in OTHER_COUNTRIES if c in words}


def stamp(v):
    """When a job was posted, as a timestamp; 0 = not said."""
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            return float(v) / (1000 if float(v) > 1e11 else 1)
        m = re.match(r"(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d))?", str(v or ""))
        return time.mktime((int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0), 0, 0, 0, -1)) if m else 0
    except (ValueError, OverflowError):
        return 0


# ---- arbeitnow ----
def arbeitnow(since, stop):
    for n in range(1, PAGES + 1):
        rows = [] if stop.is_set() else json.loads(get(f"https://www.arbeitnow.com/api/job-board-api?page={n}")).get("data") or []
        for r in rows:
            place = r.get("location") or ""
            if not lands(place) and GERMAN.search(r.get("title") or ""):
                place += ", Germany"      # a small town, and the title is written the German way: (m/w/d)
            yield dict(url=r.get("url") or "", title=r.get("title") or "", company=r.get("company_name") or "", place=place, ts=stamp(r.get("created_at")), remote=bool(r.get("remote")))
        if not rows or stamp(rows[-1].get("created_at")) < since:
            return
        time.sleep(0.5)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def target(url):
    """arbeitnow's page of a job -> the company's own page its Apply button leads to ('' = not known)."""
    try:
        urllib.request.build_opener(_Stay).open(urllib.request.Request(url.rstrip("/") + "/apply", headers={"User-Agent": "job-search/1.0"}), timeout=12).close()
    except urllib.error.HTTPError as e:
        to = e.headers.get("Location") or ""
        if e.code in (301, 302, 303, 307, 308) and re.match(r"https?://", to) and "arbeitnow.com" not in db.host(to):
            return to
    except Exception:
        pass
    return ""


# ---- single companies ----
SYSTEMS = [("greenhouse", r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([\w-]+)/jobs/"), ("greenhouse", r"greenhouse\.io/embed/job_(?:app|board)\?(?:[^\s\"]*&)?for=([\w-]+)"),
           ("lever", r"jobs\.lever\.co/([\w.-]+)/"), ("lever.eu", r"jobs\.eu\.lever\.co/([\w.-]+)/"), ("recruitee", r"\b([\w-]+)\.recruitee\.com"), ("personio", r"\b([\w-]+\.jobs\.personio\.(?:de|com))")]


def companies():
    """[(system, name)]: every company the bot has met, newest first, then the built-in ones."""
    out = {}
    for r in db.q("SELECT IFNULL(url,'')||' '||IFNULL(note,'')||' '||IFNULL(site,'') t FROM jobs ORDER BY id DESC"):
        for system, rx in SYSTEMS:
            for name in re.findall(rx, r["t"]):
                if name.lower() not in ("www", "api", "app", "support", "help", "recruitee-main"):
                    out[(system, name if system.startswith("lever") else name.lower())] = 1
    for line in COMPANIES.replace("\n", " ").replace("lever:", "\nlever:").splitlines():
        system, names = line.split(":", 1)
        out.update({(system.strip(), n): 1 for n in names.split()})
    return list(out)[:MOST]


def company_jobs(system, name):
    """All open jobs of one company. Raises when its list cannot be read."""
    if system == "greenhouse":
        for r in json.loads(get(f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs")).get("jobs") or []:
            url = r.get("absolute_url") or ""
            if "greenhouse.io" not in url:    # the company shows the form inside its own page: the form itself
                url = f"https://job-boards.greenhouse.io/{name}/jobs/{r.get('id')}"
            yield dict(url=url, title=r.get("title") or "", company=r.get("company_name") or name, place=(r.get("location") or {}).get("name") or "", ts=stamp(r.get("first_published") or r.get("updated_at")))
    elif system in ("lever", "lever.eu"):
        eu = ".eu" if system == "lever.eu" else ""
        for r in json.loads(get(f"https://api{eu}.lever.co/v0/postings/{up.quote(name)}?mode=json")):
            c = r.get("categories") or {}
            yield dict(url=r.get("applyUrl") or r.get("hostedUrl") or "", title=r.get("text") or "", company=name, ts=stamp(r.get("createdAt")),
                       place="; ".join(c.get("allLocations") or [c.get("location") or ""]), remote=r.get("workplaceType") == "remote")
    elif system == "recruitee":
        for r in json.loads(get(f"https://{name}.recruitee.com/api/offers/")).get("offers") or []:
            yield dict(url=r.get("careers_url") or "", title=r.get("title") or "", company=r.get("company_name") or name, ts=stamp(r.get("published_at") or r.get("created_at")),
                       place=", ".join(x for x in (r.get("city"), r.get("country")) if x) or r.get("location") or "", remote=bool(r.get("remote")))
    elif system == "personio":
        raw = get(f"https://{name}/xml?language=en")
        if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
            return
        for p in ET.fromstring(raw).iter("position"):
            t = lambda k: (p.findtext(k) or "").strip()
            title, place = t("name"), ", ".join([t("office")] + [(o.text or "").strip() for o in p.iter("office")][1:])
            if not lands(place) and (GERMAN.search(title) or name.endswith(".de")):
                place += ", Germany"
            yield dict(url=f"https://{name}/job/{t('id')}", title=title, company=t("subcompany") or name.split(".")[0], place=place, ts=stamp(t("createdAt")))


_gone = {}   # companies whose list could not be read: not asked again for a day


def company_lists(since, stop):
    ask = [c for c in companies() if time.time() - _gone.get(c, 0) > 86400]

    def one(c):
        if stop.is_set():
            return []
        try:
            return list(company_jobs(*c))
        except Exception:
            _gone[c] = time.time()
            return []
    with ThreadPoolExecutor(6) as ex:
        for rows in ex.map(one, ask):
            yield from rows


SOURCES = {"arbeitnow": arbeitnow, "companies": company_lists}


def find(name, search, hours, status, stop):
    """[{url, title, company, country}] of one list that fit your search: words in the title, country, age, remote only."""
    from . import discover, linkedin
    if name not in SOURCES:
        raise ValueError(f"unknown list \"{name}\" (known: {', '.join(SOURCES)})")
    since = time.time() - hours * 3600
    inc, exc = search.get("include_title") or "", search.get("exclude_title") or ""
    mine = [(c, land(c)) for c in search.get("countries", [])]
    known = {r["url"] for r in db.q("SELECT url FROM jobs")}
    out, seen, read = [], set(), 0
    for j in SOURCES[name](since, stop):
        read += 1
        if read % 500 == 0:
            status(f"reading public job lists ({name}): {read} jobs so far, {len(out)} fit")
        if not j["url"] or j["url"] in seen or not linkedin.about(j["title"], search.get("keywords")):
            continue
        seen.add(j["url"])
        if (j["ts"] and j["ts"] < since) or (exc and re.search(exc, j["title"], re.I)) or (inc and not re.search(inc, j["title"], re.I)):
            continue
        at = lands(j["place"])
        country = next((c for c, key in mine if key in at and (not discover.remote_for(search, c) or j.get("remote") or REMOTE.search(j["place"] + " " + j["title"]))), None)
        if country is None:
            continue
        if name == "arbeitnow":
            j["url"] = target(j["url"]) if not stop.is_set() else ""
        url = discover.clean(j["url"]) if j["url"] else ""
        if url and url not in known:
            known.add(url)
            out.append(dict(url=url, title=j["title"][:200], company=j["company"][:120], country=country))
    db.log(f"public job lists ({name}): {read} jobs read, {len(out)} new ones fit your words, countries and time")
    return out
