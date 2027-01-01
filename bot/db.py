"""SQLite storage. One central users.db for accounts, and one folder per user
(data/<user id>/) holding that user's jobbot.db, uploaded files and browser login."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse as up

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("JOBBOT_DATA") or os.path.join(BASE, "data")   # JOBBOT_DATA: keep the data somewhere else
_lock = threading.RLock()
_ctx = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT, url TEXT UNIQUE, title TEXT, company TEXT, location TEXT,
  status TEXT DEFAULT 'new', note TEXT DEFAULT '',
  created REAL, updated REAL,
  applied_at REAL,          -- when the application was sent (or you marked it as applied). NULL = not known
  site TEXT DEFAULT ''      -- where it was sent: the site that took the application
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  qkey TEXT UNIQUE, text TEXT, kind TEXT, options TEXT,
  answer TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS job_questions (job_id INTEGER, question_id INTEGER,
  UNIQUE(job_id, question_id));
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, level TEXT, msg TEXT);
CREATE TABLE IF NOT EXISTS translations (src TEXT PRIMARY KEY, en TEXT);
CREATE TABLE IF NOT EXISTS improvements (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, job_id INTEGER, text TEXT);
CREATE TABLE IF NOT EXISTS filled (job_id INTEGER PRIMARY KEY, url TEXT, fields TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS site_memory (host TEXT, key TEXT, value TEXT, hits INTEGER DEFAULT 1, updated REAL,
  PRIMARY KEY(host, key));
"""
USERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE,
  name TEXT, pass_hash TEXT, created REAL);
CREATE TABLE IF NOT EXISTS shared_memory (host TEXT, key TEXT, value TEXT, hits INTEGER DEFAULT 1, updated REAL, PRIMARY KEY(host, key));
"""
# added later: role 'admin' | 'user'; disabled 1 = may not log in; pw_changed = every older login is thrown out;
# reset_hash / reset_until = one password-reset link (only its hash is stored)
USER_COLS = [("role", "TEXT DEFAULT 'user'"), ("disabled", "INTEGER DEFAULT 0"), ("last_login", "REAL"), ("pw_changed", "REAL DEFAULT 0"),
             ("reset_hash", "TEXT"), ("reset_until", "REAL")]


# ---------- which user is this thread working for ----------
def use_dir(path):
    """Point this thread at a user's data folder (also used by tests)."""
    os.makedirs(os.path.join(path, "files"), exist_ok=True)
    _ctx.dir = path
    _ctx.uid = None


def use_user(user_id):
    use_dir(os.path.join(DATA, str(int(user_id))))
    _ctx.uid = int(user_id)


def current_uid():
    """The user this thread works for (a page request of that user, or that user's bot). None: no account, as in tests."""
    return getattr(_ctx, "uid", None)


_HERE = object()


class PerUser:
    """A value that every user has their own copy of: several bots run side by side, and what belongs to one run
    (is it running, was Stop pressed, which code is it waiting for) must not leak into another user's run.
    Used like the plain value; it stands for the copy of the user this thread works for. .of(uid) = that user's copy."""

    def __init__(self, make):
        self._make, self._all = make, {}

    def of(self, uid=_HERE):
        key = current_uid() if uid is _HERE else uid
        with _lock:
            if key not in self._all:
                self._all[key] = self._make()
            return self._all[key]

    def everyone(self):
        with _lock:
            return dict(self._all)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.of(), name)

    def __getitem__(self, k): return self.of()[k]
    def __setitem__(self, k, v): self.of()[k] = v
    def __contains__(self, k): return k in self.of()
    def __iter__(self): return iter(self.of())
    def __len__(self): return len(self.of())
    def __eq__(self, other): return self.of() == other
    def __ne__(self, other): return self.of() != other
    __hash__ = object.__hash__
    def __repr__(self): return "PerUser(%r)" % (self.of(),)


def user_dir():
    d = getattr(_ctx, "dir", None)
    if not d:
        raise RuntimeError("no user selected")
    return d


def abs_path(p):
    """Files are stored relative to the user's folder."""
    if not p:
        return ""
    return p if os.path.isabs(p) else os.path.join(user_dir(), p)


