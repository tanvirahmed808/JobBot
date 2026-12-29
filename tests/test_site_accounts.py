"""Setting "make_accounts": on a site that only takes applications with an account the bot makes one for you (once),
logs in with it afterwards, and never does so in a dry run or with the setting off. Throw-away data folder; the site
is made here, nothing is opened on the internet."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db
db.DATA = tempfile.mkdtemp(prefix="jobbot_test_acc_")
from bot import accounts, ats, config, forms
from playwright.sync_api import sync_playwright

bad = []
def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info if not ok else "")
    if not ok: bad.append(name)

uid = db.create_user("a@example.com", "A", "x")
db.use_user(uid); db.init(); config.ensure_defaults()
db.set_setting("profile", dict(config.get("profile"), first_name="Lea", last_name="Test", email="lea@example.com", phone="+49 151 000"))
prof, skills = config.get("profile"), config.get("skills")
check("making accounts is OFF unless you switch it on", config.get("run").get("make_accounts") is False)
ON = dict(config.get("run"), make_accounts=True, dry_run=False, captcha_wait_minutes=0.05)

JS = """<script>
const users = () => JSON.parse(localStorage.users || '{}'), me = () => localStorage.user;
function reg() { const u = users(), e = document.getElementById('email').value;
  if (document.getElementById('pw').value !== document.getElementById('pw2').value || !document.getElementById('terms').checked) { document.getElementById('msg').innerText = 'Please check the form'; return; }
  if (u[e]) { document.getElementById('msg').innerText = 'This e-mail is already registered'; return; }
  u[e] = document.getElementById('pw').value; localStorage.users = JSON.stringify(u); localStorage.regs = (+localStorage.regs || 0) + 1;
  localStorage.seen = JSON.stringify({ first: document.getElementById('fn').value, last: document.getElementById('ln').value, news: document.getElementById('news').checked });
  if (location.host.startsWith('verify')) { document.body.innerHTML = '<h1>Almost done</h1><p>We sent you an e-mail. Please confirm your e-mail address.</p>'; return; }
  localStorage.user = e; location.href = '/welcome'; }
function login() { const u = users(), e = document.getElementById('email').value;
  if (u[e] && u[e] === document.getElementById('pw').value) { localStorage.user = e; location.href = '/welcome'; } else document.getElementById('msg').innerText = 'Incorrect password or e-mail'; }
