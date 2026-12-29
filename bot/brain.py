"""The bot's own small model. It trains itself, again and again, on what happened: no subscription, no internet,
nothing but this file. Two things are learned:

  "job"    - will an application on this job go through by itself, or end with "needs you"? Learned from every job the
             bot worked on (the site, the kind of site, the company, where the job was found). Used to take the jobs
             that will work first - none is left out.
  "button" - does a button with these words open an application form? Learned from every button the bot tried and
             every button you pressed, on top of a list of wordings it starts with. Used to try the most likely
             button first, also on sites it has never seen and in languages the fixed rules do not know.

The algorithm, all of it written here:
  * logistic regression on words and letter groups, trained by gradient steps; newer examples count more than old
    ones (sites change), and both kinds of answer count the same however many there are of each;
  * after every new example the model takes one step at once; every few examples it is trained again from the start
    on everything;
  * it tests itself the hard way: five times it is trained on four fifths of the examples and asked about the fifth
    it has not seen;
  * it tunes itself: at every third training it also tries other settings (how fast it learns, how much it forgets) and
    keeps them when they do better on that test;
  * it is checked against real life: before every job it writes down what it expects, afterwards it looks whether it
    was right. A model that is wrong in real life is switched off, whatever its test says;
  * it stays curious: a site it knows little about gets a small bonus, so it is tried and not put off forever.
Only a model that passes is used - until then, and whenever it gets worse, the bot works by its fixed rules.
It never makes up an answer to a question."""
import hashlib
import json
import math
import random
import re
import time

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS brain_examples (model TEXT, key TEXT, feats TEXT, label INTEGER, ts REAL, w REAL DEFAULT 1, PRIMARY KEY(model, key));
CREATE TABLE IF NOT EXISTS brain_models (model TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS brain_preds (model TEXT, key TEXT, p REAL, ts REAL, hit INTEGER, PRIMARY KEY(model, key));
"""
MIN_EXAMPLES = {"job": 30, "button": 12}
DEFAULT = {"rate": 0.15, "decay": 0.0005, "epochs": 30}
GRID = [{"rate": r, "decay": d, "epochs": e} for r in (0.05, 0.15, 0.4) for d in (0.0, 0.0005, 0.005) for e in (15, 30)]
FOLDS = 5
HALF_LIFE_DAYS = 90      # an example this old counts half
PASS, LIVE_MIN, LIVE_PASS = 0.6, 20, 0.5
CURIOUS = 0.12           # the bonus of a site the model has never seen
_cache = db.PerUser(dict)   # model -> data (weights, ready ...), "_ok" -> tables are there

# wordings the button model starts with, so it is of use on the first day. What really happens counts more.
SEED_YES = """apply|apply now|apply here|apply today|apply online|apply for this job|apply for this position|apply for this role|apply to this job|
start application|start your application|submit application|apply directly|apply for job|i'm interested|application form|
bewerben|jetzt bewerben|hier bewerben|online bewerben|direkt bewerben|jetzt online bewerben|bewerbung starten|zur bewerbung|zum bewerbungsformular|
bewirb dich|bewirb dich jetzt|jetzt bewerben und durchstarten|bewerbungsformular öffnen|online-bewerbung|auf diese stelle bewerben|ich will den job|
postuler|postuler maintenant|postuler à cette offre|je postule|candidater|déposer ma candidature|
solliciteer|solliciteer nu|direct solliciteren|solliciteren|
solicitar|solicitar ahora|postular|postularme|inscribirme en la oferta|aplicar ahora|
candidati|candidati ora|invia candidatura|candidatar-se|candidate-se|ansök|ansök nu|søk på stillingen|ansøg|ansøg nu|aplikuj|aplikuj teraz|hae paikkaa"""
SEED_NO = """share|share job|share this job|back|back to jobs|back to all jobs|back to overview|all jobs|view all jobs|other jobs|similar jobs|save|save job|
save for later|print|download pdf|job alert|create job alert|subscribe|newsletter|contact|contact us|about us|our team|benefits|read more|learn more|
show more|imprint|privacy|privacy policy|cookies|cookie settings|accept all|login|log in|sign in|sign up|register|create account|my account|
refer a friend|menu|search|search jobs|home|career|careers|locations|blog|faq|help|english|deutsch|
teilen|zurück|zurück zur übersicht|alle jobs|alle stellen|weitere jobs|ähnliche jobs|merken|speichern|drucken|jobalarm|abonnieren|kontakt|über uns|
unser team|mehr erfahren|mehr anzeigen|weiterlesen|impressum|datenschutz|alle akzeptieren|anmelden|einloggen|registrieren|konto erstellen|
empfehlen|suche|startseite|karriere|standorte|hilfe|initiativbewerbung|
partager|retour|toutes les offres|enregistrer|imprimer|se connecter|créer un compte|en savoir plus|
delen|terug|alle vacatures|opslaan|inloggen|meer lezen|compartir|volver|todas las ofertas|guardar|iniciar sesión|leer más"""


def _ok():
    if _cache.get("_ok"):
        return True
    try:
        with db._lock:
            for stmt in SCHEMA.strip().split(";\n"):
                if stmt.strip():
                    db.x(stmt)
            if not any(c["name"] == "data" for c in db.q("PRAGMA table_info(brain_models)")):   # an older layout: start again
                db.x("DROP TABLE brain_models")
                db.x("DROP TABLE IF EXISTS brain_examples")
                for stmt in SCHEMA.strip().split(";\n"):
                    db.x(stmt)
        _cache["_ok"] = True
        return True
    except Exception:
        return False


# ---------- what the model looks at ----------
def words(text):
    return re.findall(r"[a-zà-ÿ0-9+#]{2,}", (text or "").lower())


def button_feats(text):
    t = re.sub(r"\s+", " ", (text or "").lower()).strip(" !.›»→>")
    w = words(t)
    grams = {t[i:i + 4] for i in range(max(0, len(t) - 3))}
    pairs = {"b:" + a + "_" + b for a, b in zip(w, w[1:])}
    return sorted({"w:" + x for x in w} | {"g:" + g for g in grams} | pairs | {"n:" + str(min(len(w), 6)), "f:" + (w[0] if w else "-")})


ATS = r"personio|recruitee|teamtailor|softgarden|greenhouse|lever\.co|workable|smartrecruiters|ashbyhq|join\.com|workday|successfactors|" \
      r"bamboohr|jobvite|icims|taleo|linkedin|indeed|stepstone|xing|d\.vinci|dvinci|onlyfy|prescreen|rexx|umantis|concludis|heyrecruit|" \
      r"coveto|talention|softgarden|jobs\.ch|breezy|pinpoint|comeet|welcometothejungle|phenom|avature|oraclecloud|eightfold|gupy|kenjo|factorial"


def company_key(name):
    w = [x for x in words(name) if x not in ("gmbh", "ag", "se", "kg", "co", "ltd", "inc", "llc", "bv", "group", "gruppe", "the", "mbh", "ug")]
    return " ".join(w[:3])


def site_map():
    """Company -> how its LinkedIn jobs went so far: {job id: "easy" (Easy Apply), "external" (a site of its own, not
    known which) or the address of that site}. This is all the bot can know about a LinkedIn job BEFORE it opens it."""
    out = {}
    for r in db.q("SELECT id, company, source, status, note FROM jobs WHERE source LIKE 'linkedin%' AND IFNULL(company,'')<>''"):
        comp = company_key(r["company"])
        if not comp:
            continue
        if r["source"] == "linkedin_external":
            m = re.search(r"company site: (https?://\S+)", r["note"] or "")
            out.setdefault(comp, {})[r["id"]] = m.group(1) if m else "external"
        elif r["status"] == "applied":
            out.setdefault(comp, {})[r["id"]] = "easy"
    return out


def job_feats(job, sites=None):
    """Only what is known before the job is opened - never what the try itself brought to light (that a LinkedIn job
    leads to a company's site is learned from OTHER jobs of that company, not from this one)."""
    url = job.get("url") or ""
    src = (job.get("source") or "").split(":")[0]
    li = src.startswith("linkedin") or "linkedin.com" in url
    f = {"s:" + ("linkedin" if li else src)}
    comp = company_key(job.get("company"))
    if comp:
        f.add("c:" + comp)
    there = None
    if li:
        others = {k: v for k, v in ((sites or {}).get(comp) or {}).items() if k != job.get("id")}
        route = others[max(others)] if others else None
        f.add("x:" + ("unknown" if not route else "easy" if route == "easy" else "external"))
        there = route if route and route.startswith("http") else None
    if li and (job.get("badge") or (job.get("source") == "linkedin_easy" and "easy")):
        f.add("e:" + (job.get("badge") or "easy"))   # LinkedIn's own list said "Easy Apply" (or did not) - known before the job is opened
    for kind, u in (("", None if li else url), ("x", there)):
        if not u:
            continue
        host = db.host(u)
        parts = host.split(".")
        f.add(kind + "h:" + host)
        if len(parts) >= 2:
            f.add(kind + "d:" + ".".join(parts[-2:]))
        a = re.search(ATS, u.split("?")[0], re.I)   # not the "?source=linkedin" behind it
        f.add(kind + "a:" + (a.group(0).lower() if a else "own-site"))
    # the words of the title are left out on purpose: whether a form works does not depend on the job's name
    return sorted(f)


# ---------- the model ----------
def _p(weights, feats):
    z = weights.get("", 0.0) + sum(weights.get(f, 0.0) for f in feats)
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def _step(weights, feats, label, rate, weight=1.0, decay=0.0005):
    g = (label - _p(weights, feats)) * rate * weight
    weights[""] = weights.get("", 0.0) + g
    for f in feats:
        weights[f] = weights.get(f, 0.0) * (1 - decay) + g


def fit(examples, params=None, seed=7):
    """examples: [(feats, label, weight)]. Both kinds of answer count the same, however many there are of each."""
    params = params or DEFAULT
    rows = [(e[0], e[1], e[2] if len(e) > 2 else 1.0) for e in examples]
    pos = sum(w for _, y, w in rows if y)
    neg = sum(w for _, y, w in rows if not y)
    if not pos or not neg:
        return {}
    total = pos + neg
    wp, wn = total / (2.0 * pos), total / (2.0 * neg)
    weights, rnd = {}, random.Random(seed)
    for e in range(int(params["epochs"])):
        rnd.shuffle(rows)
        rate = params["rate"] / (1 + e / 10.0)
        for feats, y, w in rows:
            _step(weights, feats, y, rate, w * (wp if y else wn), params["decay"])
    return weights


def _fold(key):
    return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:6], 16) % FOLDS