# ---------- accounts ----------
def _users():
    os.makedirs(DATA, exist_ok=True)
    c = sqlite3.connect(os.path.join(DATA, "users.db"), timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(USERS_SCHEMA)
    have = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    for col, kind in USER_COLS:
        if col not in have:
            c.execute(f"ALTER TABLE users ADD COLUMN {col} {kind}")
    # somebody has to be able to manage the accounts: the oldest account, when nobody is admin yet
    if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        c.execute("UPDATE users SET role='admin' WHERE id=(SELECT MIN(id) FROM users)")
    c.commit()
    return c


def create_user(email, name, pass_hash):
    """The first account ever made is the admin."""
    with _lock, _users() as c:
        if c.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return None
        role = "user" if c.execute("SELECT 1 FROM users").fetchone() else "admin"
        return c.execute("INSERT INTO users(email,name,pass_hash,created,role,pw_changed) VALUES(?,?,?,?,?,?)",
                         (email, name, pass_hash, time.time(), role, time.time())).lastrowid


def user_count():
    with _lock, _users() as c:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def list_users():
    with _lock, _users() as c:
        return [dict(r) for r in c.execute("SELECT * FROM users ORDER BY id")]


USER_FIELDS = {"name", "pass_hash", "role", "disabled", "last_login", "pw_changed", "reset_hash", "reset_until"}


def update_user(user_id, **fields):
    bad = set(fields) - USER_FIELDS
    if bad:
        raise ValueError("not a user field: " + ", ".join(sorted(bad)))
    with _lock, _users() as c:
        c.execute("UPDATE users SET " + ", ".join(k + "=?" for k in fields) + " WHERE id=?", list(fields.values()) + [int(user_id)])


def user_by_reset(reset_hash):
    """The account a password-reset link belongs to, while the link is still good."""
    with _lock, _users() as c:
        r = c.execute("SELECT * FROM users WHERE reset_hash=? AND reset_until>?", (reset_hash, time.time())).fetchone()
        return dict(r) if r else None


def delete_user(user_id):
    """The account and its whole data folder (jobs, answers, CV, the bot's browser profile). Cannot be undone."""
    import shutil
    with _lock, _users() as c:
        c.execute("DELETE FROM users WHERE id=?", (int(user_id),))
    folder = os.path.join(DATA, str(int(user_id)))
    for _ in range(5):            # Windows refuses while a database handle of that folder is still alive
        if not os.path.isdir(folder):
            break
        import gc
        gc.collect()
        shutil.rmtree(folder, ignore_errors=True)
        if os.path.isdir(folder):
            time.sleep(0.3)
    return not os.path.isdir(folder)


def get_user(email=None, user_id=None):
    with _lock, _users() as c:
        r = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone() if email is not None else \
            c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(r) if r else None


def conn():
    c = sqlite3.connect(os.path.join(user_dir(), "jobbot.db"), timeout=30)
    c.row_factory = sqlite3.Row
    # LIKE ignores capitals only for a-z: fold(text) makes "MÜNCHEN" find "München"
    c.create_function("fold", 1, lambda t: str(t or "").casefold(), deterministic=True)
    return c


# a job that the site showed as applied already: nobody knows on which day that was
EARLIER = r"already applied earlier|site says you already applied"
_upgraded = set()


def init():
    with _lock, conn() as c:
        c.executescript(SCHEMA)
        d = user_dir()
        if d in _upgraded:
            return
        # databases made by an older version: add the new columns, keep everything else
        cols = {r["name"] for r in c.execute("PRAGMA table_info(jobs)")}
        if "applied_at" not in cols:
            c.execute("ALTER TABLE jobs ADD COLUMN applied_at REAL")
        if "site" not in cols:
            c.execute("ALTER TABLE jobs ADD COLUMN site TEXT DEFAULT ''")
        if "score" not in cols:       # how many % of the skills the job names are yours (only when you set a minimum)
            c.execute("ALTER TABLE jobs ADD COLUMN score INTEGER")
        if "badge" not in cols:       # what LinkedIn's search list said about the job: 'easy' (Easy Apply) or 'none'
            c.execute("ALTER TABLE jobs ADD COLUMN badge TEXT")
        if "hidden" not in cols:      # 1 = you cleared it off the Dashboard: the job and its result stay known
            c.execute("ALTER TABLE jobs ADD COLUMN hidden INTEGER DEFAULT 0")
        if "outcome" not in cols:     # what came back: interview, rejected, offer ('' = nothing yet)
            c.execute("ALTER TABLE jobs ADD COLUMN outcome TEXT DEFAULT ''")
        if "cancelled" not in {r["name"] for r in c.execute("PRAGMA table_info(questions)")}:   # 1 = you do not want to be asked this
            c.execute("ALTER TABLE questions ADD COLUMN cancelled INTEGER DEFAULT 0")
        # An application without its day (sent by the older version) gets the day of its last change.
        # Done at every start and not only together with the new column, so an upgrade that was cut off
        # half-way is finished the next time. Jobs the site showed as applied already stay without a day.
        c.execute("""UPDATE jobs SET applied_at=updated WHERE status='applied' AND applied_at IS NULL
                     AND COALESCE(note,'') NOT LIKE '%already applied earlier%'
                     AND COALESCE(note,'') NOT LIKE '%site says you already applied%'""")
        _upgraded.add(d)


def q(sql, args=()):
    with _lock, conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def x(sql, args=()):
    with _lock, conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


# ---------- settings ----------
def get_setting(key, default=None):
    r = q("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r[0]["value"]) if r else default


def set_setting(key, value):
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, json.dumps(value, ensure_ascii=False)))


