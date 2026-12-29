"""Accounts on a shared JobBot: the first account is the admin, password links, switching accounts off, deleting,
closed sign-up, and the guards of the login. Runs against a throw-away data folder, never the real one."""
import os, re, sqlite3, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_acc_")      # BEFORE the app is imported: accounts go here
import app as web
from bot import config, notify, runner

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

mails = []
notify.send = lambda run, subject, body: (mails.append((run.get("notify_to"), subject, body)) or (True, ""))
new = lambda: web.app.test_client()
post = lambda c, url, body=None, **kw: c.post(url, json=body or {}, **kw)
def wait_mail(n):
    for _ in range(50):
        if len(mails) >= n: return True
        time.sleep(0.05)
    return False

# ---- an account list made by the older version: the oldest account becomes the admin, logins stay good ----
c = sqlite3.connect(os.path.join(db.DATA, "users.db"))
c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, name TEXT, pass_hash TEXT, created REAL)")
c.execute("INSERT INTO users(email,name,pass_hash,created) VALUES('boss@example.com','Boss',?,1)", (web.generate_password_hash("first-password"),))
c.commit(); c.close()
a = new()
check("an older account list is upgraded and its oldest account is the admin", db.get_user(user_id=1)["role"] == "admin" and db.get_user(user_id=1)["disabled"] == 0)
check("the old password still works", post(a, "/api/login", {"email": "boss@example.com", "password": "first-password"}).get_json()["ok"])
check("the admin is told so", a.get("/api/state").get_json()["user"]["admin"] is True)

# ---- signing up ----
b = new()
check("a second account is a plain user", post(b, "/api/signup", {"email": "Ann@Example.com", "name": "Ann Sample", "password": "ann-password-1"}).get_json()["ok"]
      and db.get_user(email="ann@example.com")["role"] == "user" and b.get("/api/state").get_json()["user"]["admin"] is False)
check("a user cannot open the admin pages", b.get("/api/admin/users").status_code == 403 and post(b, "/api/admin/users/1", {"action": "disable"}).status_code == 403
      and post(b, "/api/admin/server", {"signup_open": True}).status_code == 403)
check("nobody logged in: admin pages say so", new().get("/api/admin/users").status_code == 401)
check("short passwords are refused", post(new(), "/api/signup", {"email": "x@example.com", "password": "short"}).status_code == 400)

# ---- the admin's list ----
r = a.get("/api/admin/users").get_json()
check("the list shows both accounts, no password and no hash", [u["email"] for u in r["users"]] == ["boss@example.com", "ann@example.com"] and r["me"] == 1
      and "pass_hash" not in str(r) and "smtp_password" not in r["server"], r)

# ---- closed sign-up, accounts made by the admin ----
check("sign-up can be closed", post(a, "/api/admin/server", {"signup_open": False}).get_json()["ok"] and new().get("/api/open").get_json()["signup"] is False
      and post(new(), "/api/signup", {"email": "late@example.com", "password": "late-password"}).status_code == 403 and not db.get_user(email="late@example.com"))
r = post(a, "/api/admin/users", {"email": "carl@example.com", "name": "Carl"}).get_json()
tok = re.search(r"/login\?reset=([\w-]+)$", r.get("link", ""))
check("the admin adds an account and gets a password link for that person", r["ok"] and tok and r["mailed"] is False, r)
check("the link is stored as a hash only", tok.group(1) not in str(db.get_user(email="carl@example.com")))
d = new()
check("the new person sets a password with the link and logs in", post(d, "/api/reset", {"token": tok.group(1), "password": "carl-password"}).get_json()["ok"]
      and post(d, "/api/login", {"email": "carl@example.com", "password": "carl-password"}).get_json()["ok"])
check("the link works once", post(new(), "/api/reset", {"token": tok.group(1), "password": "other-password"}).status_code == 400)
check("an old link is refused", (db.update_user(3, reset_hash="x" * 64, reset_until=time.time() - 5) or True) and db.user_by_reset("x" * 64) is None)
check("the same address twice is refused", post(a, "/api/admin/users", {"email": "carl@example.com"}).status_code == 400)

# ---- forgot password by e-mail ----
check("no mail server: forgot password says to ask the admin", post(new(), "/api/forgot", {"email": "ann@example.com"}).status_code == 400)
check("the admin sets the mail account; a test mail goes to the admin",
      post(a, "/api/admin/server", {"signup_open": False, "site_url": "https://jobs.example.com/", "smtp_host": "smtp.example.com", "smtp_port": 465,
                                    "smtp_user": "bot@example.com", "smtp_password": "app-pass", "test": True}).get_json()["sent"] and mails[-1][0] == "boss@example.com")
s = a.get("/api/admin/users").get_json()
check("the mail password is never sent back to the page", "app-pass" not in str(s) and s["has_mail_password"] is True)
check("saving again without a password keeps it", post(a, "/api/admin/server", {"signup_open": False, "site_url": "https://jobs.example.com", "smtp_host": "smtp.example.com",
                                                                               "smtp_port": 465, "smtp_user": "bot@example.com"}).get_json()["ok"] and web.server_settings()["smtp_password"] == "app-pass")
n = len(mails)
ok1 = post(new(), "/api/forgot", {"email": "nobody@example.com"}).get_json()
ok2 = post(new(), "/api/forgot", {"email": "ann@example.com"}).get_json()
check("forgot password answers the same for a known and an unknown address", ok1 == ok2 == {"ok": True})
check("only the known address gets a mail, with a link on the site's own address", wait_mail(n + 1) and len(mails) == n + 1 and mails[-1][0] == "ann@example.com"
      and "https://jobs.example.com/login?reset=" in mails[-1][2], mails[-1])