def cross_check(rows, params):
    """rows: [(key, feats, label, weight)]. Trained five times on four fifths, asked about the fifth. Returns
    (how well each kind of answer is recognised, 0.5 = guessing; how far off the chances are, lower = better; how many asked)."""
    hit, loss, asked = {0: [0, 0], 1: [0, 0]}, 0.0, 0
    # asked about what really happened - about the wordings it started with only while there is too little of that
    own = sum(1 for r in rows if not r[0].startswith("seed:")) >= 12
    for k in range(FOLDS):
        test = [r for r in rows if _fold(r[0]) == k and not (own and r[0].startswith("seed:"))]
        if not test:
            continue
        w = fit([(f, y, wt) for key, f, y, wt in rows if _fold(key) != k], params)
        if not w:
            continue
        for _, f, y, _wt in test:
            p = _p(w, f)
            hit[y][1] += 1
            hit[y][0] += int((p >= 0.5) == bool(y))
            loss -= math.log(max(1e-6, p if y else 1 - p))
            asked += 1
    parts = [h[0] / h[1] for h in hit.values() if h[1]]
    if len(parts) < 2 or not asked:
        return 0.0, 9.9, asked
    return sum(parts) / 2, loss / asked, asked


def _rows(model):
    now = time.time()
    out = []
    for r in db.q("SELECT key, feats, label, ts, w FROM brain_examples WHERE model=?", (model,)):
        age = max(0.0, (now - (r["ts"] or now)) / 86400.0)
        out.append((r["key"], json.loads(r["feats"]), int(r["label"]), (r["w"] or 1.0) * max(0.25, 0.5 ** (age / HALF_LIFE_DAYS))))
    return out