# ---------- log ----------
def log(msg, level="info"):
    print(f"[{level}] {msg}", flush=True)
    x("INSERT INTO log(ts,level,msg) VALUES(?,?,?)", (time.time(), level, str(msg)[:2000]))
    x("DELETE FROM log WHERE id < (SELECT MAX(id) FROM log) - 3000")


# ---------- jobs ----------
def add_job(url, source="manual", title="", company="", location=""):
    url = url.strip()
    if not url:
        return None
    if q("SELECT id FROM jobs WHERE url=?", (url,)):
        return None
    now = time.time()
    return x("INSERT INTO jobs(source,url,title,company,location,status,created,updated) VALUES(?,?,?,?,?,'new',?,?)",
             (source, url, title[:300], company[:200], location[:200], now, now))


def set_job(job_id, status=None, note=None, **fields):
    now = time.time()
    sets, args = ["updated=?"], [now]
    if status is not None:
        sets.append("status=?"); args.append(status)
        sets.append("hidden=0")       # a new result is shown again
        if status != "applied":
            sets.append("applied_at=NULL")
        elif not re.search(EARLIER, note or ""):  # the note may start with "on <company site>."
            # the day the application went out (or you marked it): kept if the job is marked again later
            sets.append("applied_at=COALESCE(applied_at, ?)"); args.append(now)
    if note is not None:
        sets.append("note=?"); args.append(note[:1000])
    for k, v in fields.items():
        sets.append(f"{k}=?"); args.append(v)
    args.append(job_id)
    x(f"UPDATE jobs SET {','.join(sets)} WHERE id=?", args)


def host(url):
    try:
        return re.sub(r"^www\.", "", up.urlparse(url or "").netloc)
    except ValueError:   # a link with stray brackets is not a reason to lose the whole list
        return ""


working_on = PerUser(lambda: {"job": None})   # the job the bot works on right now: what it learns meanwhile belongs to it


def improved(text, job_id=None):
    """One line for the "Improvements" list of the Dashboard: what the bot got better at, and after which job."""
    job_id = job_id if job_id is not None else working_on["job"]
    x("INSERT INTO improvements(ts,job_id,text) VALUES(?,?,?)", (time.time(), job_id, str(text)[:500]))
    x("DELETE FROM improvements WHERE id < (SELECT MAX(id) FROM improvements) - 500")


def improvements(limit=40):
    return [dict(r) for r in q("""SELECT i.ts, i.job_id, i.text, j.title, j.company FROM improvements i
                                  LEFT JOIN jobs j ON j.id=i.job_id ORDER BY i.id DESC LIMIT ?""", (limit,))]


def remember(site, key, value, share=True):
    """What the bot learned about one site (which button opens its form, why it never works): kept for the next job there.
    Returns True when this is new or changed."""
    site, value = host(site) if "/" in (site or "") else (site or ""), (value or "")[:300]
    if not site or not value:
        return False
    old = q("SELECT value FROM site_memory WHERE host=? AND key=?", (site, key))
    if old and old[0]["value"] == value:
        x("UPDATE site_memory SET hits=hits+1, updated=? WHERE host=? AND key=?", (time.time(), site, key))
        return False
    x("INSERT OR REPLACE INTO site_memory(host,key,value,hits,updated) VALUES(?,?,?,1,?)", (site, key, value, time.time()))
    if share:
        _share(site, key, value)
    return True


