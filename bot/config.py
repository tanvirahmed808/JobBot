"""Default settings. Everything here is editable from the dashboard."""
import os
import re

from . import db

# A new account starts empty. The setup wizard fills this from the user's CV and answers.
DEFAULT_PROFILE = {
    "first_name": "", "last_name": "", "email": "", "phone": "",
    "address": "", "city": "", "postal_code": "", "country": "",
    "dob": "",                    # YYYY-MM-DD
    "nationality": "", "gender": "",
    "linkedin": "", "github": "", "website": "",
    "current_title": "",
    "current_employer": "",       # the company you work for now, or the last one; written only where a form asks for it
    "salary": "", "salary_currency": "EUR",
    "start_date": "",             # YYYY-MM-DD
    "notice_period": "",
    "total_years": 0,
    "has_degree": False, "degree": "",
    "work_permit": False,         # allowed to work in the target country already?
    "needs_sponsorship": False,
    "eu_citizen": False,
    "willing_to_relocate": False,
    "onsite_ok": True,
    "heard_from": "LinkedIn",
    "languages": {},
    "cv_path": "", "cover_letter_path": "",
    "intro_video_path": "",       # your introduction video: attached where a form has an upload field for a video
    "intro_video_link": "",       # a link to it (YouTube, Drive...): written where a form asks for a video link
}

# skill name -> years of experience. Unknown skills are ASKED, never guessed.
DEFAULT_SKILLS = {}

DEFAULT_SEARCH = {
    "keywords": [],
    "countries": [],
    "run_countries": [],           # chosen next to Start: search and apply only there. Empty = all countries of the list above
    "posted_within_days": 7,
    "posted_within_hours": 0,      # the time chosen next to Start, in hours (0 = the days above count)
    # a job title must NOT match this (words separated by |, case-insensitive)
    "exclude_title": r"werkstudent|praktik|intern\b|ausbildung|trainee",
    # if set, a job title MUST match this. Empty = accept all.
    "include_title": "",
    "remote_only": False,          # tick box "Remote jobs only" for ALL countries: only jobs that can be done from home are looked for
    "remote_countries": [],        # ... or only for these countries of the list above (the others: every kind of job)
}