tok = re.search(r"reset=([\w-]+)", mails[-1][2]).group(1)
check("Ann is still logged in until she uses it", b.get("/api/state").status_code == 200)
check("the new password is set; the old login and the old password are gone",
      post(new(), "/api/reset", {"token": tok, "password": "ann-password-2"}).get_json()["ok"] and b.get("/api/state").status_code == 401
      and post(new(), "/api/login", {"email": "ann@example.com", "password": "ann-password-1"}).status_code == 400
      and post(b, "/api/login", {"email": "ann@example.com", "password": "ann-password-2"}).get_json()["ok"])

# ---- your own password and name ----
b2 = new(); post(b2, "/api/login", {"email": "ann@example.com", "password": "ann-password-2"})
check("changing the password needs the current one", post(b, "/api/password", {"current": "wrong", "password": "ann-password-3"}).status_code == 400)
check("after the change this browser stays in, the other one is logged out",
      post(b, "/api/password", {"current": "ann-password-2", "password": "ann-password-3"}).get_json()["ok"]
      and b.get("/api/state").status_code == 200 and b2.get("/api/state").status_code == 401)
check("the name can be changed", post(b, "/api/account", {"name": "  Ann   Example "}).get_json()["ok"] and b.get("/api/state").get_json()["user"]["name"] == "Ann Example")

# ---- switching off, roles, deleting ----
check("the admin cannot switch off, demote or delete the own account (the last admin)",
      all(post(a, "/api/admin/users/1", {"action": x, "confirm": "boss@example.com"}).status_code == 400 for x in ("disable", "make_user", "delete")))
check("a switched-off account is logged out at once and cannot log in or reset",
      post(a, "/api/admin/users/2", {"action": "disable"}).get_json()["ok"] and b.get("/api/state").status_code == 401
      and post(new(), "/api/login", {"email": "ann@example.com", "password": "ann-password-3"}).status_code == 403)
runner.state.of(3).update(running=True, user_id=3); stopped = []
old_stop = runner.stop; runner.stop = lambda uid=None: stopped.append(uid)
check("an account whose bot runs cannot be deleted", post(a, "/api/admin/users/3", {"action": "delete", "confirm": "carl@example.com"}).status_code == 409)
check("switching it off stops its bot", post(a, "/api/admin/users/3", {"action": "disable"}).get_json()["ok"] and stopped == [3])
runner.stop = old_stop; runner.state.of(3).update(running=False, user_id=None)
check("switched on again", post(a, "/api/admin/users/2", {"action": "enable"}).get_json()["ok"]
      and post(b, "/api/login", {"email": "ann@example.com", "password": "ann-password-3"}).get_json()["ok"])
check("'log out everywhere' throws the account out", post(a, "/api/admin/users/2", {"action": "logout"}).get_json()["ok"] and b.get("/api/state").status_code == 401)
check("a second admin can be made and then manages accounts", post(a, "/api/admin/users/2", {"action": "make_admin"}).get_json()["ok"]
      and post(b, "/api/login", {"email": "ann@example.com", "password": "ann-password-3"}).get_json()["ok"] and b.get("/api/admin/users").status_code == 200)
folder = os.path.join(db.DATA, "3")
post(a, "/api/admin/users/3", {"action": "enable"}); post(d, "/api/login", {"email": "carl@example.com", "password": "carl-password"}); d.get("/api/state")   # Carl has data now
check("deleting needs the e-mail address typed", os.path.isdir(folder) and post(a, "/api/admin/users/3", {"action": "delete", "confirm": "yes"}).status_code == 400 and db.get_user(user_id=3))
rd = post(a, "/api/admin/users/3", {"action": "delete", "confirm": "carl@example.com"}).get_json()
check("deleting removes the account and its data folder; its login is gone", rd["ok"]
      and not db.get_user(user_id=3) and not os.path.isdir(folder) and d.get("/api/state").status_code == 401, (rd, db.get_user(user_id=3), os.path.isdir(folder) and os.listdir(folder)))
check("one user never sees another one's data", (db.use_user(1) or db.add_job("https://jobs.example.com/boss-1", "manual", "Boss job", "Firm")) and
      "Boss job" in str(a.get("/api/jobs").get_json()) and "Boss job" not in str(b.get("/api/jobs").get_json()))

# ---- guards of the login ----
check("a change sent from another website is refused, from this site it is not",
      a.post("/api/account", json={"name": "Evil"}, headers={"Origin": "https://evil.example"}).status_code == 403
      and a.post("/api/account", json={"name": "Boss"}, headers={"Origin": "http://localhost"}).status_code == 200
      and a.post("/api/account", json={"name": "Evil"}, headers={"Referer": "https://evil.example/page"}).status_code == 403)
g = new(); codes = [post(g, "/api/login", {"email": "boss@example.com", "password": "guess-%d" % i}).status_code for i in range(9)]
check("guessing a password is stopped after 8 tries, also with the right one", codes == [400] * 8 + [429]
      and post(g, "/api/login", {"email": "boss@example.com", "password": "first-password"}).status_code == 429, codes)
web.TRIES.clear()
check("after the wait the right password works again", post(g, "/api/login", {"email": "boss@example.com", "password": "first-password"}).get_json()["ok"])
h = new(); post(h, "/api/login", {"email": "boss@example.com", "password": "first-password"})
jar = h.get_cookie("session")
check("the login cookie cannot be read by page scripts", jar is not None and jar.http_only)

print("ACCOUNTS CORRECT" if not bad else "FAILED: " + "; ".join(bad))
sys.stdout.flush(); os._exit(1 if bad else 0)