# What one user's bot finds out about a SITE helps every user on this server: which button opens a site's form and
# which one sends it. Only that - nothing a user typed, no answer, no account, and not the site's "thank you" words
# (they can carry a name).
SHARED_KEYS = ("open", "send")


def _share(site, key, value):
    if key not in SHARED_KEYS:
        return
    try:
        with _lock, _users() as c:
            c.execute("INSERT INTO shared_memory(host,key,value,hits,updated) VALUES(?,?,?,1,?) ON CONFLICT(host,key) DO UPDATE SET "
                      "hits=CASE WHEN value=excluded.value THEN hits+1 ELSE 1 END, value=excluded.value, updated=excluded.updated",
                      (site, key, value, time.time()))
    except Exception:
        pass


def recall(site, key):
    """(value, how often it was seen) of what the bot learned about a site, else (None, 0). What this user's bot has
    not seen yet but another user's bot on this server has is used too (counted 0: not seen by this one)."""
    site = host(site) if "/" in (site or "") else (site or "")
    r = q("SELECT value, hits FROM site_memory WHERE host=? AND key=?", (site, key)) if site else []
    if r:
        return r[0]["value"], r[0]["hits"]
    if site and key in SHARED_KEYS:
        try:
            with _lock, _users() as c:
                s = c.execute("SELECT value FROM shared_memory WHERE host=? AND key=?", (site, key)).fetchone()
            if s:
                return s["value"], 0
        except Exception:
            pass
    return None, 0


def forget(site, key=None):
    """It does not work any more (the site changed): gone for this user and from what the users share."""
    site = host(site) if "/" in (site or "") else (site or "")
    if key:
        x("DELETE FROM site_memory WHERE host=? AND key=?", (site, key))
    else:
        x("DELETE FROM site_memory WHERE host=?", (site,))
    try:
        with _lock, _users() as c:
            if key:
                c.execute("DELETE FROM shared_memory WHERE host=? AND key=?", (site, key))
            else:
                c.execute("DELETE FROM shared_memory WHERE host=?", (site,))
    except Exception:
        pass


def learned(limit=30):
    return [dict(r) for r in q("SELECT host, key, value, hits, updated FROM site_memory ORDER BY updated DESC LIMIT ?", (limit,))]


NO_FORM_NOTE = "no application form or Apply button found"


SHOWN = "(IFNULL(hidden,0)=0 OR status NOT IN ('needs_you','failed','skipped'))"   # SQL: not cleared off the Dashboard by you


def retry_site(site, skip=()):
    """The bot learned how to open the form of a site: how many jobs there wait for you only because no form was
    found (not the ones in "skip": their page is open for you right now). They are NOT put back in the queue by the
    bot - a job that needs you is never retried by itself; "Try again" on the Dashboard does it when you say so."""
    site = host(site) if "/" in (site or "") else (site or "")
    n = 0
    for j in q("SELECT id, url FROM jobs WHERE status='needs_you' AND IFNULL(hidden,0)=0 AND (note LIKE ? OR note LIKE ?)",
               (NO_FORM_NOTE + "%", "could not find the application form%")):
        if host(j["url"]) == site and j["id"] not in skip:
            n += 1   # counted only, never put back by itself: you may have sent one of them by hand meanwhile
    return n


def site_of(job):
    """Where an application went: the site that took it, else the company site named in the note of a
    LinkedIn job ("on jobs.example.com. ..."), else the site of the job link."""
    if job.get("site"):
        return job["site"]
    note = job.get("note") or ""
    m = re.match(r"on ([a-z0-9-]+(?:\.[a-z0-9-]+)+)\. ", note + " ", re.I)
    if m:
        return re.sub(r"^www\.", "", m.group(1))
    m = re.search(r"company site: (https?://\S+)", note)   # a LinkedIn job that was handed to you on the company site
    return (m and host(m.group(1))) or host(job.get("url"))


