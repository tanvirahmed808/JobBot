"""LinkedIn: find jobs and apply with Easy Apply, or on the company's own site when the job
has a plain Apply button. You log in yourself in the bot's browser window."""
import json
import os
import random
import re
import urllib.parse as up

from . import ats, config, db, discover as links, forms
from . import tailor
from .forms import NeedsYou

ROOT = '[data-jbroot="1"]'


class DailyLimit(Exception):
    """LinkedIn takes no more Easy Apply today. everything=True: leave LinkedIn alone altogether."""
    everything = False


class Warned(Exception):
    """LinkedIn itself says that something is wrong. level: "slow" (too many pages), "stop" (a warning, a security check), "login"."""
    def __init__(self, level, what):
        super().__init__(what)
        self.level = level


# What LinkedIn writes in a window, a notice or on a page that holds nothing else - never looked for in the text of a job
WARN_RX = re.compile(r"unusual (activity|traffic)|suspicious activity|automated (tools?|activity|software|access)|third[- ]party (software|tools?|extensions?)|"
                     r"(account|access).{0,40}\b(restricted|limited|suspended|locked)|temporarily (restricted|limited|blocked)|security (verification|check)|"
                     r"verify (that )?(it'?s you|you'?re (a )?human|your identity)|not a robot|"
                     r"ungewöhnliche aktivität|automatisierte|konto.{0,40}(eingeschränkt|gesperrt)|sicherheits(überprüfung|check)|bestätigen sie.{0,30}identität", re.I)
SLOW_RX = re.compile(r"too many requests|\b429\b|zu viele anfragen|HTTP ERROR 999", re.I)
NOTICES_JS = r"""() => { const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const own = /Easy Apply|Apply to |Einfach bewerben|Bewerbung bei/i;
  const out = [...document.querySelectorAll('[role="dialog"],[role="alertdialog"],[role="alert"],.artdeco-modal,.artdeco-toast-item')].filter(vis)
    .map(e => (e.innerText || '').trim()).filter(t => t && t.length < 1500 && !own.test(t.slice(0, 200)));
  const all = (document.body ? document.body.innerText : '').trim();
  return { notices: out.slice(0, 6), page: all.length < 1500 ? all : '' }; }"""


def look(page, response=None):
    """Raises Warned when LinkedIn shows that it is too much for it, warns, or logged you out."""
    if re.search(r"/checkpoint", page.url):
        raise Warned("stop", "LinkedIn wants a security check")
    if re.search(r"/login|/authwall|/uas/|/signup", page.url):
        raise Warned("login", "LinkedIn logged out")
    code = getattr(response, "status", None)
    if code in (429, 999):
        raise Warned("slow", f"LinkedIn answered with {code} (too many pages in a short time)")
    try:
        seen = page.evaluate(NOTICES_JS)
    except Exception:
        return
    for text in seen["notices"] + [seen["page"]]:
        m = WARN_RX.search(text)
        if m:
            raise Warned("stop", "LinkedIn shows: \"" + re.sub(r"\s+", " ", text)[:220] + "\"")
    if SLOW_RX.search(seen["page"]):
        raise Warned("slow", "LinkedIn says: too many requests")


class NotToday(Exception):
    """This job is of the kind (Easy Apply / company site) whose daily number is used up: it stays in the queue."""


SEARCH_PAUSE = (8, 20)   # seconds between two search pages: an unhurried pace, easy on LinkedIn (Settings change it)


UNIT_HOURS = {"minute": 1 / 60, "minuten": 1 / 60, "hour": 1, "stunde": 1, "day": 24, "tag": 24,
              "week": 168, "woche": 168, "month": 720, "monat": 720, "year": 8760, "jahr": 8760}
AGE_RX = re.compile(r"(?:(?<!\d)(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago(?![a-z])"   # also "... ago14 hours ago"
                    r"|\bvor\s+(\d+)\s+(minuten|stunde|tag|woche|monat|jahr)(?:n|en|e)?\b)", re.I)


# LinkedIn's own note "You're now using AI-powered job search ..." - closed so it covers nothing
NOTE_JS = r"""() => { const rx = /AI-powered job search|KI-gest\u00fctzte Jobsuche/i;
  const hit = [...document.querySelectorAll('div, section, aside, p, span')].filter(e => rx.test(e.innerText || '') && (e.innerText || '').length < 400)
    .sort((a, b) => a.innerText.length - b.innerText.length)[0];
  for (let e = hit, i = 0; e && i < 6; e = e.parentElement, i++) {
    if ((e.innerText || '').length > 600) break;
    const b = [...e.querySelectorAll('button, [role=button], [aria-label*="ismiss"], [aria-label*="lose"], [aria-label*="chlie"]')]
      .find(x => x.getBoundingClientRect().height > 0 && !x.closest('a[href]') && x.tagName !== 'A');
    if (b) { b.click(); return 'closed'; } }
  return hit ? 'seen' : ''; }"""