def live(model, last=40):
    """Checked against real life: of the last things the model expected, how many came true. (right, asked)"""
    r = db.q("SELECT hit FROM brain_preds WHERE model=? AND hit IS NOT NULL ORDER BY ts DESC LIMIT ?", (model, last))
    return sum(x["hit"] for x in r), len(r)


def _data(model):
    if model not in _cache:
        r = db.q("SELECT data FROM brain_models WHERE model=?", (model,)) if _ok() else []
        _cache[model] = json.loads(r[0]["data"]) if r else {"weights": {}, "ready": False, "rounds": 0, "seen": 0, "params": dict(DEFAULT), "acc": 0.0, "counts": {}}
    return _cache[model]


def train(model):
    """Train again from the start on everything; test, tune, check against real life; keep the result. Returns the stats."""
    if model == "button":
        _seed()
    rows = _rows(model)
    real = [r for r in rows if not r[0].startswith("seed:")]
    n, pos = len(real), sum(r[2] for r in real)
    data = dict(_data(model))
    was_ready, params = bool(data.get("ready")), dict(data.get("params") or DEFAULT)
    acc, loss, asked, note = 0.0, 9.9, 0, ""
    enough = len(rows) >= MIN_EXAMPLES.get(model, 30) and 0 < sum(r[2] for r in rows) < len(rows)
    if enough:
        acc, loss, asked = cross_check(rows, params)
        # it tunes itself: at every third training two other settings are tried, a better one is kept
        # (not at every one: the bot has jobs to do, and the test of one setting is five trainings)
        rnd = data.get("rounds", 0)
        for other in ((GRID[(2 * rnd // 3) % len(GRID)], GRID[(2 * rnd // 3 + 1) % len(GRID)]) if rnd % 3 == 0 else ()):
            if other == params:
                continue
            a2, l2, k2 = cross_check(rows, other)
            if k2 and (a2 > acc + 0.01 or (a2 >= acc and l2 < loss - 0.02)):
                note = (f"own model ({NAMES.get(model, model)}) tuned itself: other settings do better on its test "
                        f"({round(acc * 100)}% -> {round(a2 * 100)}%, error {loss:.2f} -> {l2:.2f}) and were kept")
                params, acc, loss, asked = dict(other), a2, l2, k2
    right, checked = live(model)
    live_ok = not (checked >= LIVE_MIN and right / checked < LIVE_PASS)
    ready = bool(enough and asked >= 5 and acc >= PASS and live_ok)
    weights = fit([(f, y, w) for _, f, y, w in rows], params) if rows else {}
    counts, went = {}, {}
    for _, f, y, _w in real:
        for x in f:
            counts[x] = counts.get(x, 0) + 1
            went[x] = went.get(x, 0) + y
    data = {"weights": weights, "ready": ready, "rounds": data.get("rounds", 0) + 1, "seen": len(rows), "params": params, "acc": acc, "loss": loss,
            "asked": asked, "n": n, "pos": pos, "counts": counts, "went": went, "trained": time.time(), "live_ok": live_ok}
    db.x("INSERT OR REPLACE INTO brain_models(model,data) VALUES(?,?)", (model, json.dumps(data)))
    _cache[model] = data
    if note:
        db.log(note)
        db.improved(note)
    if ready and not was_ready:
        text = (f"own model ({NAMES.get(model, model)}) passed its test and is used now: right in {round(acc * 100)}% of {asked} examples "
                f"it had not seen. It goes on training with every new one")
        db.log(text)
        db.improved(text)
    elif was_ready and not ready:
        text = (f"own model ({NAMES.get(model, model)}) is switched off: " +
                (f"it was right in only {right} of its last {checked} real cases" if not live_ok else f"its test fell to {round(acc * 100)}%") +
                " - the fixed rules decide until it is better again")
        db.log(text)
        db.improved(text)
    return {"model": model, "n": n, "pos": pos, "acc": acc, "ready": ready}


NAMES = {"job": "which jobs go through by themselves", "button": "which button opens a form"}


def _seed():
    """The wordings the button model starts with. Put in once; what really happens is added on top and counts double."""
    if db.q("SELECT 1 FROM brain_examples WHERE model='button' AND key LIKE 'seed:%' LIMIT 1"):
        return
    now = time.time()
    for label, block in ((1, SEED_YES), (0, SEED_NO)):
        for t in {x.strip() for x in block.replace("\n", "").split("|") if x.strip()}:
            db.x("INSERT OR IGNORE INTO brain_examples(model,key,feats,label,ts,w) VALUES('button',?,?,?,?,0.5)",
                 ("seed:" + t, json.dumps(button_feats(t)), label, now))


def learn(model, key, feats, label, quiet=False, ts=None, w=1.0):
    """One more thing that happened. The model takes a step at once; every few examples it is trained again in full.
    quiet: only put it with the examples (many at once - the caller trains afterwards). ts: when it happened (default: now)."""
    if not _ok() or not feats:
        return
    key, label = str(key)[:200], int(bool(label))
    pred = db.q("SELECT p FROM brain_preds WHERE model=? AND key=? AND hit IS NULL", (model, key))
    if pred:   # what the model expected of this one: was it right?
        db.x("UPDATE brain_preds SET hit=? WHERE model=? AND key=?", (int((pred[0]["p"] >= 0.5) == bool(label)), model, key))
        db.x("DELETE FROM brain_preds WHERE model=? AND ts < ?", (model, time.time() - 120 * 86400))
    old = db.q("SELECT label, feats, w FROM brain_examples WHERE model=? AND key=?", (model, key))
    if old and old[0]["label"] == label:
        if old[0]["feats"] != json.dumps(feats) or abs((old[0]["w"] or 1.0) - w) > 1e-6:   # more is known about it now
            db.x("UPDATE brain_examples SET feats=?, w=? WHERE model=? AND key=?", (json.dumps(feats), w, model, key))
        return
    db.x("INSERT OR REPLACE INTO brain_examples(model,key,feats,label,ts,w) VALUES(?,?,?,?,?,?)", (model, key, json.dumps(feats), label, float(ts or time.time()), w))
    if quiet:
        return
    data = _data(model)
    _step(data["weights"], feats, label, data["params"]["rate"], 1.0, data["params"]["decay"])
    n = db.q("SELECT COUNT(*) n FROM brain_examples WHERE model=?", (model,))[0]["n"]
    seen = data.get("seen", 0) if data.get("rounds") else -99
    if n - seen >= max(3, n // 20) or n < seen:
        train(model)


def score(model, feats):
    """How likely (0-1), by the model - or None while it is not good enough to be asked."""
    if model == "button" and not _data(model).get("rounds") and _ok():
        train(model)   # the first time: from the wordings it starts with
    data = _data(model)
    return _p(data["weights"], feats) if data.get("ready") and data.get("weights") else None


def expect(model, key, feats):
    """Before the bot tries: what does the model expect? Written down, and compared with what happens (see learn)."""
    p = score(model, feats)
    if p is not None:
        db.x("INSERT OR REPLACE INTO brain_preds(model,key,p,ts,hit) VALUES(?,?,?,?,NULL)", (model, str(key)[:200], p, time.time()))
    return p


CURABLE, CURABLE_W = r"no application form|could not find the application form|no submit button found", 0.5
NOT_THE_SITE = r"net::ERR|ERR_[A-Z_]{4,}|Page\.goto|Timeout \d+ ?ms|Target (page|closed)|browser has been closed|connection (was )?(reset|refused|closed)"


def learn_jobs():
    """Every job the bot worked on is an example: sent = it works there, "needs you" / failed = it does not.
    Called every round, so nothing that happened is missed - also what happened before this model existed."""
    if not _ok():
        return
    known = {r["key"]: (r["label"], r["feats"], r["w"] or 1.0) for r in db.q("SELECT key, label, feats, w FROM brain_examples WHERE model='job'")}
    sites, todo, still = site_map(), [], set()
    for j in db.q("SELECT id, url, source, title, company, status, note, updated, badge FROM jobs WHERE status IN ('applied','needs_you','failed')"):
        note = j["note"] or ""
        if j["status"] == "applied" and re.search(r"marked|by you|open tab|earlier", note, re.I):
            continue   # you sent it, not the bot: that says nothing about what the bot can do
        if j["status"] != "applied" and re.search(r"internet|did not answer|too slow|window was closed|file for|e-mailed you a security code|" + NOT_THE_SITE, note, re.I):
            continue   # the connection or something of yours that is missing, not the site
        still.add(str(j["id"]))
        y, f = int(j["status"] == "applied"), job_feats(dict(j), sites)
        # "no form found" is the one failure the bot works on getting rid of (it learns buttons, from itself and from you,
        # and newer versions open more kinds of pages): it says less about the site than a login wall or a captcha does
        wt = CURABLE_W if not y and re.search(CURABLE, note, re.I) else 1.0
        if known.get(str(j["id"])) != (y, json.dumps(f), wt):
            todo.append((j["id"], f, y, known.get(str(j["id"]), (None,))[0] != y, j["updated"], wt))
    fresh = sum(1 for t in todo if t[3])
    for jid, f, y, _new, when, wt in todo:
        learn("job", jid, f, y, quiet=fresh > 5, ts=when, w=wt)   # a whole history at once: put in first, trained once
    # a job that is in the queue again (the bot learned the site, or you answered): its old result stands no longer
    gone = [k for k in known if k not in still]
    for k in gone:
        db.x("DELETE FROM brain_examples WHERE model='job' AND key=?", (k,))
    if fresh > 5 or len(gone) > 2 or len(todo) - fresh > 20:   # also when much of what is known changed its weight
        train("job")
    # what the model expected of a job that was tried again and ended the same way
    for pr in db.q("SELECT key, p FROM brain_preds WHERE model='job' AND hit IS NULL"):
        r = db.q("SELECT status FROM jobs WHERE id=?", (pr["key"],))
        if r and r[0]["status"] in ("applied", "needs_you", "failed") and pr["key"] in known:
            db.x("UPDATE brain_preds SET hit=? WHERE model='job' AND key=?", (int((pr["p"] >= 0.5) == (r[0]["status"] == "applied")), pr["key"]))


def chance(job, sites=None):
    """The chance (0-1) that this job goes through by itself, or None while the model is not in use."""
    return score("job", job_feats(dict(job), site_map() if sites is None else sites))


def why(job, sites=None):
    """In plain words: what the chance of this job rests on - the thing the model knows that weighs most."""
    d = _data("job")
    if not d.get("ready"):
        return ""
    f = job_feats(dict(job), site_map() if sites is None else sites)
    w, counts, went = d["weights"], d.get("counts", {}), d.get("went", {})
    known = [x for x in f if counts.get(x) and x[:2] != "s:"]
    if not known:
        return "nothing is known about this company or site yet"
    x = max(known, key=lambda k: abs(w.get(k, 0.0)))
    n, ok = counts[x], went.get(x, 0)
    name = x.split(":", 1)[1]
    if x == "x:easy":
        return "this company took LinkedIn Easy Apply before"
    if x == "e:easy":
        return f"LinkedIn's list says Easy Apply: {ok} of {n} of those went through"
    if x == "e:none":
        return f"LinkedIn's list shows no Easy Apply for it: {ok} of {n} of those went through"
    if x == "x:unknown":
        return f"LinkedIn jobs of companies the bot has not seen: {ok} of {n} went through"
    if x == "x:external":
        return f"LinkedIn jobs that lead to a company's own site: {ok} of {n} went through"
    what = {"c": f"this company ({name})", "h": f"this site ({name})", "d": f"sites of {name}", "a": f"sites of the kind \"{name}\"",
            "xh": f"this company's site ({name})", "xd": f"sites of {name}", "xa": f"company sites of the kind \"{name}\""}.get(x.split(":")[0], name)
    return f"{what}: {ok} of {n} went through"


def trend(days=7):
    """Is the bot getting better? Of the jobs it tried, how many went through by themselves: the last days against the
    days before. {"now": (sent, tried), "before": (sent, tried)}"""
    now, out = time.time(), {}
    for name, a, b in (("now", now - days * 86400, now), ("before", now - 2 * days * 86400, now - days * 86400)):
        r = db.q("""SELECT SUM(status='applied') s, COUNT(*) n FROM jobs WHERE status IN ('applied','needs_you','failed')
                    AND COALESCE(applied_at, updated) >= ? AND COALESCE(applied_at, updated) < ?
                    AND NOT (status='applied' AND (IFNULL(note,'') LIKE '%marked%' OR IFNULL(note,'') LIKE '%by you%' OR IFNULL(note,'') LIKE '%open tab%'))""", (a, b))[0]
        out[name] = (r["s"] or 0, r["n"] or 0)
    return out


def best_job(jobs):
    """Of the jobs that wait, the one the model gives the best chance - the first one while the model is not ready.
    A site the model knows little about gets a small bonus: it is tried, and the model learns from it."""
    if not jobs:
        return None
    sites, counts, best, top = site_map(), _data("job").get("counts", {}), None, -1.0
    for j in jobs:
        f = job_feats(dict(j), sites)
        p = score("job", f)
        if p is None:
            return jobs[0]
        seen = max([counts.get(x, 0) for x in f if x[:2] in ("h:", "c:") or x[:3] == "xh:"] or [0])
        value = p + CURIOUS / math.sqrt(1 + seen)
        if value > top + 1e-9:
            best, top = j, value
    return best


def stats():
    if not _ok():
        return []
    out = []
    for r in db.q("SELECT model, data FROM brain_models ORDER BY model"):
        d = json.loads(r["data"])
        right, checked = live(r["model"])
        out.append({"model": r["model"], "acc": d.get("acc", 0), "ready": int(bool(d.get("ready"))), "rounds": d.get("rounds", 0),
                    "trained": d.get("trained"), "params": d.get("params"), "live_right": right, "live_asked": checked,
                    # what the model has seen up to now (the single steps included), without the wordings it started with
                    "n": db.q("SELECT COUNT(*) n FROM brain_examples WHERE model=? AND key NOT LIKE 'seed:%'", (r["model"],))[0]["n"]})
    return out