# Job portals and application systems many companies use: their address tells which one it is.
PLATFORMS = [
    (r"linkedin\.com", "LinkedIn"), (r"personio\.(de|com)", "Personio"), (r"recruitee\.com", "Recruitee"),
    (r"greenhouse\.io", "Greenhouse"), (r"lever\.co", "Lever"), (r"join\.com", "JOIN"), (r"workable\.com", "Workable"),
    (r"smartrecruiters\.com", "SmartRecruiters"), (r"ashbyhq\.com", "Ashby"), (r"teamtailor\.com", "Teamtailor"),
    (r"(myworkdayjobs|myworkdaysite|workday)\.com", "Workday"), (r"softgarden\.(io|de)", "softgarden"),
    (r"bamboohr\.com", "BambooHR"), (r"breezy\.hr", "Breezy"), (r"jobvite\.com", "Jobvite"), (r"icims\.com", "iCIMS"),
    (r"successfactors\.(com|eu)", "SuccessFactors"), (r"indeed\.[a-z.]+", "Indeed"), (r"stepstone\.[a-z.]+", "StepStone"),
    (r"xing\.com", "XING"), (r"glassdoor\.[a-z.]+", "Glassdoor"), (r"monster\.[a-z.]+", "Monster"),
]
COMPANY_SITE = "Company site"


def place_of(job):
    """The kind of place an application went to: "LinkedIn", "Personio", another job portal by its name, or
    "Company site" for a company's own career page."""
    h = (site_of(job) or "").lower()
    for rx, name in PLATFORMS:
        if re.search(r"(^|\.)" + rx + "$", h):
            return name
    return COMPANY_SITE


def title_key(title):
    """A job title without what differs between two postings of the same job: "(m/w/d)", the city, punctuation."""
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", str(title or "").lower())
    t = re.sub(r"\b[mwfdx]\s*/\s*[mwfdx](\s*/\s*[mwfdx])?\b|\ball genders\b", " ", t)
    t = re.split(r"\s[-–|@]\s|,\s", t)[0]
    return re.sub(r"[^a-z0-9äöüß+#.]+", " ", t).strip()


def same_job(job, left=False):
    """The id of an application already sent for the same title at the same company (another city, posted twice), or None.
    left=True: of such a job that was left for you instead (needs you, waits for your answer)."""
    t, c = title_key(job.get("title")), re.sub(r"\s+", " ", str(job.get("company") or "")).strip().lower()
    if len(t) < 6 or len(c) < 2:
        return None
    which = "('needs_you','needs_answer')" if left else "('applied')"
    rows = q(f"SELECT id, title FROM jobs WHERE status IN {which} AND id<>? AND LOWER(TRIM(company))=?", (job["id"], c))
    return next((r["id"] for r in rows if title_key(r["title"]) == t), None)


def applied_today(source_like):
    start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    # applications that really went out today; a job found "already applied" on the site is not one of them
    r = q("SELECT COUNT(*) n FROM jobs WHERE status='applied' AND applied_at>=? AND source LIKE ?", (start, source_like))
    return r[0]["n"]


def requeue_answered():
    """Jobs that waited for your answers and now have all of them go back into the queue. Returns how many."""
    rows = q("""SELECT j.id FROM jobs j WHERE j.status='needs_answer'
                AND EXISTS (SELECT 1 FROM job_questions jq WHERE jq.job_id=j.id)
                AND NOT EXISTS (SELECT 1 FROM job_questions jq JOIN questions qu ON qu.id=jq.question_id
                                WHERE jq.job_id=j.id AND (qu.answer IS NULL OR qu.answer=''))""")
    for r in rows:
        x("UPDATE jobs SET status='new', note='answers received - retrying', updated=? WHERE id=? AND status='needs_answer'",
          (time.time(), r["id"]))
    return len(rows)


def link(job_id, qid):
    x("INSERT OR IGNORE INTO job_questions(job_id,question_id) VALUES(?,?)", (job_id, qid))


# ---------- questions / answer bank ----------
def qkey(text):
    """The words of a question, without punctuation and capitals: what makes two questions the same question."""
    t = (text or "").lower()
    k = re.sub(r"[^a-z0-9äöüß#+.]+", " ", t).strip()
    if re.search(r"[^\W\d_a-zäöüß]", t):
        # letters of other alphabets or with accents: they must stay, or different questions become the same one
        k = re.sub(r"[^\w#+.]+", " ", t).strip()
    if len(k) > 250:
        # a very long question: its end must count too (two questions can share a long introduction)
        k = k[:230] + " #" + hashlib.sha1(k.encode("utf-8")).hexdigest()[:16]
    return k


