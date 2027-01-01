"""JobBot dashboard. Run:  python app.py   then open http://127.0.0.1:5005"""
import csv
import hashlib
import datetime as dt
import io
import json
import os
import re
import secrets
import sys
import threading
import time

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

from bot import accounts, ai, brain, mailbox, answers, config, cvparse, db, forms, runner, tailor, translate, notify, viewer

app = Flask(__name__)
os.makedirs(db.DATA, exist_ok=True)
_key = os.path.join(db.DATA, "secret.key")
if not os.path.exists(_key):
    with open(_key, "w") as f:
        f.write(secrets.token_hex(32))
app.secret_key = open(_key).read().strip()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=300 * 1024 * 1024,
                  PERMANENT_SESSION_LIFETIME=dt.timedelta(days=14))
# On a server, behind an https address:  JOBBOT_HTTPS=1  (the login cookie is sent over https only)
# and  JOBBOT_PROXY=1  when a web server such as nginx or Caddy stands in front (it tells the real visitor address).
if os.environ.get("JOBBOT_HTTPS") == "1":
    app.config["SESSION_COOKIE_SECURE"] = True
if os.environ.get("JOBBOT_PROXY") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
OPEN = {"/login", "/api/signup", "/api/login", "/api/forgot", "/api/reset", "/api/open"}
SERVER_DEFAULT = {"signup_open": True, "remote_view": False, "site_url": "", "smtp_host": "", "smtp_port": 587, "smtp_user": "", "smtp_password": ""}


def server_settings():
    """What belongs to the whole installation, not to one user: who may sign up, and the mail account for password links."""
    out = dict(SERVER_DEFAULT)
    try:
        with open(os.path.join(db.DATA, "server.json"), encoding="utf-8") as f:
            out.update({k: v for k, v in json.load(f).items() if k in SERVER_DEFAULT})
    except (OSError, ValueError):
        pass
    return out


def save_server_settings(new):
    cur = server_settings()
    cur.update({k: v for k, v in new.items() if k in SERVER_DEFAULT})
    tmp = os.path.join(db.DATA, "server.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=1)
    os.replace(tmp, os.path.join(db.DATA, "server.json"))
    return cur


def same_site():
    """A page of another website must not be able to press buttons here with your login: a change (POST) that a
    browser sends from somewhere else carries that other address, and is refused."""
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if not origin or origin == "null":
        return not request.headers.get("Origin")       # no browser header at all: a script or a test, not a foreign page
    m = re.match(r"https?://([^/]+)", origin)
    return bool(m) and m.group(1).lower() == request.host.lower()


def stamp_of(user):
    return int(user.get("pw_changed") or 0)


def log_in(user):
    session.clear()
    session.permanent = True
    session["uid"], session["pv"] = user["id"], stamp_of(user)
    db.update_user(user["id"], last_login=time.time())
YEARS_RX = r"\byears?\b|jahre"


@app.before_request
def guard():
    """Every page and API call belongs to the logged-in user's own data folder."""
    if request.path.startswith("/static"):
        return None
    if request.method == "POST" and not same_site():
        return jsonify(ok=False, error="This request did not come from the JobBot page."), 403
    uid = session.get("uid")
    user = db.get_user(user_id=uid) if uid else None
    # a disabled account, or a login from before the password was changed, is logged out everywhere at once
    if user and not user.get("disabled") and session.get("pv", 0) == stamp_of(user):
        request.user = user
        if request.path.startswith("/api/admin/") and user.get("role") != "admin":
            return jsonify(ok=False, error="Only an admin can do this."), 403
        db.use_user(uid)
        config.ensure_defaults()
        return None
    if uid:
        session.clear()
    if request.path in OPEN:
        return None
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error="not logged in"), 401
    return redirect("/login")


# ---------------- accounts ----------------
@app.get("/login")
def login_page():
    return render_template("login.html")


@app.post("/api/signup")
def api_signup():
    d = request.get_json(force=True)
    email, name, pw = (d.get("email") or "").strip().lower(), (d.get("name") or "").strip(), d.get("password") or ""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(ok=False, error="Enter a valid email address."), 400
    if db.user_count() and not server_settings()["signup_open"]:
        return jsonify(ok=False, error="New accounts are closed here. Ask the admin to make one for you."), 403
    if too_many("signup", 10):
        return jsonify(ok=False, error="Too many tries. Wait 15 minutes."), 429
    bad = bad_password(pw)
    if bad:
        return jsonify(ok=False, error=bad), 400
    uid = db.create_user(email, name[:80], generate_password_hash(pw))
    if not uid:
        return jsonify(ok=False, error="An account with this email already exists. Log in instead."), 400
    log_in(db.get_user(user_id=uid))
    db.use_user(uid)
    config.ensure_defaults()
    if name:
        p = config.get("profile")
        parts = name.split()
        p.update(first_name=" ".join(parts[:-1]) or name, last_name=parts[-1] if len(parts) > 1 else "", email=email)
        db.set_setting("profile", p)
    return jsonify(ok=True)


@app.post("/api/login")
def api_login():
    d = request.get_json(force=True)
    email = (d.get("email") or "").strip().lower()
    if too_many("login:" + email, 8) or too_many("login", 40):
        return jsonify(ok=False, error="Too many wrong tries. Wait 15 minutes, or use \"Forgot password?\"."), 429
    u = db.get_user(email=email)
    if not u or not check_password_hash(u["pass_hash"], d.get("password") or ""):
        return jsonify(ok=False, error="Wrong email or password."), 400
    if u.get("disabled"):
        return jsonify(ok=False, error="This account is switched off. Ask the admin."), 403
    TRIES.pop((request.remote_addr, "login:" + email), None)
    log_in(u)
    return jsonify(ok=True)


TRIES = {}   # (visitor address, what) -> times of the last tries


def too_many(what, limit, window=900):
    """Counts this try. True when this visitor made more than `limit` of them in 15 minutes (guessing passwords)."""
    now, key = time.time(), (request.remote_addr, what)
    seen = [t for t in TRIES.get(key, []) if now - t < window] + [now]
    TRIES[key] = seen
    if len(TRIES) > 5000:
        for k in [k for k, v in TRIES.items() if now - v[-1] > window]:
            TRIES.pop(k, None)
    return len(seen) > limit


def bad_password(pw):
    if len(pw) < 8:
        return "Password must be at least 8 characters."
    if len(pw) > 200:
        return "Password is too long."
    return ""


def reset_link(user, hours):
    """A link that lets its holder set a new password once. Only a hash of it is stored."""
    token = secrets.token_urlsafe(32)
    db.update_user(user["id"], reset_hash=hashlib.sha256(token.encode()).hexdigest(), reset_until=time.time() + hours * 3600)
    base = (server_settings()["site_url"] or request.host_url).rstrip("/")
    return base + "/login?reset=" + token


def server_mail(to, subject, body):
    s = server_settings()
    if not str(s["smtp_host"]).strip():
        return False, "no mail server is set up"
    return notify.send(dict(s, notify_to=to), subject, body)


@app.get("/api/open")
def api_open():
    """What the login page needs to know before anybody is logged in."""
    s = server_settings()
    return jsonify(signup=bool(s["signup_open"]) or not db.user_count(), mail=bool(str(s["smtp_host"]).strip()))