</script>"""
PAGES = {
 "/job/1": "<h1>Developer</h1><a href='/apply'>Apply now</a>",
 "/apply": "<script>if (!localStorage.user) location.href = '/login'</script><h1>Your application</h1><form><label for=e>E-Mail</label><input id=e type=email><input type=file name=cv><input name=n><button type=submit>Send application</button></form>",
 "/login": JS + "<h1>Log in</h1><form onsubmit='login();return false'><label for=email>E-Mail</label><input id=email type=email><label for=pw>Password</label><input id=pw type=password><button type=submit>Log in</button></form><p id=msg></p><a href='/register'>Create an account</a> <button>Sign in with Google</button>",
 "/register": JS + "<h1>Create your account</h1><form onsubmit='reg();return false'><label for=fn>First name</label><input id=fn><label for=ln>Last name</label><input id=ln><label for=email>E-Mail</label><input id=email type=email>"
              "<label for=pw>Password</label><input id=pw type=password><label for=pw2>Repeat password</label><input id=pw2 type=password>"
              "<label><input type=checkbox id=terms> I accept the terms and the privacy policy</label><label><input type=checkbox id=news> Send me the newsletter</label>"
              "<button type=submit>Create account</button></form><p id=msg></p><a href='/login'>Log in</a>",
 "/welcome": "<h1>Welcome</h1><p>You are logged in.</p><a href='/job/1'>Jobs</a>",
 "/confirm": "<script>const u = JSON.parse(localStorage.users || '{}'); localStorage.user = Object.keys(u)[0]</script><h1>Your e-mail is confirmed</h1>",
}
class Reached(Exception): pass
def stop(*a, **k): raise Reached()
real_fill, forms.fill = forms.fill, stop
def go(pg, host, run):
    try:
        ats._apply(pg, {"id": 1, "url": f"https://{host}/job/1", "title": "Dev", "note": ""}, prof, skills, run, lambda t: None)
        return "done"
    except Reached:
        return "FORM"
    except Exception as e:
        return f"{type(e).__name__}: {e}"

with sync_playwright() as p:
    br = p.chromium.launch(headless=True)
    ctx = br.new_context()
    ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body="<html><body>" + PAGES.get(r.request.url.split("/", 3)[3].split("?")[0].join(["/", ""]), "<h1>404</h1>") + "</body></html>"))
    pg = ctx.new_page()
    H = "jobs.acme.example"
    ls = lambda key: pg.evaluate("k => localStorage[k] || ''", key)
    r = go(pg, H, dict(ON, make_accounts=False))
    check("setting off: a site that wants a login is left for you, no account is made", "NeedsYou" in r and "login" in r.lower() and not accounts.listing(), r)
    r = go(pg, H, dict(ON, dry_run=True))
    check("dry run: no account is made either - the bot does not even touch the login", "NeedsYou" in r and "login" in r.lower() and not accounts.listing() and not ls("regs"), r)
    r = go(pg, H, ON)
    acc = accounts.get(f"https://{H}/")
    check("setting on: the bot makes your account and gets to the application form", r == "FORM" and acc and acc["email"] == "lea@example.com" and acc["state"] in ("made", "ok"), (r, acc))
    import json
    seen = json.loads(ls("seen") or "{}"); users = json.loads(ls("users") or "{}")
    check("... with your name, your e-mail and the password it keeps", seen.get("first") == "Lea" and seen.get("last") == "Test" and users.get("lea@example.com") == acc["password"] and len(acc["password"]) >= 16, (seen, users))
    check("... the terms are ticked, the newsletter is not", seen.get("news") is False)
    raw = db.q("SELECT secret FROM site_accounts")[0]["secret"]
    check("the password is not kept in plain text", acc["password"] not in raw and len(raw) > 40)
    check("it is in the Improvements list", any("made your account" in i["text"] for i in db.improvements()))
    pg.evaluate("() => localStorage.removeItem('user')")
    r = go(pg, H, ON)
    check("next job there: logged in with that account, no second one made", r == "FORM" and ls("regs") == "1" and len(accounts.listing()) == 1 and accounts.get(f"https://{H}/")["state"] == "ok", (r, ls("regs")))
    pg.evaluate("() => { localStorage.removeItem('user'); localStorage.users = JSON.stringify({ 'lea@example.com': 'changed-by-you' }); }")
    r = go(pg, H, ON)
    check("the site does not take the login any more: said plainly, nothing is retried blindly", "did not take the login" in r and ls("regs") == "1", r)
    # an account you made yourself with that e-mail
    H2 = "jobs.other.example"
    pg.goto(f"https://{H2}/welcome"); pg.evaluate("() => { localStorage.users = JSON.stringify({ 'lea@example.com': 'yours' }); }")
    r = go(pg, H2, ON)
    check("an account of your own exists there: the bot keeps nothing and tells you", "account with your e-mail already" in r and accounts.get(f"https://{H2}/") is None, (r, accounts.listing()))
    # the site wants the e-mail confirmed
    H3 = "verify.firm.example"
    r = go(pg, H3, ON)
    check("the site wants the e-mail confirmed: the account is kept and you are told to press the link", "confirm the address" in r and accounts.get(f"https://{H3}/")["state"] == "made", r)
    mails = [{"from": "noreply@firm.example", "subject": "Please confirm your e-mail", "text": f"Hello Lea, confirm here: https://{H3}/confirm?token=abc. Unsubscribe: https://{H3}/unsubscribe"}]
    link = accounts.verify_link(dict(ON, read_mail=True, imap_host="h", imap_user="u", imap_password="p"), f"https://{H3}/", 0, fetch=lambda *a: mails)
    check("with 'read my mailbox' on, the confirmation link is found in the mail (not the unsubscribe link)", link == f"https://{H3}/confirm?token=abc", link)
    check("... and nothing is read when that setting is off", accounts.verify_link(ON, f"https://{H3}/", 0, fetch=lambda *a: mails) == "")
    pg.goto(link); r = go(pg, H3, ON)
    check("after the confirmation the job goes on by itself", r == "FORM", r)
    check("one account per site: pages of the same site share it, shared systems are told apart",
          accounts.site("https://www.acme.example/x") == accounts.site("https://acme.example/y") and accounts.site("https://a.teamtailor.com/x") != accounts.site("https://b.teamtailor.com/x") and accounts.site("https://acme.wd3.myworkdayjobs.com/a") != accounts.site("https://other.wd3.myworkdayjobs.com/a"))
    pw = {accounts.new_password() for _ in range(50)}
    check("every password is different and has letters, digits and a sign", len(pw) == 50 and all(any(c.isdigit() for c in x) and any(c.isupper() for c in x) and any(c in "!#%+" for c in x) for x in pw))
    accounts.forget(accounts.site(f"https://{H}/"))
    check("'Forget' takes an account off the list", accounts.get(f"https://{H}/") is None and len(accounts.listing()) == 1)
    br.close()

print("\nSITE ACCOUNTS CORRECT" if not bad else "\nFAILED: " + ", ".join(bad))
sys.stdout.flush()
os._exit(1 if bad else 0)