MARKS = r"[\s*:]*[(\[]\s*(?:required|erforderlich|optional|pflichtfeld|mandatory|pflicht)\s*[)\]][\s*:]*$"


def _plain(text):
    """A question without the marks a site puts behind it: "Town* (required)" and "Town *" are the same question."""
    t, last = text or "", None
    while t != last:
        last, t = t, re.sub(MARKS, "", t, flags=re.I)
    return qkey(t)


def bank_answer(text):
    from . import answers
    if not qkey(text) or answers.NO_QUESTION.match(text):
        return None   # no readable words, or a box called "Search" / "Enter" / "Password": nothing to recognise a question by
    r = q("SELECT answer FROM questions WHERE qkey=? AND answer IS NOT NULL AND answer<>''", (qkey(text),))
    if r:
        return r[0]["answer"]
    # not answered in exactly these words: the same question with another "(required)" mark counts too,
    # as long as it is clear which answer is meant
    want = _plain(text)
    found = {row["answer"] for row in q("SELECT text, answer FROM questions WHERE answer IS NOT NULL AND answer<>'' AND qkey NOT LIKE '% ~%'")
             if _plain(row["text"]) == want} if want else set()
    if len(found) == 1:
        return found.pop()
    return None if found else similar_answer(text)


# ---- the same question in other words: your earlier answer is used again ----
SAME_WORD = {}
for _group in (["postcode", "postal", "postalcode", "zip", "zipcode", "plz", "postleitzahl"], ["city", "town", "stadt", "ort", "wohnort"],
               ["state", "province", "bundesland", "region"], ["country", "land"], ["salary", "gehalt", "compensation", "vergütung", "gehaltsvorstellung", "gehaltswunsch"],
               ["expectation", "expectations", "expected", "desired", "vorstellung", "wunsch"], ["located", "based", "living", "live", "reside", "residing"],
               ["authorization", "authorisation", "authorized", "authorised", "permit", "permission"],
               ["require", "requires", "required", "need", "needs", "needed"], ["hear", "heard", "learn", "learned", "find", "found"],
               ["experience", "experiences", "erfahrung", "erfahrungen"], ["year", "years", "jahr", "jahre", "jahren"], ["relocate", "relocating", "relocation", "move", "moving"]):
    for _w in _group:
        SAME_WORD[_w] = _group[0]
SMALL = set("""a an the to of in on at for with and or is are do does did you your we our us this that it be as by from will would can could please
  i me my about if so any also there their them they was were been being what which who whom how when where why
  der die das den dem des ein eine einen einem einer und oder ist sind sie du ihr ihre ihren dein deine wir uns unser unsere zu von im in am an auf für mit
  bei bitte wird werden kann können würde würden es dass ob wie was wo wann welche welcher welches
  code number no. nr optional required erforderlich pflichtfeld mandatory currently presently now aktuell derzeit momentan kindly
  tell let know share provide enter specify indicate angeben nennen mitteilen""".split())
NOT_WORDS = set("not no without never non kein keine keinen keinem keiner nicht ohne nie cannot unable".split())


def _words(text):
    """What a question is about: its words without the small ones, each said the usual way. Plus its "not"s and its numbers."""
    low = re.sub(r"n't\b", " not", (text or "").lower())
    raw = re.findall(r"[a-zäöüß#+.]*[a-zäöüß#+][a-zäöüß#+.]*|\d+", low)
    raw = [w.strip(".") for w in raw if w.strip(".")]
    words = {SAME_WORD.get(w, w) for w in raw if w not in SMALL and w not in NOT_WORDS and not w.isdigit()}
    return words, {w for w in raw if w in NOT_WORDS}, {w for w in raw if w.isdigit()}


_told = set()