DEFAULT_RUN = {
    "dry_run": True,              # fill forms but do NOT submit (turn off when you trust it)
    "linkedin_enabled": True,
    "linkedin_external": True,    # LinkedIn jobs without Easy Apply: apply on the company's own site
    "linkedin_daily_limit": 30,   # Easy Apply only (LinkedIn itself stops at about this number)
    "linkedin_guard": True,       # LinkedIn answers slowly, warns or wants a check: the bot slows down, or leaves LinkedIn alone until tomorrow
    "queue_first": True,          # jobs that wait are all applied to before new ones are searched; off: a search every "discover_every_minutes"
    "queue_max": 50,              # the search stops when this many jobs wait, and goes on where it stopped when they are done (0 = no limit)
    "limit_external": True,       # off: no daily limit on company sites and other portals (Easy Apply keeps its own)
    "external_daily_limit": 40,   # on company sites and other portals, jobs found on LinkedIn included
    "delay_min_sec": 25,
    "delay_max_sec": 70,
    "captcha_wait_minutes": 3,    # bot waits for YOU to solve a captcha in the browser window
    "stuck_keep_tab": True,       # stuck on a job ("needs you"): leave that page open in a tab, go on with the next job
    "stuck_tabs_max": 8,          # at most this many such tabs stay open; the oldest is closed first
    "translate_questions": True,  # Questions tab: English under each question (its text goes to an online translator)
    "discover_every_minutes": 120,
    "search_pages": 5,            # pages read of each LinkedIn search in the first round; later rounds read 2 (1-10)
    "browser_channel": "chrome",  # "chrome" = your installed Chrome, "chromium" = bundled
    "headless": False,
    "search_pause_min_sec": 8, "search_pause_max_sec": 20,   # wait between two LinkedIn searches
    "code_wait_minutes": 10,   # a site e-mails you a security code: how long the bot waits for you to type it on the Dashboard
    "skip_optional": True,   # do not ask about questions a form marks as optional: they are left empty
    "reuse_similar_answers": True,   # a question that says the same as one you answered, in other words: use that answer
    "skip_old_jobs": False,   # LinkedIn: leave out a job whose own page says it is older than the "jobs of the last ..." setting
    "reopen_browser": True,   # the bot's browser window was closed while it works: open it again and go on (3 times in one run)
    "dashboard_in_bot_window": False,   # also open this dashboard as a tab of the bot's browser window: one window for everything
    "auto_resume": False,         # the dashboard was restarted while the bot was running: start the bot again by itself
    "tailor_cv": False,           # a CV per job: your CV plus a first page with the skills of yours the job asks for
    # ---- everything below does nothing until you switch it on / fill it in ----
    "min_match_percent": 0,       # skip a job when fewer than this many % of the skills it names are yours (0 = off)
    "blocked_companies": "",      # companies never to apply to, separated by commas or lines
    "work_hours": "",             # the bot only works in these hours, e.g. "9-18" (empty = always)
    "tailor_cover": False,        # a cover letter per job, made from your own text below
    "cover_template": "",         # your letter; {company}, {position}, {name}, {date} are filled in
    "followup_days": 7,           # an application without an answer after this many days is listed for a follow-up
    "notify_email": False,        # e-mail to yourself when the bot needs you, and a summary once a day
    "smtp_host": "", "smtp_port": 587, "smtp_user": "", "smtp_password": "",
    "notify_to": "",              # where the mails go (empty = to smtp_user)
    "notify_summary_hour": 20,    # the hour of the daily summary (0-23; -1 = no summary)
    "watchdog_minutes": 15,       # the bot did nothing for this long: its browser is closed and opened again (0 = never)
    # "Answer new questions by itself": a question nobody answered yet gets YOUR default below instead of waiting for you.
    # Never for questions about permits, visa, citizenship, convictions, health, salary, dates, consents - those are asked.
    "auto_answer": False,
    "auto_experience": "cv",      # ... experience with X: "cv" = Yes when X is in your Skills or CV, No / 0 years when nothing of it is there, else ask. Or "Yes" / "No": always that
    "auto_unclear": True,         # ... unclear from Skills and CV: do not ask, take the smaller claim (No, fewer years, sentences of the CV). Off = ask
    "auto_years": "",             # ... years of experience with an X the bot cannot tell from Skills and CV (empty = 0 when it is not in the CV, else ask)
    "auto_text": "",              # ... a question that wants a written answer (empty = for "why / about you" a few sentences from the profile, else ask)
    "make_accounts": False,       # a site that only takes applications with an account: the bot makes ONE for you there (your name and e-mail, a password of its own) and logs in with it. OFF unless you switch it on
    "own_model": True,            # the bot's own small model: trains itself on every result, takes the jobs most likely to go through first and picks the likeliest Apply button
    "self_learn": True,           # no Apply button found by the rules: the bot tries the other buttons that look like one, and remembers per site what worked
    "learn_from_me": True,        # in a tab left open for you: the bot notes the button you press and the answers you type (never passwords), and does it itself next time
    "page_retries": 2,            # how often the bot tries ONE job (page does not load, CV not taken, browser closed, stuck in the form before Send) before it moves on to the next
    "need_panel": True,           # Dashboard: the list "why jobs need you", reason by reason
    "show_report": True,          # Dashboard: the table "what works" (answers by place and by country)
    "mail_button": True,          # Jobs: a "Write e-mail" button for companies that only take e-mail applications
    "one_per_company": True,      # the same job title at the same company (other city, posted twice): apply once only
    "review_below_percent": 0,    # a match under this % is not applied to but put on a list for your yes / no (0 = off)
    "skip_no_sponsorship": False,  # leave out a job whose text says it gives no visa sponsorship / needs an existing work permit
    "skip_if_text": "",           # leave out a job whose text contains one of these words or phrases (commas or lines)
    "min_salary_year": 0,         # leave out a job that names a yearly salary whose top is under this (0 = off)
    "ai_drafts": False,           # a "Draft with AI" button on the Questions tab (Claude, with your own API key)
    "ai_api_key": "", "ai_model": "claude-opus-5-6",
    "read_mail": False,           # read your mailbox for answers to applications and for security codes (IMAP, read-only)
    "imap_host": "", "imap_port": 993, "imap_user": "", "imap_password": "",
}