@app.post("/api/forgot")
def api_forgot():
    """E-mails a password link. The reply is the same whether the address has an account or not."""
    email = (request.get_json(force=True).get("email") or "").strip().lower()
    if too_many("forgot", 5):
        return jsonify(ok=False, error="Too many tries. Wait 15 minutes."), 429
    if not str(server_settings()["smtp_host"]).strip():
        return jsonify(ok=False, error="This JobBot cannot send e-mails yet. Ask the admin for a password link."), 400
    u = db.get_user(email=email)
    if u and not u.get("disabled"):
        link = reset_link(u, 1)
        threading.Thread(target=server_mail, daemon=True, args=(
            u["email"], "JobBot: set a new password",
            f"Somebody asked for a new JobBot password for this address.\n\nOpen this link within 1 hour to set it:\n{link}\n\n"
            "If that was not you, do nothing: your password stays as it is.")).start()
    return jsonify(ok=True)


@app.post("/api/reset")
def api_reset():
    d = request.get_json(force=True)
    if too_many("reset", 10):
        return jsonify(ok=False, error="Too many tries. Wait 15 minutes."), 429
    u = db.user_by_reset(hashlib.sha256(str(d.get("token") or "").encode()).hexdigest())
    if not u or u.get("disabled"):
        return jsonify(ok=False, error="This link is used up or too old. Ask for a new one."), 400
    bad = bad_password(d.get("password") or "")
    if bad:
        return jsonify(ok=False, error=bad), 400
    db.update_user(u["id"], pass_hash=generate_password_hash(d["password"]), pw_changed=max(time.time(), stamp_of(u) + 1), reset_hash=None, reset_until=None)
    session.clear()
    return jsonify(ok=True)


@app.post("/api/password")
def api_password():
    """Your own password. Every other place where you are logged in is logged out."""
    d, u = request.get_json(force=True), request.user
    if too_many("password", 8) or not check_password_hash(u["pass_hash"], d.get("current") or ""):
        return jsonify(ok=False, error="Your current password is not right."), 400
    bad = bad_password(d.get("password") or "")
    if bad:
        return jsonify(ok=False, error=bad), 400
    db.update_user(u["id"], pass_hash=generate_password_hash(d["password"]), pw_changed=max(time.time(), stamp_of(u) + 1), reset_hash=None, reset_until=None)
    log_in(db.get_user(user_id=u["id"]))
    return jsonify(ok=True)


@app.post("/api/account")
def api_account():
    name = re.sub(r"\s+", " ", str(request.get_json(force=True).get("name") or "")).strip()[:80]
    if not name:
        return jsonify(ok=False, error="Write your name."), 400
    db.update_user(request.user["id"], name=name)
    return jsonify(ok=True)


# ---------------- the bot's browser window inside the site ----------------
def my_viewer():
    s = runner.state.of(session["uid"])
    if not runner.remote_view() or not s["running"] or not s.get("debug_port"):
        return None
    return viewer.get(session["uid"], s["debug_port"])


@app.get("/api/view/frame")
def api_view_frame():
    """The newest picture of YOUR bot's window. Nobody else's: the window is found by the logged-in account."""
    v = my_viewer()
    if not v or not v.frame:
        return Response(status=204, headers={"X-View": "off" if not v else (v.error or "starting")[:120]})
    return Response(v.frame, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/view/tabs")
def api_view_tabs():
    v = my_viewer()
    return jsonify(ok=True, on=bool(v), tabs=v.tabs if v else [], pick=v.pick if v else None, error=v.error if v else "")


@app.post("/api/view/input")
def api_view_input():
    """Clicks and keys made on the picture, passed on to your bot's window. They are not logged or stored."""
    v = my_viewer()
    if not v:
        return jsonify(ok=False, error="Your bot's browser is not open. Press Start first."), 409
    d = request.get_json(force=True)
    if "pick" in d:
        v.pick = int(d["pick"]) if isinstance(d["pick"], int) and d["pick"] >= 0 else None
    for e in viewer.clean(d.get("events")):
        v.todo.put(e)
    return jsonify(ok=True)


# ---------------- admin: the accounts of this installation ----------------
def bot_of(uid):
    return bool(runner.state.of(uid)["running"])


def user_row(u):
    row = {k: u.get(k) for k in ("id", "email", "name", "role", "created", "last_login")}
    row.update(disabled=bool(u.get("disabled")), running=bot_of(u["id"]), applied=0, jobs=0, status=runner.state.of(u["id"])["status"] if bot_of(u["id"]) else "")
    path = os.path.join(db.DATA, str(u["id"]), "jobbot.db")
    if os.path.exists(path):
        try:
            import sqlite3
            c = sqlite3.connect("file:" + path.replace("\\", "/") + "?mode=ro", uri=True, timeout=5)
            row["jobs"], row["applied"] = c.execute("SELECT COUNT(*), IFNULL(SUM(status='applied'),0) FROM jobs").fetchone()
            c.close()
        except Exception:
            pass
    return row


@app.get("/api/admin/users")
def api_admin_users():
    return jsonify(ok=True, users=[user_row(u) for u in db.list_users()], me=request.user["id"],
                   server={k: v for k, v in server_settings().items() if k != "smtp_password"}, has_mail_password=bool(server_settings()["smtp_password"]),
                   bots=len(runner.running_bots()), max_bots=runner.MAX_BOTS)


@app.post("/api/admin/users")
def api_admin_user_new():
    """A new account made by the admin. The person gets a link to set their own password: the admin never knows it."""
    d = request.get_json(force=True)
    email, name = (d.get("email") or "").strip().lower(), re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:80]
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(ok=False, error="Enter a valid email address."), 400
    uid = db.create_user(email, name, generate_password_hash(secrets.token_urlsafe(24)))
    if not uid:
        return jsonify(ok=False, error="An account with this email already exists."), 400
    link = reset_link(db.get_user(user_id=uid), 72)
    mailed = server_mail(email, "Your JobBot account", f"An account was made for you on JobBot.\n\nSet your password within 3 days:\n{link}\n")[0]
    return jsonify(ok=True, link=link, mailed=mailed)


@app.post("/api/admin/users/<int:uid>")
def api_admin_user(uid):
    d, me, u = request.get_json(force=True), request.user, db.get_user(user_id=uid)
    act = d.get("action")
    if not u:
        return jsonify(ok=False, error="No such account."), 404
    admins = [x for x in db.list_users() if x.get("role") == "admin" and not x.get("disabled")]
    last_admin = u.get("role") == "admin" and len(admins) <= 1 and not u.get("disabled")
    if act in ("disable", "make_user", "delete") and (uid == me["id"] or last_admin):
        return jsonify(ok=False, error="Not on your own account, and never on the last admin: nobody could manage JobBot then."), 400
    if act == "disable":
        if bot_of(uid):
            runner.stop(uid)
        db.update_user(uid, disabled=1)
    elif act == "stop_bot":
        if bot_of(uid):
            runner.stop(uid)
    elif act == "enable":
        db.update_user(uid, disabled=0)
    elif act == "make_admin":
        db.update_user(uid, role="admin")
    elif act == "make_user":
        db.update_user(uid, role="user")
    elif act == "reset":          # a link for that person; their old password stops working when they use it
        link = reset_link(u, 24)
        mailed = server_mail(u["email"], "JobBot: set a new password", f"The admin made a password link for you.\n\nOpen it within 24 hours:\n{link}\n")[0]
        return jsonify(ok=True, link=link, mailed=mailed)
    elif act == "logout":         # throws out every login of that account
        # the mark must differ from the one the open logins carry, also within the same second
        db.update_user(uid, pw_changed=max(time.time(), stamp_of(db.get_user(user_id=uid) or {}) + 1))
    elif act == "delete":
        if bot_of(uid):
            return jsonify(ok=False, error="This account's bot is running. Switch the account off first, wait until the bot has stopped, then delete."), 409
        if d.get("confirm") != u["email"]:
            return jsonify(ok=False, error="Type the account's e-mail address to confirm."), 400
        if not db.delete_user(uid):
            return jsonify(ok=False, error="The account is gone, but some of its files are still in use. Delete its folder in data/ later."), 500
    else:
        return jsonify(ok=False, error="Unknown action."), 400
    return jsonify(ok=True)