# Runs in every page of the bot's browser, before the page's own code: on LinkedIn it takes the note
# out of sight the moment it is drawn, so it never stays on the screen. Nothing is clicked.
HIDE_NOTE_JS = r"""(() => {
  if (!/(^|\.)linkedin\.com$/.test(location.hostname) && !window.__jb_note_test) return;
  const rx = /AI-powered job search|KI-gest\u00fctzte Jobsuche/i;
  const sweep = () => {
    if (!document.body || !rx.test(document.body.textContent || '')) return;
    const hit = [...document.body.querySelectorAll('*')].filter(e => !/^(SCRIPT|STYLE|CODE|TEMPLATE)$/.test(e.tagName)
        && rx.test(e.textContent || '') && e.textContent.length < 400).sort((a, b) => a.textContent.length - b.textContent.length)[0];
    if (!hit) return;
    let box = hit;   // the whole note: as far up as the element still holds nothing but the note
    while (box.parentElement && box.parentElement !== document.body && (box.parentElement.textContent || '').length < 500) box = box.parentElement;
    box.style.setProperty('display', 'none', 'important');
    box.setAttribute('data-jb-hidden', 'note');
  };
  let due = 0;
  const later = () => { if (!due) due = setTimeout(() => { due = 0; try { sweep(); } catch (e) {} }, 150); };
  const start = () => { try { new MutationObserver(later).observe(document.documentElement, { childList: true, subtree: true, characterData: true }); } catch (e) {} later(); };
  if (document.documentElement) start(); else document.addEventListener('DOMContentLoaded', start);
})()"""


def close_note(page):
    """'closed', 'seen' (it is there but has no button the bot can find) or ''."""
    try:
        return page.evaluate(NOTE_JS) or ""
    except Exception:
        return ""


def age_hours(text):
    """How old the job page says the job is ("Reposted 2 weeks ago", "vor 3 Tagen"), in hours -
    the smallest age those words allow. None when the page does not say."""
    m = AGE_RX.search(text or "")
    if not m:
        return None
    n, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    return int(n) * UNIT_HOURS[unit.lower()]


def too_old(text, search):
    """LinkedIn's search can drop the "posted in the last ..." filter (its AI search says so), so
    the job's own page is asked. Only a job that is clearly older than the setting counts."""
    age = age_hours(text)
    return age is not None and age > links.hours_of(search)


MODAL_JS = r"""
() => {
  document.querySelectorAll('[data-jbroot]').forEach(e => e.removeAttribute('data-jbroot'));
  const ds = [...document.querySelectorAll('[role=dialog], dialog')].filter(d => d.getBoundingClientRect().height > 0);
  const all = ds.map(d => (d.innerText || '').trim());
  const limit = all.some(t => /Easy Apply limit|Limit für Einfach bewerben|tägliche.{0,30}limit|limit (daily|the number of) (submissions|applications)|(reached|exceeded).{0,40}(daily |today.s ).{0,30}limit|(continue|keep) applying tomorrow|apply (again )?tomorrow/i.test(t));
  const m = ds.find(d => /^(Apply to|Apply|Bewerben|Bewerbung bei)/i.test((d.innerText || '').trim()) && d.querySelector('button'));
  if (m) m.setAttribute('data-jbroot', '1');
  const btns = m ? [...m.querySelectorAll('button')].map(b => (b.innerText || '').trim()).filter(Boolean) : [];
  const sent = all.some(t => /application was sent|application sent|Bewerbung wurde gesendet|Bewerbung gesendet/i.test(t));
  const said = new Set();
  const flat = e => (e.innerText || '').replace(/\s+/g, ' ').trim();
  const by = e => (e.getAttribute('aria-errormessage') || e.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean).map(i => document.getElementById(i)).filter(Boolean).map(flat).join(' ');
  const name = e => ((e.labels && e.labels[0] && flat(e.labels[0])) || e.getAttribute('aria-label') || e.name || '').slice(0, 120);
  let values = '', empty = [];
  if (m) {
    m.querySelectorAll('[role=alert], .artdeco-inline-feedback--error, [id*="error" i], [data-test-form-element-error-messages]').forEach(e => { if (flat(e)) said.add(flat(e)); });
    m.querySelectorAll('[aria-invalid="true"]').forEach(e => { const t = by(e); said.add((name(e) + (t ? ': ' + t : ' is not accepted')).trim()); });
    const ins = [...m.querySelectorAll('input:not([type=hidden]):not([type=file]), select, textarea')].filter(e => e.getClientRects().length);
    values = ins.map(e => /radio|checkbox/.test(e.type) ? +e.checked : e.value).join('\x1f');
    empty = ins.filter(e => !/radio|checkbox/.test(e.type) && !e.value).map(name).filter(Boolean).slice(0, 6);
  }
  const text = m ? flat(m) : '';
  return { open: !!m, btns, limit, sent, err: [...said].join(' | ').slice(0, 400), text: text.slice(0, 400), page: text + '\x1f' + values, empty };
}
"""