# Job portals / web searches used to DISCOVER job links. Add your own here.
# {keyword} and {location} are replaced. link_regex decides which links are jobs.
# "feed:..." as the address: a public list of jobs, see bot/feeds.py - no browser, no login.
FEEDS = [
    {"name": "Arbeitnow (public list, Germany)", "enabled": True, "search_url": "feed:arbeitnow", "link_regex": "", "max_links": 15, "login_url": ""},
    {"name": "Company job lists (Greenhouse, Lever, Personio ...)", "enabled": True, "search_url": "feed:companies", "link_regex": "", "max_links": 15, "login_url": ""},
]
DEFAULT_PORTALS = FEEDS + [
    {"name": "Web search: Personio jobs", "enabled": True,
     "search_url": "https://html.duckduckgo.com/html/?q=site%3Ajobs.personio.de+%22{keyword}%22+{location}",
     "link_regex": r"jobs\.personio\.(de|com)/job/\d+", "max_links": 15, "login_url": ""},
    {"name": "Web search: Recruitee jobs", "enabled": True,
     "search_url": "https://html.duckduckgo.com/html/?q=site%3Arecruitee.com+%22{keyword}%22+{location}",
     "link_regex": r"recruitee\.com/o/[\w-]+", "max_links": 15, "login_url": ""},
    {"name": "Web search: Softgarden jobs", "enabled": True,
     "search_url": "https://html.duckduckgo.com/html/?q=site%3Asoftgarden.io+%22{keyword}%22+{location}",
     "link_regex": r"softgarden\.io/job/\d+", "max_links": 15, "login_url": ""},
    {"name": "Web search: Teamtailor jobs", "enabled": False,
     "search_url": "https://html.duckduckgo.com/html/?q=site%3Ateamtailor.com+%22{keyword}%22+{location}",
     "link_regex": r"teamtailor\.com/jobs/\d+", "max_links": 15, "login_url": ""},
    {"name": "StepStone (needs login for most jobs)", "enabled": False,
     "search_url": "https://www.stepstone.de/jobs/{keyword}/in-{location}",
     "link_regex": r"stepstone\.de/stellenangebote--", "max_links": 15,
     "login_url": "https://www.stepstone.de/candidate/login"},
    {"name": "Indeed (often blocks bots)", "enabled": False,
     "search_url": "https://de.indeed.com/jobs?q={keyword}&l={location}",
     "link_regex": r"indeed\.com/(viewjob|rc/clk)", "max_links": 15,
     "login_url": "https://secure.indeed.com/auth"},
]
# login_url (optional): when you start the bot on that one portal, it opens this page first and waits
# until YOU have logged in there. The bot never types a password and never makes an account.

DEFAULTS = {
    "profile": DEFAULT_PROFILE,
    "skills": DEFAULT_SKILLS,
    "search": DEFAULT_SEARCH,
    "run": DEFAULT_RUN,
    "portals": DEFAULT_PORTALS,
}


def ensure_defaults():
    """Create/upgrade the settings of the user this thread works for."""
    db.init()
    if db.get_setting("setup_done") is None:
        db.set_setting("setup_done", False)
    for k, v in DEFAULTS.items():
        cur = db.get_setting(k)
        if cur is None:
            db.set_setting(k, v)
        elif isinstance(v, dict) and isinstance(cur, dict) and k in ("run", "search", "profile"):
            # add keys introduced by newer versions, keep the user's values
            merged = {**v, **cur}
            if merged != cur:
                db.set_setting(k, merged)
        elif k == "portals" and isinstance(cur, list):
            # portals saved by an older version have no login page yet: take it from the built-in portal
            # of the same name. Portals you added or changed otherwise stay exactly as they are.
            known = {p["name"]: p.get("login_url", "") for p in v}
            if any(isinstance(p, dict) and "login_url" not in p for p in cur):
                db.set_setting(k, [dict(p, login_url=known.get(p.get("name"), "")) if isinstance(p, dict) and "login_url" not in p else p
                                   for p in cur])


    if not db.get_setting("feeds_added"):    # new with this version: added to your portals once (take them out and they stay out)
        have = db.get_setting("portals")
        if isinstance(have, list):
            old = {p.get("search_url") for p in have if isinstance(p, dict)}
            if any(f["search_url"] not in old for f in FEEDS):
                db.set_setting("portals", [dict(f) for f in FEEDS if f["search_url"] not in old] + have)
        db.set_setting("feeds_added", True)


