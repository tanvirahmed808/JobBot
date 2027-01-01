"""Find job links on any portal / web search configured in the dashboard."""
import base64
import re
import urllib.parse as up

from . import db, feeds


def expand(href):
    """Search engines wrap result links in redirects - return every URL hidden in a link."""
    out = [href]
    try:
        qs = up.parse_qs(up.urlparse(href).query)
    except Exception:
        return out
    for key in ("uddg", "url", "q", "u", "target", "redirect"):
        for v in qs.get(key, []):
            if v.startswith("http"):
                out.append(v)
            elif key == "u" and v.startswith("a1"):  # bing
                try:
                    pad = v[2:] + "=" * (-len(v[2:]) % 4)
                    out.append(base64.urlsafe_b64decode(pad).decode("utf-8", "ignore"))
                except Exception:
                    pass
    return out


def clean(url):
    u = up.urlparse(url)
    keep = [(k, v) for k, v in up.parse_qsl(u.query) if not re.match(r"utm_|gh_src|source|ref|trk|fbclid|gclid", k, re.I)]
    return up.urlunparse((u.scheme, u.netloc, u.path.rstrip("/") if "/" in u.path[1:] else u.path, "", up.urlencode(keep), ""))


def hours_of(search):
    """How far back a job may be posted, in hours (1 to 8760): the time chosen next to Start ("2 hours",
    "3 days"), else the days of the Search tab."""
    try:
        h = int(float(search.get("posted_within_hours") or 0))
    except (TypeError, ValueError):
        h = 0
    if h >= 1:
        return min(365 * 24, h)
    try:
        d = int(float(search.get("posted_within_days") or 7))
    except (TypeError, ValueError):
        d = 7
    return min(365, max(1, d)) * 24


def days_of(search):
    """The same in whole days, from 1 to 365 - for sites that only know days: 2 hours become "the last day"."""
    return min(365, max(1, -(-hours_of(search) // 24)))


def with_age(url, days):
    """Narrow a search address to pages of the last `days` days, where the site has a way to say so.
    Web searches only know day / week / month / year: the next bigger one is taken."""
    try:
        u = up.urlparse(url)
    except ValueError:
        return url
    host, has = u.netloc.lower(), {k.lower() for k, _ in up.parse_qsl(u.query, keep_blank_values=True)}
    step = "d" if days <= 1 else "w" if days <= 7 else "m" if days <= 31 else "y"
    extra = None
    if re.search(r"(^|\.)duckduckgo\.com$", host):
        extra = ("df", step)
    elif re.search(r"(^|\.)google\.[a-z.]+$", host):
        extra = ("tbs", "qdr:" + step)
    elif re.search(r"(^|\.)indeed\.[a-z.]+$", host):
        extra = ("fromage", str(days))
    elif re.search(r"(^|\.)stepstone\.[a-z.]+$", host) and days <= 7:
        extra = ("ag", "age_1" if days <= 1 else "age_7")
    if not extra or extra[0] in has:        # the portal's own address already says it: that one counts
        return url
    query = (u.query + "&" if u.query else "") + up.urlencode([extra])
    return up.urlunparse(u._replace(query=query))   # also right with a #fragment or a bare "?" at the end


def remote_for(search, country):
    """Remote jobs only for this country? Ticked for all countries, or for this one in the list on the Search tab."""
    if search.get("remote_only"):
        return True
    low = (country or "").strip().lower()
    return bool(low) and low in {str(c).strip().lower() for c in (search.get("remote_countries") or [])}


class Queue:
    """Setting "queue_max": the search adds jobs only until so many wait, and remembers the place where it stopped."""
    def __init__(self, waiting, most, left, no_easy=False):
        self.waiting, self.most, self.left, self.no_easy, self.stopped = waiting, most, left, no_easy, False

    def at(self, what):
        return self.left.get(what, 0)

    def full(self, what, n):
        if self.most > 0 and self.waiting() >= self.most:
            self.left[what], self.stopped = n, True
        return self.stopped


def run(page, portals, search, status, stop):
    added, queue, n_at = 0, search.get("_queue"), -1
    days = days_of(search)
    inc, exc = search.get("include_title") or "", search.get("exclude_title") or ""
    for portal in portals:
        if not portal.get("enabled"):
            continue
        if (portal.get("search_url") or "").startswith("feed:"):
            # a list made for programs: read at once for all words and countries, no page is opened
            key = portal["search_url"][5:].strip().lower()
            if stop.is_set():
                return added
            found = queue.left.pop("feed:" + key, None) if queue else None
            if found is None:
                status(f"{portal['name']}: reading")
                try:
                    found = feeds.find(key, search, hours_of(search), status, stop)
                except Exception as e:
                    db.log(f"{portal['name']} failed: {str(e)[:120]}", "warn")
                    continue
            for i, j in enumerate(found):
                if queue and queue.full("portals", queue.at("portals")):
                    queue.left["feed:" + key] = found[i:]      # the rest comes first the next time, without reading it again
                    return added
                if db.add_job(j["url"], "portal:" + portal["name"], j["title"], j["company"], j["country"]):
                    added += 1
            if queue:
                queue.left["feed:" + key] = []                 # read to its end in this round
            continue
        try:
            rx = re.compile(portal["link_regex"], re.I)
        except re.error as e:
            db.log(f"portal '{portal['name']}': bad link_regex ({e})", "warn")
            continue
        for country in search.get("countries", []):
            for kw in search.get("keywords", []):
                n_at += 1
                if stop.is_set():
                    return added
                if queue:
                    if n_at < queue.at("portals"):
                        continue
                    if queue.full("portals", n_at):
                        return added
                if remote_for(search, country) and not re.search(r"\bremote\b", kw, re.I):
                    kw = kw + " remote"   # tick box "Remote jobs only"
                url = portal["search_url"].replace("{keyword}", up.quote_plus(kw)).replace("{location}", up.quote_plus(country))
                url = with_age(url.replace("{days}", str(days)), days)   # only what was posted in the last N days
                status(f"{portal['name']}: {kw} / {country}")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(3000)
                    links = page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a => ({href: a.href,
                        text: (a.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 200)}))""")
                except Exception as e:
                    if "has been closed" in str(e):
                        raise   # the bot's browser window is gone
                    db.log(f"{portal['name']} failed: {str(e)[:120]}", "warn")
                    continue
                n = 0
                for l in links:
                    hit = next((u for u in expand(l["href"]) if rx.search(u)), None)
                    if not hit:
                        continue
                    title = l["text"]
                    if title and exc and re.search(exc, title, re.I):
                        continue
                    if title and inc and not re.search(inc, title, re.I):
                        continue
                    if queue and queue.full("portals", n_at):
                        return added
                    if db.add_job(clean(hit), "portal:" + portal["name"], title, "", country):
                        added += 1
                    n += 1
                    if n >= int(portal.get("max_links", 15)):
                        break
                page.wait_for_timeout(2500)
    return added
