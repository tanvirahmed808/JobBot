"""Background worker: discover jobs, then apply one by one."""
import json
import os
import random
import re
import socket
import threading
import time
import traceback

from . import answers, ats, brain, config, db, discover, forms, linkedin, mailbox, notify, tailor, viewer

# target: where this run searches and applies. "all" = everything that is switched on,
# "linkedin" = LinkedIn only, "portal:<name>" = that one job portal only.
# Every user has an own bot with an own browser: all of this exists once per user (see db.PerUser).
state = db.PerUser(lambda: {"running": False, "status": "stopped", "thread": None, "linkedin_limit_day": None, "easy_limit_day": None, "li_lost": False, "user_id": None,
                            "target": "all", "login_wait": "", "debug_port": None, "idle_until": 0, "search_now": False, "beat": 0.0, "kicked": None, "gen": 0})
_me = threading.local()   # the bot thread knows which start of the bot it belongs to


class _Stop(threading.Event):
    """A user's Stop. Each time the bot's own thread asks "was Stop pressed?" it also shows that it is alive (see the
    watchdog). A bot thread that was given up on (it hung and a new one was started) sees Stop for ever."""
    gen, seen = 0, 0.0

    def is_set(self):
        mine = getattr(_me, "gen", None)
        if mine is not None:
            if mine != self.gen:
                return True
            self.seen = time.time()
        return super().is_set()


stop_event = db.PerUser(_Stop)
continue_event = db.PerUser(threading.Event)   # you pressed "I am logged in" on the dashboard
LOGIN_WAIT_SEC = 600
_again = db.PerUser(set)   # jobs sent back to the queue once because their answers arrived while the form was being filled
# Each running bot is one Chrome window (about 1 GB of memory). More bots than the machine can carry make all of them
# fail, so the number that run at the same time is limited:  JOBBOT_MAX_BOTS=5 python app.py
try:
    MAX_BOTS = max(1, int(os.environ.get("JOBBOT_MAX_BOTS", "3")))
except ValueError:
    MAX_BOTS = 3


def running_bots():
    return [uid for uid, s in state.everyone().items() if s["running"]]


def status(msg):
    state["beat"] = time.time()
    if state["status"] != msg:
        state["status"] = msg
        db.log(msg)


def target_ok(target, portals):
    return target in ("all", "linkedin") or any(target == "portal:" + (p.get("name") or "") for p in portals)


def _marker(uid=None):
    """Each user's own note (in that user's data folder)."""
    uid = db.current_uid() if uid is None else uid
    return os.path.join(db.DATA, "resume.json") if uid is None else os.path.join(db.DATA, str(int(uid)), "resume.json")


def _remember(user_id, target):
    """Written while the bot runs, removed when YOU press Stop: so after a restart of the dashboard
    it is known that the bot was running, for whom and where."""
    try:
        with open(_marker(user_id), "w", encoding="utf-8") as f:
            json.dump({"user_id": user_id, "target": target, "pid": os.getpid()}, f)
    except Exception:
        pass


def _forget(own=False, uid=None):
    """own: only a note this process wrote - a bot that ends must not remove the note of another dashboard's bot."""
    try:
        if own:
            with open(_marker(uid), encoding="utf-8") as f:
                if json.load(f).get("pid") not in (None, os.getpid()):
                    return
        os.remove(_marker(uid))
    except (OSError, ValueError):
        pass


_only = None