NOT_OPEN = db.PerUser(lambda: {"n": 0})   # Easy Apply windows in a row that did not open
SEEN_JS = r"""
() => { const t = e => (e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 300), vis = e => e.getClientRects().length > 0;
  return { windows: [...document.querySelectorAll('[role=dialog], [role=alertdialog], dialog')].filter(vis).map(t).filter(Boolean).slice(0, 4),
    alerts: [...document.querySelectorAll('[role=alert], [role=status], [data-test-artdeco-toast-item-type]')].filter(vis).map(t).filter(Boolean).slice(0, 4),
    apply: [...document.querySelectorAll('button, a')].filter(b => vis(b) && /apply|bewerb/i.test(t(b))).slice(0, 6).map(b => b.tagName + ' ' + t(b).slice(0, 50) + ' ' + (b.getAttribute('href') || '').slice(0, 120)),
    frames: [...document.querySelectorAll('iframe')].filter(vis).map(f => (f.src || '').slice(0, 100)).slice(0, 4) }; }
"""

RESUME_JS = r"""
(cvName) => {
  const m = document.querySelector('[data-jbroot="1"]'); if (!m) return 'nomodal';
  const card = e => e.parentElement && e.parentElement.parentElement && e.parentElement.parentElement.parentElement;
  const rs = [...m.querySelectorAll('input[type=radio]')].filter(e => card(e) && /\.(pdf|docx?)/i.test(card(e).innerText || ''));
  if (!rs.length) return 'none';
  rs.forEach(e => e.setAttribute('data-jbskip', '1'));
  const t = rs.find(e => (card(e).innerText || '').includes(cvName));
  if (!t) return 'missing';
  if (!t.checked) { const l = (t.id && document.querySelector('label[for="' + CSS.escape(t.id) + '"]')) || t; l.click(); }
  return 'selected';
}
"""

CLICK_BTN_JS = r"""
(names) => {
  const m = document.querySelector('[data-jbroot="1"]'); if (!m) return null;
  for (const n of names) { const b = [...m.querySelectorAll('button')].find(b => (b.innerText || '').trim() === n); if (b) { b.click(); return n; } }
  return null;
}
"""

SUBMIT = ["Submit application", "Bewerbung senden", "Bewerbung absenden"]
NEXT = ["Review", "Next", "Continue", "Überprüfen", "Weiter", "Fortfahren"]

# the plain Apply button of a job that is applied to on the company's own site
EXTERNAL_JS = r"""
() => {
  document.querySelectorAll('[data-jbext]').forEach(e => e.removeAttribute('data-jbext'));
  const RX = /^(Apply|Apply now|Apply on company (web)?site|Bewerben|Jetzt bewerben|Auf (der )?Unternehmenswebsite bewerben)$/i;
  const b = [...document.querySelectorAll('main button, main a')].find(b =>
    b.getBoundingClientRect().height > 0 && RX.test((b.innerText || '').replace(/\s+/g, ' ').trim()));
  if (!b) return null;
  b.setAttribute('data-jbext', '1');
  return { href: b.tagName === 'A' ? (b.href || '') : '' };
}
"""


def _is_linkedin(url):
    return bool(re.search(r"(^|\.)linkedin\.com$", up.urlparse(url).netloc.split(":")[0], re.I))


def _unwrap(url):
    """LinkedIn wraps outgoing links in a redirect. Return the company address, or '' if there is none."""
    if not (url or "").startswith("http"):
        return ""
    if not _is_linkedin(url):
        return url
    return next((u for u in links.expand(url)[1:] if u.startswith("http") and not _is_linkedin(u)), "")


def external_url(page):
    """Address of the company page behind the Apply button. None = this job has no such button."""
    b = page.evaluate(EXTERNAL_JS)
    if not b:
        return None
    url = _unwrap(b["href"])
    if url:
        return url
    ctx, start = page.context, page.url
    before = len(ctx.pages)
    page.locator('[data-jbext="1"]').first.click(timeout=5000)
    for _ in range(20):
        page.wait_for_timeout(500)
        if len(ctx.pages) > before:  # the company site opened in a new tab
            tab = ctx.pages[-1]
            try:
                tab.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:
                pass
            for _ in range(16):
                url = _unwrap(tab.url)
                if url:
                    break
                tab.wait_for_timeout(500)
            try:
                tab.close()
            except Exception:
                pass
            break
        if page.url != start and _unwrap(page.url):  # same tab
            url = _unwrap(page.url)
            break
    if not url:
        # LinkedIn may have put a window of its own in the way; the bot does not click through those
        raise NeedsYou("LinkedIn's Apply button did not open the company site - open the job and apply yourself")
    return url