@app.post("/api/admin/server")
def api_admin_server():
    d = request.get_json(force=True)
    new = {"signup_open": bool(d.get("signup_open")), "remote_view": bool(d.get("remote_view")), "site_url": str(d.get("site_url") or "").strip()[:200],
           "smtp_host": str(d.get("smtp_host") or "").strip()[:200], "smtp_user": str(d.get("smtp_user") or "").strip()[:200]}
    if new["site_url"] and not re.match(r"https?://[^/\s]+", new["site_url"]):
        return jsonify(ok=False, error="The site address must start with http:// or https://"), 400
    try:
        new["smtp_port"] = int(d.get("smtp_port") or 587)
    except (TypeError, ValueError):
        return jsonify(ok=False, error="The mail port must be a number (587 or 465)."), 400
    if d.get("smtp_password"):     # empty = keep the one that is stored
        new["smtp_password"] = str(d["smtp_password"])
    save_server_settings(new)
    if d.get("test"):
        ok, why = server_mail(request.user["email"], "JobBot test e-mail", "The mail account for password links works.")
        return jsonify(ok=ok, error="" if ok else "The e-mail could not be sent: " + why, sent=ok)
    return jsonify(ok=True)


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify(ok=True)


# ---------------- pages / state ----------------
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/state")
def api_state():
    uid = session["uid"]
    mine = runner.state["running"] and runner.state["user_id"] == uid
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM jobs WHERE " + SHOWN + " GROUP BY status")}
    pending = db.q("SELECT COUNT(*) n FROM questions WHERE " + db.OPEN_Q)[0]["n"]
    profile = config.get("profile")
    files = {k: bool(profile.get(k)) and os.path.exists(db.abs_path(profile.get(k))) for k in ("cv_path", "cover_letter_path", "intro_video_path")}
    user = db.get_user(user_id=uid)
    sent = db.q("SELECT url, note, site FROM jobs WHERE status='applied'")
    for r in sent:
        r["place"] = db.place_of(r)
    outcomes = {r["outcome"]: r["n"] for r in db.q("SELECT outcome, COUNT(*) n FROM jobs WHERE status='applied' AND IFNULL(outcome,'')<>'' GROUP BY outcome")}
    waiting = db.q("SELECT COUNT(*) n FROM jobs WHERE status='applied' AND IFNULL(outcome,'')='' AND applied_at IS NOT NULL AND applied_at<?", (followup_before(),))[0]["n"]
    at_captcha = db.q("SELECT COUNT(*) n FROM jobs WHERE status='needs_you' AND note LIKE ? AND " + SHOWN, (CAPTCHA_NOTE,))[0]["n"]
    return jsonify(review=db.q("SELECT COUNT(*) n FROM jobs WHERE status='review'")[0]["n"], report=report(), learned=db.learned(12), improvements=db.improvements(40), trend=brain.trend(), brain=brain.stats(), need_groups=need_groups(), by_country=country_counts(), applied_places=place_counts(sent), captcha_jobs=at_captcha, outcomes=outcomes, followup=waiting, queue_cleared=len(cleared_jobs()), hidden=hidden_counts(), idle_until=runner.state["idle_until"] if mine else 0, running=mine, busy_other=runner.state["running"] and not mine,
                   status=runner.state["status"] if mine else "stopped", counts=counts,
                   target=runner.state["target"] if mine else "all", login_wait=runner.state["login_wait"] if mine else "", code_wait=forms.CODE["want"] if mine else "",
                   pending_questions=pending, files=files, setup_done=bool(db.get_setting("setup_done")),
                   user={"email": user["email"], "name": user["name"], "admin": user.get("role") == "admin"}, remote_view=runner.remote_view(),
                   applied_today=db.applied_today("%"), linkedin_today=db.applied_today("linkedin%"),
                   linkedin_guard=dict(runner.guard(), rests=runner.rests(config.get("run")), slow=runner.slowly(config.get("run"))))


# why a job waits for the user, in a few plain groups: (key, what the note says, title, what to do)
NEED_KINDS = [
    ("maybe", r"it is probably sent|it may be sent", "Send was clicked, but the site did not say that it took the application",
     "Do NOT press Try again first. Look at the tab the bot left open and at your e-mail: when a confirmation came, press \"I applied\". Only when nothing arrived, send it again."),
    ("captcha", r"captcha", "Stopped at a captcha", "Press Show, then \"Finish it myself\": the form opens in your own browser with every answer ready to copy. In the bot's window a captcha often says \"error\" even when you solve it: the site sees that a program drives that browser."),
    ("code", r"security code", "A security code was not typed in time", "Press Try again and type the code the site e-mails you into the box on this Dashboard."),
    ("account", r"needs an account|asks for a login|account / login|wants a password|shows the login again|did not take the (login|sign-up)|account there|make the account yourself",
     "The site wants an account or a login", "Apply there yourself, then press \"I applied\" on the job. (With \"Make accounts for me\" under Settings the bot makes and uses an account per site; passwords you made yourself it never types.)"),
    ("email", r"by e-mail only", "The company takes applications by e-mail only", "There is no form. Write to the address in the job's note yourself."),
    ("upload", r"required upload|CV file not found|did not take", "A file is missing", "The form wants a file the bot does not have - the job's note says which one."),
    ("list", r"could not read|not in the list|not one of the options|could not (set|choose)|no options to choose", "A list on the form could not be answered", "Try again. If it stays, choose the entry yourself in the tab the bot left open."),
    ("cancelled", r"you cancelled a question", "You cancelled a question of the form", "The rest of the form was filled. Fill in the empty field yourself, or press \"Ask again\" on the Questions tab."),
    ("rejected", r"form was not accepted|did not confirm|error of its own|submit button is disabled|keeps asking", "The site did not accept the form", "The job's note says which field. Correct your answer under Questions or Profile, then Try again."),
    ("noform", r"no application form|could not find the application form|no submit button|no Next/Submit|did not open the company site|too many steps|stuck on", "No form was found on the page", "Try again: newer versions of the bot open more kinds of pages. If it stays, apply yourself."),
]


HIDEABLE = ("needs_you", "failed", "skipped")
SHOWN = db.SHOWN