def single_instance():
    """True if no other dashboard works on this data folder. Two of them would each run a bot on the same
    queue: the same job applied to twice. The lock is held until this process ends."""
    global _only
    if _only:
        return True
    try:
        os.makedirs(db.DATA, exist_ok=True)
        f = open(os.path.join(db.DATA, "dashboard.lock"), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        _only = f
        return True
    except OSError:
        return True   # the folder cannot be written at all: not a second dashboard


def resume():
    """Called once when the dashboard starts. Every bot that was running when the dashboard went down, and whose
    user switched on "start again by itself" in the Settings, starts again. Returns True if one did."""
    notes = [os.path.join(db.DATA, "resume.json")]            # the note of the version with one bot for all
    try:
        notes += [os.path.join(db.DATA, d, "resume.json") for d in sorted(os.listdir(db.DATA)) if d.isdigit()]
    except OSError:
        pass
    started = False
    for note in notes:
        if os.path.exists(note) and _resume_one(note):
            started = True
    return started


def _resume_one(note):
    try:
        with open(note, encoding="utf-8") as f:
            m = json.load(f)
        uid, target = int(m["user_id"]), str(m.get("target") or "all")
    except Exception:
        return False
    finally:
        # the note is used up by this start, whatever is decided: a note that stays would start a bot on
        # some later day that was not running then. A bot that does start writes a new one.
        try:
            os.remove(note)
        except OSError:
            pass
    u = db.get_user(user_id=uid)
    if not u or u.get("disabled"):
        return False
    db.use_user(uid)
    config.ensure_defaults()
    if not config.get("run").get("auto_resume") or not db.get_setting("setup_done"):
        return False
    if not target_ok(target, config.get("portals")):
        return False   # the portal it ran on is gone: better stopped than applying everywhere
    if not start(uid, target):
        return False
    db.log("the dashboard was restarted - the bot starts again by itself")
    return True


def start(user_id, target="all"):
    """Each user has one bot with its own browser window. False: that user's bot runs already, or the machine is full."""
    with db._lock:
        mine = state.of(user_id)
        if mine["running"] or len(running_bots()) >= MAX_BOTS:
            return False
        ev = stop_event.of(user_id)
        ev.clear()
        continue_event.of(user_id).clear()
        gen = mine["gen"] + 1
        ev.gen, ev.seen = gen, time.time()
        t = threading.Thread(target=_main, args=(user_id,), daemon=True)
        mine.update(running=True, thread=t, status="starting", user_id=user_id, linkedin_limit_day=None, easy_limit_day=None,
                    target=target, login_wait="", beat=time.time(), kicked=None, gen=gen)
    _remember(user_id, target)
    t.start()
    _watchdog()
    return True


# ---- watchdog: a bot that shows no sign of life is brought back, so it never sits there for hours ----
STALL_SEC = 15 * 60     # no step of the bot takes this long (the longest wait, for a code you type, is 10 minutes and reports)
GIVE_UP_SEC = 4 * 60    # after its browser was closed for it, the bot must be back within this time
_dog = None


def _kill_browser(uid):
    """Close the Chrome of that user's bot (only that one: it is found by the bot's own profile folder). Returns how many
    programs were ended."""
    try:
        import psutil
    except ImportError:
        return 0
    prof = os.path.normcase(os.path.abspath(os.path.join(db.DATA, str(int(uid)), "browser_profile")))
    n = 0
    for pr in psutil.process_iter(["cmdline"]):
        try:
            line = os.path.normcase(" ".join(pr.info["cmdline"] or []))
            if "--user-data-dir=" in line and prof in line:
                pr.kill()
                n += 1
        except Exception:
            pass
    return n


def watch_once(now=None):
    """One look of the watchdog at every running bot. Returns what it did, as [(uid, 'kicked'|'restarted'|'stopped')]."""
    now, did = time.time() if now is None else now, []
    for uid, s in state.everyone().items():
        if uid is None or not s["running"]:
            continue
        ev = stop_event.of(uid)
        idle = now - max(ev.seen, s.get("beat") or 0)
        db.use_user(uid)
        try:   # each user's own setting: after how many silent minutes (0 = the watchdog is off)
            limit = max(0.0, float(config.get("run").get("watchdog_minutes", STALL_SEC / 60))) * 60
        except Exception:
            limit = STALL_SEC
        if not limit or idle < limit:
            s["kicked"] = None
            continue
        if not s.get("kicked"):
            # stuck inside the browser (a page that never answers): closing that browser wakes the bot up, and it
            # opens a new one and goes on with the same job
            s["kicked"] = now
            n = _kill_browser(uid)
            db.log(f"The bot did nothing for {int(idle // 60)} minutes - its browser window was closed ({n} program(s)) so it "
                   "can start again by itself.", "warn")
            did.append((uid, "kicked"))
        elif now - s["kicked"] > GIVE_UP_SEC:
            # even that did not wake it: this run is given up, and a fresh one is started in its place
            target, wanted = s["target"], not ev.is_set()
            ev.gen += 1   # the stuck thread sees "Stop" from now on, should it ever wake up
            s.update(running=False, status="stopped", user_id=None, target="all", login_wait="", debug_port=None, kicked=None)
            viewer.close(uid)
            again = False
            try:
                again = wanted and bool(config.get("run").get("auto_resume")) and start(uid, target)
            except Exception:
                pass
            db.log("The bot was stuck and did not come back. " + ("A fresh run was started in its place." if again
                   else "It was stopped - press Start to run it again."), "error")
            did.append((uid, "restarted" if again else "stopped"))
    return did


def _watchdog():
    global _dog
    if _dog and _dog.is_alive():
        return

    def loop():
        while True:
            time.sleep(30)
            try:
                watch_once()
            except Exception:
                pass
    _dog = threading.Thread(target=loop, daemon=True, name="jobbot-watchdog")
    _dog.start()


def stop(uid=None):
    """Stops the bot of the user this thread works for, or of the user given (an admin switching an account off)."""
    uid = db.current_uid() if uid is None else uid
    _forget(uid=uid)   # you stopped it: it stays stopped after a restart
    stop_event.of(uid).set()
    state.of(uid)["status"] = "stopping (finishing current step)"


def _wait_login(page, portal):
    """A portal you chose to run on has a login page: open it and wait until YOU are logged in and say so
    on the dashboard. The bot types nothing on that page."""
    name = portal.get("name") or "portal"
    if not re.match(r"https?://", str(portal.get("login_url") or ""), re.I):
        db.log(f"{name}: the login page must be a web address starting with http - going on without it", "warn")
        return
    try:
        page.goto(portal["login_url"], wait_until="domcontentloaded", timeout=45000)
    except Exception as e:
        db.log(f"{name}: could not open the login page ({str(e)[:100]})", "warn")
    continue_event.clear()
    state["login_wait"] = name
    status(f"{name}: log in in the bot's browser window, then press \"I am logged in\" on the Dashboard "
           f"(waiting up to {LOGIN_WAIT_SEC // 60} min)")
    end = time.time() + LOGIN_WAIT_SEC
    while time.time() < end and not stop_event.is_set() and not continue_event.is_set():
        time.sleep(0.5)
    state["login_wait"] = ""
    if not continue_event.is_set() and not stop_event.is_set():
        db.log(f"{name}: nobody pressed \"I am logged in\" - going on without it", "warn")


def online():
    """Is there an internet connection at all? (asked only after a page did not load)"""
    for host in ("www.linkedin.com", "www.google.com", "1.1.1.1"):
        try:
            socket.create_connection((host, 443), timeout=6).close()
            return True
        except OSError:
            pass
    return False


def _wait_online():
    told = False
    while not stop_event.is_set() and not online():
        if not told:
            db.log("No internet connection - the bot waits until it is back; no job is marked as failed for this.", "warn")
            told = True
        status("no internet connection: waiting")
        _sleep(20)
    if told and not stop_event.is_set():
        db.log("The internet connection is back - going on.")


def _sleep(sec):
    end = time.time() + sec
    while time.time() < end and not stop_event.is_set():
        time.sleep(0.5)


def remote_view():
    """True on a server: the bot's window is shown inside the site (the "Browser" tab), because nobody sits in front
    of it. Switched on by the admin under "Users", or with JOBBOT_REMOTE_VIEW=1."""
    if os.environ.get("JOBBOT_REMOTE_VIEW") == "1":
        return True
    try:
        with open(os.path.join(db.DATA, "server.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("remote_view"))
    except (OSError, ValueError):
        return False


def _launch(p, run):
    kw = dict(user_data_dir=os.path.join(db.user_dir(), "browser_profile"), headless=bool(run.get("headless")),
              no_viewport=not run.get("headless"), args=["--start-maximized"])
    state["debug_port"] = None
    if remote_view():
        # this window can be looked at and used from the site: it listens on a port of this machine only
        port = viewer.free_port()
        w, h = viewer.SIZE
        kw.update(no_viewport=False, viewport={"width": w, "height": h},
                  args=[f"--window-size={w + 16},{h + 140}", f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1"])
        state["debug_port"] = port
    ch = run.get("browser_channel") or "chromium"
    # the browser keeps its own protection (sandbox) on: without it Chrome shows a warning bar "--no-sandbox" and is
    # less stable. Only as root in a container it cannot be on.
    safe = os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() != 0)
    for sandbox in ([True, False] if safe else [False]):
        opts = dict(kw, chromium_sandbox=sandbox)
        if ch != "chromium":
            try:
                return p.chromium.launch_persistent_context(channel=ch, **opts)
            except Exception as e:
                db.log(f"could not start '{ch}' ({str(e)[:100]}), using bundled Chromium", "warn")
        try:
            return p.chromium.launch_persistent_context(**opts)
        except Exception:
            if not sandbox:
                raise
            _kill_browser(state.get("user_id"))   # what the failed start left behind must not block the next one
    raise RuntimeError("the browser did not start")


def _host(url):
    return db.host(url)


def working_now(run, hour=None):
    """Setting "work_hours" ("9-18", "22-6"): is this an hour the bot may work in? Empty or unreadable = always."""
    m = re.match(r"\s*(\d{1,2})(?::00)?\s*(?:-|–|to|bis)\s*(\d{1,2})(?::00)?\s*$", str(run.get("work_hours") or ""))
    if not m:
        return True
    a, b = int(m.group(1)) % 24, int(m.group(2)) % 24
    hour = time.localtime().tm_hour if hour is None else hour
    return True if a == b else a <= hour < b if a < b else (hour >= a or hour < b)


def _after_apply(job, before, run):
    """After every application: the bot's own model trains on the result, and the Improvements list gets what the
    bot got better at through this job - or, honestly, that this one taught it nothing new."""
    old = {m["model"]: m for m in brain.stats()} if run.get("own_model", True) else {}
    if run.get("own_model", True):
        brain.learn_jobs()
        for m in brain.stats():
            o = old.get(m["model"], {"n": 0, "acc": 0, "ready": 0, "rounds": 0})
            if m["n"] == o["n"] and m["rounds"] == o["rounds"]:
                continue
            what = "which jobs go through by themselves" if m["model"] == "job" else "which button opens a form"
            line = f"own model ({what}): {o['n']} -> {m['n']} examples"
            if m["rounds"] != o["rounds"]:
                line += f", trained again, test {round((o['acc'] or 0) * 100)}% -> {round((m['acc'] or 0) * 100)}%"
                line += " - in use" if m["ready"] else " - not good enough yet, the fixed rules decide"
            else:
                line += ", one training step"
            db.improved(line, job["id"])
    if not db.q("SELECT 1 FROM improvements WHERE id>? AND job_id=?", (before, job["id"])):
        db.improved("nothing new: this one went the way the bot already knew", job["id"])


def _pick(rows, run):
    """Of the jobs that wait: links you added yourself and jobs sent back to the queue first, as they came. Then,
    with setting "own_model", the one the bot's own model gives the best chance to go through. No job is left out:
    the others follow."""
    try:
        if not run.get("own_model", True) or brain.score("job", brain.job_feats(dict(rows[0]))) is None:
            return rows[0]   # no model (yet): in the order the jobs came, as always
        first = [j for j in rows if j["source"] == "manual" or (j["note"] or "").strip()]
        return first[0] if first else brain.best_job(rows)
    except Exception:
        return rows[0]


def day_left(run):
    """(Easy Apply still possible today, company sites still possible today) - each has its own number per day."""
    ext = db.applied_today("linkedin_external")
    easy_ok = state["easy_limit_day"] != time.strftime("%Y-%m-%d") and db.applied_today("linkedin%") - ext < int(run.get("linkedin_daily_limit", 30))
    if run.get("limit_external", True) is False:
        return easy_ok, True
    return easy_ok, ext + db.applied_today("portal%") + db.applied_today("manual%") < int(run.get("external_daily_limit", 40))


def _next_job(run, target="all", search=None, count=False):
    """The job to work on now, or None. count=True: how many could be worked on today."""
    today = time.strftime("%Y-%m-%d")
    # "jobs of the last N hours / days": a job the search found longer ago than that was posted longer ago than that.
    # It waits (it is not thrown away) - except links you added yourself and jobs the bot already worked on.
    fresh, since = "", ()
    if search is not None:
        fresh = " AND (source='manual' OR IFNULL(note,'')<>'' OR created>=?)"
        since = (time.time() - discover.hours_of(search) * 3600,)
        only = config.chosen_countries(search)
        if only:    # jobs of the other countries wait; links you added yourself have no country and always go
            fresh += f" AND (source='manual' OR fold(IFNULL(location,'')) IN ({','.join('?' * len(only))}))"
            since += tuple(c.casefold() for c in only)
    # a run on one target only takes jobs of that target; choosing LinkedIn as the target switches it on for this run
    li_on = run.get("linkedin_enabled") if target == "all" else target == "linkedin"
    easy_ok, ext_ok = day_left(run)
    total = 0
    if li_on and state["linkedin_limit_day"] != today and not rests(run) and (easy_ok or ext_ok and run.get("linkedin_external")):
        # LinkedIn's own daily limit is for Easy Apply only: a job on the company's own site goes on after it.
        # (badge: what LinkedIn's list said about the job; not known = it is looked at once, see linkedin.NotToday)
        kind = "" if easy_ok and ext_ok else " AND source<>'linkedin_external' AND IFNULL(badge,'')<>'none'" if easy_ok \
            else " AND (source='linkedin_external' OR IFNULL(badge,'')<>'easy')"
        if count:
            total += db.q("SELECT COUNT(*) n FROM jobs WHERE status='new' AND source LIKE 'linkedin%'" + kind + fresh, since)[0]["n"]
        r = None if count else db.q("SELECT * FROM jobs WHERE status='new' AND source LIKE 'linkedin%'" + kind + fresh + " ORDER BY id LIMIT 300", since)
        if r:
            return _pick(r, run)
    if ext_ok and target == "all":
        if count:
            total += db.q("SELECT COUNT(*) n FROM jobs WHERE status='new' AND source NOT LIKE 'linkedin%'" + fresh, since)[0]["n"]
        r = None if count else db.q("SELECT * FROM jobs WHERE status='new' AND source NOT LIKE 'linkedin%'" + fresh + " ORDER BY id LIMIT 300", since)
        if r:
            return _pick(r, run)
    if ext_ok and target.startswith("portal:"):
        if count:
            total += db.q("SELECT COUNT(*) n FROM jobs WHERE status='new' AND source=?" + fresh, (target,) + since)[0]["n"]
        r = None if count else db.q("SELECT * FROM jobs WHERE status='new' AND source=?" + fresh + " ORDER BY id LIMIT 300", (target,) + since)
        if r:
            return _pick(r, run)
    return total if count else None


def queue_max(run):
    try:
        return max(0, int(run.get("queue_max", 50)))
    except (TypeError, ValueError):
        return 50


def _apply_one(page, job, run):
    profile, skills = config.get("profile"), config.get("skills")
    label = f"#{job['id']} {job.get('title') or job['url']}"[:110]
    status(f"applying: {label}")
    profile = config.cv_for(job, profile)   # a country with a CV of its own (Profile tab)
    if profile.get("_cv_country"):
        db.log(f"CV for {profile['_cv_country']}: {os.path.basename(profile['cv_path'])}")
    if str(job.get("note") or "") in ("set by you", "approved by you", "re-queued"):
        _tries.pop(job["id"], None)   # a job YOU sent back starts counting its tries again
    again = job["id"] in _again   # this very job was sent back last time, see below
    _again.discard(job["id"])
    try:
        hit = tailor.blocked(job.get("company"), job["url"], run)
        if hit:
            raise tailor.NotForYou(f"'{hit}' is on your list of companies not to apply to")
        twin = db.same_job(job) if run.get("one_per_company", True) and job["source"] != "manual" else None
        if twin:
            e = tailor.NotForYou(f"the same job at this company was applied to already (job #{twin}) - one application per job")
            e.unopened = True
            raise e
        # the same job under a second link, and the first one is open for you already: not the same page once more -
        # unless you sent this one back yourself, or its questions are answered now
        if run.get("one_per_company", True) and job["source"] != "manual" and not (job.get("note") or "").strip():
            twin = db.same_job(job, left=True)
            if twin:
                e = tailor.NotForYou(f"the same job at this company is with you already (job #{twin}) - its page is not opened a second time")
                e.unopened = True
                raise e
        mod = linkedin if job["source"].startswith("linkedin") else ats
        if mod is linkedin:
            easy_ok, ext_ok = day_left(run)
            run = dict(run, _easy_full=not easy_ok, _ext_full=not ext_ok)
        result, note = mod.apply(page, job, profile, skills, run, status)
        db.set_job(job["id"], status=result, note=note)
        if result == "applied" and not db.q("SELECT site FROM jobs WHERE id=?", (job["id"],))[0]["site"]:
            # where it went, for the "applied on which day, where" list
            db.set_job(job["id"], site=db.site_of({"note": note, "url": job["url"]}))
        db.log(f"{result.upper()}: {label} {('- ' + note) if note else ''}")
    except tailor.NeedsReview as e:
        db.set_job(job["id"], status="review", note=str(e))
        db.log(f"YOUR YES OR NO: {label} - {e}")
        return "review"
    except tailor.NotForYou as e:
        db.set_job(job["id"], status="skipped", note=str(e))
        db.log(f"SKIPPED: {label} - {e}")
        if getattr(e, "unopened", False):
            return "twin"
    except forms.SiteClosed as e:
        # the same site stopped the bot a short time ago: on your list with its link, but no further tab with the same login
        db.set_job(job["id"], status="needs_you", note=e.args[0])
        db.log(f"NOT OPENED: {label} - its site stopped the bot at job #{e.args[1]} already, no second tab: {e.args[0]}", "warn")
        return "closed"
    except forms.NeedAnswers as e:
        gone = db.cancelled(e.qids)
        if gone:   # you do not want to be asked this: the form is filled as far as it goes and stays open for you
            note = f"{db.Q_CANCELLED} (\"{gone[0][:100]}\"), so that field is empty - the rest of this page is filled in: finish it in the open tab"
            db.set_job(job["id"], status="needs_you", note=note)
            db.drop_unasked([job["id"]])
            db.log(f"NEEDS YOU: {label} - {note}", "warn")
            return "needs_you"
        marks = ",".join("?" * len(e.qids))
        still = db.q(f"SELECT COUNT(*) n FROM questions WHERE id IN ({marks}) AND (answer IS NULL OR answer='')", tuple(e.qids))[0]["n"] if e.qids else 0
        if not still and not again:
            # Every question it stopped for has an answer by now: you answered while the form was being filled.
            # So the job goes straight back into the queue - once.
            _again.add(job["id"])
            db.set_job(job["id"], status="new", note="answers received - retrying")
            db.log(f"ANSWERED MEANWHILE: {label} - back in the queue")
            return None
        if not still:
            # the second time in a row: waiting would never end, retrying would never stop
            db.set_job(job["id"], status="needs_you", note="the form keeps asking a question that already has an answer - finish this one yourself")
            db.log(f"NEEDS YOU: {label} - the form keeps asking a question that already has an answer", "warn")
            return "needs_you"
        db.set_job(job["id"], status="needs_answer", note=f"{still} question(s) waiting in the Questions tab")
        db.log(f"QUESTION: {label} - answer in the Questions tab, then it is retried automatically")
        notify.event(run, f"{still} question(s) wait for your answer: {label}")
    except forms.NeedsYou as e:
        n, tries = _tries.get(job["id"], 0) + 1, real_tries(run)
        if n < tries and not stop_event.is_set() and may_try_again(str(e)):
            _tries[job["id"]] = n
            db.set_job(job["id"], status="new", note=f"try {n} of {tries} did not work ({str(e)[:160]}) - it is tried again")
            db.log(f"TRYING AGAIN: {label} - try {n} of {tries}: {str(e)[:160]}", "warn")
            return "again"
        db.set_job(job["id"], status="needs_you", note=str(e))
        db.log(f"NEEDS YOU: {label} - {e}", "warn")
        notify.event(run, f"Needs you: {label} - {e}")
        return "needs_you"
    except linkedin.Warned as e:
        warned(e, run)
        return "later"
    except linkedin.NotToday:
        db.log(f"LATER: {label} - today's number for this kind of job is used up, it stays in the queue")
        return "later"
    except linkedin.DailyLimit as e:
        if e.everything:
            state["linkedin_limit_day"] = time.strftime("%Y-%m-%d")
        else:
            state["easy_limit_day"] = time.strftime("%Y-%m-%d")
            db.x("UPDATE jobs SET badge='easy' WHERE id=?", (job["id"],))
            db.log("LinkedIn's daily limit for Easy Apply is reached - no more Easy Apply today; jobs on the company's own site go on", "warn")
    except Exception as e:
        text = str(e)
        n = _tries.get(job["id"], 0) + 1
        _tries[job["id"]] = n
        tries = real_tries(run)
        if "has been closed" in text and n < tries and not stop_event.is_set():
            # the browser window went away in the middle of this job: the job is not at fault, it is done again
            db.set_job(job["id"], status="new", note="the browser window closed while this job was being worked on - it is tried again")
            raise
        if re.search(NET_RX, text) and n < tries:
            # the page did not load (connection dropped, site slow): not a failed application - it is tried again
            db.set_job(job["id"], status="new", note=f"the page did not load (try {n} of {tries}) - it is tried again")
            db.log(f"PAGE DID NOT LOAD: {label} - trying again later ({n} of {tries})", "warn")
            return "retry"
        db.set_job(job["id"], status="failed", note=plain_error(text))
        db.log(f"FAILED: {label} - {plain_error(text)[:200]}", "error")
        db.log(traceback.format_exc()[-800:], "debug")


# ---- LinkedIn warns: the bot takes it seriously. Kept in the database, so that a new start does not forget it ----
SLOW_PAUSE = (25, 70)     # seconds between two jobs, and between two searches, after LinkedIn said it was too much
REST_MIN = 20             # minutes without LinkedIn after the first "too many"


def guard():
    """{"until": no LinkedIn before, "slow_until": slowly before, "why": what LinkedIn showed}"""
    g = db.get_setting("linkedin_guard_state") or {}
    return {"until": float(g.get("until") or 0), "slow_until": float(g.get("slow_until") or 0), "why": g.get("why") or "", "at": float(g.get("at") or 0)}


def warned(e, run):
    """What to do about linkedin.Warned. The job or search it happened on is not at fault and stays as it was."""
    now, g = time.time(), guard()
    if e.level == "login":
        state["li_lost"] = True
        db.log("LinkedIn logged the bot out - log in again in the bot's browser window. The jobs stay in the queue", "warn")
        return
    again = e.level == "slow" and now < g["slow_until"]     # it said so today already
    stop = e.level == "stop" or again
    tomorrow = time.mktime(time.localtime(now)[:2] + (time.localtime(now).tm_mday + 1, 0, 5, 0, 0, 0, -1))
    until = max(tomorrow, now + 12 * 3600) if stop else now + REST_MIN * 60
    db.set_setting("linkedin_guard_state", {"until": until, "slow_until": until + 24 * 3600 if stop else now + 24 * 3600, "why": str(e)[:300], "at": now})
    when = time.strftime("%d.%m. %H:%M", time.localtime(until))
    db.log(f"LINKEDIN WARNING: {e} - the bot leaves LinkedIn alone until {when}, then goes on slowly. The jobs stay in the queue", "error")
    notify.event(run, f"LinkedIn warning: {e}. The bot leaves LinkedIn alone until {when}")


def guard_clear():
    """You looked at LinkedIn yourself and say it is fine: go on - slowly for the rest of the day."""
    g = guard()
    db.set_setting("linkedin_guard_state", {"until": 0, "slow_until": max(g["slow_until"], time.time() + 24 * 3600) if g["until"] else g["slow_until"], "why": g["why"], "at": g["at"]})


def rests(run):
    return run.get("linkedin_guard", True) is not False and time.time() < guard()["until"]


def slowly(run):
    return run.get("linkedin_guard", True) is not False and time.time() < guard()["slow_until"]


def pause_after(result, status_now, source, run):
    """Seconds before the next job. The long pause (settings) follows an Easy Apply that was sent; where nothing went out, or it
    went to a company's own site (each time another one), it is the pause between two searches."""
    low = int(run.get("delay_min_sec", 25))
    if source.startswith("linkedin") and slowly(run):
        return random.randint(max(low, SLOW_PAUSE[0]), max(low, SLOW_PAUSE[1], int(run.get("delay_max_sec", 70))))
    if result in ("twin", "closed"):
        return 1      # no page was opened at all
    if result == "review" or status_now == "skipped":
        return random.randint(5, 10)
    if status_now in ("needs_you", "needs_answer", "failed", "new") or source == "linkedin_external":
        a = max(5, int(run.get("search_pause_min_sec", 8)))
        a = min(a, max(5, low))
        return random.randint(a, max(a, int(run.get("search_pause_max_sec", 20))))
    return random.randint(low, max(low, int(run.get("delay_max_sec", 70))))


NET_RX = r"net::ERR_|Timeout \d+ms exceeded|NS_ERROR_|ERR_CONNECTION|ERR_NAME_NOT_RESOLVED"
_tries = db.PerUser(dict)   # how often a job was started again because of the connection or the browser, in this run


# the bot got stuck before anything was sent, and a fresh start can go better
STUCK_RX = re.compile(r"^(Easy Apply window did not open|stuck on an Easy Apply step|no Next/Submit button|too many Easy Apply steps|LinkedIn rejected an answer|"
                      r"LinkedIn's Apply button did not open|could not (set|choose|read)\b|the list of |no submit button found|submit button is disabled|"
                      r"no application form or Apply button found|could not find the application form|form has too many steps|form was not accepted: )", re.I)
# never again by itself: it may have been sent already (the company would get it twice), or only you can go on
NOT_AGAIN_RX = re.compile(r"send was clicked|submit clicked|no confirmation|did not confirm|captcha|robot|security code|password|log ?in\b|account|by e-mail|"
                          r"already applied|no longer|closed|expired|too many (requests|attempts)|limit", re.I)


def may_try_again(reason):
    return bool(STUCK_RX.search(reason)) and not NOT_AGAIN_RX.search(reason)


def real_tries(run):
    try:
        return max(1, min(5, int(run.get("page_retries", 2))))
    except (TypeError, ValueError):
        return 2


def plain_error(text):
    """What went wrong, in words - not the browser's technical report with its call log."""
    text = str(text)
    first = text.split("\nCall log:")[0].split("\n")[0].strip()
    if re.search(r"ERR_INTERNET_DISCONNECTED|ERR_NAME_NOT_RESOLVED|ERR_NETWORK_CHANGED|ERR_ADDRESS_UNREACHABLE", text):
        return "no internet connection when the page was opened (tried several times) - press retry"
    if re.search(r"net::ERR_|NS_ERROR_", text):
        return "the site did not answer (tried several times) - press retry: " + first[:120]
    if re.search(r"Timeout \d+ms exceeded", text):
        return "the site was too slow to load (tried several times) - press retry"
    if "has been closed" in text:
        return "the bot's browser window was closed while it worked on this job - press retry"
    return first[:300]


DASHBOARD = "http://127.0.0.1:5005/"
_pinned = db.PerUser(list)   # tabs of the bot's window that are yours: the dashboard, when you asked for it there


def _open_dashboard(ctx, run):
    """Setting "dashboard_in_bot_window": the dashboard as a tab of the bot's own window, so one window is enough.
    (The bot cannot work inside your everyday browser - Chrome does not let any program drive that profile.)"""
    _pinned[:] = []
    if not run.get("dashboard_in_bot_window") or run.get("headless"):
        return
    try:
        tab = ctx.new_page()
        tab.goto(DASHBOARD, wait_until="domcontentloaded", timeout=15000)
        _pinned.append(tab)
        db.log("the dashboard is open as a tab of the bot's window (log in there once; it is remembered)")
    except Exception as e:
        db.log(f"could not open the dashboard in the bot's window ({str(e)[:100]})", "warn")


def _tidy(ctx, page, parked, run):
    """One working tab, plus the tabs left open for you where the bot got stuck. Returns the working tab."""
    keep = max(0, int(run.get("stuck_tabs_max", 8))) if run.get("stuck_keep_tab") else 0
    parked[:] = [t for t in parked if not t.is_closed()]
    while len(parked) > keep:  # too many: the oldest one goes
        try:
            parked.pop(0).close()
        except Exception:
            pass
    _pinned[:] = [t for t in _pinned if not t.is_closed()]
    if page is None or page.is_closed() or page in parked or page in _pinned:
        page = ctx.new_page()
    for extra in ctx.pages:
        if extra is not page and extra not in parked and extra not in _pinned:
            try:
                extra.close()
            except Exception:
                pass
    return page


def _park(ctx, page, parked):
    """The bot is stuck on this job: leave the page where it stopped open for you. Returns it."""
    opened = [t for t in ctx.pages if t is not page and t not in parked and t not in _pinned and not t.is_closed()]
    tab = opened[-1] if opened else page  # the form may have opened in a tab of its own
    parked.append(tab)
    return tab


def _keep_filled(ctx, page, parked, job):
    """The bot could not finish this job: keep the address of the form and what it had filled in, so that you can finish
    it in your own browser (Jobs: "Finish it myself") without looking every answer up again."""
    opened = [t for t in ctx.pages if t is not page and t not in parked and t not in _pinned and not t.is_closed()]
    tab = opened[-1] if opened else page
    if not re.match(r"https?://", tab.url or ""):
        return
    db.x("INSERT OR REPLACE INTO filled(job_id,url,fields,ts) VALUES(?,?,?,?)",
         (job["id"], tab.url, json.dumps(forms.snapshot(tab), ensure_ascii=False), time.time()))


def _park_job(ctx, page, parked, job):
    """Leave the page open for you, and watch what you do there (setting "learn_from_me")."""
    tab = _park(ctx, page, parked)
    if config.get("run").get("learn_from_me", True):
        _watch_tab(tab, job)
    return tab


# ---- learning from you: in a tab the bot left open because it was stuck, it notes which button you press and
# what you type, and does the same by itself next time. Never a password, a code, a card number or a file.
LEARN_JS = r"""
(() => {
  if (window.__jbLearn) return; window.__jbLearn = 1;
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const txt = e => clean(e && (e.innerText || e.value || e.getAttribute('aria-label')));
  const tell = o => { try { if (window.jbTell) window.jbTell(JSON.stringify(o)); } catch (e) {} };
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const form = () => [...document.querySelectorAll('input[type=email]')].some(shown) ||
    (document.querySelector('input[type=file]') && [...document.querySelectorAll('input:not([type=hidden]), textarea, select')].filter(shown).length >= 3);
  document.addEventListener('click', ev => {
    if (!ev.isTrusted || !ev.target.closest) return;
    const e = ev.target.closest('button, a, [role=button], input[type=submit], input[type=button]');
    if (!e) return;
    const t = txt(e).replace(/[\s!.›»→>]+$/, '').replace(/^[\s›»→>]+/, '');
    if (t && t.length <= 60) tell({ t: 'click', text: t, form: !!form(), host: location.hostname.replace(/^www\./, '') });
  }, true);
  const SECRET = /pass|pwd|kennwort|zugang|credential|\bpw\b|otp|code|digit|ziffer|verif|\btan\b|captcha|card|iban|cvv|cvc|ssn|token|secret|pin\b/i;
  const wasPw = new WeakSet();   // a password box stays one when "show password" turns it into a text box
  document.addEventListener('focusin', ev => { const e = ev.target; if (e && e.tagName === 'INPUT' && (e.type || '').toLowerCase() === 'password') wasPw.add(e); }, true);
  const label = e => { let t = '';
    if (e.id) t = txt(document.querySelector('label[for="' + CSS.escape(e.id) + '"]'));
    if (!t) t = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => txt(document.getElementById(i))).filter(Boolean).join(' ');
    if (!t) t = clean(e.getAttribute('aria-label')) || (e.type !== 'radio' && txt(e.closest('label'))) || '';
    return t; };
  const group = e => { const g = e.closest('fieldset, [role=radiogroup], [role=group]');
    return g ? (txt(g.querySelector('legend')) || clean(g.getAttribute('aria-label')) ||
      (g.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => txt(document.getElementById(i))).filter(Boolean).join(' ')) : ''; };
  document.addEventListener('change', ev => {
    const e = ev.target;
    if (!ev.isTrusted || !e || !/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)) return;
    const type = (e.type || '').toLowerCase();
    if (/^(password|file|hidden|checkbox|email|tel|submit|button)$/.test(type)) return;
    if (wasPw.has(e) || SECRET.test([e.name, e.id, e.autocomplete, e.placeholder, e.getAttribute('aria-label') || ''].join(' '))) return;
    if (e.tagName === 'INPUT' && ((e.inputMode || '') === 'numeric' || e.maxLength === 1) && e.maxLength > 0 && e.maxLength <= 8) return;   // a one-time code
    let q, a, kind = 'text', options = [];
    if (type === 'radio') { if (!e.checked) return; q = group(e); a = txt(document.querySelector('label[for="' + CSS.escape(e.id || '-') + '"]')) || txt(e.closest('label')) || e.value; kind = 'radio';
      options = [...document.getElementsByName(e.name)].map(r => txt(document.querySelector('label[for="' + CSS.escape(r.id || '-') + '"]')) || txt(r.closest('label')) || r.value); }
    else if (e.tagName === 'SELECT') { q = label(e) || group(e); const o = e.selectedOptions[0]; a = o ? clean(o.text) : ''; if (!o || !o.value) return; kind = 'select';
      options = [...e.options].filter(x => x.value).map(x => clean(x.text)); }
    else { q = label(e) || clean(e.placeholder); a = clean(e.value); }
    if (!q || q.length < 3 || q.length > 400 || !a || a.length > 600 || SECRET.test(q)) return;
    tell({ t: 'typed', q: q, a: a, kind: kind, options: options.slice(0, 40) });
  }, true);
})();
"""
_watch = db.PerUser(dict)   # tab left open for you -> what you did there


def _heard(source, data):
    """A page tells what you did in it. Only the tabs left open for you count; nothing is done here but noting it."""
    try:
        w = _watch.get(source["page"])
        d = json.loads(data)
        if w is None or not isinstance(d, dict):
            return
        if d.get("t") == "click":
            w["clicks"].append((str(d.get("text") or "")[:60], bool(d.get("form")), str(d.get("host") or "")[:120]))
            del w["clicks"][:-30]
        elif d.get("t") == "typed":
            w["typed"][str(d.get("q"))[:400]] = (str(d.get("a"))[:600], d.get("kind") or "text", list(d.get("options") or [])[:40])
    except Exception:
        pass


def keep_answer(text, answer, kind="text", options=None):
    """An answer you typed into a form yourself. Kept when the bot would not have known it: in the profile when it
    belongs there and is missing, else with your answers. An answer you saved before is never changed. Returns
    what was done ('profile', 'answer') or None."""
    text, answer = (text or "").strip(), (answer or "").strip()
    if len(text) < 3 or not answer:
        return None
    key = answers.profile_key(text)
    if key:
        p = config.get("profile")
        if not str(p.get(key) or "").strip():
            p[key] = answer
            db.set_setting("profile", p)
            return "profile"
        return None
    field = {"kind": kind, "label": text, "options": [{"label": o, "value": o} for o in options or []]}
    try:
        if answers.decide(field, config.get("profile"), config.get("skills")) is not None:
            return None   # the bot knows this one already
    except Exception:
        return None
    qid = db.ask(text, kind, options or [], None)
    if db.q("SELECT 1 FROM questions WHERE id=? AND answer IS NOT NULL AND answer<>''", (qid,)):
        return None
    db.answer_question(qid, answer)   # jobs that waited for exactly this answer go back into the queue
    return "answer"


def _watch_tab(tab, job):
    try:
        had = ats.has_form(forms.extract(tab))
    except Exception:
        had = False
    try:
        body = re.sub(r"\s+", " ", tab.evaluate("() => document.body.innerText.slice(0, 20000)") or "").lower()
    except Exception:
        body = ""
    _watch[tab] = {"job": job["id"], "form": had, "clicks": [], "typed": {}, "done": ats.is_success(tab), "opened": False, "body": body}


def learn_from_tabs(run):
    """Once a round: what you did in the tabs left open for you becomes something the bot can do itself."""
    for tab, w in list(_watch.items()):
        closed = tab.is_closed()
        try:
            for text, (answer, kind, options) in list(w["typed"].items()):
                del w["typed"][text]
                how = keep_answer(text, answer, kind, options) if run.get("learn_from_me", True) else None
                if how:
                    db.improved(f"learned from you: \"{text[:120]}\" = {answer[:60]} - filled in by the bot from now on", w["job"])
                    db.log(f"LEARNED from you: \"{text[:80]}\" = {answer[:60]} (kept {'in your profile' if how == 'profile' else 'with your answers'} - "
                           "the bot fills it in itself from now on)")
            if closed or not run.get("learn_from_me", True):
                continue
            first = [c for c in w["clicks"] if not c[1]]   # pressed while no form was on the page
            if first and not w["form"] and not w["opened"] and ats.has_form(forms.extract(tab)):
                w["opened"] = True
                text, _, site = first[-1]
                if run.get("own_model", True):
                    brain.learn("button", site + "|" + text.lower(), brain.button_feats(text), 1)
                # kept for you only (share=False): a button you pressed can carry your name ("Continue as ...")
                if site and "linkedin." not in site and db.remember(site, "open", text, share=False):
                    db.log(f"LEARNED from you: on {site} the form opens with \"{text}\" - the bot presses it itself from now on")
                    db.improved(f"learned from you: on {site} the form opens with \"{text}\" - pressed by the bot from now on", w["job"])
                    n = db.retry_site(site, skip={v["job"] for v in _watch.values()})   # not the ones you are busy with
                    if n:
                        db.log(f"{n} earlier job(s) on {site} wait for you because no form was found - the bot can open it now: \"Try again\" on the Dashboard")
            if not w["done"] and db.q("SELECT 1 FROM jobs WHERE id=? AND status='applied'", (w["job"],)):
                # you pressed "I applied" for the job of this tab. If you sent it here and the form is gone, the page now
                # shows this site's own words for "sent": the bot did not know them - it does now
                w["done"] = True
                # only when you pressed something ON THE FORM in this tab, the form is gone now, and the words were not on the
                # page when the tab was left for you (else it is the page's usual headline, not a confirmation)
                if any(c[1] for c in w["clicks"]) and not ats.has_form(forms.extract(tab)) and not tab.locator("input[type=password]").count():
                    said, site = (tab.evaluate(ats.HEADLINE_JS) or "").strip(), db.host(tab.url)
                    fresh = re.sub(r"\s+", " ", said).lower() not in (w.get("body") or "")
                    if len(said) >= 12 and fresh and "linkedin." not in site and db.remember(site, "success", said):
                        db.log(f"LEARNED from you: on {site} the page says \"{said[:80]}\" when an application went out - the bot knows it from now on")
                        db.improved(f"learned from you: on {site} \"{said[:100]}\" means the application went out - recognised by the bot from now on", w["job"])
            # marked as applied by the bot only when you pressed something on the application form in this tab, the form is
            # gone and the site confirms - "Thank you for registering" after a sign-up is no application
            if (any(c[1] for c in w["clicks"]) and not w["done"] and ats.is_success(tab) and not ats.has_form(forms.extract(tab))
                    and not tab.locator("input[type=password]").count()):
                w["done"] = True
                if db.q("SELECT 1 FROM jobs WHERE id=? AND status='needs_you'", (w["job"],)):
                    db.set_job(w["job"], status="applied", note="you finished it in the open tab - the bot saw the site confirm it")
                    db.log(f"job #{w['job']}: you sent it yourself in the open tab - marked as applied")
        except Exception:
            pass
        finally:
            if closed:
                _watch.pop(tab, None)


REOPEN_TIMES = 3   # in one run
OFFLINE_TIMES = 20  # pages that did not load one after the other, although the connection is there, before the bot gives up
forms.stop_check = lambda: stop_event.is_set()   # the Stop of the user whose bot is asking
forms.code_from_mail = lambda site, since: mailbox.find_code(config.get("run"), site, since)   # only with "read_mail" on


def search_pause(run):
    """(min, max) seconds between two LinkedIn searches, from the settings; never negative, max never under min."""
    def num(key, default):
        try:
            return max(0, min(600, int(run.get(key, default))))
        except (TypeError, ValueError):
            return default
    lo = num("search_pause_min_sec", 8)
    return lo, max(lo, num("search_pause_max_sec", 20))


def search_pages(run):
    """Setting "search_pages": how many pages of each LinkedIn search are read."""
    try:
        return max(1, min(10, int(run.get("search_pages", 5))))
    except (TypeError, ValueError):
        return 5


def _session(p):
    """One browser window, from opening it until Stop. Raises when the window goes away."""
    run = config.get("run")
    ctx = _launch(p, run)
    try:
        try:
            ctx.add_init_script(linkedin.HIDE_NOTE_JS)   # LinkedIn's "AI-powered job search" note is kept off the screen
        except Exception:
            pass
        _watch.clear()
        try:   # tabs left open for you tell the bot what you did in them: see learn_from_tabs
            ctx.expose_binding("jbTell", _heard)
            ctx.add_init_script(LEARN_JS)
        except Exception:
            pass
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        _open_dashboard(ctx, run)
        last_discover, li_ready, parked, logged_in, places, left = 0, False, [], set(), None, {}
        rounds, kind = 0, None     # finished rounds of searching with this choice; the choice: how old the jobs may be, remote only
        if state["target"] != "all":
            db.log(f"this run works on one target only: {state['target'].replace('portal:', '')}")
        while not stop_event.is_set():
            target = state["target"]  # read every round: a portal renamed in the settings keeps its run
            run, search = config.get("run"), config.get("search")
            only = config.chosen_countries(search)
            if only:
                search = dict(search, countries=only)
            if only != places:      # the choice next to Start: also while the bot runs, and the new ones are searched without waiting
                if places is not None or only:
                    db.log("countries: " + (", ".join(only) + " only - jobs of other countries stay in the queue" if only else "all"))
                if places is not None:
                    last_discover, left, rounds = 0, {}, 0
                places = only
            now_kind = (discover.hours_of(search), bool(search.get("remote_only")))
            if now_kind != kind or state["search_now"]:     # another choice while the bot runs, or "Search now": not in an hour, now
                if kind is not None:
                    last_discover, left, rounds = 0, {}, 0
                kind, state["search_now"] = now_kind, False
            learn_from_tabs(run)   # before tabs are closed: what you did in them
            if run.get("own_model", True):
                try:
                    brain.learn_jobs()   # the bot's own model trains on everything that happened, every round
                except Exception:
                    pass
            page = _tidy(ctx, page, parked, run)
            notify.tick(run)
            mailbox.tick(run)
            if not working_now(run):
                status(f"outside the hours you set ({run.get('work_hours')}): waiting")
                _sleep(60)
                continue
            portals = config.get("portals")
            if target == "all":
                use_li, use_portals = run.get("linkedin_enabled"), portals
            else:  # the target you chose runs even if it is switched off for the normal run
                use_li = target == "linkedin"
                use_portals = [dict(p_, enabled=True) for p_ in portals if "portal:" + (p_.get("name") or "") == target]

            if state["li_lost"]:
                state["li_lost"] = li_ready = False
            if rests(run):
                use_li = False
            # jobs that already wait are applied to first, the search for new ones comes when none of them is left (for today)
            first_apply = (last_discover == 0 or run.get("queue_first", True) is not False) and bool(_next_job(run, target, search))
            if first_apply and "first" not in logged_in:
                logged_in.add("first")
                db.log("jobs are already waiting in the queue: applying to them first, the search for new jobs comes after that")
            if not first_apply and time.time() - last_discover > int(run.get("discover_every_minutes", 120)) * 60:
                found = 0
                queue = discover.Queue(lambda: _next_job(run, target, search, count=True), queue_max(run), left, no_easy=not day_left(run)[0])
                # the first round reads the lists deep, the rounds after it only look for what is new
                search = dict(search, _queue=queue, _pages=search_pages(run) if not rounds else min(2, search_pages(run)))
                state["idle_until"] = 0
                try:
                    if use_li and left.get("linkedin") != "done":
                        li_ready = linkedin.ensure_login(page, status, stop_event)
                        if li_ready:
                            linkedin.SEARCH_PAUSE = SLOW_PAUSE if slowly(run) else search_pause(run)
                            linkedin.GUARD["on"] = run.get("linkedin_guard", True) is not False
                            found += linkedin.discover(page, search, status, stop_event,
                                                       easy_only=not run.get("linkedin_external"))
                        else:
                            db.log("LinkedIn: not logged in - skipping LinkedIn this round", "warn")
                    if use_li and not queue.stopped and not stop_event.is_set():
                        left["linkedin"] = "done"    # the whole LinkedIn round is through; what is left are the portals
                    if target != "all" and not queue.stopped:
                        for p_ in use_portals:  # the portal you picked: log in there first, once per run
                            if p_.get("login_url") and p_["login_url"] not in logged_in and not stop_event.is_set():
                                _wait_login(page, p_)
                                logged_in.add(p_["login_url"])
                    if not queue.stopped:
                        found += discover.run(page, use_portals, search, status, stop_event)
                except linkedin.Warned as e:
                    warned(e, run)
                except Exception as e:
                    if "has been closed" in str(e):
                        raise
                    db.log(f"discovery error: {plain_error(e)[:200]}", "error")
                    if re.search(NET_RX, str(e)):
                        _wait_online()
                if queue.stopped:
                    last_discover = 0      # enough for now: when these are done, the search goes on where it stopped
                    db.log(f"{queue_max(run)} jobs wait now (setting \"Jobs in the queue at most\"): applying to them first, then the search goes on where it stopped")
                else:
                    last_discover = time.time()
                    rounds += 1
                    left.clear()
                # a portal was renamed while it was being searched: the jobs found under its old name follow it
                for old, new in config.renamed_portals(portals, config.get("portals")).items():
                    db.x("UPDATE jobs SET source=? WHERE source=?", ("portal:" + new, "portal:" + old))
                db.log(f"discovery finished: {found} new job(s)")
                continue

            if run.get("auto_answer"):
                forms.answer_open(run, config.get("profile"), config.get("skills"))
            n = db.requeue_answered()  # every question of a waiting job is answered -> back in the queue
            if n:
                db.log(f"{n} job(s) have all their answers now - back in the queue")
            job = _next_job(run, target, search)
            if job and job["source"].startswith("linkedin") and not li_ready:
                li_ready = linkedin.ensure_login(page, status, stop_event)
                if not li_ready:
                    state["linkedin_limit_day"] = time.strftime("%Y-%m-%d")
                    continue
            if not job:
                status("LinkedIn warned: the bot leaves it alone until " + time.strftime("%d.%m. %H:%M", time.localtime(guard()["until"])) + ", the jobs stay in the queue"
                       if rests(run) else "idle: no new jobs - all that were found are done. The bot is not stopped: next search at "
                       + time.strftime("%H:%M", time.localtime(last_discover + int(run.get("discover_every_minutes", 120)) * 60)))
                state["idle_until"] = 0 if rests(run) else last_discover + int(run.get("discover_every_minutes", 120)) * 60
                _sleep(30)
                continue
            db.working_on["job"], state["idle_until"] = job["id"], 0
            before = db.q("SELECT MAX(id) m FROM improvements")[0]["m"] or 0
            if run.get("own_model", True):
                try:
                    brain.expect("job", job["id"], brain.job_feats(dict(job), brain.site_map()))   # written down, checked afterwards
                except Exception:
                    pass
            result = _apply_one(page, job, run)
            try:
                _after_apply(job, before, run)
            except Exception:
                pass
            db.working_on["job"] = None
            if result == "retry":
                _wait_online()
                _sleep(30)
                continue
            if result == "needs_you":
                try:
                    _keep_filled(ctx, page, parked, job)
                except Exception:
                    pass
            if result == "needs_you" and run.get("stuck_keep_tab"):
                try:
                    _park_job(ctx, page, parked, job)
                    db.log(f"left the page of job #{job['id']} open in a tab for you - going on with the next job")
                except Exception:
                    pass
            if not stop_event.is_set():
                wait = pause_after(result, *db.q("SELECT status, source FROM jobs WHERE id=?", (job["id"],))[0].values(), run)
                status(f"waiting {wait}s before the next application")
                _sleep(wait)
    finally:
        try:   # also when the window is gone already: nothing of it may stay behind and block the next one
            ctx.close()
        except Exception:
            pass


def _main(user_id, gen=None):
    from playwright.sync_api import sync_playwright
    db.use_user(user_id)
    gen = state["gen"] if gen is None else gen
    _me.gen = gen
    _tries.clear()
    try:
        reopened, offline = 0, 0
        while True:
            began = time.time()
            try:
                # a fresh browser driver for every window: one that lost its window is not trusted to open the next
                with sync_playwright() as p:
                    _session(p)
                break
            except Exception as e:
                if re.search(NET_RX, str(e)) and not stop_event.is_set():
                    # the connection dropped (or the PC slept) outside of a job: wait for it, never stop for it
                    offline = 1 if time.time() - began > 1800 else offline + 1
                    if offline <= OFFLINE_TIMES:
                        db.log(f"A page did not load ({plain_error(e)[:120]}) - the bot waits and goes on by itself", "warn")
                        _wait_online()
                        _sleep(min(300, 15 * offline))
                        if stop_event.is_set():
                            break
                        continue
                # the bot's browser window went away (closed by hand, or Chrome fell over): open it again and go on
                if ("has been closed" not in str(e) or stop_event.is_set() or reopened >= REOPEN_TIMES
                        or not config.get("run").get("reopen_browser", True)):
                    raise
                reopened += 1
                db.log(f"The bot's browser window was closed - opening it again and going on ({reopened} of {REOPEN_TIMES}). "
                       "To stop the bot press Stop; please leave that window open (you can minimise it).", "warn")
                status("the browser window was closed: opening it again")
                _sleep(4)
    except Exception as e:
        if state["gen"] != gen:
            pass   # this run was given up on by the watchdog; another one has its place
        elif "has been closed" in str(e):
            db.log("The bot's browser window was CLOSED, so the bot stopped. Press Start again and leave that window open "
                   "(you can minimise it). Notes that LinkedIn shows in it are not errors.", "error")
        else:
            db.log(f"bot crashed: {plain_error(e)[:300]}", "error")
            db.log(traceback.format_exc()[-1200:], "debug")
    finally:
        # it ended by itself (Stop, a crash, the browser window was closed): not something to start again
        # after a restart. Only a dashboard that goes down while the bot runs leaves the note behind.
        if state["gen"] == gen:
            _forget(own=True)
            viewer.close(user_id)
            state.update(running=False, status="stopped", user_id=None, target="all", login_wait="", debug_port=None)