def _apply_external(page, job, url, profile, skills, run, status):
    host = up.urlparse(url).netloc
    db.set_job(job["id"], source="linkedin_external")
    status(f"this LinkedIn job is applied to on the company site: {host}")
    try:
        result, note = ats.apply(page, dict(job, url=url), profile, skills, run, status)
    except forms.SiteClosed as e:
        raise forms.SiteClosed(f"{e.args[0]} - company site: {url}", *e.args[1:]) from None
    except NeedsYou as e:
        raise NeedsYou(f"{e} - company site: {url[:300]}") from None
    return result, f"on {host}. {note}".strip()[:600]


def ensure_login(page, status, stop):
    page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2500)
    waited = 0
    while re.search(r"/login|/authwall|/checkpoint|/uas/|signup", page.url):
        if stop.is_set() or waited > 600:
            return False
        status("LinkedIn: please LOG IN in the bot's browser window (waiting up to 10 min)")
        page.wait_for_timeout(5000)
        waited += 5
    return True


CARDS_JS = r"""() => { const seen = {};
  const put = (id, el, own) => { if (!id) return;
    const li = el.closest('li') || el.closest('[data-job-id], [data-occludable-job-id]') || el.parentElement || el;
    const text = li.innerText || '';
    const lines = text.split('\n').map(s => s.trim()).filter(Boolean);
    const title = ((own ? el.innerText : '') || '').split('\n')[0].trim() || lines[0] || '';
    if (!title) return;
    if (!seen[id] || title.length > seen[id].title.length)
      seen[id] = { id, title, company: lines.find(l => l !== title && !/verified|with verification/i.test(l)) || '',
                   applied: /\bApplied\b|Beworben/.test(text), text: text.slice(0, 600), kind: 'old' }; };
  document.querySelectorAll('a[href*="/jobs/view/"]').forEach(a => {
    const m = a.href.match(/\/jobs\/view\/(?:[^\/?#]*-)?(\d{6,})/); if (m) put(m[1], a, true); });
  document.querySelectorAll('[data-job-id], [data-occludable-job-id]').forEach(e => {
    const id = e.getAttribute('data-job-id') || e.getAttribute('data-occludable-job-id'); if (/^\d{6,}$/.test(id || '')) put(id, e, false); });
  // LinkedIn's new search page: one box per job, named after the job's number. The title is the line that is
  // written twice (once for screen readers); a box whose title is not drawn yet has none and is counted only.
  document.querySelectorAll('[role="button"][componentkey^="job-card-component-ref-"]').forEach(c => {
    const id = (c.getAttribute('componentkey').match(/(\d{6,})$/) || [])[1]; if (!id) return;
    const text = c.innerText || '';
    const twice = c.querySelector('p span[aria-hidden="true"]');
    const title = twice ? (twice.innerText || '').trim().replace(/\s*\(Verified job\)\s*$/i, '') : '';
    const ps = [...c.querySelectorAll('p')].map(p => (p.innerText || '').split('\n')[0].trim()).filter(Boolean);
    const company = title ? (ps.find(t => t !== title && !t.startsWith(title)) || '') : '';
    seen[id] = { id, title, company, applied: /\bApplied\b|Beworben/.test(text), text: text.slice(0, 600), kind: 'new' }; });
  return Object.values(seen); }"""

NEXT_JS = r"""() => { const b = document.querySelector('[data-testid="pagination-controls-next-button-visible"]');
  if (!b || b.disabled || b.getAttribute('aria-disabled') === 'true') return false; b.scrollIntoView({ block: 'center' }); b.click(); return true; }"""

GENERIC = set("""senior junior lead principal staff mid level developer engineer entwickler softwareentwickler software full stack fullstack
  backend frontend front back end web application applications specialist expert consultant architect manager and und for the in of m w d f x""".split())


def core_words(keywords):
    """The words of your search words that say what the job is about (".net", "c#", "angular"), without "senior", "developer" ..."""
    out = set()
    for kw in keywords or []:
        words = [w for w in re.split(r"[\s/,()|]+", kw.lower()) if w]
        out.update([w for w in words if w not in GENERIC] or words)
    return out


def about(title, keywords):
    """Does the title name one of those words? LinkedIn's new search also lists jobs that have nothing to do with the search."""
    t = (title or "").lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t) for w in core_words(keywords))


NEW_PAGE_MIN = 3
NOT_A_TITLE = re.compile(r"\?\s*$|^(show|see|view|learn|dismiss|save|apply|easy apply|next|previous|feedback|mehr|anzeigen|weiter)\b|helpful|hilfreich", re.I)