def similar_answer(text):
    """Your answer to a question that says the same in other words ("Postal" - "Postcode", "Where are you located?" -
    "Where are you currently based?"). Strict: the same words that say something (small words, word order and a few
    words that mean the same do not count), the same "not"s, the same numbers. Several such questions with different answers: none.
    Setting "reuse_similar_answers" (on unless you switch it off)."""
    if (get_setting("run") or {}).get("reuse_similar_answers", True) is False:
        return None
    mine, nots, nums = _words(text)
    if not mine:
        return None
    best = {}
    for row in q("SELECT text, answer FROM questions WHERE answer IS NOT NULL AND answer<>'' AND qkey NOT LIKE '% ~%'"):
        theirs, n2, d2 = _words(row["text"])
        if not theirs or nots != n2 or nums != d2:
            continue
        both, either = mine & theirs, mine | theirs
        if both != either:
            continue   # every word that says something must be in both: "... with Python" is not "... with Java"
        best[row["answer"].strip().lower()] = (row["answer"], row["text"])
    if len(best) != 1:
        return None
    answer, like = next(iter(best.values()))
    if (qkey(text), answer) not in _told:
        _told.add((qkey(text), answer))
        log(f"\"{(text or '')[:90]}\" - answered like your earlier answer to \"{like[:90]}\": {answer[:60]}")
    return answer


def ask(text, kind, options, job_id):
    """Register an unanswered question and link it to the job. Returns question id."""
    k = qkey(text)
    r = q("SELECT id FROM questions WHERE qkey=?", (k,))
    if r:
        qid = r[0]["id"]
    else:
        qid = x("INSERT INTO questions(qkey,text,kind,options,created) VALUES(?,?,?,?,?)",
                (k, text[:500], kind, json.dumps(options or [], ensure_ascii=False), time.time()))
    if job_id:
        x("INSERT OR IGNORE INTO job_questions(job_id,question_id) VALUES(?,?)", (job_id, qid))
    return qid


def told():
    """Your answers so far as [(question, answer)]."""
    return [(r["text"], r["answer"]) for r in q("SELECT text, answer FROM questions WHERE answer IS NOT NULL AND answer<>''")]


def _osig(options):
    """The same list of options, whatever their order or spacing."""
    return hashlib.sha1("\x1f".join(sorted({re.sub(r"\s+", " ", str(o)).strip().lower() for o in options})).encode("utf-8")).hexdigest()[:12]


def _okey(text, options):
    """Key of a question as ONE form asks it: the same words with other options are another question."""
    return qkey(text) + " ~" + _osig(options)   # "~" never occurs in a normal key


def options_answer(text, options):
    """Your answer to this question as asked with exactly these options, else None."""
    if not options:
        return None
    r = q("SELECT answer FROM questions WHERE qkey=? AND answer IS NOT NULL AND answer<>''", (_okey(text, options),))
    return r[0]["answer"] if r else None


def ask_options(text, kind, options, job_id):
    """Your saved answer to this question is not one of the options this form offers: ask the question
    again for these options (the earlier answer stays as it is for the other forms). Returns the question id."""
    k = _okey(text, options)
    r = q("SELECT id FROM questions WHERE qkey=?", (k,))
    qid = r[0]["id"] if r else x("INSERT INTO questions(qkey,text,kind,options,created) VALUES(?,?,?,?,?)",
                                 (k, text[:500], kind, json.dumps(options, ensure_ascii=False), time.time()))
    if job_id:
        link(job_id, qid)
    return qid


def reask(text, kind, options, job_id):
    """A saved answer fits none of the options a form offers. If the question was answered without its
    options being known (free text), or its answer is not one of its own options, open it again with
    the options and return its id. Else (it was asked with OTHER options before) None: see ask_options."""
    r = q("SELECT id, options FROM questions WHERE qkey=?", (qkey(text),))
    have = json.loads(r[0]["options"] or "[]") if r else []
    if not r or not options or (have and _osig(have) != _osig(options)):
        return None
    x("UPDATE questions SET answer=NULL, kind=?, options=? WHERE id=?",
      (kind, json.dumps(options, ensure_ascii=False), r[0]["id"]))
    if job_id:
        x("INSERT OR IGNORE INTO job_questions(job_id,question_id) VALUES(?,?)", (job_id, r[0]["id"]))
    return r[0]["id"]


NO_ACCOUNT_RX = r"this site needs an account / login - apply yourself|apply link goes to a site that needs an account|site asks for a login / password"   # "Make accounts for me" was off
WALL_RX = NO_ACCOUNT_RX + (r"|robot check|no way to make one|shows the login again|did not take the (login|sign-up)|sign-up form could not be read|at the (login / )?sign-up|"
                           r"says there is an account|to confirm the address|did not come to an end|no Log ?in|nobody typed it in time - type it in the open tab|after your e-mail")