def get(key):
    return db.get_setting(key, DEFAULTS.get(key))


def renamed_portals(before, after):
    """{old name: new name} for portals whose name was changed in the editor. A portal counts as the same
    one when its search address and link pattern are unchanged and exactly one new name fits."""
    same = lambda p: (p.get("search_url") or "", p.get("link_regex") or "")
    old_names, new_names = {p.get("name") for p in before}, {p.get("name") for p in after}
    out = {}
    for o in before:
        if not o.get("name") or o["name"] in new_names:
            continue
        fits = [n["name"] for n in after if n.get("name") and n["name"] not in old_names and same(n) == same(o)]
        if len(fits) == 1 and fits[0] not in out.values() and sum(same(b) == same(o) for b in before) == 1:
            out[o["name"]] = fits[0]
    return out


# ---- a CV of its own for a country (Profile tab): Germany gets one file, the other countries the usual one ----
def _country_key(name):
    """One key for a country, whatever language it is written in ("Deutschland" = "Germany")."""
    from . import answers
    low = re.sub(r"\s+", " ", (name or "").strip().lower())
    for names in answers.COUNTRIES:
        if low in names:
            return names[0]
    return low


def chosen_countries(search):
    """The countries picked next to Start, or [] = all of them."""
    got = (search or {}).get("run_countries") or []
    return [str(c).strip() for c in got if str(c).strip()] if isinstance(got, list) else []


def country_of(place):
    """The country key of a job's place: "Germany", "Berlin, Germany" and "München, Bayern, Deutschland" are all germany."""
    from . import answers
    key = _country_key(place)
    known = {names[0]: names for names in answers.COUNTRIES}
    if key in known or not key:
        return key
    parts = [x.strip() for x in re.split(r"[,/|()\-]| - ", key) if x.strip()]
    for part in reversed(parts):  # the country is usually written last
        k = _country_key(part)
        if k in known:
            return k
    for first, names in known.items():  # anywhere in the text, as whole words; short ones like "us" only as a part of their own
        if any(len(n) > 3 and re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", key) for n in names):
            return first
    return key


def country_cvs():
    """{country key: {"country": name as you wrote it, "path": file}} - only entries whose file is still there."""
    saved = db.get_setting("country_cvs") or {}
    return {k: v for k, v in saved.items() if v.get("path") and os.path.exists(db.abs_path(v["path"]))}


_cv_texts = {}   # {(path, time of the last change): text}


def cv_text():
    """The text of all your CVs (the usual one and those per country): what they say about you is true for every job."""
    from . import cvparse
    out = []
    for path in [(get("profile") or {}).get("cv_path")] + [v["path"] for v in country_cvs().values()]:
        path = db.abs_path(path) if path else ""
        if not path or not os.path.exists(path):
            continue
        key = (path, os.path.getmtime(path))
        if key not in _cv_texts:
            try:
                _cv_texts[key] = cvparse._clean(cvparse.extract_text(path))
            except Exception as e:
                db.log(f"could not read the CV {os.path.basename(path)}: {str(e)[:100]}", "debug")
                _cv_texts[key] = ""
        if _cv_texts[key] not in out:
            out.append(_cv_texts[key])
    return "\n\x0c\n".join(out)   # one CV after the other: the dates of each belong to its own jobs


def cv_for(job, profile):
    """The profile to apply with: for a job in a country that has a CV of its own, that CV. Else the profile as it is."""
    hit = country_cvs().get(country_of((job or {}).get("location")))
    if not hit or not (job or {}).get("location"):
        return profile
    return dict(profile, cv_path=hit["path"], _cv_country=hit["country"])