def real_title(title):
    """A job title, not a button or a question of the page ("Is this information helpful?")."""
    t = (title or "").strip()
    return 3 <= len(t) <= 200 and not NOT_A_TITLE.search(t)


def keep_page(page):
    """The new search page could not be read: its HTML is kept on this PC (data/<you>/debug/) so the reading can be fixed."""
    try:
        d = os.path.join(db.user_dir(), "debug")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "linkedin_search.html"), "w", encoding="utf-8") as f:
            f.write(page.content()[:3_000_000])
    except Exception:
        pass


def in_words(search, easy_only, country=None):
    """The time and Easy Apply wishes as words for LinkedIn's new search box ("type them into search")."""
    h = links.hours_of(search)
    age = "posted in the past 24 hours" if h <= 24 else "posted in the past week" if h <= 168 else "posted in the past month" if h <= 720 else ""
    return " ".join(x for x in ("remote" if links.remote_for(search, country) else "", age, "easy apply" if easy_only else "") if x)


REMOTE_RX = r"\bremote\b|home ?-?office|work(ing)? from home|\bwfh\b|télétravail|\bremoto\b|fernarbeit|mobiles arbeiten"


def search_pages(kw, country, search, easy_only, new_first=True):
    """The addresses to try for one search. First LinkedIn's new search page, asked the way a person types
    it (no old filter codes, so LinkedIn has nothing to warn about); then the old address with its codes."""
    secs = links.hours_of(search) * 3600
    out = []
    if new_first:
        text = " ".join(x for x in (kw, "in " + country if country else "", in_words(search, easy_only, country)) if x)
        out.append(("new", "https://www.linkedin.com/jobs/search-results/?" + up.urlencode({"keywords": text})))
    for start in (0, 25):
        params = {"keywords": kw, "location": country, "f_TPR": f"r{secs}", "start": start}
        if easy_only:
            params["f_AL"] = "true"
        if links.remote_for(search, country):
            params["f_WT"] = "2"   # LinkedIn's own filter "Remote"
        out.append(("old", "https://www.linkedin.com/jobs/search/?" + up.urlencode(params)))
    return out


GUARD = db.PerUser(lambda: {"on": True})     # setting "linkedin_guard", for the search