NOT_OPENED = "not opened: the same as job #"


def wall(site, job_id, make=False, hours=24):
    """Did the last job the bot opened on this site stop at its login or robot check, within that time? Then (its id, its note), else None.
    make: the bot may make accounts now, so a stop from before that does not count."""
    site = host(site)
    if not site or site.endswith("linkedin.com"):
        return None
    for r in q("SELECT id, url, note, site, status FROM jobs WHERE status IN ('needs_you','applied','failed') AND id<>? AND updated>? ORDER BY updated DESC", (job_id, time.time() - hours * 3600)):
        note = r["note"] or ""
        m = re.search(r"company site: (https?://\S+)", note)
        if NOT_OPENED in note or site not in (host(m.group(1) if m else r["url"]), r["site"] or ""):
            continue
        if r["status"] != "needs_you" or not re.search(WALL_RX, note, re.I) or (make and re.search(NO_ACCOUNT_RX, note, re.I)):
            return None
        return r["id"], re.sub(r" - company site: .*", "", note)
    return None


OPEN_Q = "(answer IS NULL OR answer='') AND IFNULL(cancelled,0)=0"   # SQL: a question that waits for your answer
Q_CANCELLED = "you cancelled a question of its form"


def cancelled(qids):
    """The texts of those questions that you cancelled and that have no answer since."""
    return [r["text"] for i in qids for r in q("SELECT text FROM questions WHERE id=? AND cancelled=1 AND (answer IS NULL OR answer='')", (i,))]


def drop_unasked(job_ids):
    """These jobs do not wait for answers any more: their open questions go too, unless another waiting job has them."""
    for j in job_ids:
        x(f"""DELETE FROM questions WHERE {OPEN_Q} AND id IN (SELECT question_id FROM job_questions WHERE job_id=?)
              AND id NOT IN (SELECT jq.question_id FROM job_questions jq JOIN jobs j ON j.id=jq.job_id WHERE j.status='needs_answer')""", (j,))


def cancel_question(qid):
    """You do not want to answer this: it is not asked again, and the jobs that wait for it are taken off the list.
    Returns how many jobs that were."""
    x(f"UPDATE questions SET cancelled=1 WHERE id=? AND {OPEN_Q}", (qid,))
    if not cancelled([qid]):
        return 0   # answered already (or gone): nothing to cancel
    jobs = [r["id"] for r in q("SELECT j.id FROM jobs j JOIN job_questions jq ON jq.job_id=j.id WHERE jq.question_id=? AND j.status='needs_answer'", (qid,))]
    for j in jobs:
        x("UPDATE jobs SET status='skipped', hidden=1, note=?, updated=? WHERE id=? AND status='needs_answer'", (Q_CANCELLED, time.time(), j))
    drop_unasked(jobs)
    return len(jobs)


def uncancel_question(qid):
    """Ask it again; the jobs that were taken off the list for it wait for the answer again."""
    if not cancelled([qid]):
        return
    x("UPDATE questions SET cancelled=0 WHERE id=?", (qid,))
    x("""UPDATE jobs SET status='needs_answer', hidden=0, note='1 question(s) waiting in the Questions tab', updated=?
         WHERE status='skipped' AND note=? AND id IN (SELECT job_id FROM job_questions WHERE question_id=?)""", (time.time(), Q_CANCELLED, qid))


def answer_question(qid, answer):
    x("UPDATE questions SET answer=?, cancelled=0 WHERE id=?", (answer, qid))
    # re-queue jobs whose questions are now all answered
    jobs = q("SELECT DISTINCT job_id FROM job_questions WHERE question_id=?", (qid,))
    for j in jobs:
        left = q("""SELECT COUNT(*) n FROM job_questions jq JOIN questions qu ON qu.id=jq.question_id
                    WHERE jq.job_id=? AND (qu.answer IS NULL OR qu.answer='')""", (j["job_id"],))[0]["n"]
        if left == 0:
            # only jobs that wait for answers. A job that "needs you" is never retried by itself:
            # its page was left open for you, and you may have finished it by hand already.
            x("UPDATE jobs SET status='new', note='answers received - retrying', updated=? WHERE id=? AND status='needs_answer'",
              (time.time(), j["job_id"]))