def hidden_counts():
    return {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM jobs WHERE NOT " + SHOWN + " GROUP BY status")}


def report():
    """What came back, by the place the application went to and by country: where do answers come from?"""
    rows = db.q("SELECT url, note, site, location, outcome FROM jobs WHERE status='applied'")
    out = {}
    for r in rows:
        for kind, name in (("place", db.place_of(r)), ("country", (r["location"] or "").strip() or "No country")):
            g = out.setdefault((kind, name), dict(kind=kind, name=name, applied=0, interview=0, offer=0, rejected=0))
            g["applied"] += 1
            if r["outcome"] in ("interview", "offer", "rejected"):
                g[r["outcome"]] += 1
    return sorted(out.values(), key=lambda g: (g["kind"] != "place", -g["applied"]))


@app.get("/api/jobs/<int:job_id>/mail")
def api_job_mail(job_id):
    """A ready e-mail for a company that takes applications by e-mail only. Nothing is sent: it opens in YOUR mail program."""
    job = db.q("SELECT title, company, note, url FROM jobs WHERE id=?", (job_id,))
    m = re.search(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+", job[0]["note"] or "") if job else None
    if not m:
        return jsonify(ok=False, error="No e-mail address is known for this job."), 404
    p, run, j = config.get("profile"), config.get("run"), job[0]
    name = (p.get("full_name") or " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)).strip()
    body = str(run.get("cover_template") or "").strip() or (
        "Dear hiring team,\n\nI would like to apply for the position {position}. My CV is attached.\n\n"
        "I am happy to tell you more in a call.\n\nKind regards\n{name}")
    for k, v in (("{company}", j["company"] or "your company"), ("{position}", j["title"] or "advertised on your site"), ("{name}", name),
                 ("{date}", time.strftime("%d.%m.%Y"))):
        body = body.replace(k, v)
    return jsonify(ok=True, to=m.group(0), subject=f"Application: {j['title'] or 'open position'}"[:150], body=body + "\n\n" + j["url"],
                   cv=os.path.basename(p.get("cv_path") or ""))


@app.post("/api/questions/<int:qid>/draft")
def api_question_draft(qid):
    """A draft answer written by Claude with the user's own API key. It is only shown: the user saves it, or not."""
    row = db.q("SELECT text, options FROM questions WHERE id=?", (qid,))
    if not row:
        return jsonify(ok=False, error="No such question."), 404
    try:
        options = [o for o in json.loads(row[0]["options"] or "[]") if o and not re.match(r"(select|choose|please|bitte|wähl)", o, re.I)]
    except ValueError:
        options = []
    job = db.q("SELECT j.title, j.company FROM jobs j JOIN job_questions jq ON jq.job_id=j.id WHERE jq.question_id=? ORDER BY j.id DESC LIMIT 1", (qid,))
    p = config.get("profile")
    cv_text = ""
    try:
        path = db.abs_path(p.get("cv_path"))
        if path and os.path.exists(path):
            from bot import cvparse
            cv_text = cvparse.extract_text(path)
    except Exception:
        pass
    text, err = ai.draft(config.get("run"), row[0]["text"], options, dict(job[0]) if job else {}, p, config.get("skills"), cv_text)
    return jsonify(ok=not err, text=text, error=err)


def need_kind(note):
    return next((k for k, rx, _, _ in NEED_KINDS if re.search(rx, note or "", re.I)), "other")


def need_groups():
    """The jobs that wait for the user, counted by the reason."""
    n = {}
    for r in db.q("SELECT note FROM jobs WHERE status='needs_you' AND " + SHOWN):
        k = need_kind(r["note"])
        n[k] = n.get(k, 0) + 1
    out = [dict(key=k, title=t, tip=tip, n=n[k]) for k, _, t, tip in NEED_KINDS if n.get(k)]
    if n.get("other"):
        out.append(dict(key="other", title="Other reasons", tip="Open the jobs and read their notes.", n=n["other"]))
    return sorted(out, key=lambda g: -g["n"])


def country_counts():
    """Per country (the one the search found the job in; '' = a link you added yourself): how many applications went
    out, today and in total, and how many jobs wait. Most applications first."""
    start = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    out = {}
    for r in db.q("SELECT IFNULL(location,'') c, status, COUNT(*) n, SUM(CASE WHEN status='applied' AND applied_at>=? THEN 1 ELSE 0 END) t "
                  "FROM jobs WHERE " + SHOWN + " GROUP BY fold(IFNULL(location,'')), status", (start,)):
        row = out.setdefault(r["c"].casefold(), {"country": r["c"], "applied": 0, "today": 0, "needs_you": 0, "needs_answer": 0, "new": 0, "total": 0})
        row["total"] += r["n"]
        row["today"] += r["t"] or 0
        if r["status"] in row:
            row[r["status"]] += r["n"]
    return sorted(out.values(), key=lambda x: (-x["applied"], -x["total"], x["country"]))


@app.get("/api/settings")
def api_settings():
    return jsonify({k: config.get(k) for k in config.DEFAULTS})


@app.post("/api/settings")
def api_settings_save():
    data = request.get_json(force=True)
    for k, v in data.items():
        if k not in config.DEFAULTS:
            continue
        if k in ("search", "run"):
            # a part is merged into what is stored: one tick box or list of the page must never put back, or wipe,
            # the other settings (dry run among them) from an old copy of the page
            if not isinstance(v, dict):
                return jsonify(ok=False, error=f"{k}: not a group of settings"), 400
            old = config.get(k)
            if k == "search" and "posted_within_days" in v and "posted_within_hours" not in v:
                try:   # the days were changed on the Search tab: they count again, not an older choice in hours
                    if float(v["posted_within_days"] or 0) != float(old.get("posted_within_days") or 0):
                        v = dict(v, posted_within_hours=0)
                except (TypeError, ValueError):
                    pass
            v = {**old, **v}
        if k == "search":
            picked = v.get("run_countries") or []
            if not isinstance(picked, list) or not all(isinstance(c, str) for c in picked):
                return jsonify(ok=False, error="run_countries: not a list of countries"), 400
            for key in ("exclude_title", "include_title"):
                try:
                    re.compile(v.get(key) or "")
                except re.error as e:
                    return jsonify(ok=False, error=f"{key}: invalid pattern ({e})"), 400
        if k == "portals":
            if not isinstance(v, list) or not all(isinstance(p, dict) for p in v):
                return jsonify(ok=False, error="portals: not a list of portals"), 400
            for old, new in renamed_portals(config.get("portals"), v).items():
                # jobs found on a portal carry its name: a renamed portal keeps its queued jobs
                db.x("UPDATE jobs SET source=? WHERE source=?", ("portal:" + new, "portal:" + old))
                if runner.state["user_id"] == session["uid"] and runner.state["target"] == "portal:" + old:
                    runner.state["target"] = "portal:" + new
                    runner._remember(session["uid"], "portal:" + new)   # ... also after a restart
        db.set_setting(k, v)
    learned = relearn() if ("skills" in data or "profile" in data or ("run" in data and config.get("run").get("auto_answer"))) else 0
    return jsonify(ok=True, learned=learned, search=config.get("search"), run=config.get("run"))


renamed_portals = config.renamed_portals


@app.post("/api/setup_done")
def api_setup_done():
    db.set_setting("setup_done", True)
    return jsonify(ok=True)


# ---------------- learning ----------------
def relearn():
    """After the profile or skills change: close every open question the bot can now answer
    by itself, and put the waiting jobs back in the queue."""
    n = forms.answer_open(config.get("run"), config.get("profile"), config.get("skills"))
    if n:
        db.log(f"learned from your new settings: {n} open question(s) answered automatically")
    return n


def skill_from_question(text):
    """'How many years of experience do you have with Kubernetes?' -> 'Kubernetes'"""
    if not re.search(YEARS_RX, text, re.I):
        return None
    m = re.search(r"(?:\bwith|\bmit|\bin|\busing)\s*:?\s+([^?*:]{2,40}?)\s*[?*]*\s*$", text.strip(), re.I)
    if not m:
        return None
    name = re.sub(r"^(the|der|die|das|dem)\s+", "", m.group(1).strip(), flags=re.I)
    if re.search(r"\b(this|dieser|industry|branche|role|position|field|total|company)\b", name, re.I) or len(name.split()) > 4:
        return None
    return name


def tokens(text):
    stop = {"the", "a", "an", "of", "do", "you", "have", "is", "are", "your", "in", "with", "to", "for", "what", "how", "sie",
            "haben", "wie", "ist", "der", "die", "das", "mit", "ihre", "ihr", "du", "hast", "dein", "deine", "und", "and", "or"}
    return {t for t in re.findall(r"[a-zäöüß#+.0-9]+", text.lower()) if t not in stop and len(t) > 1}


# ---------------- CV ----------------
@app.post("/api/upload/<which>")
def api_upload(which):
    if which not in ("cv_path", "cover_letter_path", "intro_video_path") or "file" not in request.files:
        return jsonify(ok=False), 400
    f = request.files["file"]
    name = re.sub(r"[^\w.\- ]", "_", os.path.basename(f.filename or "file.pdf"))
    if which == "intro_video_path":
        if not re.search(r"\.(mp4|mov|m4v|webm|avi|mkv)$", name, re.I):
            return jsonify(ok=False, error="Upload a video file (MP4, MOV or WEBM)."), 400
    elif not re.search(r"\.(pdf|docx?|txt)$", name, re.I):
        return jsonify(ok=False, error="Upload a PDF, DOCX or TXT file."), 400
    rel = "files/" + name
    f.save(db.abs_path(rel))
    profile = config.get("profile")
    profile[which] = rel
    db.set_setting("profile", profile)
    return jsonify(ok=True, path=rel)


def _cv_list():
    """Every country of your search, and every country that has a CV of its own, with that file's name ('' = the usual CV)."""
    saved = config.country_cvs()
    names = list(config.get("search").get("countries") or [])
    names += [v["country"] for k, v in saved.items() if k not in {config._country_key(n) for n in names}]
    return [{"country": n, "file": os.path.basename((saved.get(config._country_key(n)) or {}).get("path") or "")} for n in names]


@app.get("/api/cvs")
def api_cvs():
    return jsonify(ok=True, cvs=_cv_list(), usual=os.path.basename(config.get("profile").get("cv_path") or ""))


@app.post("/api/cvs")
def api_cvs_set():
    """A CV of its own for one country. With a file: store it. Without: back to the usual CV for that country."""
    country = re.sub(r"\s+", " ", request.form.get("country", "")).strip()[:60]
    if not country:
        return jsonify(ok=False, error="Write the country first."), 400
    key, saved = config._country_key(country), db.get_setting("country_cvs") or {}
    f = request.files.get("file")
    if f is None or not f.filename:
        saved.pop(key, None)
    else:
        name = re.sub(r"[^\w.\- ]", "_", os.path.basename(f.filename))
        if not re.search(r"\.(pdf|docx?)$", name, re.I):
            return jsonify(ok=False, error="Upload a PDF or DOCX file."), 400
        # a folder of its own: a file with the same name as your usual CV must not replace it
        rel = "files/cv_" + re.sub(r"[^a-z0-9]+", "_", key).strip("_") + "/" + name
        os.makedirs(os.path.dirname(db.abs_path(rel)), exist_ok=True)
        f.save(db.abs_path(rel))
        saved[key] = {"country": country, "path": rel}
    db.set_setting("country_cvs", saved)
    return jsonify(ok=True, cvs=_cv_list())


@app.post("/api/cv/analyze")
def api_cv_analyze():
    """Read the uploaded CV and return SUGGESTIONS next to the current values. Saves nothing."""
    profile = config.get("profile")
    path = db.abs_path(profile.get("cv_path"))
    if not path or not os.path.exists(path):
        return jsonify(ok=False, error="Upload your CV first."), 400
    try:
        r = cvparse.parse_file(path, list(config.get("skills")))
    except Exception as e:
        return jsonify(ok=False, error=f"Could not read this file: {str(e)[:150]}"), 400
    return jsonify(ok=True, found=r, current={"profile": profile, "skills": config.get("skills"), "search": config.get("search")})


# ---------------- bot control ----------------
@app.post("/api/start")
def api_start():
    if not db.get_setting("setup_done"):
        return jsonify(ok=False, error="Finish the setup first."), 400
    if runner.state["running"]:
        return jsonify(ok=False, error="The bot is already running."), 400
    if len(runner.running_bots()) >= runner.MAX_BOTS:
        return jsonify(ok=False, error=f"All {runner.MAX_BOTS} bots this server can run at once are busy with other users. Try again in a while."), 409
    # where to work: "all" (everything switched on), "linkedin", or "portal:<name of one job portal>"
    target = str((request.get_json(silent=True) or {}).get("target") or "all")
    if not runner.target_ok(target, config.get("portals")):
        return jsonify(ok=False, error="Unknown target. Save the portal under \"Job portals\" first."), 400
    return jsonify(ok=runner.start(session["uid"], target))


@app.post("/api/code")
def api_code():
    """The code a site e-mailed you: handed to the bot, which is waiting on that page."""
    code = re.sub(r"\s+", "", str(request.get_json(force=True).get("code", "")))[:20]
    if not re.fullmatch(r"[A-Za-z0-9-]{3,20}", code):
        return jsonify(ok=False, error="Type the code from the e-mail (letters and numbers only)."), 400
    if runner.state["user_id"] != session["uid"] or not forms.CODE["want"]:
        return jsonify(ok=False, error="The bot is not waiting for a code any more - type it in the open tab yourself."), 409
    forms.CODE["value"] = code
    return jsonify(ok=True)


@app.post("/api/linkedin_ok")
def api_linkedin_ok():
    """LinkedIn warned and the bot stays away from it; you looked at LinkedIn yourself and say: go on."""
    runner.guard_clear()
    return jsonify(ok=True)


@app.post("/api/search_now")
def api_search_now():
    """The bot has nothing left to do and waits for the next search: do not wait."""
    if runner.state["user_id"] != session["uid"] or not runner.state["running"]:
        return jsonify(ok=False, error="The bot is not running: press Start."), 400
    runner.state["search_now"] = True
    return jsonify(ok=True)


@app.post("/api/continue")
def api_continue():
    """You logged in on the portal the bot is waiting at."""
    if runner.state["user_id"] == session["uid"]:
        runner.continue_event.set()
    return jsonify(ok=True)


@app.post("/api/stop")
def api_stop():
    if runner.state["user_id"] == session["uid"]:
        runner.stop()
    elif not runner.state["running"]:
        runner._forget()   # nothing runs: make sure nothing starts by itself after a restart either
    return jsonify(ok=True)


# ---------------- jobs ----------------
LIST_MAX = 2000   # rows the Jobs tab shows at once (the CSV has no limit)


def _day(text, plus=0):
    """Start of the day YYYY-MM-DD (+ plus days) on this PC's clock, as a timestamp."""
    return time.mktime((dt.date.fromisoformat(text) + dt.timedelta(days=plus)).timetuple())


# a job the bot filled and then had to leave at a captcha (the two notes bot/ats.py writes for that)
CAPTCHA_NOTE = "%captcha%not solved in time%"


def jobs_where(args):
    """Filter of the Jobs tab and of the CSV: status, words to look for, and the days on which the
    applications went out. (The place - LinkedIn, Personio, company site ... - is worked out per job: jobs_list.)
    Returns (sql after FROM jobs, values). Raises ValueError for a date that is not YYYY-MM-DD."""
    st, d1, d2 = args.get("status", ""), args.get("from", ""), args.get("to", "")
    words = (args.get("q") or "").strip()[:200]
    where, vals = [], []
    if st == "captcha":                          # "needs you", and the reason is a captcha
        where.append("status='needs_you' AND note LIKE ? AND " + SHOWN); vals.append(CAPTCHA_NOTE)
    elif st == "followup":                       # sent, and no answer for the days you set
        where.append("status='applied' AND IFNULL(outcome,'')='' AND applied_at IS NOT NULL AND applied_at<?"); vals.append(followup_before())
    elif st in OUTCOMES:                         # sent, and this came back
        where.append("status='applied' AND outcome=?"); vals.append(st)
    elif st == "hidden":                         # cleared off the Dashboard by you
        where.append("NOT " + SHOWN)
    elif st:
        where.append("status=? AND " + SHOWN); vals.append(st)
    for word in words.split()[:8]:               # every word must occur somewhere in the row
        like = "%" + word.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cols = ("title", "company", "location", "url", "note", "site", "source")
        where.append("(" + " OR ".join(f"fold({c}) LIKE ? ESCAPE '\\'" for c in cols) + ")")   # capitals do not matter, also for ä ö ü
        vals += [like] * len(cols)
    country = (args.get("country") or "").strip()[:60]
    if country == "-":                           # jobs without a country: links you added yourself
        where.append("IFNULL(location,'')=''")
    elif country:
        where.append("fold(IFNULL(location,''))=?"); vals.append(country.casefold())
    if d1 or d2:
        # "applied from ... to ...": only applications with a known day
        where.append("status='applied' AND applied_at IS NOT NULL")
        if d1:
            where.append("applied_at>=?"); vals.append(_day(d1))
        if d2:
            where.append("applied_at<?"); vals.append(_day(d2, 1))  # the whole "to" day is included
    by_day = st == "applied" or d1 or d2
    return ((" WHERE " + " AND ".join(where)) if where else "") + \
        (" ORDER BY applied_at IS NULL, applied_at DESC, updated DESC" if by_day else " ORDER BY updated DESC"), vals


OUTCOMES = ("interview", "rejected", "offer")


def followup_before():
    """Applications sent before this moment have waited the days you set for an answer."""
    try:
        days = max(1, int(float(config.get("run").get("followup_days") or 7)))
    except (TypeError, ValueError):
        days = 7
    return time.time() - days * 86400


def place_counts(rows):
    """[{place, n}] for the "where" list: LinkedIn first, company sites last, the portals between them by size."""
    n = {}
    for r in rows:
        n[r["place"]] = n.get(r["place"], 0) + 1
    order = lambda p: (p != "LinkedIn", p == db.COMPANY_SITE, -n[p], p)
    return [{"place": p, "n": n[p]} for p in sorted(n, key=order)]


def jobs_list(args, sql, vals):
    """The jobs of a filter, each with its site and its place (LinkedIn, Personio, company site ...), and how
    many jobs each place has under the other filters. `place` in the filter then keeps one place only."""
    rows = db.q("SELECT * FROM jobs" + sql, vals)
    own_cv = tailor.made_ids()
    for r in rows:
        r["site"] = db.site_of(r)
        r["place"] = db.place_of(r)
        r["own_cv"] = r["id"] in own_cv          # a CV was made for this job: the Jobs tab links to it
    places = place_counts(rows)
    want = args.get("place", "")
    return ([r for r in rows if r["place"] == want] if want else rows), places


@app.get("/api/applied")
def api_applied():
    """On which day how many applications went where: overall, or from ... to ... (YYYY-MM-DD)."""
    args = {"status": "applied", "from": request.args.get("from", ""), "to": request.args.get("to", "")}
    try:
        sql, vals = jobs_where(args)
    except (ValueError, OverflowError, OSError):
        return jsonify(ok=False, error="Dates must look like 2026-12-25."), 400
    rows, places = jobs_list(args, sql, vals)
    days, countries = {}, {}
    for r in rows:
        days.setdefault(time.strftime("%Y-%m-%d", time.localtime(r["applied_at"])) if r["applied_at"] else "", []).append(r)
        c = (r["location"] or "").strip()
        countries[c] = countries.get(c, 0) + 1
    return jsonify(ok=True, total=len(rows), places=places, countries=[{"country": c, "n": countries[c]} for c in sorted(countries, key=lambda c: (-countries[c], c))],
                   days=[{"day": d, "n": len(days[d]), "places": place_counts(days[d])} for d in sorted(days, reverse=True)])


@app.get("/api/jobs")
def api_jobs():
    try:
        sql, vals = jobs_where(request.args)
    except (ValueError, OverflowError, OSError):
        return jsonify(ok=False, error="Dates must look like 2026-12-25."), 400
    rows, places = jobs_list(request.args, sql, vals)
    try:   # the bot's own model: the chance that a waiting job goes through by itself (only while the model is in use)
        if config.get("run").get("own_model", True) and any(r["status"] == "new" for r in rows[:LIST_MAX]):
            sites = brain.site_map()
            for r in rows[:LIST_MAX]:
                if r["status"] == "new":
                    c = brain.chance(r, sites)
                    r["chance"] = None if c is None else round(c * 100)
                    r["chance_why"] = "" if c is None else brain.why(r, sites)
    except Exception:
        pass
    if not request.args.get("meta"):
        return jsonify(rows[:LIST_MAX])
    # the list is cut at LIST_MAX rows; the numbers are counted over everything the filter matches
    days, undated = {}, 0
    for r in rows:
        if r["status"] != "applied":
            continue
        if r["applied_at"]:
            k = time.strftime("%Y-%m-%d", time.localtime(r["applied_at"]))
            days[k] = days.get(k, 0) + 1
        else:
            undated += 1
    return jsonify(ok=True, rows=rows[:LIST_MAX], total=len(rows), days=days, undated=undated, places=places)


def _cv_of(job_id, job):
    """The file a job gets: the CV made for it, else the one for its country, else the usual one."""
    path = tailor.made_for(job_id)
    if not path:
        rel = config.cv_for(job, config.get("profile")).get("cv_path")
        path = db.abs_path(rel) if rel else ""
    return path if path and os.path.isfile(path) else ""


@app.get("/api/jobs/<int:job_id>/finish")
def api_job_finish(job_id):
    """Everything you need to finish a job by hand in your own browser: the form's address and the answers to copy."""
    job = db.q("SELECT * FROM jobs WHERE id=?", (job_id,))
    if not job:
        return jsonify(ok=False, error="No such job."), 404
    job, kept = job[0], db.q("SELECT url, fields FROM filled WHERE job_id=?", (job_id,))
    said = re.search(r"company site: (https?://\S+)", job["note"] or "")
    url = (kept[0]["url"] if kept else "") or (said.group(1) if said else "") or job["url"] or ""
    fields = json.loads(kept[0]["fields"] or "[]") if kept else []
    from_form = bool(fields)
    if not fields:   # a job from before this was kept, or no form was reached: your details and the answers you gave for it
        p = config.get("profile")
        fields = [[n, str(p[k])] for k, n in (("first_name", "First name"), ("last_name", "Last name"), ("email", "E-mail"), ("phone", "Phone"),
                  ("address", "Address"), ("postal_code", "Postcode"), ("city", "City"), ("country", "Country"), ("linkedin", "LinkedIn")) if p.get(k)]
        fields += [[r["text"], r["answer"]] for r in db.q("""SELECT q.text, q.answer FROM job_questions jq JOIN questions q ON q.id=jq.question_id
                   WHERE jq.job_id=? AND IFNULL(q.answer,'')<>''""", (job_id,)) if not re.search(r"pass ?wor[dt]|kennwort", r["text"], re.I)]
    return jsonify(ok=True, title=job["title"] or "", company=job["company"] or "", url=url if re.match(r"https?://", url) else "",
                   fields=fields, from_form=from_form, cv=os.path.basename(_cv_of(job_id, job)))


@app.get("/api/jobs/<int:job_id>/mycv")
def api_job_mycv(job_id):
    """The CV for this job as a download, to attach it yourself."""
    job = db.q("SELECT * FROM jobs WHERE id=?", (job_id,))
    path = _cv_of(job_id, job[0]) if job else ""
    if not path:
        return Response("No CV is stored.", status=404, mimetype="text/plain")
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@app.get("/api/jobs/<int:job_id>/cv")
def api_job_cv(job_id):
    """The CV that was made for this job (setting "tailor_cv"), to look at what was sent."""
    path = tailor.made_for(job_id)
    if not path:
        return Response("No CV was made for this job: it got your usual CV.", status=404, mimetype="text/plain")
    return send_file(path, mimetype="application/pdf", as_attachment=False, download_name=os.path.basename(path))


@app.post("/api/jobs/add")
def api_jobs_add():
    urls = re.findall(r"https?://\S+", request.get_json(force=True).get("urls", ""))
    n = 0
    for u in urls:
        u = re.split(r"[\[\]<>\"']", u)[0].rstrip(",.;)")   # pasted with brackets or quotes around it
        if not db.host(u):
            continue
        m = re.search(r"linkedin\.com/jobs/view/(\d+)", u)
        if m:
            ok = db.add_job(f"https://www.linkedin.com/jobs/view/{m.group(1)}/", "linkedin_easy")
        else:
            ok = db.add_job(u, "manual")
        n += 1 if ok else 0
    return jsonify(ok=True, added=n, seen=len(urls))


@app.post("/api/jobs/<int:job_id>/status")
def api_job_status(job_id):
    st = request.get_json(force=True).get("status")
    if st not in ("new", "skipped", "applied"):
        return jsonify(ok=False), 400
    more = {}
    job = db.q("SELECT url, note, site, status FROM jobs WHERE id=?", (job_id,))
    said_yes = st == "new" and job and job[0]["status"] == "review"   # your yes to a job the bot was not sure about
    if st == "applied" and job and not job[0]["site"]:
        # a LinkedIn job that went to a company site: the note says where ("company site: ...", "on <host>. ...").
        # Keep that - the note is replaced below.
        site = db.site_of(job[0])
        if site and site != db.host(job[0]["url"]):
            more["site"] = site
    db.set_job(job_id, status=st, note="approved by you" if said_yes else "set by you", **more)
    return jsonify(ok=True)


@app.post("/api/jobs/<int:job_id>/outcome")
def api_job_outcome(job_id):
    """What came back for an application you sent: interview, rejected, offer, or nothing yet."""
    out = request.get_json(force=True).get("outcome") or ""
    if out not in OUTCOMES + ("",):
        return jsonify(ok=False), 400
    db.x("UPDATE jobs SET outcome=? WHERE id=? AND status='applied'", (out, job_id))
    return jsonify(ok=True)


@app.post("/api/notify/test")
def api_notify_test():
    ok, why = notify.send(config.get("run"), "JobBot test", "This is the test e-mail of your JobBot dashboard.\nIf you can read it, the mail settings are right.")
    return jsonify(ok=ok, error=why)


@app.get("/api/site_accounts")
def api_site_accounts():
    """The accounts the bot made for you on job sites (setting "make_accounts"): yours to see, to use and to delete."""
    return jsonify([dict(a, created=a["created"]) for a in accounts.listing()])


@app.post("/api/site_accounts/forget")
def api_site_accounts_forget():
    """Takes the account off the bot's list (it then never logs in there again). The account on the site itself stays:
    only you can delete that, on the site."""
    accounts.forget(str((request.json or {}).get("host") or "")[:200])
    return jsonify(ok=True)


@app.post("/api/jobs/requeue")
def api_requeue():
    st = request.get_json(force=True).get("status")
    if st not in ("dry_run", "failed", "needs_you"):
        return jsonify(ok=False), 400
    kind = request.get_json(force=True).get("kind")
    if kind == "maybe":   # these may be sent already: never all at once - one by one, after you looked
        return jsonify(ok=False, error="Look at each of these jobs first: they may be sent already."), 400
    if kind and st == "needs_you":   # only the jobs that wait for this one reason
        ids = [r["id"] for r in db.q("SELECT id, note FROM jobs WHERE status='needs_you' AND " + SHOWN) if need_kind(r["note"]) == kind]
        for i in ids:
            db.x("UPDATE jobs SET status='new', note='re-queued', updated=? WHERE id=?", (time.time(), i))
        return jsonify(ok=True, n=len(ids))
    db.x("UPDATE jobs SET status='new', note='re-queued', updated=? WHERE status=? AND " + SHOWN, (time.time(), st))
    return jsonify(ok=True)


@app.post("/api/jobs/hide")
def api_jobs_hide():
    """Clears "need you", "failed" or "skipped" off the Dashboard, or brings them back (back: true). Only hidden: the
    job stays known, so the bot does not find it again as new, and what the bot learned from it stays."""
    d = request.get_json(force=True)
    st, back = d.get("status"), bool(d.get("back"))
    if st not in HIDEABLE:
        return jsonify(ok=False), 400
    n = db.q("SELECT COUNT(*) n FROM jobs WHERE status=? AND IFNULL(hidden,0)=?", (st, int(back)))[0]["n"]
    db.x("UPDATE jobs SET hidden=? WHERE status=?", (int(not back), st))
    return jsonify(ok=True, n=n)


CLEARED_NOTE = "queue cleared by you"


def cleared_jobs():
    """[(id, old note)] of the last "Clear queue" that are still where it put them (not started again or marked by you)."""
    old = {int(i): note for i, note in db.get_setting("queue_cleared") or []}
    still = db.q("SELECT id FROM jobs WHERE status='skipped' AND note=?", (CLEARED_NOTE,)) if old else []
    return [(r["id"], old[r["id"]]) for r in still if r["id"] in old]


@app.post("/api/queue/clear")
def api_queue_clear():
    """Every waiting job goes to Skipped, and is not counted there; nothing is sent and nothing is deleted. The old notes are kept for "Put back"."""
    rows = db.q("SELECT id, note FROM jobs WHERE status='new'")
    if rows:
        db.set_setting("queue_cleared", [[r["id"], r["note"]] for r in rows])
        with db._lock, db.conn() as c:
            c.executemany("UPDATE jobs SET status='skipped', hidden=1, note=?, updated=? WHERE id=? AND status='new'",
                          [(CLEARED_NOTE, time.time(), r["id"]) for r in rows])
        db.log(f"you cleared the queue: {len(rows)} job(s) taken out, nothing was sent for them")
    return jsonify(ok=True, n=len(rows))


@app.post("/api/queue/restore")
def api_queue_restore():
    """Takes the last "Clear queue" back."""
    jobs = cleared_jobs()
    with db._lock, db.conn() as c:
        c.executemany("UPDATE jobs SET status='new', hidden=0, note=?, updated=? WHERE id=? AND status='skipped'",
                      [(note, time.time(), i) for i, note in jobs])
    db.set_setting("queue_cleared", [])
    if jobs:
        db.log(f"you put {len(jobs)} job(s) back in the queue")
    return jsonify(ok=True, n=len(jobs))


# ---------------- questions (answer bank) ----------------
@app.get("/api/questions")
def api_questions():
    rows = db.q("SELECT * FROM questions ORDER BY (" + db.OPEN_Q + ") DESC, (answer IS NULL OR answer=''), id DESC LIMIT 500")
    for r in rows:
        r["cancelled"] = bool(r["cancelled"]) and not r["answer"]
    done = [(r, tokens(r["text"])) for r in rows if r["answer"]]
    run, profile, skills, about = dict(config.get("run"), auto_answer=True), config.get("profile"), config.get("skills"), {}

    def names(text):   # what a question is about: LangGraph, Databases, Germany ...
        if text not in about:
            about[text] = {n.lower() for n in answers.subject(text)[0]}
        return about[text]
    for r in rows:
        r["options"] = json.loads(r["options"] or "[]")
        r["jobs"] = db.q("""SELECT j.id, j.title, j.company FROM job_questions jq JOIN jobs j ON j.id=jq.job_id
                            WHERE jq.question_id=? LIMIT 3""", (r["id"],))
        r["suggestion"] = None
        if r["cancelled"]:
            continue
        if not r["answer"]:
            # what your Skills, CV and profile say: stands in the box already, you only save it
            try:
                own = forms.self_answer(r["text"], r["kind"], r["options"], run, profile, skills)
            except Exception:
                own = None
            if own:
                r["suggestion"] = {"text": "", "answer": own}
        if not r["answer"] and done and not r["suggestion"]:
            # a similar question you answered before: stands in the box, never used without your click
            t = tokens(r["text"])
            best, score = None, 0
            for o, ot in done:
                if names(o["text"]) != names(r["text"]):
                    continue   # years with LangGraph say nothing about years with Databases
                sc = len(t & ot) / max(1, len(t | ot))
                if sc > score:
                    best, score = o, sc
            ans = best["answer"] if best else ""
            if r["kind"] == "checkbox" and not r["options"]:
                ans = ans.strip().lower()   # a tick box is answered with yes or no
                ok = ans in ("yes", "no")
            else:
                ok = not r["options"] or ans in r["options"]
            if best and score >= 0.6 and ok:
                r["suggestion"] = {"text": best["text"], "answer": ans}
    return jsonify(rows)


@app.post("/api/translate")
def api_translate():
    """English for the questions shown in the Questions tab (question text and options only)."""
    if not config.get("run").get("translate_questions"):
        return jsonify(ok=True, map={}, failed=[])
    texts = [str(t)[:500] for t in (request.get_json(force=True).get("texts") or [])][:400]
    failed = []
    return jsonify(ok=True, map=translate.to_english(texts, failed=failed), failed=failed)


@app.post("/api/questions/<int:qid>/cancel")
def api_question_cancel(qid):
    """You do not want to answer this one. back: true = ask it again."""
    if request.get_json(force=True).get("back"):
        db.uncancel_question(qid)
        return jsonify(ok=True)
    return jsonify(ok=True, jobs=db.cancel_question(qid))


@app.post("/api/questions/cancel_all")
def api_question_cancel_all():
    n = jobs = 0
    for r in db.q("SELECT id FROM questions WHERE " + db.OPEN_Q):
        jobs += db.cancel_question(r["id"])
        n += 1
    return jsonify(ok=True, n=n, jobs=jobs)


@app.post("/api/questions/<int:qid>")
def api_answer(qid):
    ans = (request.get_json(force=True).get("answer") or "").strip()
    db.answer_question(qid, ans)
    learned = None
    r = db.q("SELECT text FROM questions WHERE id=?", (qid,))
    if r and re.fullmatch(r"\d+(\.\d+)?", ans):
        skill = skill_from_question(r[0]["text"])
        skills = config.get("skills")
        if skill and not answers.find_skill(skill.lower(), skills):
            # remember it as a skill, so the same question in other words / languages is answered too
            skills[skill] = float(ans) if float(ans) % 1 else int(float(ans))
            db.set_setting("skills", skills)
            learned = skill
            relearn()
    # an answer that belongs in the profile (address, nationality ...) and is missing there: kept in the profile, so no
    # form asks for it again, whatever words it uses
    key = answers.profile_key(r[0]["text"]) if r and ans else None
    if key:
        p = config.get("profile")
        if not str(p.get(key) or "").strip() or (key == "address" and len(ans) > len(str(p.get(key)))):
            p[key] = ans
            db.set_setting("profile", p)
    return jsonify(ok=True, learned_skill=learned, learned_profile=key)


@app.get("/api/log")
def api_log():
    rows = db.q("SELECT * FROM log WHERE level<>'debug' ORDER BY id DESC LIMIT 200")
    return jsonify(rows)


@app.get("/export.csv")
def export_csv():
    try:  # same filter as the Jobs tab: /export.csv?status=applied&from=2026-12-01&to=2026-12-25
        sql, vals = jobs_where(request.args)
    except (ValueError, OverflowError, OSError):
        return Response("Dates must look like 2026-12-25.", status=400, mimetype="text/plain")
    stamp = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""
    # Titles, companies and notes come from web pages. A cell that starts like a formula gets an apostrophe
    # in front, so a spreadsheet program shows it as text and does not run it.
    def text(v):
        v = str(v or "")
        return "'" + v if v.lstrip()[:1] in ("=", "+", "-", "@") or v[:1] in ("\t", "\r", "\n") else v
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["applied_on", "last_change", "source", "site", "company", "title", "status", "note", "url", "place", "answer", "match_percent", "country"])
    for r in jobs_list(request.args, sql, vals)[0]:
        w.writerow([stamp(r["applied_at"]), stamp(r["updated"])] +
                   [text(v) for v in (r["source"], r["site"], r["company"], r["title"], r["status"], r["note"], r["url"], r["place"], r.get("outcome"))]
                   + ["" if r.get("score") is None else r["score"], text(r.get("location"))])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=applications.csv"})


if __name__ == "__main__":
    if not runner.single_instance():
        # a second dashboard would run a second bot on the same queue: the same job applied to twice
        print("\n  JobBot is ALREADY RUNNING on this PC.\n  Open  http://127.0.0.1:5005  in the browser - this second window is not needed.\n")
        sys.exit(0)
    # On your own PC: nothing to set. On a server:  JOBBOT_HOST=0.0.0.0  (and JOBBOT_PORT), behind an https web server.
    HOST, PORT = os.environ.get("JOBBOT_HOST", "127.0.0.1"), int(os.environ.get("JOBBOT_PORT", "5005"))
    print(f"\n  JobBot dashboard:  http://{HOST}:{PORT}\n")
    # the bot was running when the dashboard went down, and that user asked for it in the Settings: start it again
    _t = threading.Timer(3.0, runner.resume)
    _t.daemon = True
    _t.start()
    if HOST != "127.0.0.1":
        try:
            from waitress import serve           # a web server made for many users at once
            serve(app, host=HOST, port=PORT, threads=24)
            sys.exit(0)
        except ImportError:
            print("  waitress is not installed (pip install waitress): using Flask's simple server.\n")
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