def discover(page, search, status, stop, easy_only=True):
    """Add jobs matching the search settings: Easy Apply only, or (easy_only=False) also the ones
    that are applied to on the company's site. Returns number of new jobs."""
    added, searched, new_first, said = 0, False, True, set()
    source = "linkedin_easy" if easy_only else "linkedin"
    inc, exc = search.get("include_title") or "", search.get("exclude_title") or ""

    def say(key, text, level="info"):
        if key not in said:
            said.add(key)
            db.log(text, level)

    # "_queue": a discover.Queue of the runner - stop when enough jobs wait, and go on there the next time
    queue, n = search.get("_queue"), -1

    def put(found, at):
        """Adds these jobs. False when enough wait: the rest is kept and comes first the next time, without asking LinkedIn again."""
        nonlocal added
        for i, j in enumerate(found):
            if queue and queue.no_easy and j["badge"] == "easy":
                continue    # today's Easy Apply is used up: it would only lie in the queue
            if queue and queue.full("linkedin", at):
                queue.left["spare"] = found[i:]
                return False
            jid = db.add_job(j["url"], j["source"], j["title"], j["company"], j["country"])
            if jid:
                added += 1
                if j["badge"]:   # what the list says before the job is opened - the bot's own model learns what it is worth
                    db.x("UPDATE jobs SET badge=? WHERE id=?", (j["badge"], jid))
        return True

    if queue and not put(queue.left.pop("spare", None) or [], queue.at("linkedin")):
        return added
    for country in search.get("countries", []):
        for kw in search.get("keywords", []):
            n += 1
            if stop.is_set():
                return added
            if queue:
                if n < queue.at("linkedin"):
                    continue
                if queue.full("linkedin", n):
                    return added
            status(f"LinkedIn search: {kw} / {country}")
            new_worked = False
            for kind, url in search_pages(kw, country, search, easy_only, new_first):
                if kind == "old" and new_worked:
                    break
                if searched:
                    end = random.uniform(*SEARCH_PAUSE)
                    while end > 0 and not stop.is_set():
                        page.wait_for_timeout(500)
                        end -= 0.5
                    if stop.is_set():
                        return added
                searched = True
                try:
                    answer = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(random.randint(3500, 6500) if SEARCH_PAUSE[1] else 3500)   # a look at the page first
                    if GUARD["on"]:
                        look(page, answer)
                    note = close_note(page)
                    for _ in range(8 if kind == "new" else 5):
                        page.mouse.move(350, 500)
                        page.mouse.wheel(0, 1600)
                        page.wait_for_timeout(random.randint(900, 1800))
                    note = close_note(page) or note   # it may only show once the list is loaded
                    cards = page.evaluate(CARDS_JS)
                    here = page.url
                except Warned:
                    raise
                except Exception as e:
                    if "has been closed" in str(e):
                        raise   # the bot's browser window is gone: nothing more can be searched
                    db.log(f"LinkedIn search failed ({kw}): {str(e)[:120]}", "warn")
                    break
                if note:
                    say("note", "LinkedIn shows its note \"You're now using AI-powered job search\" - LinkedIn's own message, not an error; "
                        "the bot keeps it off the screen. Leave the bot's browser window open.")
                if kind == "new":
                    boxes = [c for c in cards if c.get("kind") == "new"]
                    if len(boxes) < NEW_PAGE_MIN:   # the list is not there in the form the bot knows
                        keep_page(page)
                        say("new0", f"LinkedIn's new search page showed no list of jobs the bot can read ({len(boxes)} found, it ended at {here[:160]}) - using the old search address", "warn")
                        continue
                    new_worked = True
                    try:   # the next pages of the list, as long as they bring jobs about your search words
                        for _ in range(max(1, int(search.get("_pages") or 2)) - 1):
                            if stop.is_set() or not page.evaluate(NEXT_JS):
                                break
                            page.wait_for_timeout(random.randint(3500, 6500) if SEARCH_PAUSE[1] else 800)
                            for _ in range(8):
                                page.mouse.move(350, 500)
                                page.mouse.wheel(0, 1600)
                                page.wait_for_timeout(random.randint(900, 1800) if SEARCH_PAUSE[1] else 100)
                            if GUARD["on"]:
                                look(page)
                            ids = {c["id"] for c in boxes}
                            more = [c for c in page.evaluate(CARDS_JS) if c.get("kind") == "new" and c["id"] not in ids]
                            boxes += more
                            if not any(real_title(c["title"]) and (inc or about(c["title"], search.get("keywords"))) for c in more):
                                break
                    except Warned:
                        raise
                    except Exception as e:
                        if "has been closed" in str(e):
                            raise
                    cards = [c for c in boxes if real_title(c["title"])]
                    fit = [c for c in cards if inc or about(c["title"], search.get("keywords"))]
                    say("new1", "LinkedIn: searching on its new search page, in words, like a person does")
                    db.log(f"LinkedIn new search ({kw}): {len(boxes)} jobs listed, {len(fit)} of them about your search words")
                    cards = fit
                else:
                    cards = [c for c in cards if c.get("kind") != "new"]
                    if not cards:
                        break
                    if "new0" in said and new_first:
                        new_first = False   # the old address works where the new one did not: use only the old one for the rest of this round
                    if "f_TPR" not in here:
                        say("tpr", "LinkedIn dropped the time filter from the old search address", "warn")
                ready = []
                for c in cards:
                    if c["applied"]:
                        continue
                    if exc and re.search(exc, c["title"], re.I):
                        continue
                    if inc and not re.search(inc, c["title"], re.I):
                        continue
                    if too_old(c.get("text") or "", search):   # the list itself says "Posted 3 days ago": not what you asked for
                        continue
                    if kind == "new" and easy_only and not re.search(r"Easy Apply|Einfach bewerben", c.get("text") or ""):
                        continue
                    # "Remote jobs only": the new search takes it as a word only, so the list itself must say so
                    # (the old address has LinkedIn's own filter for it)
                    if kind == "new" and links.remote_for(search, country) and not re.search(REMOTE_RX, (c.get("text") or "") + " " + c["title"], re.I):
                        continue
                    text = c.get("text") or ""
                    ready.append({"url": f"https://www.linkedin.com/jobs/view/{c['id']}/", "source": source, "title": c["title"], "company": c["company"], "country": country,
                                  "badge": "" if not text else "easy" if re.search(r"Easy Apply|Einfach bewerben", text) else "none"})
                # the new page is read to its end by now: after these jobs the next search is due, not this one again
                if not put(ready, n + 1 if kind == "new" else n):
                    return added
    return added

def apply(page, job, profile, skills, run, status):
    """Returns ('applied'|'dry_run'|'skipped', note). Raises NeedAnswers / NeedsYou / DailyLimit.
    With run['linkedin_external'] a job without Easy Apply is applied to on the company's site (ats.apply)."""
    cv_name = os.path.basename(profile.get("cv_path") or "")
    answer = page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3500)
    if run.get("linkedin_guard", True) is not False:
        look(page, answer)
    elif re.search(r"/login|/authwall|/checkpoint", page.url):
        raise Warned("login", "LinkedIn logged out")     # the job is not at fault: it stays in the queue
    if not job.get("company"):
        try:  # the tab title of a LinkedIn job reads "Job title | Company | LinkedIn"
            m = re.match(r"(?:\(\d+\+?\)\s*)?.+ \| (.+?) \| LinkedIn\s*$", page.title() or "")
            if m:
                db.set_job(job["id"], company=m.group(1).strip()[:200])
        except Exception:
            pass
    top = page.evaluate("() => (document.querySelector('main') || document.body).innerText.slice(0, 2500)")
    if re.search(r"No longer accepting applications|Keine Bewerbungen mehr", top):
        return "skipped", "no longer accepting applications"
    # only when you switch it on (Settings): a job the search brought is applied to, whatever its age
    if (run.get("skip_old_jobs") and job.get("source") != "manual" and not job.get("note")
            and too_old(top[:600], config.get("search") or {})):
        return "skipped", f"older than your setting ({links.hours_of(config.get('search') or {})} hours) - LinkedIn's search did not keep the time filter"
    easy = r"""() => [...document.querySelectorAll('main button, main a')]
        .find(b => /^(Easy Apply|Einfach bewerben)$/.test((b.innerText || '').trim()))"""
    done = re.search(r"Applied \d+ |Application submitted|Bewerbung gesendet|Applied on", top)
    # LinkedIn takes the Easy Apply button away once you applied. While it is still there, words like
    # "Applied ..." come from somewhere else on the page and do not mean that this job is done.
    if done and not page.evaluate(f"() => !!({easy})()"):
        seen = re.sub(r"\s+", " ", top[max(0, done.start() - 60):done.end() + 60]).strip()
        return "applied", f"already applied earlier (LinkedIn shows: \"{seen}\")"

    # which kind it is decides which daily number it counts for
    is_easy = page.evaluate(f"() => !!({easy})()")
    if run.get("_easy_full") and is_easy or run.get("_ext_full") and not is_easy and run.get("linkedin_external"):
        db.x("UPDATE jobs SET badge=? WHERE id=?", ("easy" if is_easy else "none", job["id"]))
        raise NotToday()

    # setting "tailor_cv": a CV for this job, made from the description on this page
    profile = tailor.profile_for(page, job, profile, run, skills, linkedin=True)
    profile = dict(profile, _cv_checked=True)   # decided here, on the job's own page: not again on the company site
    cv_name = os.path.basename(profile.get("cv_path") or "")
    clicked = page.evaluate(f"() => {{ const b = ({easy})(); if (b) {{ b.click(); return true; }} return false; }}")
    if not clicked:
        if not run.get("linkedin_external"):
            return "skipped", "no Easy Apply button (external or closed)"
        url = external_url(page)
        if not url:
            return "skipped", "no Easy Apply or Apply button (closed?)"
        return _apply_external(page, job, url, profile, skills, run, status)

    st = None
    for _ in range(12):
        page.wait_for_timeout(1000)
        st = page.evaluate(MODAL_JS)
        if st["limit"]:
            raise DailyLimit()
        if st["open"]:
            break
        page.evaluate(r"""() => { const a = [...document.querySelectorAll('a,button')].find(a => /^(Continue applying|Bewerbung fortsetzen)$/.test((a.innerText || '').trim())); if (a) a.click(); }""")
    if not st or not st["open"]:
        # once more with an ordinary mouse click: the page may not have been ready for the first one
        try:
            page.locator("main button, main a").filter(has_text=re.compile(r"^\s*(Easy Apply|Einfach bewerben)\s*$")).first.click(timeout=4000)
            for _ in range(8):
                page.wait_for_timeout(1000)
                st = page.evaluate(MODAL_JS)
                if st["open"] or st["limit"]:
                    break
        except Exception as e:
            db.log(f"Easy Apply: the second click did not work: {str(e)[:120]}", "debug")
    if st and st["limit"]:
        raise DailyLimit()
    if not st or not st["open"]:
        if run.get("linkedin_guard", True) is not False:
            look(page)
        seen = page.evaluate(SEEN_JS)
        db.log(f"Easy Apply window did not open. Address: {page.url[:150]} - on the page: {json.dumps(seen, ensure_ascii=False)[:3000]}", "debug")
        NOT_OPEN["n"] += 1
        says = next((t for t in seen["windows"] + seen["alerts"] if t), "")
        if NOT_OPEN["n"] >= 3:
            # the same on job after job is not about the job: LinkedIn is not taking applications right now. The queue is kept.
            NOT_OPEN["n"] = 0
            db.log("LinkedIn did not open its Easy Apply window for 3 jobs in a row - no more LinkedIn applications today, the jobs stay in the queue"
                   + (f". LinkedIn shows: \"{says[:200]}\"" if says else ""), "warn")
            stop = DailyLimit()
            stop.everything = True
            raise stop
        raise NeedsYou("Easy Apply window did not open" + (f" - LinkedIn shows: \"{says[:200]}\"" if says else ""))
    NOT_OPEN["n"] = 0

    state, notes, same = {}, [], 0
    for step in range(20):
        st = page.evaluate(MODAL_JS)
        if st["limit"]:
            raise DailyLimit()
        if st["sent"] or not st["open"]:
            return "applied", "; ".join(notes)[:300]
        # A CV made for this job is never taken from the files LinkedIn has stored: one of the same name can be
        # the CV of another job, or an older one of this job. It is uploaded.
        r = page.evaluate(RESUME_JS, "\x00 always upload" if profile.get("_cv_made") else cv_name)
        if r == "selected":
            state.setdefault("uploaded", set()).add("cv")
        status(f"Easy Apply step {step + 1}")
        notes += forms.fill(page, job["id"], profile, skills, root=ROOT, linkedin=True, state=state)
        if r == "missing":
            if "cv" not in state.get("uploaded", ()):
                # LinkedIn would send the file it has selected by itself - the last one used, perhaps for another job
                _discard(page)
                raise NeedsYou("could not upload your CV in the Easy Apply window - LinkedIn would have sent another stored file")
            if "uploaded your CV to LinkedIn" not in notes:
                notes.append("uploaded your CV to LinkedIn")
        page.wait_for_timeout(600)
        st = page.evaluate(MODAL_JS)
        asked = st["page"]
        if any(b in SUBMIT for b in st["btns"]):
            if run.get("dry_run"):
                _discard(page)
                return "dry_run", "filled, NOT submitted (dry run)"
            page.evaluate(CLICK_BTN_JS, SUBMIT)
            for _ in range(8):
                page.wait_for_timeout(1000)
                s2 = page.evaluate(MODAL_JS)
                if s2["sent"] or not s2["open"]:
                    _close(page)
                    return "applied", "; ".join(notes)[:300]
            raise NeedsYou("submit clicked but no confirmation: " + s2.get("err", "")[:200])
        if not page.evaluate(CLICK_BTN_JS, NEXT):
            raise NeedsYou(f"no Next/Submit button in Easy Apply window (buttons there: {' | '.join(st['btns'])[:200] or 'none'}; "
                           f"window says: {st['text'][:150]})")
        page.wait_for_timeout(2000)
        s2 = page.evaluate(MODAL_JS)
        # the whole page with what stands in its boxes, before and after Next: only then it is the same page
        for _ in range(3):
            if s2["page"] != asked or s2["err"] or s2["sent"] or not s2["open"]:
                break
            page.wait_for_timeout(1000)   # slow to turn the page
            s2 = page.evaluate(MODAL_JS)
        stays = s2["open"] and (s2["page"] == asked or (bool(s2["err"]) and s2["text"][:200] == st["text"][:200]))
        same = same + 1 if stays else 0
        if not stays:
            state.pop("insist", None)
            continue
        if same == 1:
            # LinkedIn does not go on. A box it needs is often not marked as required, and was left empty: this time none is.
            state["insist"] = True
            db.log(f"Easy Apply: LinkedIn stays on step {step + 1}" + (f" and says: {s2['err'][:200]}" if s2["err"] else "") + " - filling every empty box, then once more")
            continue
        db.log("Easy Apply stuck: " + (page.evaluate("() => { const m = document.querySelector('[data-jbroot]'); return m ? m.outerHTML.replace(/\\s+/g, ' ') : ''; }") or "")[:6000], "debug")
        _discard(page)
        if s2["err"]:
            raise NeedsYou("LinkedIn rejected an answer: " + s2["err"][:300])
        missed = [n for n in notes if n.startswith("could not fill")]
        raise NeedsYou("stuck on an Easy Apply step" + (f"; empty: {', '.join(s2['empty'])}"[:260] if s2["empty"] else "")
                       + (f"; {missed[-1]}"[:200] if missed else "") + f"; the window says: {s2['text'][:160]}")
    _discard(page)
    raise NeedsYou("too many Easy Apply steps")


def _close(page):
    try:
        page.evaluate(r"""() => { const b = document.querySelector('[role=dialog] button[aria-label*="Dismiss"], [role=dialog] button[aria-label*="schließen"]'); if (b) b.click(); }""")
        page.wait_for_timeout(600)
    except Exception:
        pass


def _discard(page):
    try:
        _close(page)
        page.evaluate(r"""() => { const b = [...document.querySelectorAll('[role=alertdialog] button, [role=dialog] button')]
            .find(b => /^(Discard|Verwerfen)$/.test((b.innerText || '').trim())); if (b) b.click(); }""")
        page.wait_for_timeout(600)
    except Exception:
        pass
